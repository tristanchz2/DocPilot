"""Tier 1: Markdown heading-aware document chunker with section breadcrumbs.

Ported from WeKnora's chunker/heading_splitter.go.
"""

from __future__ import annotations

from dataclasses import dataclass

from .fenced_code import MarkdownFence
from .heading_hierarchy import HeadingHierarchy
from .patterns import MARKDOWN_HEADING_PATTERN
from .profiler import DocProfile, profile_document
from .splitter import Chunk, SplitterConfig, split_text


@dataclass(slots=True)
class HeadingBoundary:
    start: int
    line: str = ""


@dataclass(slots=True)
class SectionBreadcrumb:
    start: int
    breadcrumb: str


def common_heading_prefix(a: str, b: str) -> str:
    """Return the longest line-aligned prefix shared by two breadcrumb strings."""
    if a == b:
        return a
    if not a or not b:
        return ""
    lines_a = a.split("\n")
    lines_b = b.split("\n")
    common: list[str] = []
    for la, lb in zip(lines_a, lines_b):
        if la != lb:
            break
        common.append(la)
    return "\n".join(common)


def coalesce_tiny_chunks(chunks: list[Chunk], chunk_size: int) -> list[Chunk]:
    """Merge adjacent small chunks that share a common heading ancestor."""
    if len(chunks) <= 1 or chunk_size <= 0:
        return chunks

    target = max(200, chunk_size // 2)
    out: list[Chunk] = []

    first = chunks[0]
    cur = Chunk(
        content=first.content,
        context_header=first.context_header,
        seq=first.seq,
        start=first.start,
        end=first.end,
    )
    cur_len = len(cur.content)

    for nxt in chunks[1:]:
        nxt_len = len(nxt.content)
        shared_header = common_heading_prefix(cur.context_header, nxt.context_header)
        if (
            shared_header != ""
            and cur.end == nxt.start
            and cur_len < target
            and cur_len + nxt_len <= chunk_size
        ):
            cur.content += nxt.content
            cur.context_header = shared_header
            cur.end = nxt.end
            cur_len += nxt_len
            continue

        out.append(cur)
        cur = Chunk(
            content=nxt.content,
            context_header=nxt.context_header,
            seq=nxt.seq,
            start=nxt.start,
            end=nxt.end,
        )
        cur_len = nxt_len

    out.append(cur)
    for idx, c in enumerate(out):
        c.seq = idx
    return out


def find_heading_boundaries(text: str, primary_level: int) -> list[HeadingBoundary]:
    """Return boundary at offset 0 plus one per heading of ``level <= primary_level``."""
    bounds = [HeadingBoundary(start=0)]
    if not text:
        return bounds

    pos = 0
    fence = MarkdownFence()
    lines = text.split("\n")
    last_idx = len(lines) - 1

    for i, line in enumerate(lines):
        code, _ = fence.consume(line)
        if not code:
            clean_line = line[:-1] if line.endswith("\r") else line
            m = MARKDOWN_HEADING_PATTERN.match(clean_line)
            if m is not None:
                level = len(m.group(1))
                if 1 <= level <= primary_level:
                    if pos > 0:
                        bounds.append(HeadingBoundary(start=pos, line=clean_line))
                    else:
                        bounds[0].line = clean_line
        pos += len(line)
        if i < last_idx:
            pos += 1  # account for '\n'

    return bounds


def observe_sub_headings(section_text: str, primary_level: int, hierarchy: HeadingHierarchy) -> None:
    """Advance *hierarchy* over headings deeper than *primary_level* inside *section_text*."""
    if not section_text:
        return
    fence = MarkdownFence()
    for line in section_text.split("\n"):
        code, _ = fence.consume(line)
        if code:
            continue
        clean_line = line[:-1] if line.endswith("\r") else line
        m = MARKDOWN_HEADING_PATTERN.match(clean_line)
        if m is not None and len(m.group(1)) > primary_level:
            hierarchy.observe(clean_line)


def section_breadcrumbs(
    section_text: str,
    primary_level: int,
    seed: HeadingHierarchy,
) -> list[SectionBreadcrumb]:
    """Record intra-section breadcrumb changes for sub-headings deeper than *primary_level*."""
    h = seed.copy()
    result = [SectionBreadcrumb(start=0, breadcrumb=h.breadcrumb_with_hashes())]
    pos = 0
    fence = MarkdownFence()
    lines = section_text.split("\n")
    last_idx = len(lines) - 1

    for i, line in enumerate(lines):
        code, _ = fence.consume(line)
        if not code:
            clean_line = line[:-1] if line.endswith("\r") else line
            m = MARKDOWN_HEADING_PATTERN.match(clean_line)
            if m is not None and len(m.group(1)) > primary_level:
                h.observe(clean_line)
                result.append(
                    SectionBreadcrumb(start=pos, breadcrumb=h.breadcrumb_with_hashes())
                )
        pos += len(line)
        if i < last_idx:
            pos += 1

    return result


def breadcrumb_at_offset(
    breadcrumbs: list[SectionBreadcrumb],
    offset: int,
    fallback: str,
) -> str:
    bc = fallback
    for entry in breadcrumbs:
        if entry.start > offset:
            break
        bc = entry.breadcrumb
    return bc


def split_by_headings(
    text: str,
    cfg: SplitterConfig,
    profile: DocProfile | None = None,
) -> list[Chunk]:
    """Tier-1 Markdown heading-aware splitter."""
    if not text:
        return []
    if profile is None:
        profile = profile_document(text)

    primary_level = profile.dominant_heading_level()
    if primary_level == 0:
        return split_text(text, cfg)

    bounds = find_heading_boundaries(text, primary_level)
    if len(bounds) <= 1:
        return split_text(text, cfg)

    hierarchy = HeadingHierarchy()
    out: list[Chunk] = []
    seq = 0
    total_len = len(text)

    for i, b in enumerate(bounds):
        end_pos = bounds[i + 1].start if i + 1 < len(bounds) else total_len
        if b.line:
            hierarchy.observe(b.line)

        breadcrumb = hierarchy.breadcrumb_with_hashes()
        section_start = hierarchy.copy()
        section_content = text[b.start : end_pos]
        observe_sub_headings(section_content, primary_level, hierarchy)

        sec_len = len(section_content)
        if sec_len == 0:
            continue

        bc_len = len(breadcrumb)
        if bc_len + 2 + sec_len <= cfg.chunk_size:
            out.append(
                Chunk(
                    content=section_content,
                    context_header=breadcrumb,
                    seq=seq,
                    start=b.start,
                    end=end_pos,
                )
            )
            seq += 1
            continue

        sub_breadcrumbs = section_breadcrumbs(section_content, primary_level, section_start)
        sub_chunks = split_text(section_content, cfg)
        for sub in sub_chunks:
            out.append(
                Chunk(
                    content=sub.content,
                    context_header=breadcrumb_at_offset(sub_breadcrumbs, sub.start, breadcrumb),
                    seq=seq,
                    start=b.start + sub.start,
                    end=b.start + sub.end,
                )
            )
            seq += 1

    return coalesce_tiny_chunks(out, cfg.chunk_size)

