"""FR <-> rule (BR/NFR/constraint) matching, expressed as a LangGraph workflow.

This replaces the O(n^2) "compare everything with everything" approach. Only items
whose ``rule_checked_at`` is still NULL are processed, recall is bucketed
(feature + embedding ANN + lexical overlap + explicit code reference), and the
model judges one functional requirement at a time against its candidate rules.

Graph: START -> triage -> recall -> judge -> persist -> END

* triage  - one call per batch of new rules: global vs scoped (keeps global rules from
            turning into N edges). Batched because the prompt and the reply are tiny.
* recall  - pure Python blocking; no model calls, no full-table pairwise scan.
* judge   - one call per functional requirement, anchored on the FR ("what must a
            developer follow to build this?"). Runs several at a time and writes each
            requirement's edges as soon as they are decided.
* persist - write the project-wide edges, then settle the rules.
"""
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field, ValidationError

from ...database import (
    clear_global_rules,
    embedding_neighbours,
    list_global_rule_ids,
    list_pending_rule_requirements,
    list_requirement_rows_for_rules,
    mark_rules_checked,
    upsert_requirement_rules,
)
from ..llm.llm_json import JsonReplyError, ask_json, json_object
from ..llm.llm_service import chat_complete
from .requirement_link_service import words
from ..documents.summary_service import check_llm_configured

logger = logging.getLogger(__name__)

RULE_KINDS = ("non_functional", "business_rule", "constraint")
FR_KIND = "functional"
FEATURE_LIMIT = 40
EMBEDDING_PER_KIND = 10
PER_KIND_SLOTS = 6
LEXICAL_LIMIT = 10
MAX_CANDIDATES = 30
MAX_RATIONALE = 300
CALL_TIMEOUT_SECONDS = 180
# Scope is a per-rule decision with a tiny prompt and a tiny reply, so it is asked in batches.
TRIAGE_BATCH = 20


def _concurrency() -> int:
    """How many requirements to judge at once. Model calls are latency-bound, not CPU-bound."""
    try:
        return max(1, min(16, int(os.environ.get("RULE_MATCH_CONCURRENCY", "6"))))
    except ValueError:
        return 6


JUDGE_CONCURRENCY = _concurrency()

TRIAGE_SYSTEM = """You decide, for each rule below, whether it applies to every functional requirement or only to some of them. Reply with one JSON object only:
{"rules": [{"id": 12, "scope": "global", "why": "..."}]}

global: the rule constrains every functional requirement in exactly the same way, and no subset of features is affected more than another. Examples: "all API responses are JSON", "all timestamps are stored in UTC", "every endpoint requires authentication".

scoped: the rule is about specific capabilities, screens, endpoints, data or workflows. Being a security, performance, availability or compliance rule does NOT make it global — if the text names something concrete the system does, it is scoped.

Default to scoped. A global rule is never attached to any individual functional requirement, so answer global only when nothing narrower is being described.
why: one short sentence; for a scoped rule, name the capability it constrains.
Include every rule id exactly once. Use only the text given."""

JUDGE_SYSTEM = """You decide which of the listed rules a developer must follow when implementing the given functional requirement. Reply with one JSON object only:
{"rules": [{"id": 12, "relevant": true, "strength": "must", "why": "..."}]}

Rules:
- relevant: true only if the rule constrains how this functional requirement is built or verified.
- strength: "must" (mandatory), "should" (recommended), "related" (context only).
- why: one short sentence explaining the link.
- Choose only from the ids given. Never invent a rule. Judge from the point of view of implementing the functional requirement."""


class RuleMatchError(RuntimeError):
    pass


class RuleMatchJsonError(JsonReplyError):
    pass


class TriageVerdict(BaseModel):
    id: int
    scope: str = "scoped"
    why: str = ""


class TriageBatchReply(BaseModel):
    rules: list[TriageVerdict] = Field(default_factory=list)


class RuleVerdict(BaseModel):
    id: int
    relevant: bool = False
    strength: str = "related"
    why: str = ""


class JudgeReply(BaseModel):
    rules: list[RuleVerdict] = Field(default_factory=list)


class RuleMatchState(TypedDict, total=False):
    project_id: int
    user_id: int
    settings: dict | None
    complete: object
    force: bool
    rows: list[dict]
    pending: list[dict]
    frs: list[dict]
    rules: list[dict]
    triage: dict[int, dict]
    globals: list[int]
    global_rule_ids: list[int]
    candidates: dict[int, list[int]]
    verdicts: list[dict]
    edges: list[dict]


def clean(text: str, limit: int) -> str:
    return " ".join((text or "").split())[:limit].strip()


# --------------------------------------------------------------------------- prompts


