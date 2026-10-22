import logging
import math
import os
from dataclasses import dataclass, field, replace

from pydantic import BaseModel, Field, ValidationError

from ...database import (
    list_project_documents,
    get_document_chunks,
    save_document_concepts,
    create_study_items,
    get_concept_passages,
    list_study_texts,
    select_study_concepts,
    study_progress,
)
from ..llm.llm_json import JsonReplyError, ask_json, json_object
from ..llm.llm_service import chat_complete
from ..documents.summary_service import check_llm_configured

logger = logging.getLogger(__name__)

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
MAX_REASON_TEXT = 240
RECENT_ATTEMPTS = 5

FLASHCARD_SYSTEM = """You write flashcards that help a student learn course material. Reply with one JSON object only:
{"items": [{"concept_id": 12, "front": "...", "back": "...", "sources": [345]}]}

Rules:
- Write all questions and answers in English only, regardless of the source language.
- Make exactly the requested number of cards for every concept.
- front: a question or prompt of at most 300 characters. back: the answer in at most 600 characters, using only what the passages say.
- sources: the ids of the passages the back is taken from. Use only the passage ids given for that concept. Every card needs at least one source.
- Don't repeat the existing cards listed for a concept. Vary the angle: definition, why it matters, how it relates to other ideas, a worked example."""

QUIZ_SYSTEM = """You write multiple-choice quiz questions that test a student on course material. Reply with one JSON object only:
{"items": [{"concept_id": 12, "question": "...", "options": ["...", "...", "...", "..."], "answer": 0, "explanation": "...", "sources": [345]}]}

Rules:
- Write all questions, options and explanations in English only, regardless of the source language.
- Make exactly the requested number of questions for every concept.
- question: at most 300 characters. options: exactly 4 distinct options of at most 200 characters each; one is correct and the others are plausible but wrong according to the passages.
- answer: the index of the correct option, starting at 0. explanation: at most 600 characters saying why, using only what the passages say.
- sources: the ids of the passages the answer is taken from. Use only the passage ids given for that concept. Every question needs at least one source.
- Don't repeat the existing questions listed for a concept."""

VERIFY_SYSTEM = """You check study material against the passages it was made from. Reply with one JSON object only:
{"items": [{"index": 0, "supported": true, "reason": "..."}]}

Rules:
- Write reasons in English only, translating source information when necessary.
- Evaluate meaning across languages: a faithful English translation or paraphrase of a non-English passage is supported. Do not reject an answer merely because its wording or language differs from the passage.
- An item is supported only if the passages state or directly imply its answer. For a quiz question the marked answer must be correct according to the passages and every other option must be wrong according to them. For a flashcard the back must be correct according to the passages.
- reason: one sentence of at most 240 characters that quotes or paraphrases the passage. For an unsupported item, say what the passages actually say.
- Judge every item by its index. Use only the passages given, never outside knowledge."""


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


class VerdictItem(BaseModel):
    index: int
    supported: bool
    reason: str = ""


class VerifyReply(BaseModel):
    items: list[VerdictItem] = Field(default_factory=list)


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


@dataclass
class Generated:
    item_ids: list[int]
    dropped: int
    checked: bool


@dataclass
class Prepared:
    """Validated generation result before any database write."""
    items: list[dict]
    dropped: int
    checked: bool
    passages: list[dict]


def verification_enabled() -> bool:
    return os.environ.get("STUDY_VERIFY", "true").strip().lower() != "false"


def mastery_score(results: list[bool]) -> float | None:
    recent = results[:RECENT_ATTEMPTS]
    return round(sum(1 for result in recent if result) / len(recent), 2) if recent else None


def study_rank(row: dict, kind: str) -> tuple:
    mastery = mastery_score(row["results"])
    if mastery is None:
        band = 1
    elif mastery < 0.5:
        band = 0
    elif mastery < 0.8:
        band = 2
    else:
        band = 3
    existing = row["flashcards"] if kind == "flashcard" else row["quizzes"]
    return (band, existing, -row["chunk_count"], row["name"])


def choose_concepts(project_id: int, user_id: int, kind: str, count: int) -> list[int]:
    rows = sorted(study_progress(project_id, user_id), key=lambda row: study_rank(row, kind))
    return [row["concept_id"] for row in rows[:count]]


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


