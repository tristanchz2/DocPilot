import logging
from typing import Optional

from pydantic import BaseModel, Field, ValidationError

from ...database import (
    assessment_concepts_with_passages,
    finish_assessment,
    get_concept_passages,
    insert_assessment_questions,
    study_progress,
)
from ..llm.llm_json import JsonReplyError, ask_json, json_object
from ..llm.llm_service import chat_complete
from .study_service import (
    CALL_TIMEOUT_SECONDS,
    MAX_ANSWER_TEXT,
    MAX_OPTION_TEXT,
    MAX_PROMPT_TEXT,
    PASSAGE_CHARS,
    PASSAGES_PER_CONCEPT,
    VERIFY_SYSTEM,
    ConceptBrief,
    batch_briefs,
    clean,
    parse_verdicts,
    study_rank,
    text_key,
    verification_enabled,
)
from ..documents.summary_service import check_llm_configured

logger = logging.getLogger(__name__)

KIND_NOUNS = {"mcq": "multiple-choice question", "true_false": "true-or-false statement", "short": "short-answer question", "long": "extended-answer question"}
MARK_BATCH = 6
MAX_LONG_TEXT = 1600
LATE_GRACE_SECONDS = 30

GENERATE_SYSTEMS = {
    "mcq": """You write multiple-choice exam questions from course material. Reply with one JSON object only:
{"items": [{"concept_id": 12, "question": "...", "options": ["...", "...", "...", "..."], "answer": 0, "explanation": "...", "sources": [345]}]}

Rules:
- Make exactly the requested number of questions for every concept, each with exactly the requested number of options: one correct, the others plausible but wrong according to the passages.
- question: at most 300 characters. options: at most 200 characters each, all distinct. answer: the index of the correct option, starting at 0.
- explanation: at most 600 characters saying why, using only what the passages say.
- sources: the ids of the passages the answer is taken from. Use only the passage ids given for that concept. Every question needs at least one source.
- Follow the section instructions when they are given. Don't repeat the existing questions listed for a concept.""",
    "true_false": """You write true-or-false exam statements from course material. Reply with one JSON object only:
{"items": [{"concept_id": 12, "statement": "...", "answer": true, "explanation": "...", "sources": [345]}]}

Rules:
- Make exactly the requested number of statements for every concept. Each statement is a single claim of at most 300 characters that the passages make clearly true or clearly false. Mix true and false statements.
- answer: true or false. explanation: at most 600 characters saying why, using only what the passages say.
- sources: the ids of the passages that settle the statement. Use only the passage ids given for that concept. Every statement needs at least one source.
- Follow the section instructions when they are given. Don't repeat the existing statements listed for a concept.""",
    "short": """You write short-answer exam questions from course material. Reply with one JSON object only:
{"items": [{"concept_id": 12, "question": "...", "model_answer": "...", "key_points": ["...", "..."], "sources": [345]}]}

Rules:
- Make exactly the requested number of questions for every concept. Each question is answerable in a few sentences from the passages.
- question: at most 300 characters. model_answer: at most 600 characters, using only what the passages say.
- key_points: two to four short points, at most 160 characters each, that a full-mark answer must contain.
- sources: the ids of the passages the answer is taken from. Use only the passage ids given for that concept. Every question needs at least one source.
- Follow the section instructions and word limit when they are given. Don't repeat the existing questions listed for a concept.""",
    "long": """You write extended-answer exam questions from course material. Reply with one JSON object only:
{"items": [{"concept_id": 12, "question": "...", "model_answer": "...", "rubric": [{"point": "...", "marks": 2}], "sources": [345]}]}

Rules:
- Make exactly the requested number of questions for every concept. Each question asks the student to explain, compare, justify or apply what the passages teach.
- question: at most 400 characters. model_answer: at most 1200 characters, using only what the passages say.
- rubric: three to six criteria, each with the marks it earns; the marks must add up to the marks given for a question.
- sources: the ids of the passages the answer is taken from. Use only the passage ids given for that concept. Every question needs at least one source.
- Follow the section instructions and word limit when they are given. Don't repeat the existing questions listed for a concept.""",
}

