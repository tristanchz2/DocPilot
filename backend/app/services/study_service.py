import math
import os
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, ValidationError

from ..database import (
    create_study_items,
    get_concept_passages,
    list_study_texts,
    select_study_concepts,
)
from .llm_json import JsonReplyError, ask_json, json_object
from .llm_service import chat_complete
from .summary_service import check_llm_configured

KINDS = ("flashcard", "quiz")
MAX_COUNT = 20
PASSAGES_PER_CONCEPT = 6
PASSAGE_CHARS = 1500
EXISTING_PER_CONCEPT = 20
BATCH_CHARS = int(os.environ.get("STUDY_BATCH_CHARS", "12000"))
CALL_TIMEOUT_SECONDS = 180
MIN_OPTIONS = 3
MAX_OPTIONS = 5
MAX_PROMPT_TEXT = 300
MAX_ANSWER_TEXT = 600
MAX_OPTION_TEXT = 200

FLASHCARD_SYSTEM = """You write flashcards that help a student learn course material. Reply with one JSON object only:
{"items": [{"concept_id": 12, "front": "...", "back": "...", "sources": [345]}]}

Rules:
- Make exactly the requested number of cards for every concept.
- front: a question or prompt of at most 300 characters. back: the answer in at most 600 characters, using only what the passages say.
- sources: the ids of the passages the back is taken from. Use only the passage ids given for that concept. Every card needs at least one source.
- Don't repeat the existing cards listed for a concept. Vary the angle: definition, why it matters, how it relates to other ideas, a worked example."""

QUIZ_SYSTEM = """You write multiple-choice quiz questions that test a student on course material. Reply with one JSON object only:
{"items": [{"concept_id": 12, "question": "...", "options": ["...", "...", "...", "..."], "answer": 0, "explanation": "...", "sources": [345]}]}

Rules:
- Make exactly the requested number of questions for every concept.
- question: at most 300 characters. options: exactly 4 distinct options of at most 200 characters each; one is correct and the others are plausible but wrong according to the passages.
- answer: the index of the correct option, starting at 0. explanation: at most 600 characters saying why, using only what the passages say.
- sources: the ids of the passages the answer is taken from. Use only the passage ids given for that concept. Every question needs at least one source.
- Don't repeat the existing questions listed for a concept."""


class StudyGenerationError(RuntimeError):
    pass


class UnknownConceptError(LookupError):
    pass


class FlashcardItem(BaseModel):
    concept_id: int
    front: str = ""
    back: str = ""
    sources: list[int] = Field(default_factory=list)


class QuizItem(BaseModel):
    concept_id: int
    question: str = ""
    options: list[str] = Field(default_factory=list)
    answer: int = -1
    explanation: str = ""
    sources: list[int] = Field(default_factory=list)


class FlashcardReply(BaseModel):
    items: list[FlashcardItem] = Field(default_factory=list)


class QuizReply(BaseModel):
    items: list[QuizItem] = Field(default_factory=list)


@dataclass
class ConceptBrief:
    id: int
    name: str
    description: str
    passages: list[dict]
    existing: list[str] = field(default_factory=list)

    @property
    def size(self) -> int:
        return sum(len(passage["content"]) for passage in self.passages) + sum(len(text) for text in self.existing)


def text_key(text: str) -> str:
    return " ".join(text.split()).casefold()


def clean(text: str, limit: int) -> str:
    return " ".join(text.split())[:limit].strip()


def noun(kind: str, count: int) -> str:
    word = "flashcard" if kind == "flashcard" else "quiz question"
    return word if count == 1 else f"{word}s"


def batch_briefs(briefs: list[ConceptBrief], budget: int | None = None) -> list[list[ConceptBrief]]:
    budget = BATCH_CHARS if budget is None else budget
    batches: list[list[ConceptBrief]] = []
    current: list[ConceptBrief] = []
    used = 0
    for brief in briefs:
        if current and used + brief.size > budget:
            batches.append(current)
            current, used = [], 0
        current.append(brief)
        used += brief.size
    if current:
        batches.append(current)
    return batches


def build_prompt(kind: str, per_concept: int, briefs: list[ConceptBrief]) -> str:
    blocks = []
    for brief in briefs:
        lines = [f'<concept id="{brief.id}" name="{brief.name}">']
        if brief.description:
            lines.append(f"Description: {brief.description}")
        if brief.existing:
            lines.append("Existing (do not repeat):")
            lines.extend(f"- {text}" for text in brief.existing)
        for passage in brief.passages:
            lines.append(f'<passage id="{passage["chunk_id"]}" file="{passage["filename"]}" chunk="{passage["chunk_index"]}">')
            lines.append(passage["content"][:PASSAGE_CHARS].strip())
            lines.append("</passage>")
        lines.append("</concept>")
        blocks.append("\n".join(lines))
    return f"Make {per_concept} {noun(kind, per_concept)} for each concept below.\n\n" + "\n\n".join(blocks)


