"""Trusted per-request context and budgets, never supplied by the model."""
import json
import re
import time
from dataclasses import dataclass, field, replace
from contextlib import contextmanager

from .. import database as db
from ..core.document_chat import fits_budget
from ..schemas.chat import ChatSourceItem
from ..services.llm.cancellable_chat_service import CURRENT_TRANSPORT
from .config import AgentConfig


class AgentBudgetExceeded(RuntimeError):
    """Recoverable admission exhaustion; access and cancellation still fail closed."""


@dataclass
class AgentContext:
    project_id: int
    user_id: int
    expert: str
    settings: dict
    config: AgentConfig
    top_k: int = 5
    mode: str = "hybrid"
    started: float = field(default_factory=time.monotonic)
    model_calls: int = 0
    tool_calls: int = 0
    input_units: int = 0
    output_reserved: int = 0
    versions: dict = field(default_factory=dict)
    sources: dict = field(default_factory=dict)
    requirements: dict = field(default_factory=dict)
    tool_results: dict = field(default_factory=dict)
    stalled_steps: int = 0
    phase: str | None = None
    output_actual: int = 0
    settled_calls: int = 0
    expansion_attempted: bool = False
    expansion_query: str | None = None
    expansion_terms: tuple[str, ...] = ()
    question: str = ""
    retrieval_grade: dict | None = None
    grading_fingerprint: str | None = None
    grading_calls: int = 0
    retrieval_retry_used: bool = False

    @contextmanager
    def stage(self, phase):
        previous = self.phase
        self.phase = phase
        try:
            yield
        finally:
            self.phase = previous

    def phase_limits(self, phase=None):
        phase = phase or self.phase
        if phase in {"decision", "verification", "revision", "expansion", "grading"}:
            return replace(self.config.limits,
                           max_output_tokens=getattr(self.config, f"{phase}_output_tokens"),
                           timeout_seconds=getattr(self.config, f"{phase}_timeout"))
        return self.config.limits

    def reserves(self, phase):
        review = self.phase_limits("verification")
        review_reserve = (1, review.context_tokens, review.max_output_tokens, review.timeout_seconds) if self.config.verification_enabled else (0, 0, 0, 0)
        if phase in {"decision", "tool", "expansion", "grading"}:
            answer = self.config.limits
            return tuple(a + b for a, b in zip(
                (1, answer.context_tokens, answer.max_output_tokens, answer.timeout_seconds), review_reserve))
        if phase in {"answer", "revision"}:
            return review_reserve
        return 0, 0, 0, 0

    def can_start(self, phase, messages, tools=None):
        try:
            self._admit(messages, self.phase_limits(phase), tools, phase)
            return True
        except AgentBudgetExceeded:
            return False

    def check(self):
        transport = CURRENT_TRANSPORT.get()
        if transport is not None and transport.stopped.is_set():
            raise RuntimeError("Agent request cancelled.")
        remaining = self.config.total_seconds - (time.monotonic() - self.started)
        if remaining <= 0:
            raise AgentBudgetExceeded("Agent request reached its total deadline.")
        return remaining

    def authorize(self):
        self.check()
        project = db.find_project_by_id(self.project_id, self.user_id)
        if not project or project.get("expert", "basic") != self.expert:
            raise RuntimeError("Project access or expert mode changed. Please retry.")

    def document(self, document_id):
        self.check()
        doc = db.get_project_document(document_id, self.user_id)
        if not doc or doc["project_id"] != self.project_id:
            raise RuntimeError("Document is not available in this project.")
        if doc["status"] != "ready" or doc["processing_stage"] != "completed":
            raise RuntimeError("Document is not ready.")
        version = str(doc["updated_at"])
        if document_id in self.versions and self.versions[document_id] != version:
            raise RuntimeError("Document changed during the agent request. Please retry.")
        self.versions[document_id] = version
        return doc

    def remember(self, sources):
        for source in sources:
            self.document(source.document_id)
            key = (source.document_id, source.chunk_index)
            previous = self.sources.get(key)
            # Reading an already retrieved passage must not erase its ranking score.
            if (source.score is None and previous is not None
                    and previous.content == source.content):
                source = source.model_copy(update={"score": previous.score})
            self.sources[key] = source

    def validate_sources(self):
        self.authorize()
        for document_id in self.versions:
            self.document(document_id)
            chunks = {c["chunk_index"]: c["content"] for c in db.get_document_chunks(document_id, self.user_id)}
            for (doc_id, index), source in self.sources.items():
                if doc_id == document_id and chunks.get(index) != source.content:
                    raise RuntimeError("Source passages changed during the agent request.")

    def remember_requirements(self, rows):
        """Track requirements the agent actually read, for citation reporting."""
        for row in rows:
            self.requirements[int(row["id"])] = {
                "id": int(row["id"]),
                "code": row.get("code") or "",
                "title": row.get("title") or "",
                "kind": row.get("kind") or "other",
                "filename": row.get("filename") or "",
            }

    def cited_requirements(self, answer: str):
        """Keep only the requirements the final answer cites, by code or [#id]."""
        by_code = {row["code"].casefold(): row for row in self.requirements.values() if row["code"]}
        found = []
        for token in re.findall(r"\[([^\]]+)\]", answer or ""):
            token = token.strip()
            if token.startswith("#") and token[1:].isdigit():
                row = self.requirements.get(int(token[1:]))
            else:
                row = by_code.get(token.casefold())
            if row is not None and row not in found:
                found.append(row)
        return found

    def fits(self, messages, tools=None, reserve=0):
        encoded = json.dumps({"messages": messages, "tools": tools}, ensure_ascii=False)
        limits = replace(self.config.limits, safety_tokens=self.config.limits.safety_tokens + reserve)
        return fits_budget([{"role": "user", "content": encoded}], limits)

    def _admit(self, messages, limits, tools, phase):
        remaining = self.check()
        # Include tool schemas and tool-call arguments in admission accounting.
        encoded = json.dumps({"messages": messages, "tools": tools}, ensure_ascii=False)
        admitted = [{"role": "user", "content": encoded}]
        if not fits_budget(admitted, limits):
            raise AgentBudgetExceeded("Agent context budget exceeded. Narrow the question or history.")
        size = len(encoded.encode("utf-8")) + 64
        calls, inputs, outputs, seconds = self.reserves(phase)
        if (self.model_calls + 1 + calls > self.config.max_model_calls
                or self.input_units + size + inputs > self.config.max_input_units
                or self.output_reserved + limits.max_output_tokens + outputs > self.config.max_output_tokens):
            raise AgentBudgetExceeded("Agent cumulative model budget exhausted.")
        if remaining - seconds < 1:
            raise AgentBudgetExceeded("Agent is preserving time for its answer and verification.")
        return size, replace(limits, timeout_seconds=min(limits.timeout_seconds, remaining - seconds))

    def charge(self, messages, limits, tools=None):
        size, limits = self._admit(messages, limits, tools, self.phase)
        self.model_calls += 1
        self.input_units += size
        self.output_reserved += limits.max_output_tokens
        return limits

    def settle(self, limits, payload, provider):
        """Replace this call's reservation only when reported output usage is valid."""
        if not isinstance(payload, dict):
            return
        usage = payload.get("usage")
        count = payload.get("eval_count") if provider == "ollama" else (
            usage.get("completion_tokens") if isinstance(usage, dict) else None)
        if type(count) is not int or count < 0:
            return
        # Zero usage for a nonempty response is not reliable enough to refund it.
        if count == 0:
            return
        self.output_reserved += count - limits.max_output_tokens
        self.output_actual += count
        self.settled_calls += 1

    def source(self, row, filename=None):
        return ChatSourceItem(document_id=row["document_id"], filename=filename or row["filename"],
                              chunk_index=row["chunk_index"], content=row["content"], score=None)