TEMPLATE_SYSTEM = """You read an exam paper or assessment template and describe its structure. Reply with one JSON object only:
{"title": "...", "duration_minutes": 60, "sections": [{"title": "Part A", "kind": "mcq", "count": 10, "marks": 1, "options": 4, "instructions": "...", "word_limit": null}], "notes": ["..."]}

Rules:
- kind: mcq (choose one option), true_false, short (a few sentences), long (an extended or essay answer). Map any other format to the closest kind and say so in notes.
- count: the number of questions in the section. marks: the marks per question; when the paper only gives a section total, divide it evenly. options: the number of choices for mcq sections. word_limit: the limit the paper states for written answers, or null.
- instructions: the section's own instructions in at most 300 characters, or "".
- duration_minutes: the stated time limit, or 0 when none is stated.
- Keep the sections in the paper's order. Use only what the paper says; never invent sections. Put anything you had to guess in notes."""

MARK_SYSTEM = """You mark a student's written exam answers. Reply with one JSON object only:
{"items": [{"index": 0, "awarded": 2, "feedback": "..."}]}

Rules:
- Judge every item by its index. Award marks from 0 up to the item's maximum, in steps of 0.5, for what the student's answer gets right according to the model answer, key points or rubric and the passages. Never use outside knowledge.
- An empty or irrelevant answer earns 0. Award full marks only when every key point or rubric criterion is met.
- feedback: at most 300 characters saying what was right and what was missing or wrong, written to the student."""


class McqItem(BaseModel):
    concept_id: int
    question: str = ""
    options: list[str] = Field(default_factory=list)
    answer: int = -1
    explanation: str = ""
    sources: list[int] = Field(default_factory=list)


class TrueFalseItem(BaseModel):
    concept_id: int
    statement: str = ""
    answer: bool = True
    explanation: str = ""
    sources: list[int] = Field(default_factory=list)


class ShortItem(BaseModel):
    concept_id: int
    question: str = ""
    model_answer: str = ""
    key_points: list[str] = Field(default_factory=list)
    sources: list[int] = Field(default_factory=list)


class RubricLine(BaseModel):
    point: str = ""
    marks: float = 0


class LongItem(BaseModel):
    concept_id: int
    question: str = ""
    model_answer: str = ""
    rubric: list[RubricLine] = Field(default_factory=list)
    sources: list[int] = Field(default_factory=list)


class McqReply(BaseModel):
    items: list[McqItem] = Field(default_factory=list)


class TrueFalseReply(BaseModel):
    items: list[TrueFalseItem] = Field(default_factory=list)


class ShortReply(BaseModel):
    items: list[ShortItem] = Field(default_factory=list)


class LongReply(BaseModel):
    items: list[LongItem] = Field(default_factory=list)


class TemplateSection(BaseModel):
    title: str = ""
    kind: str = "mcq"
    count: int = 1
    marks: float = 1
    options: int = 4
    instructions: str = ""
    word_limit: Optional[int] = None


class TemplateReply(BaseModel):
    title: str = ""
    duration_minutes: int = 0
    sections: list[TemplateSection] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class MarkItem(BaseModel):
    index: int
    awarded: float = 0
    feedback: str = ""


class MarkReply(BaseModel):
    items: list[MarkItem] = Field(default_factory=list)


REPLY_MODELS = {"mcq": McqReply, "true_false": TrueFalseReply, "short": ShortReply, "long": LongReply}


class AssessmentGenerationError(RuntimeError):
    pass


def noun(kind: str, count: int) -> str:
    word = KIND_NOUNS[kind]
    return word if count == 1 else f"{word}s"


def build_generation_prompt(section: dict, per_concept: int, briefs: list[ConceptBrief]) -> str:
    kind = section["kind"]
    header = [f"Make {per_concept} {noun(kind, per_concept)} for each concept below."]
    if section.get("title"):
        header.append(f"Section: {section['title']}.")
    if section.get("instructions"):
        header.append(f"Section instructions: {section['instructions']}")
    if kind == "mcq":
        header.append(f"Options per question: {section.get('options', 4)}.")
    header.append(f"Marks per question: {section.get('marks', 1)}.")
    if section.get("word_limit"):
        header.append(f"Word limit for an answer: {section['word_limit']} words.")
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
    return " ".join(header) + "\n\n" + "\n\n".join(blocks)


