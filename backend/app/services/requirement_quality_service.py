import re

from pydantic import BaseModel, Field, ValidationError

from ..database import list_project_requirement_rows, list_requirement_links
from .llm_json import JsonReplyError, ask_json, json_object
from .llm_service import chat_complete
from .summary_service import check_llm_configured

VAGUE_TERMS = (
    "fast", "quick", "quickly", "easy", "easily", "user-friendly", "user friendly", "intuitive", "appropriate", "adequate",
    "sufficient", "efficient", "efficiently", "effective", "flexible", "robust", "seamless", "seamlessly", "reasonable",
    "reasonably", "timely", "optimal", "optimised", "optimized", "minimal", "maximise", "maximize", "minimise", "minimize",
    "improve", "improved", "better", "normally", "usually", "generally", "approximately", "about", "roughly", "around",
    "as needed", "as required", "as appropriate", "where possible", "if possible", "when necessary", "etc", "etc.",
    "and/or", "various", "several", "many", "some", "large", "small", "high", "low", "state of the art", "best practice",
    "best practices", "modern", "simple", "secure", "scalable", "performant", "responsive", "soon", "rapid", "rapidly",
)
OBLIGATION = re.compile(r"\b(shall|must|will|should|may|can|is|are|has|have|cannot|only)\b", re.I)
WEAK = re.compile(r"\b(should|may|might|could|can)\b", re.I)
PASSIVE = re.compile(r"\b(is|are|be|been|being|was|were)\s+(?:\w+ly\s+)?\w+(ed|en)\b", re.I)
NUMBER = re.compile(r"\d|\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty|sixty|ninety|hundred|thousand|million|half|quarter|once|twice|daily|hourly|weekly|monthly|annually)\b", re.I)
STANDARD = re.compile(r"\b(WCAG|ISO|IEC|IEEE|RFC|GDPR|PCI|HIPAA|SOC|OWASP|NIST|HTTPS?|TLS|AES|OAuth|SAML)\b", re.I)
COMPOUND = re.compile(r"\b(shall|must)\b.*\b(and|;)\b.*\b(shall|must)\b", re.I)
MAX_QUESTIONS = 8
MAX_QUESTION_CHARS = 240
CALL_TIMEOUT_SECONDS = 120

QUESTION_SYSTEM = """You help a developer prepare questions for the stakeholders about the requirements of one feature. Reply with one JSON object only:
{"questions": [{"question": "...", "about": "FR-3", "why": "..."}]}

Rules:
- Ask only what the listed requirements leave open: vague words, missing numbers or limits, missing error or edge cases, missing non-functional expectations, conflicts between requirements, undefined terms or actors.
- At most 8 questions, the most important first, each at most 240 characters, written so a product owner can answer them directly.
- about: the code of the requirement the question concerns, or "" when it concerns the whole feature. why: one short sentence on what the answer would settle.
- Use only the material given; never invent requirements."""


class QuestionItem(BaseModel):
    question: str = ""
    about: str = ""
    why: str = ""


class QuestionsReply(BaseModel):
    questions: list[QuestionItem] = Field(default_factory=list)


class QuestionsError(RuntimeError):
    pass


def vague_words(text: str) -> list[str]:
    lowered = f" {text.lower()} "
    found = []
    for term in VAGUE_TERMS:
        pattern = r"(?<![\w-])" + re.escape(term) + r"(?![\w-])"
        if re.search(pattern, lowered) and term not in found:
            found.append(term)
    return found


def lint_requirement(row: dict) -> list[dict]:
    text = row.get("text", "") or ""
    issues: list[dict] = []
    words = vague_words(text)
    if words:
        issues.append({"rule": "vague", "severity": "high", "detail": "Uses words that can't be tested: " + ", ".join(words), "words": words})
    if row.get("kind") == "non_functional" and not NUMBER.search(text) and not STANDARD.search(text):
        issues.append({"rule": "unmeasured", "severity": "high", "detail": "A non-functional requirement without a number, limit or standard to check against", "words": []})
    if not OBLIGATION.search(text):
        issues.append({"rule": "no_obligation", "severity": "medium", "detail": "No shall / must / is, so it reads as a description rather than a requirement", "words": []})
    elif WEAK.search(text) and not re.search(r"\b(shall|must)\b", text, re.I):
        weak = sorted({match.lower() for match in WEAK.findall(text)})
        issues.append({"rule": "weak", "severity": "medium", "detail": "Only " + " / ".join(weak) + ": is it mandatory or optional?", "words": weak})
    if COMPOUND.search(text) or len(re.findall(r"\b(shall|must)\b", text, re.I)) > 1:
        issues.append({"rule": "compound", "severity": "medium", "detail": "Looks like two requirements in one sentence; split them so each can be tested on its own", "words": []})
    if PASSIVE.search(text) and " by " not in text.lower() and row.get("kind") in ("functional", "other"):
        issues.append({"rule": "passive", "severity": "low", "detail": "Passive voice without saying who does it", "words": []})
    if not (row.get("feature") or "").strip():
        issues.append({"rule": "no_feature", "severity": "low", "detail": "Not assigned to a feature, so it won't show up in the feature's requirement set", "words": []})
    return issues


