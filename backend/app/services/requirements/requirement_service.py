import logging
import os
import unicodedata
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, ValidationError

from ..academic.concept_service import batch_chunks, build_prompt
from ..rag.embedding_service import generate_embeddings_for_chunks
from ..llm.llm_json import JsonReplyError, ask_json, json_object
from ..llm.llm_service import chat_complete
from ..llm.llm_trace import call_context

logger = logging.getLogger(__name__)

BATCH_CHARS = int(os.environ.get("REQUIREMENT_BATCH_CHARS", "12000"))
KINDS = ("functional", "non_functional", "business_rule", "constraint", "other")
MAX_CODE_CHARS = 40
MAX_TITLE_CHARS = 120
MAX_TEXT_CHARS = 1200
MAX_PRIORITY_CHARS = 20
MAX_FEATURE_CHARS = 80
MAX_PER_BATCH = 80
CALL_TIMEOUT_SECONDS = 180

SYSTEM_PROMPT = """You extract the requirements a software project must satisfy from documents such as a URS or an SRS. Reply with one JSON object only, no prose:
{"requirements": [{"code": "FR1", "title": "...", "text": "...", "kind": "functional", "priority": "High", "feature": "Login", "chunks": [0]}]}

Rules:
- One entry per requirement statement. Skip headings, tables of contents, introductions, glossary entries, examples and anything that isn't a requirement.
- kind: functional (behaviour the system provides, i.e. what a user or another system can do), non_functional (a quality such as performance, security, usability or availability), business_rule (a policy of the organisation the system must respect), constraint (a limit on technology, platform, standards, interfaces or the project), other.
- code: the identifier the document gives the requirement (FR1, NFR2, BR1, C3, R.4.1), or "" if it has none. Never invent one.
- title: at most 120 characters naming the requirement, taken from the document's heading when it has one.
- text: the requirement statement as the document writes it, at most 1200 characters. Keep the wording; don't summarise or merge statements.
- priority: the priority the document states (High, Medium, Low, Must, Should, Could), or "".
- feature: the capability or area the requirement concerns, in at most four words (Login, Document upload, Reporting). Use the same wording for the same feature.
- chunks: the indices of the chunks the statement appears in. Use only the indices given."""


class RequirementExtractionError(JsonReplyError):
    pass


class RequirementItem(BaseModel):
    code: str = ""
    title: str = ""
    text: str = ""
    kind: str = "other"
    priority: str = ""
    feature: str = ""
    chunks: list[int] = Field(default_factory=list)


class RequirementReply(BaseModel):
    requirements: list[RequirementItem] = Field(default_factory=list)


@dataclass
class ExtractedRequirement:
    code: str
    title: str
    text: str
    kind: str
    priority: str = ""
    feature: str = ""
    chunk_indices: set[int] = field(default_factory=set)

    @property
    def key(self) -> str:
        return f"code:{self.code.casefold()}" if self.code else f"text:{text_key(self.text)}"

    def absorb(self, other: "ExtractedRequirement") -> None:
        self.chunk_indices |= other.chunk_indices
        self.priority = self.priority or other.priority
        self.feature = self.feature or other.feature
        if len(other.text) > len(self.text):
            self.text = other.text


def text_key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def clean(text: str, limit: int) -> str:
    return " ".join(text.split())[:limit].strip()


KIND_ALIASES = {
    "fr": "functional",
    "func": "functional",
    "functional_requirement": "functional",
    "functional_requirements": "functional",
    "feature": "functional",
    "nfr": "non_functional",
    "nonfunctional": "non_functional",
    "non_func": "non_functional",
    "non_functional_requirement": "non_functional",
    "non_functional_requirements": "non_functional",
    "quality": "non_functional",
    "br": "business_rule",
    "businessrule": "business_rule",
    "business_rules": "business_rule",
    "rule": "business_rule",
    "c": "constraint",
    "constraints": "constraint",
}


def normalise_kind(kind: str) -> str:
    value = kind.strip().lower().replace("-", "_").replace(" ", "_")
    if value in KINDS:
        return value
    return KIND_ALIASES.get(value, "other")