def parse_reply(kind: str, reply: str, briefs: dict[int, ConceptBrief], taken: dict[int, set[str]]) -> list[dict]:
    model = FlashcardReply if kind == "flashcard" else QuizReply
    try:
        parsed = model.model_validate(json_object(reply))
    except (JsonReplyError, ValidationError) as exc:
        raise JsonReplyError(str(exc).splitlines()[0]) from None

    items = []
    for item in parsed.items:
        brief = briefs.get(item.concept_id)
        if brief is None:
            continue
        allowed = {passage["chunk_id"] for passage in brief.passages}
        sources = sorted({source for source in item.sources if source in allowed})
        payload = _payload(kind, item)
        if payload is None or not sources:
            continue
        key = text_key(payload.get("front") or payload.get("question") or "")
        if key in taken.setdefault(brief.id, set()):
            continue
        taken[brief.id].add(key)
        items.append({"concept_id": brief.id, "payload": payload, "sources": sources})
    return items


def _payload(kind: str, item) -> dict | None:
    if kind == "flashcard":
        front, back = clean(item.front, MAX_PROMPT_TEXT), clean(item.back, MAX_ANSWER_TEXT)
        if not front or not back:
            return None
        return {"front": front, "back": back}
    question = clean(item.question, MAX_PROMPT_TEXT)
    options = []
    for option in item.options:
        option = clean(option, MAX_OPTION_TEXT)
        if option and text_key(option) not in {text_key(seen) for seen in options}:
            options.append(option)
    if not question or len(options) != len(item.options) or not MIN_OPTIONS <= len(options) <= MAX_OPTIONS:
        return None
    if not 0 <= item.answer < len(options):
        return None
    return {
        "question": question,
        "options": options,
        "answer": item.answer,
        "explanation": clean(item.explanation, MAX_ANSWER_TEXT),
    }


def generate_study_items(
    project_id: int,
    user_id: int,
    kind: str,
    concept_ids: list[int] | None,
    count: int,
    user_settings: dict | None,
    complete=None,
) -> list[int]:
    complete = complete or chat_complete
    is_ok, problem = check_llm_configured(user_settings)
    if not is_ok:
        raise StudyGenerationError(problem)

    concepts = select_study_concepts(project_id, user_id, kind, concept_ids, count)
    if concept_ids and len(concepts) != len(set(concept_ids)):
        raise UnknownConceptError("Concept not found")
    if not concepts:
        raise StudyGenerationError("There are no concepts to study yet. Upload a file and wait for it to finish processing.")

    ids = [concept["id"] for concept in concepts]
    passages = get_concept_passages(project_id, ids, PASSAGES_PER_CONCEPT)
    existing = list_study_texts(project_id, ids, kind, EXISTING_PER_CONCEPT)
    briefs = [
        ConceptBrief(concept["id"], concept["name"], concept["description"], passages.get(concept["id"], []), existing.get(concept["id"], []))
        for concept in concepts
        if passages.get(concept["id"])
    ]
    if not briefs:
        raise StudyGenerationError("These concepts have no source passages left, so nothing can be generated from them.")

    per_concept = math.ceil(count / len(briefs))
    system = FLASHCARD_SYSTEM if kind == "flashcard" else QUIZ_SYSTEM
    taken = {brief.id: {text_key(text) for text in brief.existing} for brief in briefs}
    produced: dict[int, list[dict]] = {brief.id: [] for brief in briefs}
    batches = batch_briefs(briefs)
    for number, batch in enumerate(batches, start=1):
        by_id = {brief.id: brief for brief in batch}
        try:
            items = ask_json(
                system,
                build_prompt(kind, per_concept, batch),
                user_settings,
                lambda reply: parse_reply(kind, reply, by_id, taken),
                complete=complete,
                timeout=CALL_TIMEOUT_SECONDS,
                part=number,
                total=len(batches),
                what=kind,
            )
        except JsonReplyError as exc:
            raise StudyGenerationError(str(exc)) from None
        for item in items:
            produced[item["concept_id"]].append(item)

    chosen = []
    while len(chosen) < count and any(produced.values()):
        for concept_id in produced:
            if produced[concept_id] and len(chosen) < count:
                chosen.append(produced[concept_id].pop(0))
    if not chosen:
        raise StudyGenerationError(
            f"The chat model didn't produce any usable {noun(kind, 2)} for these concepts. "
            "Try again, or choose a stronger chat model in Settings."
        )
    return create_study_items(project_id, kind, chosen)


def public_payload(kind: str, payload: dict) -> dict:
    if kind != "quiz":
        return dict(payload)
    return {key: value for key, value in payload.items() if key not in ("answer", "explanation")}


def grade(kind: str, payload: dict, selected: int | None, rating: str | None) -> tuple[bool, dict]:
    if kind == "quiz":
        if selected is None:
            raise ValueError("Choose an option before checking the answer.")
        if not 0 <= selected < len(payload["options"]):
            raise ValueError("That option doesn't exist for this question.")
        return selected == payload["answer"], {"selected": selected}
    if rating is None:
        raise ValueError("Rate the card before moving on.")
    return rating in ("good", "easy"), {"rating": rating}