def _payload(kind: str, item, section: dict) -> dict | None:
    if kind == "mcq":
        question = clean(item.question, MAX_PROMPT_TEXT)
        options = []
        for option in item.options:
            option = clean(option, MAX_OPTION_TEXT)
            if option and text_key(option) not in {text_key(seen) for seen in options}:
                options.append(option)
        if not question or len(options) != len(item.options) or len(options) < 2 or not 0 <= item.answer < len(options):
            return None
        return {"question": question, "options": options, "answer": item.answer, "explanation": clean(item.explanation, MAX_ANSWER_TEXT)}
    if kind == "true_false":
        statement = clean(item.statement, MAX_PROMPT_TEXT)
        if not statement:
            return None
        return {"statement": statement, "answer": bool(item.answer), "explanation": clean(item.explanation, MAX_ANSWER_TEXT)}
    if kind == "short":
        question = clean(item.question, MAX_PROMPT_TEXT)
        model_answer = clean(item.model_answer, MAX_ANSWER_TEXT)
        points = [clean(point, 160) for point in item.key_points if clean(point, 160)]
        if not question or not model_answer:
            return None
        return {"question": question, "model_answer": model_answer, "key_points": points[:4], "word_limit": section.get("word_limit")}
    question = clean(item.question, 400)
    model_answer = clean(item.model_answer, MAX_LONG_TEXT)
    rubric = [{"point": clean(line.point, 200), "marks": max(0.0, float(line.marks))} for line in item.rubric if clean(line.point, 200)]
    if not question or not model_answer:
        return None
    total = sum(line["marks"] for line in rubric)
    marks = float(section.get("marks", 1))
    if rubric and total > 0 and abs(total - marks) > 0.01:
        rubric = [{"point": line["point"], "marks": round(line["marks"] * marks / total, 1)} for line in rubric]
    return {"question": question, "model_answer": model_answer, "rubric": rubric[:6], "word_limit": section.get("word_limit")}


def parse_generation(kind: str, reply: str, briefs: dict[int, ConceptBrief], taken: set[str], section: dict) -> list[dict]:
    try:
        parsed = REPLY_MODELS[kind].model_validate(json_object(reply))
    except (JsonReplyError, ValidationError) as exc:
        raise JsonReplyError(str(exc).splitlines()[0]) from None
    items = []
    for item in parsed.items:
        brief = briefs.get(item.concept_id)
        if brief is None:
            continue
        allowed = {passage["chunk_id"] for passage in brief.passages}
        sources = sorted({source for source in item.sources if source in allowed})
        payload = _payload(kind, item, section)
        if payload is None or not sources:
            continue
        key = text_key(payload.get("question") or payload.get("statement") or "")
        if key in taken:
            continue
        taken.add(key)
        items.append({"concept_id": brief.id, "kind": kind, "payload": payload, "sources": sources})
    return items


def build_verify_prompt(items: list[dict], briefs: dict[int, ConceptBrief]) -> str:
    blocks = []
    for index, item in enumerate(items):
        brief = briefs[item["concept_id"]]
        payload = item["payload"]
        lines = [f'<item index="{index}" concept="{brief.name}">']
        if item["kind"] == "mcq":
            lines.append(f"Question: {payload['question']}")
            for position, option in enumerate(payload["options"]):
                lines.append(f"{chr(65 + position)}) {option}")
            lines.append(f"Marked answer: {chr(65 + payload['answer'])}")
        elif item["kind"] == "true_false":
            lines.append(f"Statement: {payload['statement']}")
            lines.append(f"Marked answer: {'True' if payload['answer'] else 'False'}")
        else:
            lines.append(f"Question: {payload['question']}")
            lines.append(f"Model answer: {payload['model_answer']}")
            for point in payload.get("key_points", []):
                lines.append(f"Key point: {point}")
            for line in payload.get("rubric", []):
                lines.append(f"Rubric ({line['marks']} marks): {line['point']}")
        for passage in brief.passages:
            if passage["chunk_id"] in item["sources"]:
                lines.append(f'<passage id="{passage["chunk_id"]}">')
                lines.append(passage["content"][:PASSAGE_CHARS].strip())
                lines.append("</passage>")
        lines.append("</item>")
        blocks.append("\n".join(lines))
    return "Check each item against its passages.\n\n" + "\n\n".join(blocks)


