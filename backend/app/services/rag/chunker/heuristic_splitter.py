"""Tier 2: Heuristic boundary-driven chunker for unformatted / semi-structured documents.

Ported from WeKnora's chunker/heuristic_splitter.go.
"""

from __future__ import annotations

from dataclasses import dataclass

from .fenced_code import MarkdownFence
from .patterns import (
    ALL_CAPS_HEADING_PATTERN,
    EXCESSIVE_BLANKS_PATTERN,
    NUMBERED_SECTION_PATTERN,
    PAGE_FOOTER_PATTERN,
    PRIO_ALL_CAPS_HEADING,
    PRIO_BLANK_BLOCK,
    PRIO_CHAPTER_MARKER,
    PRIO_FORM_FEED,
    PRIO_NUMBERED_HEAD,
    PRIO_PAGE_FOOTER,
    PRIO_REQUIREMENT_HEAD,
    PRIO_VISUAL_SEP,
    REQUIREMENT_SECTION_PATTERN,
    VISUAL_SEPARATOR_PATTERN,
    chapter_patterns_for_langs,
)
from .profiler import DocProfile
from .splitter import Chunk, Span, SplitterConfig, protected_spans, split_text


@dataclass(slots=True)
class Boundary:
    start: int
    priority: int = 0


def _drop_bounds_inside_spans(bounds: list[Boundary], spans: list[Span]) -> list[Boundary]:
    if not spans:
        return bounds
    out: list[Boundary] = []
    for b in bounds:
        inside = False
        for s in spans:
            if s.start >= b.start:
                break
            if b.start < s.end:
                inside = True
                break
        if not inside:
            out.append(b)
    return out


def find_heuristic_boundaries(text: str, langs: list[str] | None = None) -> list[Boundary]:
    """Scan *text* and return structural boundary positions sorted by ascending offset."""
    bounds: list[Boundary] = []

    # 1. Form feeds
    idx = text.find("\f")
    while idx != -1:
        bounds.append(Boundary(start=idx, priority=PRIO_FORM_FEED))
        idx = text.find("\f", idx + 1)

    # 2. Per-line structural patterns (skipping fenced code blocks)
    lines = text.split("\n")
    chapter_patterns = chapter_patterns_for_langs(langs)
    pos = 0
    fence = MarkdownFence()
    last_idx = len(lines) - 1

    for i, line in enumerate(lines):
        code, _ = fence.consume(line)
        if not code:
            clean_line = line[:-1] if line.endswith("\r") else line
            added = False
            for pat in chapter_patterns:
                if pat.match(clean_line):
                    bounds.append(Boundary(start=pos, priority=PRIO_CHAPTER_MARKER))
                    added = True
                    break
            if not added and NUMBERED_SECTION_PATTERN.match(clean_line):
                bounds.append(Boundary(start=pos, priority=PRIO_NUMBERED_HEAD))
                added = True
            if not added and REQUIREMENT_SECTION_PATTERN.match(clean_line):
                bounds.append(Boundary(start=pos, priority=PRIO_REQUIREMENT_HEAD))
                added = True
            if not added and ALL_CAPS_HEADING_PATTERN.match(clean_line):
                bounds.append(Boundary(start=pos, priority=PRIO_ALL_CAPS_HEADING))
                added = True
            if not added and VISUAL_SEPARATOR_PATTERN.match(clean_line):
                bounds.append(Boundary(start=pos, priority=PRIO_VISUAL_SEP))
                added = True
            if not added and PAGE_FOOTER_PATTERN.match(clean_line):
                bounds.append(Boundary(start=pos, priority=PRIO_PAGE_FOOTER))

        pos += len(line)
        if i < last_idx:
            pos += 1

    # 3. Excessive blank blocks (\n{3,}): boundary sits right after the blank run
    for m in EXCESSIVE_BLANKS_PATTERN.finditer(text):
        bounds.append(Boundary(start=m.end(), priority=PRIO_BLANK_BLOCK))

    if not bounds:
        return []

    bounds.sort(key=lambda b: (b.start, -b.priority))
    deduped: list[Boundary] = []
    prev = -1
    for b in bounds:
        if b.start != prev:
            deduped.append(b)
            prev = b.start
    return deduped


def apply_overlap_aligned(
    text: str,
    cur_end: int,
    overlap: int,
    bounds: list[Boundary],
    prev_chunk_start: int = 0,
) -> int:
    """Return character offset where the next chunk should start after *cur_end*.

    Snaps to the nearest preceding semantic boundary within ``2 * overlap`` or,
    failing that, to a preceding newline, while strictly advancing past
    ``prev_chunk_start``.
    """
    if overlap <= 0:
        return cur_end

    min_allowed = min(cur_end, max(0, prev_chunk_start + 1))
    target = max(min_allowed, cur_end - overlap)
    window_start = max(min_allowed, cur_end - 2 * overlap)

    best_bound = -1
    for b in bounds:
        if window_start <= b.start < cur_end and b.start > best_bound:
            best_bound = b.start
    if best_bound >= 0:
        return best_bound

    n = len(text)
    for idx in range(min(target, n - 1), window_start, -1):
        if text[idx] == "\n":
            return idx + 1
    return target


def _append_chunk(out: list[Chunk], text: str, start: int, end: int) -> None:
    if end <= start:
        return
    raw = text[start:end]
    if raw.strip() == "":
        return
    out.append(Chunk(content=raw, seq=len(out), start=start, end=end))


def _append_oversize_block(
    out: list[Chunk],
    text: str,
    start: int,
    end: int,
    cfg: SplitterConfig,
) -> None:
    if end <= start:
        return
    subs = split_text(text[start:end], cfg)
    for s in subs:
        out.append(
            Chunk(
                content=s.content,
                context_header=s.context_header,
                seq=len(out),
                start=start + s.start,
                end=start + s.end,
            )
        )


def split_by_heuristics(
    text: str,
    cfg: SplitterConfig,
    _profile: DocProfile | None = None,
) -> list[Chunk]:
    """Tier-2 heuristic boundary-driven splitter."""
    if not text:
        return []
    total_len = len(text)
    if total_len <= cfg.chunk_size:
        return split_text(text, cfg)

    bounds = find_heuristic_boundaries(text, cfg.languages)
    prot = protected_spans(text)
    if prot:
        bounds = _drop_bounds_inside_spans(bounds, prot)
    if not bounds:
        return split_text(text, cfg)

    bounds.append(Boundary(start=total_len))
    if bounds[0].start != 0:
        bounds.insert(0, Boundary(start=0))

    out: list[Chunk] = []
    chunk_start = bounds[0].start
    cur_end = chunk_start
    min_chunk_size = max(50, cfg.chunk_size // 4)

    for b in bounds[1:]:
        next_end = b.start
        block_len = next_end - cur_end

        if block_len > cfg.chunk_size:
            if cur_end - chunk_start > 0:
                _append_chunk(out, text, chunk_start, cur_end)
                chunk_start = cur_end
            _append_oversize_block(out, text, cur_end, next_end, cfg)
            cur_end = next_end
            chunk_start = next_end
            continue

        accumulated = next_end - chunk_start
        if accumulated > cfg.chunk_size and (cur_end - chunk_start) >= min_chunk_size:
            prev_start = chunk_start
            _append_chunk(out, text, chunk_start, cur_end)
            chunk_start = apply_overlap_aligned(
                text,
                cur_end,
                cfg.chunk_overlap,
                bounds,
                prev_chunk_start=prev_start,
            )
        cur_end = next_end

    if cur_end > chunk_start:
        _append_chunk(out, text, chunk_start, cur_end)

    return out

