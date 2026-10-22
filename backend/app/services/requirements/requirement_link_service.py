import logging
import re

from pydantic import BaseModel, Field, ValidationError

from ...database import (
    embedding_neighbours,
    list_confirmed_fr_ids,
    list_fr_rule_pairs,
    list_project_requirement_rows,
    replace_requirement_links,
    reset_requirement_analysis,
)
from ..llm.llm_json import JsonReplyError, ask_json, json_object
from ..llm.llm_service import chat_complete
from ..documents.summary_service import check_llm_configured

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
{"pairs": [{"a": 12, "b": 15, "relation": "consistent", "reconcile": false, "explanation": "..."}]}

Relations:
- contradiction: both cannot be satisfied at once: conflicting values, limits, obligations or conditions for the same situation (one says two seconds, the other five; one requires something the other forbids).
- duplicate: the same requirement stated twice, possibly in other words.
- refinement: a adds detail, a narrower condition or a stricter value to b without conflicting with it. Put the more specific requirement in a.
- consistent: anything else, including requirements about different things.

Rules:
- Judge every pair by the ids given. Use only the wording given, never outside knowledge.
- explanation: one sentence of at most 300 characters. For a contradiction, quote the two conflicting parts. Leave it empty for consistent pairs.
- Different values for different situations are not a contradiction. A stricter value for a subset of cases is a refinement.
- Set "reconcile": true when both requirements cover the same subject and scope but state different values, counts, names, parameter sets or mutually exclusive behaviour. Examples: 30 ms versus 50 ms for the same response, or five request parameters versus four for the same endpoint. A stricter value can be a refinement and still need reconciliation.
- A stricter value for a narrower scope is a refinement, not an inconsistency: leave reconcile false. Duplicates and consistent pairs also leave it false."""


class RequirementLinkError(JsonReplyError):
    pass


class PairVerdict(BaseModel):
    a: int
    b: int
    relation: str = "consistent"
    reconcile: bool = False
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


ENDPOINT_RE = re.compile(r"\b(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+(/[^\s`\"'<>),;]+)", re.I)
BARE_PATH_RE = re.compile(r"(?<![\w])(/[A-Za-z][A-Za-z0-9_./{}-]*)")
PARAM_COUNT_RE = re.compile(r"(\d+)\s+(?:request\s+|query\s+|path\s+|body\s+|url\s+)?parameters?", re.I)
NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30,
    "forty": 40, "fifty": 50, "sixty": 60, "ninety": 90, "hundred": 100, "thousand": 1000,
}
UNIT_FACTORS = {
    "ms": ("duration", 1.0), "millisecond": ("duration", 1.0), "milliseconds": ("duration", 1.0),
    "s": ("duration", 1000.0), "sec": ("duration", 1000.0), "secs": ("duration", 1000.0),
    "second": ("duration", 1000.0), "seconds": ("duration", 1000.0),
    "min": ("duration", 60000.0), "mins": ("duration", 60000.0), "minute": ("duration", 60000.0), "minutes": ("duration", 60000.0),
    "hour": ("duration", 3600000.0), "hours": ("duration", 3600000.0), "hr": ("duration", 3600000.0), "hrs": ("duration", 3600000.0),
    "kb": ("size", 1024.0), "mb": ("size", 1024.0 ** 2), "gb": ("size", 1024.0 ** 3), "tb": ("size", 1024.0 ** 4),
    "%": ("ratio", 1.0), "percent": ("ratio", 1.0),
    "rps": ("throughput", 1.0), "req/s": ("throughput", 1.0), "requests/s": ("throughput", 1.0),
}
VALUE_RE = re.compile(
    r"(?P<number>\d+(?:[.,]\d+)?|" + "|".join(NUMBER_WORDS) + r")\s*"
    r"(?:(?P<unit>milliseconds?|ms|seconds?|secs?|s|minutes?|mins?|hours?|hrs?|kb|mb|gb|tb|rps|req/s|requests/s)\b"
    r"|(?P<percent>%|percent\b))",
    re.I,
)
METRIC_TERMS = (
    "latency", "response time", "response", "respond", "timeout", "round trip", "duration", "throughput",
    "availability", "uptime", "error rate", "retention", "page size", "rate limit", "throttl",
    "concurrency", "capacity", "expiry", "expiration", "ttl", "storage", "bandwidth", "memory",
    "sla", "backoff",
)
METRIC_ALIASES = {
    "response time": "response",
    "respond": "response",
    "latency": "response",
    "expiry": "ttl",
    "expiration": "ttl",
    "uptime": "availability",
}
# A metric name only describes a value when the units fit. "The response payload is
# 5 MB" mentions a response and a size, but it is not a response-time statement.
METRIC_FAMILIES = {
    "latency": "duration", "response time": "duration", "response": "duration", "respond": "duration",
    "timeout": "duration", "round trip": "duration", "duration": "duration", "backoff": "duration",
    "retention": "duration", "expiry": "duration", "expiration": "duration", "ttl": "duration",
    "throughput": "throughput", "rate limit": "throughput", "throttl": "throughput",
    "availability": "ratio", "uptime": "ratio", "error rate": "ratio",
    "page size": "size", "storage": "size", "bandwidth": "size", "memory": "size",
}
# Deterministic keys are a recall floor: unrelated to the embedding search, they guarantee two
# rules that talk about the same endpoint / metric / feature are compared at least once.
MAX_FORCED_PER_RULE = 6
MAX_FORCED_PAIRS = 80
# FR <-> rule checks reuse the same relation prompt, but only for a small number of the
# closest attached rules per FR. The attached edge is already the relevance decision; this
# just looks for a disagreement without turning every analysis into a second full pass.
MAX_FR_RULE_PER_FR = 2
MAX_FR_RULE_PAIRS = 120


def normalise_feature(value: str) -> str:
    text = re.sub(r"[^a-z0-9 ]+", " ", (value or "").casefold())
    words = [
        word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")) else word
        for word in text.split()
    ]
    return " ".join(words)


def normalise_path(path: str) -> str:
    path = path.strip().rstrip(".,;:`")
    path = re.sub(r"\{[^}]*\}", "{param}", path)
    path = re.sub(r":[A-Za-z0-9_]+", "{param}", path)
    path = re.sub(r"/+", "/", path)
    return path.casefold().rstrip("/")


def endpoint_keys(text: str) -> set[str]:
    """Normalised endpoints a rule talks about, e.g. ``post /v1/orders/{param}``."""
    text = text or ""
    keys = {normalise_path(match.group(1)) for match in ENDPOINT_RE.finditer(text)}
    if not keys:
        for match in BARE_PATH_RE.finditer(text):
            path = normalise_path(match.group(1))
            if path.count("/") >= 2 or path.startswith(("/api/", "/v1/", "/v2/", "/v3/")):
                keys.add(path)
    return {key for key in keys if key}


def _values(text: str) -> list[tuple[int, str, float]]:
    found = []
    for match in VALUE_RE.finditer(text or ""):
        raw = match.group("number").replace(",", "").casefold()
        number = float(NUMBER_WORDS[raw]) if raw in NUMBER_WORDS else float(raw)
        unit = (match.group("unit") or match.group("percent") or "").casefold()
        factor = UNIT_FACTORS.get(unit)
        if not factor:
            continue
        kind, scale = factor
        found.append((match.start(), kind, number * scale))
    return found


def named_metric_values(text: str) -> dict[str, float]:
    """Metric name -> normalised value, only for metrics the text actually names."""
    low = (text or "").casefold()
    values = _values(low)
    if not values:
        return {}
    result: dict[str, float] = {}
    for term in METRIC_TERMS:
        position = low.find(term)
        if position < 0:
            continue
        family = METRIC_FAMILIES.get(term)
        candidates = [entry for entry in values if family is None or entry[1] == family]
        if not candidates:
            continue
        _, _, value = min(candidates, key=lambda entry: abs(entry[0] - position))
        result.setdefault(METRIC_ALIASES.get(term, term), value)
    return result


def metric_values(text: str) -> dict[str, float]:
    """Metric name -> normalised value, plus the unit family as a recall fallback."""
    result = named_metric_values(text)
    for _, kind, value in _values((text or "").casefold()):
        # Include the unit family so "latency" and "timeout" can still meet, and so a
        # duration conflict is not matched against a size conflict.
        result.setdefault(kind, value)
    return result


def endpoint_param_counts(text: str) -> dict[str, int]:
    endpoints = endpoint_keys(text)
    counts = [int(match.group(1)) for match in PARAM_COUNT_RE.finditer(text or "")]
    # Ambiguous text (several endpoints or several counts) is skipped rather than guessed:
    # a wrong parameter count would create a conflict the developer cannot act on.
    if len(endpoints) != 1 or len(counts) != 1:
        return {}
    return {next(iter(endpoints)): counts[0]}


def forced_pairs(pending: list[dict], rows: list[dict]) -> dict[tuple[int, int], tuple[int, int]]:
    """Deterministic candidate pairs the neighbour search may miss.

    Embedding/lexical neighbours are capped at ``NEIGHBOURS``, so two rules that share an
    endpoint or metric can still fall outside each other's list. These keys guarantee a
    comparison; the caps keep a large shared feature from blowing up the model call count.
    """
    forced: dict[tuple[int, int], tuple[int, int]] = {}
    counts: dict[int, int] = {}
    pending_ids = {row["id"] for row in pending}
    rules = [row for row in rows if not is_functional(row)]
    if len(rules) < 2:
        return forced

    def add(first: int, second: int) -> None:
        if first == second or len(forced) >= MAX_FORCED_PAIRS:
            return
        if counts.get(first, 0) >= MAX_FORCED_PER_RULE or counts.get(second, 0) >= MAX_FORCED_PER_RULE:
            return
        key = (min(first, second), max(first, second))
        if key in forced:
            return
        forced[key] = (first, second)
        counts[first] = counts.get(first, 0) + 1
        counts[second] = counts.get(second, 0) + 1

    def groups(values: dict[int, set[str]]) -> dict[str, list[int]]:
        clustered: dict[str, list[int]] = {}
        for rule_id, keys in values.items():
            for key in keys:
                clustered.setdefault(key, []).append(rule_id)
        return clustered

    def pair_groups(clustered: dict[str, list[int]]) -> None:
        for ids in clustered.values():
            if len(ids) < 2:
                continue
            for first in ids:
                if first not in pending_ids:
                    continue
                for second in ids:
                    add(first, second)

    endpoints = {row["id"]: endpoint_keys(row.get("text", "")) for row in rules}
    pair_groups(groups(endpoints))
    metric_groups: dict[str, list[tuple[int, float]]] = {}
    for row in rules:
        for name, value in metric_values(row.get("text", "")).items():
            metric_groups.setdefault(name, []).append((row["id"], value))
    for entries in metric_groups.values():
        for index, (first, first_value) in enumerate(entries):
            for second, second_value in entries[index + 1:]:
                if first == second or first_value == second_value:
                    continue
                if first in pending_ids or second in pending_ids:
                    add(first, second)
    features = {row["id"]: ({normalise_feature(row.get("feature", ""))} if normalise_feature(row.get("feature", "")) else set()) for row in rules}
    pair_groups(groups(features))
    return forced


def is_functional(row: dict) -> bool:
    return row.get("kind") == "functional"


def _snippet(text: str, term: str, limit: int = 160) -> str:
    low = (text or "").casefold()
    position = low.find(term)
    if position < 0:
        return clean(text or "", limit)
    return clean(text[max(0, position - 60) : position + 100], limit)


def fr_rule_conflict(fr_text: str, rule_text: str) -> dict | None:
    """A deterministic disagreement between an FR and one of its attached rules.

    Only structured contracts are compared here (metric values and endpoint parameter
    counts). Semantic contradictions still belong to the LLM relation pass, but these are
    the cases a developer can point at exactly, so they should never depend on recall.
    """
    fr_metrics = named_metric_values(fr_text)
    rule_metrics = named_metric_values(rule_text)
    for name in sorted(set(fr_metrics) & set(rule_metrics)):
        if fr_metrics[name] == rule_metrics[name]:
            continue
        return {
            "relation": "contradiction",
            "needs_reconcile": True,
            "explanation": clean(
                f'The requirement and its rule give different {name} values: "{_snippet(fr_text, name)}" '
                f'vs "{_snippet(rule_text, name)}".',
                MAX_EXPLANATION,
            ),
        }
    fr_counts = endpoint_param_counts(fr_text)
    rule_counts = endpoint_param_counts(rule_text)
    for endpoint in sorted(set(fr_counts) & set(rule_counts)):
        if fr_counts[endpoint] == rule_counts[endpoint]:
            continue
        return {
            "relation": "contradiction",
            "needs_reconcile": True,
            "explanation": clean(
                f"The requirement says {fr_counts[endpoint]} parameters for {endpoint}; "
                f"its rule says {rule_counts[endpoint]}.",
                MAX_EXPLANATION,
            ),
        }
    return None


def _pair_row(pair: dict, prefix: str) -> dict:
    return {
        "id": pair[f"{prefix}_id"],
        "code": pair.get(f"{prefix}_code") or "",
        "text": pair[f"{prefix}_text"],
        "filename": pair.get(f"{prefix}_filename") or "Note",
    }


def fr_rule_candidates(pairs: list[dict], skip: set[tuple[int, int]]) -> list[dict]:
    """Attached FR/rule pairs worth asking the model about.

    All attached pairs is too many: a global rule is attached to every FR, so the count
    grows as FRs x globals. The lexical overlap picks the rules that actually talk about
    the same subject as the FR, which is where a semantic contradiction can hide. Pairs
    already known to disagree deterministically are skipped.

    The result is interleaved across FRs, so a tight cap still gives every FR its best
    candidate before any FR gets a second one.
    """
    grouped: dict[int, list[dict]] = {}
    for pair in pairs:
        grouped.setdefault(pair["fr_id"], []).append(pair)
    rule_words_cache: dict[int, set[str]] = {}
    ranked: list[list[dict]] = []
    for fr_id, entries in grouped.items():
        own = words(entries[0]["fr_text"])
        if not own:
            continue
        scored = []
        for pair in entries:
            if (fr_id, pair["rule_id"]) in skip:
                continue
            rule_words = rule_words_cache.setdefault(pair["rule_id"], words(pair["rule_text"]))
            shared = len(own & rule_words)
            if not shared:
                continue
            scored.append((1 if pair.get("scope") == "fr" else 0, shared / len(own | rule_words), -pair["rule_id"], pair))
        scored.sort(key=lambda entry: (entry[0], entry[1], entry[2]), reverse=True)
        if scored:
            ranked.append([entry[3] for entry in scored[:MAX_FR_RULE_PER_FR]])
    candidates: list[dict] = []
    for rank in range(MAX_FR_RULE_PER_FR):
        for group in ranked:
            if rank >= len(group):
                continue
            candidates.append(group[rank])
            if len(candidates) >= MAX_FR_RULE_PAIRS:
                return candidates
    return candidates


def _llm_fr_rule_links(candidates: list[dict], user_settings: dict, complete) -> list[dict]:
    ordered = [(_pair_row(pair, "fr"), _pair_row(pair, "rule")) for pair in candidates]
    fr_ids = {pair["fr_id"] for pair in candidates}
    rule_ids = {pair["rule_id"] for pair in candidates}
    batches = [ordered[start : start + PAIRS_PER_CALL] for start in range(0, len(ordered), PAIRS_PER_CALL)]
    found: list[dict] = []
    for number, batch in enumerate(batches, start=1):
        allowed = {(min(first["id"], second["id"]), max(first["id"], second["id"])) for first, second in batch}
        parsed = ask_json(
            SYSTEM_PROMPT,
            build_prompt(batch),
            user_settings,
            lambda reply, allowed=allowed: parse_reply(reply, allowed),
            complete=complete,
            timeout=CALL_TIMEOUT_SECONDS,
            part=number,
            total=len(batches),
            what="requirement and rule relation",
        )
        for link in parsed:
            if link["relation"] != "contradiction" and not link["needs_reconcile"]:
                continue
            # parse_reply keeps the ids in their numeric order. An FR/rule link always
            # points from the FR to the rule, so the frontend can tell the two apart.
            if link["source_id"] in fr_ids and link["target_id"] in rule_ids:
                source, target = link["source_id"], link["target_id"]
            elif link["target_id"] in fr_ids and link["source_id"] in rule_ids:
                source, target = link["target_id"], link["source_id"]
            else:
                continue
            found.append({
                "source_id": source,
                "target_id": target,
                "relation": link["relation"],
                "needs_reconcile": link["needs_reconcile"],
                "explanation": link["explanation"],
            })
    return found


def sync_fr_rule_conflicts(
    project_id: int,
    user_id: int | None = None,
    user_settings: dict | None = None,
    complete=None,
    only_fr_ids: list[int] | None = None,
    use_llm: bool = False,
) -> dict:
    """Recompute FR<->rule disagreements and store them as ``fr_rule`` links.

    The deterministic pass is always cheap and runs after every match or FR edit. The
    model pass is optional: it is used for a bounded set of the closest attached rules so
    an FR is not reported as "new" when it agrees with the rule that constrains it.
    """
    pairs = list_fr_rule_pairs(project_id)
    scoped = set(only_fr_ids) if only_fr_ids is not None else None
    if scoped is not None:
        pairs = [pair for pair in pairs if pair["fr_id"] in scoped]
    grouped: dict[int, list[dict]] = {}
    for pair in pairs:
        grouped.setdefault(pair["fr_id"], []).append(pair)

    links: list[dict] = []
    deterministic: set[tuple[int, int]] = set()
    for fr_id, entries in grouped.items():
        for entry in entries:
            conflict = fr_rule_conflict(entry["fr_text"], entry["rule_text"])
            if conflict:
                links.append({"source_id": fr_id, "target_id": entry["rule_id"], **conflict})
                deterministic.add((fr_id, entry["rule_id"]))

    model_links: list[dict] = []
    candidates: list[dict] = []
    model_checked = False
    if use_llm and user_settings and grouped:
        is_ok, problem = check_llm_configured(user_settings)
        if not is_ok:
            logger.info("Skipping FR<->rule relation check for project %s: %s", project_id, problem)
        else:
            model_checked = True
            candidates = fr_rule_candidates(pairs, deterministic)
            if candidates:
                try:
                    found = _llm_fr_rule_links(candidates, user_settings, complete or chat_complete)
                except Exception as exc:
                    # The deterministic conflicts are already useful; a model failure must
                    # not turn the whole relation pass into an error.
                    logger.warning("Couldn't check FR<->rule relations for project %s: %s", project_id, exc)
                    found = []
                seen = set(deterministic)
                for link in found:
                    key = (link["source_id"], link["target_id"])
                    if key in seen:
                        continue
                    seen.add(key)
                    model_links.append(link)

    fr_ids = sorted(scoped) if scoped is not None else list_confirmed_fr_ids(project_id)
    if fr_ids:
        # Keep the two passes separate. A deterministic refresh must not delete a model
        # finding, and a model refresh must not delete the numeric/parameter conflicts that
        # were found without the model.
        replace_requirement_links(project_id, fr_ids, links, kind="fr_rule", origin="deterministic")
        if model_checked:
            replace_requirement_links(project_id, fr_ids, model_links, kind="fr_rule", origin="model")
    return {
        "checked": len(grouped),
        "links": [*links, *model_links],
        "model_pairs": len(candidates),
    }



def candidate_pairs(project_id: int, pending: list[dict], rows: list[dict]) -> dict[tuple[int, int], tuple[int, int]]:
    pairs: dict[tuple[int, int], tuple[int, int]] = {}
    for requirement in pending:
        # Relations only join rules with rules. Functional requirements are authored and
        # confirmed individually; comparing one FR with another produces decisions a
        # developer cannot act on, and FR<->rule relevance is the matching workflow's job.
        if is_functional(requirement):
            continue
        # A supporting document only feeds the rule pool, so its requirements are compared
        # against the requirement-bearing documents rather than against their own neighbours.
        own_document = requirement.get("document_id") if requirement.get("category") == "supporting" else None
        allowed = {
            row["id"] for row in rows
            if (own_document is None or row.get("document_id") != own_document)
            and not is_functional(row)
        }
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
        reconcile = bool(verdict.reconcile)
        if relation == "consistent" and reconcile:
            # A pair the model says needs reconciliation cannot also be "consistent"; the
            # symmetric label keeps the warning visible instead of silently dropping it.
            relation = "contradiction"
        if relation not in RELATIONS:
            continue
        source, target = (verdict.a, verdict.b) if relation == "refinement" else key
        links.append({
            "source_id": source,
            "target_id": target,
            "relation": relation,
            "needs_reconcile": reconcile and relation != "duplicate",
            "explanation": clean(verdict.explanation, MAX_EXPLANATION),
        })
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
    rows = [
        row for row in list_project_requirement_rows(project_id)
        if row.get("status", "active") == "active" and not is_functional(row)
    ]
    by_id = {row["id"]: row for row in rows}
    pending = [row for row in rows if row["analysed_at"] is None and (only_ids is None or row["id"] in only_ids)]
    if not pending:
        return {"checked": 0, "pairs": 0, "links": []}

    pairs = candidate_pairs(project_id, pending, rows)
    for key, pair in forced_pairs(pending, rows).items():
        pairs.setdefault(key, pair)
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
