import logging
import os
import unicodedata
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, ValidationError

from .embedding_service import generate_embeddings_for_chunks
from .llm_json import JsonReplyError, ask_json, json_object
from .llm_service import chat_complete

logger = logging.getLogger(__name__)

BATCH_CHARS = int(os.environ.get("CONCEPT_BATCH_CHARS", "12000"))
MAX_NAME_CHARS = 80
MAX_KEY_CHARS = 120
MAX_DESCRIPTION_CHARS = 300
MAX_CONCEPTS_PER_BATCH = 60
CALL_TIMEOUT_SECONDS = 120

SYSTEM_PROMPT = """You extract the key concepts a student must learn from course material.
Reply with one JSON object only, no prose, in this shape:
{"concepts": [{"name": "...", "description": "...", "chunks": [0, 2]}]}

Rules:
- A concept is a term, method, principle or relationship the material teaches. Skip boilerplate such as course admin, page headers, references and navigation.
- name: the canonical name as the material writes it, singular, at most 80 characters, in the material's language.
- description: one sentence of at most 300 characters explaining the concept using only what the material says.
- chunks: the indices of every chunk that explains or uses the concept. Use only the indices given.
- At most 6 concepts per chunk. Merge repeats into one entry."""


class ConceptExtractionError(JsonReplyError):
    pass


class ConceptItem(BaseModel):
    name: str = ""
    description: str = ""
    chunks: list[int] = Field(default_factory=list)


class ConceptReply(BaseModel):
    concepts: list[ConceptItem] = Field(default_factory=list)


@dataclass
class ExtractedConcept:
    name: str
    description: str = ""
    chunk_indices: set[int] = field(default_factory=set)

    @property
    def key(self) -> str:
        return name_key(self.name)


def name_key(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).split()).casefold()[:MAX_KEY_CHARS]


def batch_chunks(texts: list[str], budget: int | None = None) -> list[list[int]]:
    budget = BATCH_CHARS if budget is None else budget
    batches: list[list[int]] = []
    current: list[int] = []
    used = 0
    for index, text in enumerate(texts):
        if current and used + len(text) > budget:
            batches.append(current)
            current, used = [], 0
        current.append(index)
        used += len(text)
    if current:
        batches.append(current)
    return batches


def build_prompt(texts: list[str], indices: list[int]) -> str:
    parts = [f'<chunk index="{index}">\n{texts[index].strip()}\n</chunk>' for index in indices]
    return "Chunks:\n\n" + "\n\n".join(parts)


def parse_reply(reply: str, allowed: set[int]) -> list[ExtractedConcept]:
    try:
        parsed = ConceptReply.model_validate(json_object(reply))
    except (JsonReplyError, ValidationError) as exc:
        raise ConceptExtractionError(str(exc).splitlines()[0]) from None

    concepts: dict[str, ExtractedConcept] = {}
    for item in parsed.concepts:
        name = " ".join(item.name.split())[:MAX_NAME_CHARS].strip()
        indices = {index for index in item.chunks if index in allowed}
        if not name or not indices:
            continue
        description = " ".join(item.description.split())[:MAX_DESCRIPTION_CHARS]
        concept = concepts.get(name_key(name))
        if concept is None:
            if len(concepts) >= MAX_CONCEPTS_PER_BATCH:
                break
            concept = ExtractedConcept(name=name, description=description)
            concepts[concept.key] = concept
        elif not concept.description:
            concept.description = description
        concept.chunk_indices |= indices
    return list(concepts.values())


def extract_concepts(texts: list[str], user_settings: dict | None, complete=None) -> list[ExtractedConcept]:
    complete = complete or chat_complete
    merged: dict[str, ExtractedConcept] = {}
    batches = batch_chunks(texts)
    for number, indices in enumerate(batches, start=1):
        allowed = set(indices)
        try:
            concepts = ask_json(
                SYSTEM_PROMPT,
                build_prompt(texts, indices),
                user_settings,
                lambda reply: parse_reply(reply, allowed),
                complete=complete,
                timeout=CALL_TIMEOUT_SECONDS,
                part=number,
                total=len(batches),
                what="concept",
            )
        except JsonReplyError as exc:
            raise ConceptExtractionError(str(exc)) from None
        for concept in concepts:
            existing = merged.get(concept.key)
            if existing is None:
                merged[concept.key] = concept
            else:
                existing.chunk_indices |= concept.chunk_indices
                if not existing.description:
                    existing.description = concept.description
    return list(merged.values())


def embed_concepts(concepts: list[ExtractedConcept], user_settings: dict | None) -> list[list[float] | None]:
    texts = [f"{concept.name}: {concept.description}" if concept.description else concept.name for concept in concepts]
    return generate_embeddings_for_chunks(texts, user_settings)
