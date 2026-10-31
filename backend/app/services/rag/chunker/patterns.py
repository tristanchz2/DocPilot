"""Multilingual regex patterns used by the heading-aware and heuristic splitters.

Ported from WeKnora's chunker/patterns.go, extended with requirement-ID section
patterns (e.g. FR-1, NFR-02, REQ-101, UC-3) for unformatted SRS/URS documents.
"""

from __future__ import annotations

import re

from .tokens import LANG_CHINESE, LANG_ENGLISH, LANG_GERMAN

# BoundaryPriority levels for heuristic chunk boundaries. Higher = stronger.
PRIO_FORM_FEED = 100
PRIO_NUMBERED_HEAD = 90
PRIO_REQUIREMENT_HEAD = 88
PRIO_CHAPTER_MARKER = 85
PRIO_ALL_CAPS_HEADING = 70
PRIO_VISUAL_SEP = 60
PRIO_PAGE_FOOTER = 50
PRIO_BLANK_BLOCK = 40

# ATX-style Markdown heading at line start: (1) hashes, (2) heading text.
MARKDOWN_HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$", re.MULTILINE)

# Form-feed control character used by PDF converters as a page break marker.
FORM_FEED_PATTERN = re.compile(r"\f")

# Numeric or Roman section numbering followed by a non-empty title, e.g.
# "1. Intro", "2.3 Methods", "IV. Results", "2.2.1 用户与权限".
NUMBERED_SECTION_PATTERN = re.compile(
    r"^[ \t]*(?:\d+(?:\.\d+){1,3}\.?|(?:\d+|[IVX]{1,5})\.)[ \t]+\S.{0,200}$",
    re.MULTILINE,
)

# Requirement-ID section headers common in plain-text SRS/URS specifications,
# e.g. "FR-1: User Login", "NFR-02 Performance", "REQ_101 - Audit Logging".
REQUIREMENT_SECTION_PATTERN = re.compile(
    r"^[ \t]*(?:FR|NFR|REQ|URS|SRS|BR|UC|US)[-_]?\d+(?:\.\d+)*[ \t]*[:.\-–—]?[ \t]+\S.{0,200}$",
    re.MULTILINE,
)

# Short all-caps lines (likely section titles rendered without Markdown #).
ALL_CAPS_HEADING_PATTERN = re.compile(
    r"^[ \t]*([A-ZÄÖÜ][A-ZÄÖÜ \-]{3,80}):?[ \t]*$",
    re.MULTILINE,
)

# Horizontal rules / visual divider lines.
VISUAL_SEPARATOR_PATTERN = re.compile(
    r"^[ \t]*(?:-{3,}|={3,}|\*{3,}|_{3,})[ \t]*$",
    re.MULTILINE,
)

# Three or more consecutive newlines (supporting both LF and CRLF).
EXCESSIVE_BLANKS_PATTERN = re.compile(r"(?:\r?\n){3,}")

# Typical "Seite X von Y" / "Page X of Y" / "页码 X" lines.
PAGE_FOOTER_PATTERN = re.compile(
    r"^[ \t]*(?:Seite|Page|页码?)\s+\d+(?:\s*(?:von|of|/)\s*\d+)?[ \t]*$",
    re.MULTILINE | re.IGNORECASE,
)

GERMAN_CHAPTER_PATTERN = re.compile(
    r"^[ \t]*(?:Kapitel|Abschnitt|Teil)\s+(?:[0-9]+|[IVX]{1,5})[.: ].{0,200}$",
    re.MULTILINE,
)

ENGLISH_CHAPTER_PATTERN = re.compile(
    r"^[ \t]*(?:Chapter|Section|Part)\s+(?:[0-9]+|[IVX]{1,5})[.: ].{0,200}$",
    re.MULTILINE,
)

CHINESE_CHAPTER_PATTERN = re.compile(
    r"^[ \t]*第[ \t]*[一二三四五六七八九十百千零〇0-9]+[ \t]*(?:章|节|節|部分|篇)[ \t]?.{0,200}$",
    re.MULTILINE,
)


def sentence_separators(lang: str) -> list[str]:
    """Return sentence-level separators tuned for *lang*."""
    if lang == LANG_CHINESE:
        return ["。", "！", "？", "；", "\n"]
    if lang in (LANG_GERMAN, LANG_ENGLISH):
        return [". ", "! ", "? ", "; ", "\n"]
    return ["。", "！", "？", "；", ". ", "! ", "? ", "; ", "\n"]


def chapter_patterns_for_langs(langs: list[str] | tuple[str, ...] | None) -> list[re.Pattern[str]]:
    """Return chapter-marker regexes applicable to *langs* (all when empty/unknown)."""
    if not langs:
        return [GERMAN_CHAPTER_PATTERN, ENGLISH_CHAPTER_PATTERN, CHINESE_CHAPTER_PATTERN]
    out: list[re.Pattern[str]] = []
    for lang in langs:
        if lang == LANG_GERMAN:
            out.append(GERMAN_CHAPTER_PATTERN)
        elif lang == LANG_ENGLISH:
            out.append(ENGLISH_CHAPTER_PATTERN)
        elif lang == LANG_CHINESE:
            out.append(CHINESE_CHAPTER_PATTERN)
    if not out:
        return [GERMAN_CHAPTER_PATTERN, ENGLISH_CHAPTER_PATTERN, CHINESE_CHAPTER_PATTERN]
    return out

