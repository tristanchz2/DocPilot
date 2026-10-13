import logging
import os
import unicodedata
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, ValidationError

from .concept_service import batch_chunks, build_prompt
from .embedding_service import generate_embeddings_for_chunks
from .llm_json import JsonReplyError, ask_json, json_object
from .llm_service import chat_complete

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

SYSTEM_PROMPT = """You extract the individual requirements from software requirement documents such as a URS or an SRS. Reply with one JSON object only, no prose:
{"requirements": [{"code": "FR-3", "title": "...", "text": "...", "kind": "functional", "priority": "High", "feature": "Login", "chunks": [0]}]}

Rules:
- One entry per requirement statement: something the system shall do, a quality it must have, a rule it must follow or a constraint on how it is built. Skip headings, tables of contents, introductions, glossary entries, examples and anything that isn't a requirement.
- code: the identifier the document gives the requirement (FR-3, NFR2, BR1, R.4.1), or "" if it has none. Never invent one.
- title: at most 120 characters naming the requirement, taken from the document's heading when it has one.
- text: the requirement statement as the document writes it, at most 1200 characters. Keep the wording; don't summarise or merge statements.
- kind: functional (behaviour the system provides), non_functional (a quality such as performance, security, usability or availability), business_rule (a policy of the organisation the system must respect), constraint (a limit on technology, platform, standards, interfaces or the project), other.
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


def normalise_kind(kind: str) -> str:
    value = kind.strip().lower().replace("-", "_").replace(" ", "_")
    return value if value in KINDS else "other"


def parse_reply(reply: str, allowed: set[int]) -> list[ExtractedRequirement]:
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
        requirement = ExtractedRequirement(
            code=clean(item.code, MAX_CODE_CHARS),
            title=clean(item.title, MAX_TITLE_CHARS) or text[:MAX_TITLE_CHARS].rstrip(" .,;:"),
            text=text,
            kind=normalise_kind(item.kind),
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


def extract_requirements(texts: list[str], user_settings: dict | None, complete=None) -> list[ExtractedRequirement]:
    complete = complete or chat_complete
    merged: dict[str, ExtractedRequirement] = {}
    batches = batch_chunks(texts, BATCH_CHARS)
    for number, indices in enumerate(batches, start=1):
        allowed = set(indices)
        try:
            requirements = ask_json(
                SYSTEM_PROMPT,
                build_prompt(texts, indices),
                user_settings,
                lambda reply: parse_reply(reply, allowed),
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
    return generate_embeddings_for_chunks(texts, user_settings)
