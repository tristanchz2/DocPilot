import re

from ...database import list_project_requirement_rows, list_requirement_links, requirements_near_vector
from ..documents.document_chat_service import execute_project_chat
from ..rag.embedding_service import generate_query_embedding
from ..llm.llm_service import chat_complete
from .requirement_link_service import words
from ..documents.summary_service import check_llm_configured

MAX_CANDIDATES = 12
EMBEDDING_CANDIDATES = 8
MAX_HISTORY = 4
MAX_TURN_CHARS = 500
CALL_TIMEOUT_SECONDS = 120

SYSTEM_PROMPT = """You are a requirements analyst answering a developer's question from the requirements extracted from their specification documents.

Rules:
- Use only the requirements listed. Never add requirements, values or behaviour that aren't there.
- Give the complete picture for what was asked: the functional requirements first, then the non-functional requirements, business rules and constraints that apply. Skip the kinds that have nothing relevant.
- Cite every requirement you use by its code in square brackets, like [FR-3]; use [#id] for a requirement without a code.
- If the listed requirements don't cover part of the question, say exactly what is missing instead of guessing. If none of them are relevant, say that the specifications don't cover it.
- Follow the decisions listed: a superseded requirement is only mentioned as superseded, and the kept one is what applies.
- Plain text in the language of the question: short paragraphs or dash bullets, no markdown headings or tables, at most 250 words."""


class RequirementChatError(RuntimeError):
    pass


def candidate_requirements(question: str, rows: list[dict], embedded_ids: list[int]) -> list[dict]:
    asked = words(question)
    lowered = question.casefold()
    scored: dict[int, float] = {}
    for row in rows:
        score = 0.0
        if row["feature"] and row["feature"].casefold() in lowered:
            score += 1.0
        own = words(row["text"]) | words(row["title"])
        shared = asked & own
        if shared:
            score += len(shared) / len(asked | own) + 0.1 * len(shared)
        if score > 0:
            scored[row["id"]] = score
    for rank, requirement_id in enumerate(embedded_ids):
        scored[requirement_id] = scored.get(requirement_id, 0.0) + 0.5 * (EMBEDDING_CANDIDATES - rank) / EMBEDDING_CANDIDATES
    by_id = {row["id"]: row for row in rows}
    ordered = sorted(scored.items(), key=lambda item: (-item[1], item[0]))
    return [by_id[requirement_id] for requirement_id, _ in ordered[:MAX_CANDIDATES] if requirement_id in by_id]


DECISION_TEXT = {
    "keep_source": "keep {source}; {target} is superseded",
    "keep_target": "keep {target}; {source} is superseded",
    "both": "both apply, in different situations",
    "dismissed": "decided not to be a real conflict",
}


def decision_lines(candidates: list[dict], links: list[dict], rows: list[dict] | None = None) -> list[str]:
    pool = rows or candidates
    shared = {row["code"] for row in pool if row["code"] and sum(1 for other in pool if other["code"] == row["code"]) > 1}
    codes = {row["id"]: (f"{row['code']} ({row['filename']})" if row["code"] in shared else row["code"]) or f"#{row['id']}" for row in pool}
    wanted = {row["id"] for row in candidates}
    lines = []
    for link in links:
        if not link.get("resolution") or link["source_id"] not in codes or link["target_id"] not in codes:
            continue
        if link["source_id"] not in wanted and link["target_id"] not in wanted:
            continue
        text = DECISION_TEXT.get(link["resolution"], link["resolution"]).format(source=codes[link["source_id"]], target=codes[link["target_id"]])
        note = f" ({link['resolution_note']})" if link.get("resolution_note") else ""
        lines.append(f"- {codes[link['source_id']]} vs {codes[link['target_id']]} ({link['relation']}): {text}{note}")
    return lines


def build_prompt(question: str, history, candidates: list[dict], decisions: list[str] | None = None) -> str:
    lines = []
    turns = list(history or [])[-MAX_HISTORY:]
    if turns:
        lines.append("Earlier conversation:")
        for turn in turns:
            lines.append(f"{turn.role}: {' '.join(turn.content.split())[:MAX_TURN_CHARS]}")
        lines.append("")
    lines.append(f"Question: {question.strip()}")
    lines.append("")
    lines.append("Requirements:")
    for row in candidates:
        code = f' code="{row["code"]}"' if row["code"] else ""
        feature = f' feature="{row["feature"]}"' if row["feature"] else ""
        lines.append(f'<requirement id="{row["id"]}"{code} kind="{row["kind"]}"{feature} file="{row["filename"]}">')
        lines.append(row["text"])
        lines.append("</requirement>")
    if decisions:
        lines.append("")
        lines.append("Decisions:")
        lines.extend(decisions)
    return "\n".join(lines)


def cited_requirements(answer: str, candidates: list[dict]) -> list[dict]:
    by_code = {row["code"].casefold(): row for row in candidates if row["code"]}
    by_id = {row["id"]: row for row in candidates}
    found: list[dict] = []
    for token in re.findall(r"\[([^\]]+)\]", answer):
        token = token.strip()
        if token.startswith("#") and token[1:].isdigit():
            row = by_id.get(int(token[1:]))
        else:
            row = by_code.get(token.casefold())
        if row is not None and row not in found:
            found.append(row)
    return found


def answer_question(
    project_id: int,
    user_id: int,
    question: str,
    history,
    user_settings: dict | None,
    complete=None,
    fallback=None,
) -> dict:
    complete = complete or chat_complete
    fallback = fallback or execute_project_chat
    all_rows = list_project_requirement_rows(project_id)
    rows = [
        row for row in all_rows
        if row.get("status", "active") == "active" and (row.get("kind") != "functional" or row.get("confirmed_at"))
    ]
    embedded_ids: list[int] = []
    if any(row["embedded"] for row in rows):
        vector = generate_query_embedding(question, user_settings)
        if vector:
            embedded_ids = requirements_near_vector(project_id, vector, EMBEDDING_CANDIDATES)
    candidates = candidate_requirements(question, rows, embedded_ids)
    if not candidates:
        general = fallback(project_id=project_id, user_id=user_id, query=question, history=history)
        return {
            "answer": general.answer,
            "answer_path": general.answer_path or "rag",
            "sources": general.sources,
            "requirements": [],
            "model": general.model,
            "provider": general.provider,
        }

    is_ok, problem = check_llm_configured(user_settings)
    if not is_ok:
        raise RequirementChatError(problem)
    decisions = decision_lines(candidates, list_requirement_links(project_id, user_id), all_rows)
    answer = complete(SYSTEM_PROMPT, build_prompt(question, history, candidates, decisions), user_settings, timeout=CALL_TIMEOUT_SECONDS).strip()
    if not answer:
        raise RequirementChatError("The chat model returned an empty answer. Try again.")
    settings = user_settings or {}
    return {
        "answer": answer,
        "answer_path": "requirements",
        "sources": [],
        "requirements": cited_requirements(answer, candidates),
        "model": settings.get("chat_model", ""),
        "provider": settings.get("chat_provider", ""),
    }
