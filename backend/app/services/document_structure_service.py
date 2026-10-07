"""Lossless consecutive ranges into canonical Markdown; no generated positions."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class SourceRange:
    start: int
    end: int


def structure_boundaries(markdown):
    # Keep every original character. Fence contents cannot create heading boundaries.
    boundaries = []
    offset = 0
    fence = None
    for line in markdown.splitlines(keepends=True):
        marker = re.match(r'^\s{0,3}(`{3,}|~{3,})', line)
        if marker:
            chars = marker.group(1)
            if fence is None:
                fence = (chars[0], len(chars))
            elif chars[0] == fence[0] and len(chars) >= fence[1] and not line[marker.end():].strip():
                fence = None
        offset += len(line)
        # Lines provide fallbacks for tables/code. Prefer paragraphs/fence ends/headings.
        priority = 2 if not fence and (not line.strip() or marker or re.match(r'^#{1,6}\s', line)) else 1
        boundaries.append((offset, priority))
    return boundaries


def group_markdown(markdown, fits, max_groups):
    if not markdown:
        raise RuntimeError('The normalized document is empty.')
    boundaries = structure_boundaries(markdown)
    ranges = []
    start = 0
    while start < len(markdown):
        # Binary search a Unicode character boundary; never split bytes or drop a suffix.
        lo, hi = start, len(markdown)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if fits(markdown[start:mid]):
                lo = mid
            else:
                hi = mid - 1
        end = lo
        if end == start:
            raise RuntimeError('The question/history leaves no budget for document content.')
        if end < len(markdown):
            choices = [(pos, priority) for pos, priority in boundaries
                       if start < pos <= end and pos-start >= (end-start)//2]
            if choices:
                end = max(choices, key=lambda item: (item[1], item[0]))[0]
        # Always recheck actual serialized prompt; token lengths need not be monotonic.
        if not fits(markdown[start:end]):
            raise RuntimeError('Unable to fit a complete source range safely.')
        ranges.append(SourceRange(start, end))
        if len(ranges) > max_groups:
            raise RuntimeError('The document exceeds the supported group count. Narrow the scope.')
        start = end
    return ranges