def build_verify_prompt(kind: str, items: list[dict], briefs: dict[int, ConceptBrief]) -> str:
    blocks = []
    for index, item in enumerate(items):
        brief = briefs[item["concept_id"]]
        payload = item["payload"]
        lines = [f'<item index="{index}" concept="{brief.name}">']
        if kind == "flashcard":
            lines.append(f"Front: {payload['front']}")
            lines.append(f"Back: {payload['back']}")
        else:
            lines.append(f"Question: {payload['question']}")
            for position, option in enumerate(payload["options"]):
                lines.append(f"{chr(65 + position)}) {option}")
            lines.append(f"Marked answer: {chr(65 + payload['answer'])}")
        for passage in brief.passages:
            if passage["chunk_id"] in item["sources"]:
                lines.append(f'<passage id="{passage["chunk_id"]}">')
                lines.append(passage["content"][:PASSAGE_CHARS].strip())
                lines.append("</passage>")
        lines.append("</item>")
        blocks.append("\n".join(lines))
    return "Check each item against its passages.\n\n" + "\n\n".join(blocks)


def parse_verdicts(reply: str, count: int) -> dict[int, tuple[bool, str]]:
    try:
        parsed = VerifyReply.model_validate(json_object(reply))
    except (JsonReplyError, ValidationError) as exc:
        raise JsonReplyError(str(exc).splitlines()[0]) from None
    verdicts: dict[int, tuple[bool, str]] = {}
    for verdict in parsed.items:
        if 0 <= verdict.index < count and verdict.index not in verdicts:
            verdicts[verdict.index] = (verdict.supported, clean(verdict.reason, MAX_REASON_TEXT))
    return verdicts


def verify_items(
    kind: str, items: list[dict], briefs: dict[int, ConceptBrief], user_settings: dict | None, complete, part: int, total: int
) -> tuple[list[dict], int, bool]:
    try:
        verdicts = ask_json(
            VERIFY_SYSTEM,
            build_verify_prompt(kind, items, briefs),
            user_settings,
            lambda reply: parse_verdicts(reply, len(items)),
            complete=complete,
            timeout=CALL_TIMEOUT_SECONDS,
            part=part,
            total=total,
            what="verification",
        )
    except RuntimeError as exc:
        logger.warning("Couldn't verify %s batch %d of %d: %s", kind, part, total, exc)
        return items, 0, False

    kept = []
    dropped = 0
    for index, item in enumerate(items):
        verdict = verdicts.get(index)
        if verdict is None:
            kept.append(item)
        elif verdict[0]:
            kept.append({**item, "verified": True, "verification": verdict[1]})
        else:
            dropped += 1
            logger.info("Dropped unsupported %s for concept %s: %s", kind, item["concept_id"], verdict[1])
    return kept, dropped, len(verdicts) == len(items)