def build_triage_prompt(rules: list[dict]) -> str:
    lines = []
    for rule in rules:
        code = f' code="{rule["code"]}"' if rule.get("code") else ""
        lines.append(f'<rule id="{rule["id"]}"{code} kind="{rule["kind"]}">\n{rule["text"]}\n</rule>')
    return "\n".join(lines)


def build_judge_prompt(fr: dict, rules: list[dict]) -> str:
    lines = [f'<functional_requirement id="{fr["id"]}" code="{fr["code"]}" feature="{fr["feature"]}">',
             fr["text"], "</functional_requirement>", "", "Rules:"]
    for rule in rules:
        code = f' code="{rule["code"]}"' if rule.get("code") else ""
        lines.append(f'<rule id="{rule["id"]}"{code} kind="{rule["kind"]}">{rule["text"]}</rule>')
    return "\n".join(lines)


def parse_triage(reply: str, allowed: set[int]) -> dict[int, dict]:
    """Read a batch of scope verdicts, keyed by rule id.

    Anything the model did not clearly call global stays scoped. The two mistakes are not
    symmetric: a wrong ``global`` removes the rule from every requirement's candidate pool,
    while a wrong ``scoped`` only costs a few extra candidates.
    """
    try:
        parsed = TriageBatchReply.model_validate(json_object(reply))
    except (JsonReplyError, ValidationError) as exc:
        raise RuleMatchJsonError(str(exc).splitlines()[0]) from None
    verdicts: dict[int, dict] = {}
    for verdict in parsed.rules:
        if verdict.id not in allowed or verdict.id in verdicts:
            continue
        scope = verdict.scope.strip().lower()
        verdicts[verdict.id] = {
            "scope": "global" if scope == "global" else "scoped",
            "why": clean(verdict.why, MAX_RATIONALE),
        }
    return verdicts


def parse_judge(reply: str, allowed: set[int]) -> list[dict]:
    try:
        parsed = JudgeReply.model_validate(json_object(reply))
    except (JsonReplyError, ValidationError) as exc:
        raise RuleMatchJsonError(str(exc).splitlines()[0]) from None
    verdicts = []
    seen: set[int] = set()
    for verdict in parsed.rules:
        if verdict.id not in allowed or verdict.id in seen:
            continue
        seen.add(verdict.id)
        strength = verdict.strength.strip().lower()
        if not verdict.relevant or strength not in ("must", "should", "related"):
            continue
        verdicts.append({"id": verdict.id, "strength": strength, "rationale": clean(verdict.why, MAX_RATIONALE)})
    return verdicts


# --------------------------------------------------------------------------- recall


def _lexical(source: dict, pool: list[dict], limit: int) -> list[tuple[float, int]]:
    own = words(source["text"]) | words(source.get("title", ""))
    if not own:
        return []
    scored = []
    for row in pool:
        if row["id"] == source["id"]:
            continue
        other = words(row["text"]) | words(row.get("title", ""))
        if not other:
            continue
        shared = len(own & other)
        if shared:
            scored.append((shared / len(own | other), -row["id"], row["id"]))
    scored.sort(reverse=True)
    return [(score, rule_id) for score, _, rule_id in scored[:limit]]


def _feature(source: dict, pool: list[dict], limit: int) -> list[int]:
    feature = (source.get("feature") or "").casefold()
    if not feature:
        return []
    return [row["id"] for row in pool if row["id"] != source["id"] and (row.get("feature") or "").casefold() == feature][:limit]


def _code_reference(source: dict, pool: list[dict]) -> list[int]:
    code = (source.get("code") or "").casefold()
    if not code:
        return []
    return [row["id"] for row in pool if row["id"] != source["id"] and code in (row.get("text") or "").casefold()]


