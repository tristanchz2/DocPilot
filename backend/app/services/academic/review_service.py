from ...database import (
    count_concept_attempts,
    find_concept,
    get_concept_passages,
    get_concept_review,
    list_wrong_attempts,
    save_concept_review,
)
from ..llm.llm_service import chat_complete
from ..documents.summary_service import check_llm_configured

MAX_WRONG = 12
PASSAGES = 6
PASSAGE_CHARS = 1500
MAX_TEXT = 2000
CALL_TIMEOUT_SECONDS = 120

SYSTEM_PROMPT = """You are a tutor explaining a student's recurring mistakes on one concept, using only the passages given.
Write at most 150 words of plain text in the material's language, as two or three short paragraphs, no headings and no markdown:
1. The pattern in the wrong answers: what the student confused, skipped or assumed.
2. What the passages actually say, quoting the key sentence.
3. One concrete way to tell the cases apart next time."""


class ReviewError(RuntimeError):
    pass


def build_prompt(concept: dict, passages: list[dict], wrong: list[dict]) -> str:
    lines = [f"Concept: {concept['name']}"]
    if concept.get("description"):
        lines.append(f"Description: {concept['description']}")
    for passage in passages:
        lines.append(f'<passage id="{passage["chunk_id"]}" file="{passage["filename"]}">')
        lines.append(passage["content"][:PASSAGE_CHARS].strip())
        lines.append("</passage>")
    lines.append("")
    lines.append("Wrong answers, newest first:")
    for attempt in wrong:
        payload = attempt["payload"]
        response = attempt["response"] or {}
        if attempt["kind"] == "quiz":
            options = payload.get("options", [])
            chosen = response.get("selected")
            correct = payload.get("answer")
            chosen_text = options[chosen] if isinstance(chosen, int) and 0 <= chosen < len(options) else "no option"
            correct_text = options[correct] if isinstance(correct, int) and 0 <= correct < len(options) else "unknown"
            lines.append(f"- Question: {payload.get('question', '')}\n  Chose: {chosen_text}\n  Correct: {correct_text}")
        else:
            lines.append(f"- Card: {payload.get('front', '')}\n  Answer: {payload.get('back', '')}\n  Self-rating: {response.get('rating', 'again')}")
    return "\n".join(lines)


def explain_mistakes(
    project_id: int,
    user_id: int,
    concept_id: int,
    user_settings: dict | None,
    force: bool = False,
    complete=None,
) -> dict:
    complete = complete or chat_complete
    concept = find_concept(concept_id, project_id, user_id)
    if not concept:
        raise LookupError("Concept not found")
    wrong = list_wrong_attempts(concept_id, project_id, user_id, MAX_WRONG)
    if not wrong:
        raise ReviewError("There are no wrong answers for this concept yet, so there's nothing to explain.")
    attempts = count_concept_attempts(concept_id, user_id)
    cached = get_concept_review(concept_id, user_id)
    if cached and not force and cached["based_on"] == attempts:
        return cached

    is_ok, problem = check_llm_configured(user_settings)
    if not is_ok:
        raise ReviewError(problem)
    passages = get_concept_passages(project_id, [concept_id], PASSAGES).get(concept_id, [])
    text = complete(SYSTEM_PROMPT, build_prompt(concept, passages, wrong), user_settings, timeout=CALL_TIMEOUT_SECONDS).strip()
    if not text:
        raise ReviewError("The chat model returned an empty explanation. Try again.")
    return save_concept_review(concept_id, user_id, text[:MAX_TEXT], attempts, len(wrong))
