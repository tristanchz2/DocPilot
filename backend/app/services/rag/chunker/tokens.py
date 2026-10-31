"""Language-aware token count approximation and character-budget conversion.

Ported from WeKnora's chunker/tokens.go without pulling in external tokenizer
dependencies. Ratios are conservative so estimates stay safely within model
context windows.
"""

from __future__ import annotations

LANG_ENGLISH = "en"
LANG_GERMAN = "de"
LANG_CHINESE = "zh"
LANG_MIXED = "mixed"

CHARS_PER_TOKEN: dict[str, float] = {
    LANG_ENGLISH: 4.0,
    LANG_GERMAN: 4.5,
    LANG_CHINESE: 1.7,
    LANG_MIXED: 3.0,
}

_GERMAN_UMLAUTS = frozenset("äöüÄÖÜß")
_GERMAN_STOPWORDS = (
    " der ",
    " die ",
    " das ",
    " und ",
    " ist ",
    " nicht ",
    " mit ",
    " auf ",
)


def _is_cjk_char(ch: str) -> bool:
    cp = ord(ch)
    return (
        0x4E00 <= cp <= 0x9FFF  # CJK Unified Ideographs
        or 0x3400 <= cp <= 0x4DBF  # CJK Unified Ideographs Extension A
        or 0x20000 <= cp <= 0x2FA1F  # CJK Extensions B..F & Compatibility Supplement
        or 0xF900 <= cp <= 0xFAFF  # CJK Compatibility Ideographs
        or 0x3040 <= cp <= 0x309F  # Hiragana
        or 0x30A0 <= cp <= 0x30FF  # Katakana
        or 0xAC00 <= cp <= 0xD7AF  # Hangul Syllables
        or 0x1100 <= cp <= 0x11FF  # Hangul Jamo
    )


def approx_token_count(text: str, lang: str = LANG_MIXED) -> int:
    """Return a conservative token estimate for *text* in *lang*."""
    if not text:
        return 0
    return approx_token_count_from_len(len(text), lang)


def approx_token_count_from_len(char_len: int, lang: str = LANG_MIXED) -> int:
    """Allocation-free variant of :func:`approx_token_count` given character length."""
    if char_len <= 0:
        return 0
    ratio = CHARS_PER_TOKEN.get(lang, CHARS_PER_TOKEN[LANG_MIXED])
    approx = char_len / ratio
    if approx < 1.0:
        return 1
    return int(approx + 0.5)


def _has_german_words(text: str) -> bool:
    sample = text[:512].lower()
    return any(word in sample for word in _GERMAN_STOPWORDS)


def detect_language(text: str) -> str:
    """Return a coarse language label (``en``, ``de``, ``zh``, or ``mixed``)."""
    if not text:
        return LANG_MIXED

    cjk = 0
    latin = 0
    umlaut = 0
    for ch in text:
        if _is_cjk_char(ch):
            cjk += 1
        elif ch in _GERMAN_UMLAUTS:
            umlaut += 1
            latin += 1
        elif ("a" <= ch <= "z") or ("A" <= ch <= "Z"):
            latin += 1

    total = cjk + latin
    if total == 0:
        return LANG_MIXED

    cjk_ratio = cjk / total
    latin_ratio = latin / total
    if cjk_ratio >= 0.15 and latin_ratio >= 0.15:
        return LANG_MIXED
    if cjk_ratio > 0.3:
        return LANG_CHINESE
    if umlaut > 0 or _has_german_words(text):
        return LANG_GERMAN
    return LANG_ENGLISH


def chars_for_token_limit(tokens: int, lang: str = LANG_MIXED) -> int:
    """Convert a token limit into an approximate character budget (0.9 safety factor)."""
    if tokens <= 0:
        return 0
    ratio = CHARS_PER_TOKEN.get(lang, CHARS_PER_TOKEN[LANG_MIXED])
    return int(tokens * ratio * 0.9)