def recall(project_id: int, source: dict, pool: list[dict], wanted_kinds: tuple[str, ...]) -> list[int]:
    """Blend feature bucket, embedding neighbours, lexical overlap and code references.

    Neighbours are fetched one kind at a time, and a few slots per kind are reserved. A single
    nearest-neighbour list gets filled by other functional requirements and the endpoint specs
    that restate them, so the rules a requirement actually has to obey fall off the end: on the
    reference project a typical requirement saw about seven candidates and half of them saw no
    non-functional rule at all. Everything downstream is judge accuracy, so starvation here is
    the expensive kind of bug.
    """
    wanted = {row["id"] for row in pool if row["kind"] in wanted_kinds}
    kinds = {row["id"]: row["kind"] for row in pool}
    scores: dict[int, float] = {}
    if source.get("embedded"):
        for kind in wanted_kinds:
            for rank, neighbour in enumerate(
                embedding_neighbours(project_id, source["id"], EMBEDDING_PER_KIND, (kind,))
            ):
                if neighbour in wanted:
                    scores[neighbour] = scores.get(neighbour, 0.0) + 0.5 * (EMBEDDING_PER_KIND - rank) / EMBEDDING_PER_KIND
    for neighbour in _feature(source, pool, FEATURE_LIMIT):
        if neighbour in wanted:
            scores[neighbour] = scores.get(neighbour, 0.0) + 0.2
    for score, neighbour in _lexical(source, pool, LEXICAL_LIMIT):
        if neighbour in wanted:
            scores[neighbour] = scores.get(neighbour, 0.0) + 0.3 * score
    for neighbour in _code_reference(source, pool):
        if neighbour in wanted:
            scores[neighbour] = scores.get(neighbour, 0.0) + 1.0
    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    picked: list[int] = []
    seen: set[int] = set()
    if len(wanted_kinds) > 1:
        for kind in wanted_kinds:
            slots = [rule_id for rule_id, _ in ordered if rule_id not in seen and kinds[rule_id] == kind]
            picked.extend(slots[:PER_KIND_SLOTS])
            seen.update(slots[:PER_KIND_SLOTS])
    for rule_id, _ in ordered:
        if len(picked) >= MAX_CANDIDATES:
            break
        if rule_id not in seen:
            picked.append(rule_id)
            seen.add(rule_id)
    return picked[:MAX_CANDIDATES]


# --------------------------------------------------------------------------- nodes


def triage_node(state: RuleMatchState) -> dict:
    rules = state.get("rules", [])
    if not rules:
        return {"triage": {}, "globals": []}
    triage: dict[int, dict] = {}
    total = (len(rules) + TRIAGE_BATCH - 1) // TRIAGE_BATCH
    for part, start in enumerate(range(0, len(rules), TRIAGE_BATCH), start=1):
        batch = rules[start:start + TRIAGE_BATCH]
        allowed = {rule["id"] for rule in batch}
        try:
            found = ask_json(
                TRIAGE_SYSTEM,
                build_triage_prompt(batch),
                state.get("settings"),
                lambda reply, allowed=allowed: parse_triage(reply, allowed),
                complete=state["complete"],
                timeout=CALL_TIMEOUT_SECONDS,
                part=part,
                total=total,
                what="rule scope",
            )
        except JsonReplyError as exc:
            raise RuleMatchError(str(exc)) from None
        for rule in batch:
            # A rule the model skipped is treated as scoped: see parse_triage.
            triage[rule["id"]] = found.get(rule["id"], {"scope": "scoped", "why": ""})
    return {"triage": triage, "globals": [rule_id for rule_id, verdict in triage.items() if verdict["scope"] == "global"]}


def recall_node(state: RuleMatchState) -> dict:
    pool = state.get("rows", [])
    by_id = {row["id"]: row for row in pool}
    # Rules that apply to the whole project are surfaced separately, never as FR edges.
    excluded = set(state.get("global_rule_ids", [])) | set(state.get("globals", []))
    candidates: dict[int, set[int]] = {}
    # New functional requirements look up existing rules.
    for fr in state.get("frs", []):
        for rule_id in recall(state["project_id"], fr, pool, RULE_KINDS):
            if rule_id not in excluded:
                candidates.setdefault(fr["id"], set()).add(rule_id)
    # New scoped rules attach to existing functional requirements, in both directions.
    for rule in state.get("rules", []):
        if state.get("triage", {}).get(rule["id"], {}).get("scope") != "scoped":
            continue
        for fr_id in recall(state["project_id"], rule, pool, (FR_KIND,)):
            if fr_id in by_id:
                candidates.setdefault(fr_id, set()).add(rule["id"])
    return {"candidates": {fr_id: sorted(ids) for fr_id, ids in candidates.items()}}