def prepare_study_items(
    project_id: int,
    user_id: int,
    kind: str,
    concept_ids: list[int] | None,
    count: int,
    user_settings: dict | None,
    complete=None,
) -> Prepared:
    complete = complete or chat_complete
    is_ok, problem = check_llm_configured(user_settings)
    if not is_ok:
        raise StudyGenerationError(problem)

    requested = concept_ids or choose_concepts(project_id, user_id, kind, count)
    concepts = select_study_concepts(project_id, user_id, requested) if requested else []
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
    dropped = 0
    checked = verification_enabled()
    for number, batch in enumerate(batches, start=1):
        target = min(per_concept * len(batch), count - sum(len(rows) for rows in produced.values()))
        if target <= 0:
            break
        by_id = {brief.id: brief for brief in batch}
        prompt = build_prompt(kind, per_concept, batch)
        accepted = []
        for attempt in range(2):
            # Rejected drafts must not prevent a corrected answer to the same
            # question from being considered on the recovery attempt.
            attempt_taken = {key: set(values) for key, values in taken.items()}
            try:
                items = ask_json(
                    system, prompt, user_settings,
                    lambda reply: parse_reply(kind, reply, by_id, attempt_taken),
                    complete=complete, timeout=CALL_TIMEOUT_SECONDS,
                    part=number, total=len(batches), what=kind,
                )
            except RuntimeError as exc:
                if accepted:
                    logger.warning("Study refill failed; retaining %d accepted items: %s", len(accepted), exc)
                    break
                raise StudyGenerationError(str(exc)) from None
            if items and verification_enabled():
                items, dropped_here, batch_checked = verify_items(kind, items, by_id, user_settings, complete, number, len(batches))
                dropped += dropped_here
                checked = checked and batch_checked
            if items:
                for item in items:
                    payload = item["payload"]
                    taken[item["concept_id"]].add(text_key(payload.get("front") or payload.get("question") or ""))
                accepted.extend(items)
            if len(accepted) >= target:
                break
            if attempt == 0:
                remaining = target - len(accepted)
                refill_briefs = [replace(brief, existing=[*brief.existing, *[
                    item["payload"].get("front") or item["payload"].get("question") or ""
                    for item in accepted if item["concept_id"] == brief.id
                ]]) for brief in batch]
                prompt = build_prompt(kind, math.ceil(remaining / len(batch)), refill_briefs) + (
                    f"\n\nThe previous attempt left {remaining} slots unfilled. "
                    f"Generate {remaining} additional {noun(kind, remaining)} in total across these concepts. "
                    "Do not repeat the existing or already accepted questions listed above. "
                    "Use simple facts explicitly stated in the passages. Translate them faithfully into English "
                    "without adding claims. Cite the exact passage IDs, not chunk indices or concept IDs. "
                    "For quizzes, ensure exactly one option is supported and the others are clearly incorrect. "
                    "Return the additional items in the required JSON shape."
                )
        for item in accepted[:target]:
            produced[item["concept_id"]].append(item)

    chosen = []
    while len(chosen) < count and any(produced.values()):
        for concept_id in produced:
            if produced[concept_id] and len(chosen) < count:
                chosen.append(produced[concept_id].pop(0))
    if not chosen:
        if dropped:
            raise StudyGenerationError(
                f"No supported {noun(kind, 2)} could be generated after two attempts. "
                f"Verification rejected {dropped} drafts. Try another concept or add more detailed source material."
            )
        raise StudyGenerationError(
            f"The chat model didn't produce any usable {noun(kind, 2)} for these concepts. "
            "Try again, or choose a stronger chat model in Settings."
        )
    used = {source for item in chosen for source in item["sources"]}
    source_passages = {p["chunk_id"]: p for brief in briefs for p in brief.passages if p["chunk_id"] in used}
    return Prepared(items=chosen, dropped=dropped, checked=checked, passages=list(source_passages.values()))


def recover_study_concepts(project_id, user_id, user_settings):
    """Repair legacy ready documents with missing concepts, using existing chunks."""
    from .concept_service import extract_concepts
    configured, problem = check_llm_configured(user_settings)
    if not configured:
        raise StudyGenerationError(problem)
    for document in list_project_documents(project_id, user_id):
        if document["status"] != "ready" or document["processing_stage"] != "completed":
            continue
        chunks = get_document_chunks(document["id"], user_id)
        if not chunks:
            continue
        extracted = extract_concepts([chunk["content"] for chunk in chunks], user_settings)
        if not extracted:
            raise StudyGenerationError("The model did not return usable study concepts from the completed file. Retry generation or choose a stronger chat model in Settings.")
        save_document_concepts(project_id, document["id"], [
            {"name": concept.name, "name_key": concept.key, "description": concept.description,
             "chunk_ids": [chunks[index]["id"] for index in sorted(concept.chunk_indices)]}
            for concept in extracted
        ], expected_version=document["updated_at"])
        if extracted:
            return


def generate_study_items(project_id, user_id, kind, concept_ids, count, user_settings, complete=None) -> Generated:
    if not concept_ids and not study_progress(project_id, user_id):
        recover_study_concepts(project_id, user_id, user_settings)
    prepared = prepare_study_items(project_id, user_id, kind, concept_ids, count, user_settings, complete)
    return Generated(item_ids=create_study_items(project_id, kind, prepared.items),
                     dropped=prepared.dropped, checked=prepared.checked)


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