def verify(items: list[dict], briefs: dict[int, ConceptBrief], user_settings: dict | None, complete, part: int, total: int) -> tuple[list[dict], int, bool]:
    try:
        verdicts = ask_json(
            VERIFY_SYSTEM,
            build_verify_prompt(items, briefs),
            user_settings,
            lambda reply: parse_verdicts(reply, len(items)),
            complete=complete,
            timeout=CALL_TIMEOUT_SECONDS,
            part=part,
            total=total,
            what="verification",
        )
    except RuntimeError as exc:
        logger.warning("Couldn't verify assessment batch %d of %d: %s", part, total, exc)
        return items, 0, False
    kept, dropped = [], 0
    for index, item in enumerate(items):
        verdict = verdicts.get(index)
        if verdict is None:
            kept.append(item)
        elif verdict[0]:
            kept.append({**item, "verified": True, "verification": verdict[1]})
        else:
            dropped += 1
    return kept, dropped, True


def ordered_concepts(project_id: int, user_id: int) -> list[dict]:
    available = {row["id"]: row for row in assessment_concepts_with_passages(project_id, user_id)}
    ranked = sorted((row for row in study_progress(project_id, user_id) if row["concept_id"] in available), key=lambda row: study_rank(row, "quiz"))
    return [available[row["concept_id"]] for row in ranked] or list(available.values())


def plan_section(section: dict, pool: list[dict], offset: int) -> tuple[dict[int, int], int]:
    scope = pool
    wanted = section.get("concept_ids") or []
    if wanted:
        scope = [concept for concept in pool if concept["id"] in set(wanted)] or pool
    if not scope:
        return {}, offset
    per_concept: dict[int, int] = {}
    for slot in range(section["count"]):
        concept = scope[(offset + slot) % len(scope)]
        per_concept[concept["id"]] = per_concept.get(concept["id"], 0) + 1
    return per_concept, (offset + section["count"]) % max(1, len(scope))


def generate_assessment(assessment_id: int, project_id: int, user_id: int, blueprint: dict, user_settings: dict | None, complete=None) -> None:
    complete = complete or chat_complete
    try:
        questions, dropped, checked = _generate(project_id, user_id, blueprint, user_settings, complete)
    except Exception as exc:
        logger.warning("Assessment %s couldn't be generated: %s", assessment_id, exc)
        finish_assessment(assessment_id, "failed", str(exc))
        return
    if not questions:
        finish_assessment(assessment_id, "failed", "The chat model didn't produce any usable questions. Try again, or choose a stronger chat model in Settings.", dropped, checked)
        return
    insert_assessment_questions(assessment_id, questions)
    finish_assessment(assessment_id, "ready", "", dropped, checked)