def judge_node(state: RuleMatchState) -> dict:
    """Judge every candidate requirement, a few at a time, writing each result as it lands.

    Model calls are latency-bound, so the run is dominated by how many are in flight rather
    than by tokens. Persisting per requirement also means the panel fills in as it goes and a
    failure near the end no longer throws away everything the run had already decided.
    """
    project_id = state["project_id"]
    candidates = state.get("candidates", {})
    by_id = {row["id"]: row for row in state.get("rows", [])}
    tasks: list[tuple[int, dict, list[dict]]] = []
    for fr_id, rule_ids in candidates.items():
        fr = by_id.get(fr_id)
        rules = [by_id[rule_id] for rule_id in rule_ids if rule_id in by_id]
        if fr is not None and rules:
            tasks.append((fr_id, fr, rules))
    # Requirements with nothing to compare against are settled too; leaving them unchecked
    # would make every later pass redo them.
    judged = {task[0] for task in tasks}
    settled = {fr["id"] for fr in state.get("frs", []) if fr["id"] not in judged}
    if not tasks:
        mark_rules_checked(project_id, sorted(settled))
        return {"verdicts": []}

    settings = state.get("settings")
    complete = state["complete"]
    total = len(tasks)
    verdicts: list[dict] = []
    failures: list[str] = []
    lock = threading.Lock()

    def judge_one(part: int, fr_id: int, fr: dict, rules: list[dict]) -> None:
        allowed = {row["id"] for row in rules}
        found = ask_json(
            JUDGE_SYSTEM,
            build_judge_prompt(fr, rules),
            settings,
            lambda reply, allowed=allowed: parse_judge(reply, allowed),
            complete=complete,
            timeout=CALL_TIMEOUT_SECONDS,
            part=part,
            total=total,
            what="requirement rule",
        )
        edges = [
            {"scope": "fr", "fr_id": fr_id, "rule_id": verdict["id"],
             "strength": verdict["strength"], "rationale": verdict["rationale"]}
            for verdict in found
        ]
        upsert_requirement_rules(project_id, edges, replace_fr=fr_id)
        mark_rules_checked(project_id, [fr_id])
        with lock:
            verdicts.extend({"fr_id": fr_id, **verdict} for verdict in found)
            settled.add(fr_id)

    with ThreadPoolExecutor(max_workers=JUDGE_CONCURRENCY) as pool:
        futures = {
            pool.submit(judge_one, part, fr_id, fr, rules): fr_id
            for part, (fr_id, fr, rules) in enumerate(tasks, start=1)
        }
        for future in as_completed(futures):
            try:
                future.result()
            except Exception as exc:  # one bad requirement must not sink the whole pass
                logger.warning("Couldn't judge requirement %s: %s", futures[future], exc)
                failures.append(f"{futures[future]}: {exc}")

    if failures and len(failures) == len(tasks):
        raise RuleMatchError(failures[0])
    if failures:
        logger.warning("%d of %d requirements could not be judged; they stay queued", len(failures), len(tasks))
    mark_rules_checked(project_id, sorted(settled))
    return {"verdicts": verdicts}


def persist_node(state: RuleMatchState) -> dict:
    edges: list[dict] = []
    for rule_id in state.get("globals", []):
        why = state.get("triage", {}).get(rule_id, {}).get("why", "")
        edges.append({"scope": "global", "fr_id": None, "rule_id": rule_id, "strength": "must", "rationale": why})
    for verdict in state.get("verdicts", []):
        edges.append({"scope": "fr", "fr_id": verdict["fr_id"], "rule_id": verdict["id"],
                      "strength": verdict["strength"], "rationale": verdict["rationale"]})
    upsert_requirement_rules(state["project_id"], edges)
    # Triage is re-run on every forced pass, so a rule can move from global to scoped. Drop the
    # stale project-wide edge, otherwise it would keep being excluded from every FR's pool.
    scoped = [rule_id for rule_id, verdict in state.get("triage", {}).items() if verdict.get("scope") != "global"]
    clear_global_rules(state["project_id"], scoped)
    # Requirements were marked as they were judged; the rules are settled here.
    mark_rules_checked(state["project_id"], [row["id"] for row in state.get("rules", [])])
    return {"edges": edges}


def build_rule_match_graph():
    graph = StateGraph(RuleMatchState)
    graph.add_node("triage", triage_node)
    graph.add_node("recall", recall_node)
    graph.add_node("judge", judge_node)
    graph.add_node("persist", persist_node)
    graph.add_edge(START, "triage")
    graph.add_edge("triage", "recall")
    graph.add_edge("recall", "judge")
    graph.add_edge("judge", "persist")
    graph.add_edge("persist", END)
    return graph.compile()


def match_rules(
    project_id: int,
    user_id: int,
    user_settings: dict | None,
    force: bool = False,
    complete=None,
) -> dict:
    """Run the FR<->rule matching graph for the project's new items."""
    complete = complete or chat_complete
    is_ok, problem = check_llm_configured(user_settings)
    if not is_ok:
        raise RuleMatchError(problem)
    pending = list_pending_rule_requirements(project_id, force=force)
    if not pending:
        return {"checked": 0, "frs": 0, "rules": 0, "edges": []}
    rows = list_requirement_rows_for_rules(project_id)
    frs = [row for row in pending if row["kind"] == FR_KIND]
    rules = [row for row in pending if row["kind"] in RULE_KINDS]
    state: RuleMatchState = {
        "project_id": project_id,
        "user_id": user_id,
        "settings": user_settings,
        "complete": complete,
        "force": force,
        "rows": rows,
        "pending": pending,
        "frs": frs,
        "rules": rules,
        "triage": {},
        "globals": [],
        "global_rule_ids": list_global_rule_ids(project_id),
        "candidates": {},
        "verdicts": [],
        "edges": [],
    }
    result = build_rule_match_graph().invoke(state)
    return {"checked": len(pending), "frs": len(frs), "rules": len(rules), "edges": result.get("edges", [])}
