import re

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


def vague_words(text: str) -> list[str]:
    lowered = f" {text.lower()} "
    found = []
    for term in VAGUE_TERMS:
        pattern = r"(?<![\w-])" + re.escape(term) + r"(?![\w-])"
        if re.search(pattern, lowered) and term not in found:
            found.append(term)
    return found


def lint_requirement(row: dict) -> list[dict]:
    """Advisory wording hints shown inline under a requirement, never a score."""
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
    return issues