def _generate(project_id: int, user_id: int, blueprint: dict, user_settings: dict | None, complete) -> tuple[list[dict], int, bool]:
    is_ok, problem = check_llm_configured(user_settings)
    if not is_ok:
        raise AssessmentGenerationError(problem)
    pool = ordered_concepts(project_id, user_id)
    if not pool:
        raise AssessmentGenerationError("There are no concepts to build an assessment from yet. Upload a file and wait for it to finish processing.")
    by_concept = {concept["id"]: concept for concept in pool}
    taken: set[str] = set()
    questions: list[dict] = []
    dropped = 0
    checked = verification_enabled()
    offset = 0
    for section_index, section in enumerate(blueprint["sections"]):
        per_concept, offset = plan_section(section, pool, offset)
        if not per_concept:
            continue
        passages = get_concept_passages(project_id, list(per_concept), PASSAGES_PER_CONCEPT)
        briefs = [
            ConceptBrief(cid, by_concept[cid]["name"], by_concept[cid]["description"] or "", passages.get(cid, []), [])
            for cid in per_concept
            if passages.get(cid)
        ]
        if not briefs:
            continue
        produced: dict[int, list[dict]] = {brief.id: [] for brief in briefs}
        batches = batch_briefs(briefs)
        for number, batch in enumerate(batches, start=1):
            by_id = {brief.id: brief for brief in batch}
            wanted = max(per_concept[brief.id] for brief in batch)
            try:
                items = ask_json(
                    GENERATE_SYSTEMS[section["kind"]],
                    build_generation_prompt(section, wanted, batch),
                    user_settings,
                    lambda reply, by_id=by_id: parse_generation(section["kind"], reply, by_id, taken, section),
                    complete=complete,
                    timeout=CALL_TIMEOUT_SECONDS,
                    part=number,
                    total=len(batches),
                    what=noun(section["kind"], 2),
                )
            except JsonReplyError as exc:
                raise AssessmentGenerationError(str(exc)) from None
            if items and verification_enabled():
                items, dropped_here, batch_checked = verify(items, by_id, user_settings, complete, number, len(batches))
                dropped += dropped_here
                checked = checked and batch_checked
            for item in items:
                produced[item["concept_id"]].append(item)
        chosen: list[dict] = []
        while len(chosen) < section["count"] and any(produced.values()):
            for cid in produced:
                if produced[cid] and len(chosen) < section["count"]:
                    chosen.append(produced[cid].pop(0))
        for item in chosen:
            questions.append({**item, "section": section_index, "marks": section.get("marks", 1)})
    return questions, dropped, checked


def clamp_blueprint(reply: TemplateReply) -> tuple[dict, list[str]]:
    notes = list(reply.notes)
    sections = []
    for section in reply.sections[:10]:
        kind = section.kind if section.kind in GENERATE_SYSTEMS else "short"
        if kind != section.kind:
            notes.append(f"'{section.kind}' questions in '{section.title or 'a section'}' were read as short-answer questions.")
        count = min(max(int(section.count or 1), 1), 20)
        if count != section.count:
            notes.append(f"'{section.title or 'A section'}' was capped at {count} questions.")
        marks = min(max(int(round(section.marks or 1)), 1), 20)
        sections.append({
            "kind": kind,
            "count": count,
            "marks": marks,
            "title": clean(section.title, 120),
            "instructions": clean(section.instructions, 300),
            "options": min(max(int(section.options or 4), 2), 6),
            "word_limit": section.word_limit if section.word_limit and 10 <= section.word_limit <= 2000 else None,
            "concept_ids": None,
        })
    if len(reply.sections) > 10:
        notes.append("Only the first 10 sections were kept.")
    return {"title": clean(reply.title, 200), "duration_minutes": min(max(int(reply.duration_minutes or 0), 0), 240), "sections": sections}, notes


def parse_template_reply(reply: str) -> TemplateReply:
    try:
        return TemplateReply.model_validate(json_object(reply))
    except (JsonReplyError, ValidationError) as exc:
        raise JsonReplyError(str(exc).splitlines()[0]) from None


def parse_template(markdown: str, filename: str, user_settings: dict | None, complete=None) -> tuple[dict, list[str]]:
    complete = complete or chat_complete
    is_ok, problem = check_llm_configured(user_settings)
    if not is_ok:
        raise AssessmentGenerationError(problem)
    text = markdown.strip()
    if not text:
        raise AssessmentGenerationError(f"“{filename}” has no readable text.")
    reply = ask_json(
        TEMPLATE_SYSTEM,
        f"Template file: {filename}\n\n{text[:24000]}",
        user_settings,
        parse_template_reply,
        complete=complete,
        timeout=CALL_TIMEOUT_SECONDS,
        part=1,
        total=1,
        what="template",
    )
    blueprint, notes = clamp_blueprint(reply)
    if not blueprint["sections"]:
        raise AssessmentGenerationError(f"No question sections were found in “{filename}”. Build the assessment by hand instead.")
    return blueprint, notes


