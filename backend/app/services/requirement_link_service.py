import logging
import re

from pydantic import BaseModel, Field, ValidationError

from ..database import (
    embedding_neighbours,
    list_project_requirement_rows,
    replace_requirement_links,
    reset_requirement_analysis,
)
from .llm_json import JsonReplyError, ask_json, json_object
from .llm_service import chat_complete
from .summary_service import check_llm_configured

logger = logging.getLogger(__name__)

RELATIONS = ("duplicate", "refinement", "contradiction")
NEIGHBOURS = 6
LEXICAL_NEIGHBOURS = 3
PAIRS_PER_CALL = 20
MAX_EXPLANATION = 300
CALL_TIMEOUT_SECONDS = 180
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "for", "from", "if", "in", "is", "it", "its", "may", "must",
    "of", "on", "or", "shall", "should", "system", "that", "the", "this", "to", "user", "users", "will", "with",
}

SYSTEM_PROMPT = """You compare pairs of software requirements and classify how they relate. Reply with one JSON object only:
{"pairs": [{"a": 12, "b": 15, "relation": "consistent", "explanation": "..."}]}

Relations:
- contradiction: both cannot be satisfied at once: conflicting values, limits, obligations or conditions for the same situation (one says two seconds, the other five; one requires something the other forbids).
- duplicate: the same requirement stated twice, possibly in other words.
- refinement: a adds detail, a narrower condition or a stricter value to b without conflicting with it. Put the more specific requirement in a.
- consistent: anything else, including requirements about different things.

Rules:
- Judge every pair by the ids given. Use only the wording given, never outside knowledge.
- explanation: one sentence of at most 300 characters. For a contradiction, quote the two conflicting parts. Leave it empty for consistent pairs.
- Different values for different situations are not a contradiction. A stricter value for a subset of cases is a refinement."""


class RequirementLinkError(JsonReplyError):
    pass


class PairVerdict(BaseModel):
    a: int
    b: int
    relation: str = "consistent"
    explanation: str = ""


class LinkReply(BaseModel):
    pairs: list[PairVerdict] = Field(default_factory=list)


def clean(text: str, limit: int) -> str:
    return " ".join(text.split())[:limit].strip()


def words(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9]+", text.lower()) if word not in STOPWORDS and len(word) > 1}


def lexical_neighbours(requirement: dict, others: list[dict], limit: int) -> list[int]:
    own = words(requirement["text"])
    if not own:
        return []
    scored = []
    for other in others:
        if other["id"] == requirement["id"]:
            continue
        shared = len(own & words(other["text"]))
        if shared:
            scored.append((shared / len(own | words(other["text"])), -other["id"], other["id"]))
    scored.sort(reverse=True)
    return [entry[2] for entry in scored[:limit]]


def feature_neighbours(requirement: dict, others: list[dict], limit: int) -> list[int]:
    feature = requirement["feature"].casefold()
    if not feature:
        return []
    return [other["id"] for other in others if other["id"] != requirement["id"] and other["feature"].casefold() == feature][:limit]


def candidate_pairs(project_id: int, pending: list[dict], rows: list[dict]) -> dict[tuple[int, int], tuple[int, int]]:
    pairs: dict[tuple[int, int], tuple[int, int]] = {}
    has_base = any(row.get("role") == "base" for row in rows)
    for requirement in pending:
        own_document = requirement.get("document_id") if has_base and requirement.get("role") != "base" else None
        allowed = {row["id"] for row in rows if own_document is None or row.get("document_id") != own_document}
        neighbours: list[int] = []
        if own_document is not None and requirement["code"]:
            neighbours.extend(row["id"] for row in rows if row["id"] in allowed and row["code"] and row["code"].casefold() == requirement["code"].casefold())
        if requirement["embedded"]:
            neighbours.extend(embedding_neighbours(project_id, requirement["id"], NEIGHBOURS))
        neighbours.extend(lexical_neighbours(requirement, rows, LEXICAL_NEIGHBOURS))
        neighbours.extend(feature_neighbours(requirement, rows, NEIGHBOURS))
        chosen: list[int] = []
        for neighbour in neighbours:
            if neighbour in allowed and neighbour not in chosen:
                chosen.append(neighbour)
            if len(chosen) >= NEIGHBOURS:
                break
        for neighbour in chosen:
            key = (min(requirement["id"], neighbour), max(requirement["id"], neighbour))
            pairs.setdefault(key, (requirement["id"], neighbour))
    return pairs


def build_prompt(pairs: list[tuple[dict, dict]]) -> str:
    blocks = []
    for first, second in pairs:
        lines = [f'<pair a="{first["id"]}" b="{second["id"]}">']
        for requirement in (first, second):
            code = f' code="{requirement["code"]}"' if requirement["code"] else ""
            lines.append(f'<requirement id="{requirement["id"]}"{code} file="{requirement["filename"]}">')
            lines.append(requirement["text"])
            lines.append("</requirement>")
        lines.append("</pair>")
        blocks.append("\n".join(lines))
    return "Classify each pair.\n\n" + "\n\n".join(blocks)


def parse_reply(reply: str, allowed: set[tuple[int, int]]) -> list[dict]:
    try:
        parsed = LinkReply.model_validate(json_object(reply))
    except (JsonReplyError, ValidationError) as exc:
        raise RequirementLinkError(str(exc).splitlines()[0]) from None
    links = []
    seen: set[tuple[int, int]] = set()
    for verdict in parsed.pairs:
        key = (min(verdict.a, verdict.b), max(verdict.a, verdict.b))
        if key not in allowed or key in seen:
            continue
        seen.add(key)
        relation = verdict.relation.strip().lower()
        if relation not in RELATIONS:
            continue
        source, target = (verdict.a, verdict.b) if relation == "refinement" else key
        links.append({"source_id": source, "target_id": target, "relation": relation, "explanation": clean(verdict.explanation, MAX_EXPLANATION)})
    return links


def analyse_links(
    project_id: int,
    user_id: int,
    user_settings: dict | None,
    force: bool = False,
    complete=None,
    only_ids: list[int] | None = None,
) -> dict:
    complete = complete or chat_complete
    is_ok, problem = check_llm_configured(user_settings)
    if not is_ok:
        raise RequirementLinkError(problem)
    if force:
        reset_requirement_analysis(project_id)
    rows = [row for row in list_project_requirement_rows(project_id) if row.get("status", "active") == "active"]
    by_id = {row["id"]: row for row in rows}
    pending = [row for row in rows if row["analysed_at"] is None and (only_ids is None or row["id"] in only_ids)]
    if not pending:
        return {"checked": 0, "pairs": 0, "links": []}

    pairs = candidate_pairs(project_id, pending, rows)
    keys = list(pairs)
    batches = [keys[start : start + PAIRS_PER_CALL] for start in range(0, len(keys), PAIRS_PER_CALL)]
    links: list[dict] = []
    for number, batch in enumerate(batches, start=1):
        ordered = [(by_id[pairs[key][0]], by_id[pairs[key][1]]) for key in batch]
        try:
            links.extend(
                ask_json(
                    SYSTEM_PROMPT,
                    build_prompt(ordered),
                    user_settings,
                    lambda reply, allowed=set(batch): parse_reply(reply, allowed),
                    complete=complete,
                    timeout=CALL_TIMEOUT_SECONDS,
                    part=number,
                    total=len(batches),
                    what="requirement relation",
                )
            )
        except JsonReplyError as exc:
            raise RequirementLinkError(str(exc)) from None
    replace_requirement_links(project_id, [row["id"] for row in pending], links)
    return {"checked": len(pending), "pairs": len(pairs), "links": links}