RULE_LABELS = {
    "vague": "Vague wording",
    "unmeasured": "No measurable target",
    "no_obligation": "No obligation",
    "weak": "Weak obligation",
    "compound": "Compound statement",
    "passive": "Passive without actor",
    "no_feature": "No feature",
}


def quality_report(rows: list[dict]) -> dict:
    items = []
    by_rule: dict[str, int] = {}
    for row in rows:
        issues = lint_requirement(row)
        if not issues:
            continue
        for issue in issues:
            by_rule[issue["rule"]] = by_rule.get(issue["rule"], 0) + 1
        items.append(
            {
                "requirement_id": row["id"],
                "code": row["code"],
                "title": row["title"],
                "kind": row["kind"],
                "feature": row["feature"],
                "issues": issues,
            }
        )
    checked = len(rows)
    flagged = len(items)
    high = sum(1 for item in items if any(issue["severity"] == "high" for issue in item["issues"]))
    score = round(100 * (checked - flagged - high * 0.5) / checked) if checked else 100
    return {
        "checked": checked,
        "flagged": flagged,
        "score": max(0, score),
        "by_rule": by_rule,
        "items": items,
    }


def build_questions_prompt(feature: str, rows: list[dict], issues: dict[int, list[dict]], links: list[dict]) -> str:
    lines = [f"Feature: {feature or 'the whole specification'}", "", "Requirements:"]
    codes = {row["id"]: row["code"] or f"#{row['id']}" for row in rows}
    for row in rows:
        kind = row["kind"].replace("_", " ")
        lines.append(f"- {codes[row['id']]} [{kind}]: {row['text']}")
        for issue in issues.get(row["id"], []):
            lines.append(f"  issue: {issue['detail']}")
    conflicts = [link for link in links if link["source_id"] in codes and link["target_id"] in codes and link["relation"] == "contradiction" and not link.get("resolution")]
    if conflicts:
        lines.append("")
        lines.append("Open contradictions:")
        for link in conflicts:
            lines.append(f"- {codes[link['source_id']]} vs {codes[link['target_id']]}: {link['explanation']}")
    return "\n".join(lines)


def parse_questions(reply: str, codes: set[str]) -> list[dict]:
    try:
        parsed = QuestionsReply.model_validate(json_object(reply))
    except (JsonReplyError, ValidationError) as exc:
        raise QuestionsError(str(exc).splitlines()[0]) from None
    questions = []
    seen: set[str] = set()
    folded = {code.casefold(): code for code in codes}
    for item in parsed.questions:
        question = " ".join(item.question.split())[:MAX_QUESTION_CHARS].strip()
        if not question or question.casefold() in seen:
            continue
        seen.add(question.casefold())
        questions.append({"question": question, "about": folded.get(item.about.strip().casefold(), ""), "why": " ".join(item.why.split())[:MAX_QUESTION_CHARS]})
        if len(questions) >= MAX_QUESTIONS:
            break
    return questions


def stakeholder_questions(project_id: int, user_id: int, feature: str, user_settings: dict | None, complete=None) -> list[dict]:
    complete = complete or chat_complete
    rows = [row for row in list_project_requirement_rows(project_id) if row.get("status", "active") == "active"]
    wanted = feature.strip().casefold()
    if wanted:
        rows = [row for row in rows if row["feature"].strip().casefold() == wanted]
    if not rows:
        raise QuestionsError("There are no requirements for that feature yet.")
    is_ok, problem = check_llm_configured(user_settings)
    if not is_ok:
        raise QuestionsError(problem)
    issues = {row["id"]: lint_requirement(row) for row in rows}
    links = list_requirement_links(project_id, user_id)
    codes = {row["code"] for row in rows if row["code"]}
    try:
        return ask_json(
            QUESTION_SYSTEM,
            build_questions_prompt(feature.strip(), rows, issues, links),
            user_settings,
            lambda reply: parse_questions(reply, codes),
            complete=complete,
            timeout=CALL_TIMEOUT_SECONDS,
            part=1,
            total=1,
            what="question",
        )
    except JsonReplyError as exc:
        raise QuestionsError(str(exc)) from None