def public_payload(kind: str, payload: dict) -> dict:
    if kind == "mcq":
        return {"question": payload["question"], "options": payload["options"]}
    if kind == "true_false":
        return {"statement": payload["statement"]}
    return {"question": payload["question"], "word_limit": payload.get("word_limit")}


def objective_mark(question: dict, answer: str) -> dict:
    payload = question["payload"]
    if question["kind"] == "mcq":
        correct = answer.strip().isdigit() and int(answer.strip()) == payload["answer"]
    else:
        correct = answer.strip().lower() in ("true", "false") and (answer.strip().lower() == "true") == payload["answer"]
    return {"correct": bool(correct), "awarded": float(question["marks"]) if correct else 0.0, "feedback": payload.get("explanation", "")}


def build_mark_prompt(questions: list[dict], answers: list[str], passages: dict[int, dict]) -> str:
    blocks = []
    for index, (question, answer) in enumerate(zip(questions, answers)):
        payload = question["payload"]
        lines = [f'<item index="{index}" max_marks="{question["marks"]}">', f"Question: {payload['question']}", f"Model answer: {payload['model_answer']}"]
        for point in payload.get("key_points", []):
            lines.append(f"Key point: {point}")
        for line in payload.get("rubric", []):
            lines.append(f"Rubric ({line['marks']} marks): {line['point']}")
        for chunk_id in question.get("sources", []):
            passage = passages.get(chunk_id)
            if passage:
                lines.append(f'<passage id="{chunk_id}">')
                lines.append(passage["content"][:PASSAGE_CHARS].strip())
                lines.append("</passage>")
        lines.append(f"Student answer: {clean(answer, 4000) or '(no answer)'}")
        lines.append("</item>")
        blocks.append("\n".join(lines))
    return "Mark each item.\n\n" + "\n\n".join(blocks)


def parse_marks(reply: str, count: int) -> dict[int, tuple[float, str]]:
    try:
        parsed = MarkReply.model_validate(json_object(reply))
    except (JsonReplyError, ValidationError) as exc:
        raise JsonReplyError(str(exc).splitlines()[0]) from None
    marks: dict[int, tuple[float, str]] = {}
    for item in parsed.items:
        if 0 <= item.index < count and item.index not in marks:
            marks[item.index] = (item.awarded, clean(item.feedback, 300))
    return marks


def mark_written(questions: list[dict], answers: dict[str, str], passages: dict[int, dict], user_settings: dict | None, complete=None) -> tuple[dict[int, dict], str]:
    complete = complete or chat_complete
    marking: dict[int, dict] = {}
    pending = []
    for question in questions:
        answer = (answers.get(str(question["id"])) or "").strip()
        if not answer:
            marking[question["id"]] = {"correct": None, "awarded": 0.0, "feedback": "No answer was given."}
        else:
            pending.append((question, answer))
    if not pending:
        return marking, ""
    is_ok, problem = check_llm_configured(user_settings)
    if not is_ok:
        return marking, problem
    batches = [pending[start:start + MARK_BATCH] for start in range(0, len(pending), MARK_BATCH)]
    error = ""
    for number, batch in enumerate(batches, start=1):
        try:
            marks = ask_json(
                MARK_SYSTEM,
                build_mark_prompt([entry[0] for entry in batch], [entry[1] for entry in batch], passages),
                user_settings,
                lambda reply, size=len(batch): parse_marks(reply, size),
                complete=complete,
                timeout=CALL_TIMEOUT_SECONDS,
                part=number,
                total=len(batches),
                what="marking",
            )
        except RuntimeError as exc:
            error = str(exc)
            continue
        for index, (question, _) in enumerate(batch):
            awarded, feedback = marks.get(index, (None, ""))
            if awarded is None:
                continue
            capped = min(max(round(float(awarded) * 2) / 2, 0.0), float(question["marks"]))
            marking[question["id"]] = {"correct": capped >= float(question["marks"]), "awarded": capped, "feedback": feedback}
    return marking, error


def is_late(deadline, submitted) -> bool:
    if deadline is None:
        return False
    return (submitted - deadline).total_seconds() > LATE_GRACE_SECONDS