# A requirement project has two upload channels. A requirements document may state
# functional requirements; a supporting document (policy, interface, API description) must
# not. The channel decides the prompt and, for supporting documents, filters FRs out.
CATEGORIES = ("requirements", "supporting")

REQUIREMENTS_CLAUSE = (
    "\n\nThis document is a requirements document. It states each functional requirement as its own "
    "numbered section (for example FR-1, FR-2 or REQ-01) rather than folding them into running prose. "
    "Extract every such numbered section as one functional requirement and keep its number as the code. "
    "Do not turn background, examples or loose prose into functional requirements. Also extract the "
    "non-functional requirements, business rules and constraints the document states."
)

SUPPORTING_CLAUSE = (
    "\n\nThis document is a supporting document (a policy, a set of business rules, or an interface or "
    "API description). It does not define functional requirements: never emit a functional requirement "
    "for it. Extract only the business rules, non-functional requirements and constraints it states."
)


def category_system_prompt(category: str) -> str:
    return SYSTEM_PROMPT + (SUPPORTING_CLAUSE if category == "supporting" else REQUIREMENTS_CLAUSE)


def parse_reply(reply: str, allowed: set[int], category: str = "requirements") -> list[ExtractedRequirement]:
    try:
        parsed = RequirementReply.model_validate(json_object(reply))
    except (JsonReplyError, ValidationError) as exc:
        raise RequirementExtractionError(str(exc).splitlines()[0]) from None

    found: dict[str, ExtractedRequirement] = {}
    for item in parsed.requirements:
        text = clean(item.text, MAX_TEXT_CHARS)
        indices = {index for index in item.chunks if index in allowed}
        if not text or not indices:
            continue
        kind = normalise_kind(item.kind)
        if category == "supporting" and kind == "functional":
            # A supporting document never defines functional requirements.
            continue
        requirement = ExtractedRequirement(
            code=clean(item.code, MAX_CODE_CHARS),
            title=clean(item.title, MAX_TITLE_CHARS) or text[:MAX_TITLE_CHARS].rstrip(" .,;:"),
            text=text,
            kind=kind,
            priority=clean(item.priority, MAX_PRIORITY_CHARS),
            feature=clean(item.feature, MAX_FEATURE_CHARS),
            chunk_indices=indices,
        )
        existing = found.get(requirement.key)
        if existing is None:
            if len(found) >= MAX_PER_BATCH:
                break
            found[requirement.key] = requirement
        else:
            existing.absorb(requirement)
    return list(found.values())


def extract_requirements(
    texts: list[str],
    user_settings: dict | None,
    complete=None,
    category: str = "requirements",
) -> list[ExtractedRequirement]:
    complete = complete or chat_complete
    system_prompt = category_system_prompt(category)
    merged: dict[str, ExtractedRequirement] = {}
    batches = batch_chunks(texts, BATCH_CHARS)
    for number, indices in enumerate(batches, start=1):
        allowed = set(indices)
        try:
            requirements = ask_json(
                system_prompt,
                build_prompt(texts, indices),
                user_settings,
                lambda reply: parse_reply(reply, allowed, category),
                complete=complete,
                timeout=CALL_TIMEOUT_SECONDS,
                part=number,
                total=len(batches),
                what="requirement",
            )
        except JsonReplyError as exc:
            raise RequirementExtractionError(str(exc)) from None
        for requirement in requirements:
            existing = merged.get(requirement.key)
            if existing is None:
                merged[requirement.key] = requirement
            else:
                existing.absorb(requirement)
    ordered = list(merged.values())
    ordered.sort(key=lambda requirement: min(requirement.chunk_indices))
    return ordered


def embed_requirements(requirements: list[ExtractedRequirement], user_settings: dict | None) -> list[list[float] | None]:
    texts = [f"{requirement.title}: {requirement.text}" for requirement in requirements]
    with call_context("requirement embeddings"):
        return generate_embeddings_for_chunks(texts, user_settings)
