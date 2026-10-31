"""Document profiler and strategy-tier selector.

Ported from WeKnora's chunker/profiler.go. Scans a document once to gather
structural indicators that drive strategy selection (heading-aware vs.
heuristic vs. recursive/legacy).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum

from .fenced_code import MarkdownFence
from .patterns import (
    ALL_CAPS_HEADING_PATTERN,
    CHINESE_CHAPTER_PATTERN,
    ENGLISH_CHAPTER_PATTERN,
    GERMAN_CHAPTER_PATTERN,
    MARKDOWN_HEADING_PATTERN,
    NUMBERED_SECTION_PATTERN,
    PAGE_FOOTER_PATTERN,
    REQUIREMENT_SECTION_PATTERN,
    VISUAL_SEPARATOR_PATTERN,
)
from .tokens import (
    LANG_CHINESE,
    LANG_ENGLISH,
    LANG_GERMAN,
    LANG_MIXED,
    detect_language,
)


class StrategyTier(StrEnum):
    HEADING = "heading"
    HEURISTIC = "heuristic"
    LEGACY = "legacy"


TIER_HEADING = StrategyTier.HEADING
TIER_HEURISTIC = StrategyTier.HEURISTIC
TIER_LEGACY = StrategyTier.LEGACY


@dataclass
class DocProfile:
    """Document-level signals used to choose an adaptive chunking tier."""

    total_chars: int = 0
    total_lines: int = 0
    avg_line_len: float = 0.0
    std_line_len: float = 0.0

    # Markdown structure
    md_heading_counts: dict[int, int] = field(default_factory=dict)
    md_heading_total: int = 0

    # Heuristic indicators
    numbered_section_count: int = 0
    requirement_section_count: int = 0
    all_caps_short_line_count: int = 0
    blank_paragraph_breaks: int = 0
    form_feed_count: int = 0
    visual_sep_count: int = 0
    german_chapter_count: int = 0
    english_chapter_count: int = 0
    chinese_chapter_count: int = 0
    repeated_footer_count: int = 0

    # Content characteristics
    has_tables: bool = False
    has_code: bool = False
    code_ratio: float = 0.0

    # Detected language hints (best-effort)
    detected_langs: list[str] = field(default_factory=list)

    def heading_density(self) -> float:
        if self.total_lines == 0:
            return 0.0
        return self.md_heading_total / self.total_lines

    def dominant_heading_level(self) -> int:
        """Return the heading level (1..6) that should drive section splitting."""
        if self.md_heading_total == 0:
            return 0
        for level in range(1, 7):
            if self.md_heading_counts.get(level, 0) >= 3:
                return level
        for level in range(6, 0, -1):
            if self.md_heading_counts.get(level, 0) > 0:
                return level
        return 0

    def heuristic_marker_total(self) -> int:
        return (
            self.numbered_section_count
            + self.requirement_section_count
            + self.german_chapter_count
            + self.english_chapter_count
            + self.chinese_chapter_count
            + self.all_caps_short_line_count
            + self.visual_sep_count
            + self.form_feed_count
        )


def _match_heading(clean_line: str, counts: dict[int, int]) -> bool:
    m = MARKDOWN_HEADING_PATTERN.match(clean_line)
    if m is None:
        return False
    level = len(m.group(1))
    if level < 1 or level > 6:
        return False
    counts[level] = counts.get(level, 0) + 1
    return True


def profile_document(text: str) -> DocProfile:
    """Run a single pass over *text* and return its :class:`DocProfile`."""
    p = DocProfile()
    if not text:
        return p

    p.total_chars = len(text)
    p.form_feed_count = text.count("\f")

    lines = text.split("\n")
    p.total_lines = len(lines)

    lengths: list[float] = []
    fence = MarkdownFence()
    code_chars = 0

    for line in lines:
        trimmed = line.strip()

        code, delimiter = fence.consume(line)
        if code:
            p.has_code = True
            if not delimiter:
                code_chars += len(line)
            continue

        lengths.append(float(len(line)))
        clean_line = line[:-1] if line.endswith("\r") else line

        if _match_heading(clean_line, p.md_heading_counts):
            p.md_heading_total += 1
            continue
        if NUMBERED_SECTION_PATTERN.match(clean_line):
            p.numbered_section_count += 1
        elif REQUIREMENT_SECTION_PATTERN.match(clean_line):
            p.requirement_section_count += 1
        if GERMAN_CHAPTER_PATTERN.match(clean_line):
            p.german_chapter_count += 1
        if ENGLISH_CHAPTER_PATTERN.match(clean_line):
            p.english_chapter_count += 1
        if CHINESE_CHAPTER_PATTERN.match(clean_line):
            p.chinese_chapter_count += 1
        if ALL_CAPS_HEADING_PATTERN.match(clean_line):
            p.all_caps_short_line_count += 1
        if VISUAL_SEPARATOR_PATTERN.match(clean_line):
            p.visual_sep_count += 1
        if PAGE_FOOTER_PATTERN.match(clean_line):
            p.repeated_footer_count += 1
        if trimmed.startswith("|") and trimmed.endswith("|"):
            p.has_tables = True

    if lengths:
        avg = sum(lengths) / len(lengths)
        p.avg_line_len = avg
        variance = sum((length - avg) ** 2 for length in lengths) / len(lengths)
        p.std_line_len = math.sqrt(variance)

    if p.total_chars > 0:
        p.code_ratio = code_chars / p.total_chars

    p.blank_paragraph_breaks = text.count("\n\n\n") + text.count("\r\n\r\n\r\n")

    sample = text[:4096]
    lang = detect_language(sample)
    if lang == LANG_MIXED:
        p.detected_langs = [LANG_ENGLISH, LANG_GERMAN, LANG_CHINESE]
    else:
        p.detected_langs = [lang]

    return p


def select_strategy(profile: DocProfile | None) -> list[StrategyTier]:
    """Return the ordered tier chain to attempt for *profile*."""
    if profile is None:
        return [TIER_LEGACY]

    chain: list[StrategyTier] = []

    # Tier 1 candidate: Markdown heading-aware
    if (
        profile.md_heading_total >= 3
        and profile.heading_density() > 0.005
        and profile.dominant_heading_level() > 0
    ):
        chain.append(TIER_HEADING)

    # Tier 2 candidate: heuristic boundary detection
    if (
        profile.heuristic_marker_total() >= 3
        and profile.requirement_section_count >= 2
    ) or (
        profile.heuristic_marker_total() >= 5
        or profile.form_feed_count > 0
        or (
            profile.german_chapter_count
            + profile.english_chapter_count
            + profile.chinese_chapter_count
        )
        > 0
    ):
        chain.append(TIER_HEURISTIC)

    # Tier 3 (legacy/recursive) is always appended as final safety net
    chain.append(TIER_LEGACY)
    return chain

