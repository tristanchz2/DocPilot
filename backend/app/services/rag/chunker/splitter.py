"""Recursive protected-span splitter with semantic overlap and table header tracking.

Ported from WeKnora's chunker/splitter.go.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .header_tracker import HeaderTracker, header_already_present, header_column_mismatch

DEFAULT_CHUNK_SIZE = 512
DEFAULT_CHUNK_OVERLAP = 80
MAX_PROTECTED_SIZE = 7500
ABSOLUTE_MAX_SIZE = 7500
SEMANTIC_OVERLAP_LOOKBEHIND = 4  # char length of longest separator: \r\n\r\n


@dataclass
class Chunk:
    """A piece of split text with character-offset position tracking.

    For ordinary chunks (including Tier-1 heading chunks and Tier-2 heuristic
    chunks), ``content`` equals ``document[start:end]`` so ``end - start == len(content)``.
    For continuation chunks of a split Markdown table, ``content`` begins with
    a synthetic table header+separator prefix of length ``len(content) - (end - start)``
    followed by ``document[start:end]``.
    """

    content: str
    context_header: str = ""
    seq: int = 0
    start: int = 0
    end: int = 0

    def embedding_content(self) -> str:
        """Return text to feed to the embedding model (with ``context_header`` prepended)."""
        body = self.content.strip()
        if not self.context_header:
            return body
        return f"{self.context_header}\n\n{body}"

    @property
    def source_content(self) -> str:
        """Return the source-backed slice without any synthetic prepended table header."""
        span_len = self.end - self.start
        if span_len <= 0:
            return ""
        header_len = len(self.content) - span_len
        if header_len > 0:
            return self.content[header_len:]
        return self.content


@dataclass
class ImageRef:
    original_ref: str
    alt_text: str
    start: int
    end: int


@dataclass
class SplitterConfig:
    chunk_size: int = 0
    chunk_overlap: int = 0
    separators: list[str] = field(default_factory=list)
    strategy: str = ""
    token_limit: int = 0
    languages: list[str] = field(default_factory=list)

    def copy(self) -> SplitterConfig:
        return SplitterConfig(
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
            separators=list(self.separators),
            strategy=self.strategy,
            token_limit=self.token_limit,
            languages=list(self.languages),
        )


def default_config() -> SplitterConfig:
    return SplitterConfig(
        chunk_size=DEFAULT_CHUNK_SIZE,
        chunk_overlap=DEFAULT_CHUNK_OVERLAP,
        separators=["\n\n", "\n", "。"],
    )


# Protected patterns for atomic Markdown constructs that must not be split mid-construct.
PROTECTED_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\$\$.*?\$\$", re.DOTALL),  # LaTeX block math
    re.compile(r"!\[[^\]\r\n]{0,200}\]\([^)\r\n]{1,500}\)"),  # Single-line Markdown image
    re.compile(r"\[[^\]\r\n]{1,200}\]\([^)\r\n]{1,500}\)"),  # Single-line Markdown link
    re.compile(
        r"[ ]*(?:\|[^|\n]*)+\|[\r\n]+\s*(?:\|\s*:?-{3,}:?\s*)+\|[\r\n]+",
        re.MULTILINE,
    ),  # Table header + separator
    re.compile(r"[ ]*(?:\|[^|\n]*)+\|[\r\n]+", re.MULTILINE),  # Table rows
    re.compile(r"```(?:\w+)?[\r\n].*?```", re.DOTALL),  # Fenced code blocks
    re.compile(r"`[^`\r\n]+`"),  # Inline code
)


@dataclass(frozen=True, slots=True)
class Span:
    start: int
    end: int


@dataclass(slots=True)
class _SplitUnit:
    text: str
    start: int
    end: int


def protected_spans(text: str) -> list[Span]:
    """Find all non-overlapping protected character spans in *text*, sorted by start."""
    if not text:
        return []
    matches: list[tuple[int, int]] = []
    for pat in PROTECTED_PATTERNS:
        for m in pat.finditer(text):
            s, e = m.span()
            if e > s:
                matches.append((s, e))
    if not matches:
        return []

    # Sort by start ascending, then end descending (longer span wins on tie).
    matches.sort(key=lambda item: (item[0], -item[1]))

    result: list[Span] = []
    last_end = 0
    for s, e in matches:
        if s >= last_end:
            result.append(Span(s, e))
            last_end = e
    return result


def split_by_separators(text: str, separators: list[str], chunk_size: int) -> list[str]:
    """Split *text* by *separators* in priority order, recursing on oversize pieces."""
    if not text or not separators:
        return [text]
    if 0 < chunk_size and len(text) <= chunk_size:
        return [text]

    for i, sep in enumerate(separators):
        if not sep:
            continue
        parts = text.split(sep)
        if len(parts) <= 1:
            continue

        pieces: list[str] = []
        last_idx = len(parts) - 1
        for j, s in enumerate(parts):
            if s:
                pieces.append(s)
            if j < last_idx:
                pieces.append(sep)
        if len(pieces) <= 1:
            continue

        remaining = separators[i + 1 :]
        out: list[str] = []
        for p in pieces:
            if chunk_size > 0 and len(p) > chunk_size and remaining:
                out.extend(split_by_separators(p, remaining, chunk_size))
            else:
                out.append(p)
        return out

    return [text]


def _build_units_with_protection(
    text: str,
    protected: list[Span],
    separators: list[str],
    chunk_size: int,
) -> list[_SplitUnit]:
    units: list[_SplitUnit] = []
    pos = 0

    for p in protected:
        if p.start > pos:
            pre = text[pos : p.start]
            parts = split_by_separators(pre, separators, chunk_size)
            offset = pos
            for part in parts:
                part_len = len(part)
                units.append(_SplitUnit(text=part, start=offset, end=offset + part_len))
                offset += part_len
            pos = p.start

        prot_text = text[p.start : p.end]
        prot_len = len(prot_text)
        if prot_len > MAX_PROTECTED_SIZE:
            offset = 0
            while offset < prot_len:
                chunk_end = min(offset + MAX_PROTECTED_SIZE, prot_len)
                if chunk_end < prot_len:
                    floor = max(offset, chunk_end - 200)
                    for idx in range(chunk_end - 1, floor, -1):
                        if prot_text[idx] in ("\n", " "):
                            chunk_end = idx + 1
                            break
                chunk_str = prot_text[offset:chunk_end]
                units.append(
                    _SplitUnit(
                        text=chunk_str,
                        start=p.start + offset,
                        end=p.start + chunk_end,
                    )
                )
                offset = chunk_end
        else:
            units.append(_SplitUnit(text=prot_text, start=p.start, end=p.end))
        pos = p.end

    if pos < len(text):
        remaining = text[pos:]
        parts = split_by_separators(remaining, separators, chunk_size)
        offset = pos
        for part in parts:
            part_len = len(part)
            units.append(_SplitUnit(text=part, start=offset, end=offset + part_len))
            offset += part_len

    return units


def _units_text(units: list[_SplitUnit]) -> str:
    return "".join(u.text for u in units)


def _build_chunk(units: list[_SplitUnit], seq: int) -> Chunk:
    return Chunk(
        content=_units_text(units),
        seq=seq,
        start=units[0].start,
        end=units[-1].end,
    )


def _semantic_overlap_window(current: list[_SplitUnit], max_len: int) -> list[_SplitUnit]:
    if max_len <= 0 or not current:
        return []

    remaining = max_len
    reversed_units: list[_SplitUnit] = []
    for u in reversed(current):
        u_len = len(u.text)
        if u_len == 0:
            continue
        # Synthetic zero-width table header units form a hard barrier.
        if u.start == u.end or (u.end - u.start) != u_len:
            break

        if u_len <= remaining:
            reversed_units.append(_SplitUnit(text=u.text, start=u.start, end=u.end))
            remaining -= u_len
            continue

        start = u_len - remaining
        reversed_units.append(
            _SplitUnit(
                text=u.text[start:],
                start=u.start + start,
                end=u.end,
            )
        )
        remaining = 0
        break

    reversed_units.reverse()
    return reversed_units


def find_semantic_overlap_boundary_ending_at_or_after(
    text: str, min_end: int
) -> tuple[int, bool]:
    """Return ``(end_offset, found)`` for the highest-priority earliest semantic boundary."""
    n = len(text)
    if n == 0:
        return 0, False
    if min_end < 0:
        min_end = 0
    if min_end > n:
        return 0, False

    prot = protected_spans(text)

    def inside_protected(pos: int) -> bool:
        for p in prot:
            if pos < p.start:
                return False
            if p.start <= pos < p.end:
                return True
        return False

    def has_meaningful_tail(end: int) -> bool:
        return 0 <= end < n and text[end:].strip() != ""

    best_start = 0
    best_end = 0
    best_prio = 0
    found = False

    def consider(start: int, end: int, priority: int) -> None:
        nonlocal best_start, best_end, best_prio, found
        if (
            start < 0
            or end <= start
            or end < min_end
            or end > n
            or inside_protected(start)
            or not has_meaningful_tail(end)
        ):
            return
        if (
            not found
            or priority < best_prio
            or (priority == best_prio and start < best_start)
        ):
            best_start = start
            best_end = end
            best_prio = priority
            found = True

    paragraph_char = [False] * n
    i = 0
    while i < n:
        if i + 3 < n and text[i : i + 4] == "\r\n\r\n":
            consider(i, i + 4, 1)
            for j in range(i, i + 4):
                paragraph_char[j] = True
            i += 4
            continue
        if i + 1 < n and text[i : i + 2] == "\n\n":
            consider(i, i + 2, 1)
            paragraph_char[i] = True
            paragraph_char[i + 1] = True
            i += 2
            continue
        i += 1

    i = 0
    while i < n:
        if paragraph_char[i]:
            i += 1
            continue
        if i + 1 < n and text[i : i + 2] == "\r\n" and not paragraph_char[i + 1]:
            consider(i, i + 2, 2)
            i += 2
            continue
        if text[i] == "\n":
            consider(i, i + 1, 2)
        i += 1

    for idx, ch in enumerate(text):
        if ch in ("。", "？", "！"):
            consider(idx, idx + 1, 3)
        elif ch in (".", "?", "!") and idx + 1 < n and text[idx + 1] == " ":
            consider(idx, idx + 2, 3)

    if not found:
        return 0, False
    return best_end, True


def find_semantic_overlap_boundary(text: str) -> tuple[int, bool]:
    return find_semantic_overlap_boundary_ending_at_or_after(text, 0)


def _trim_units_prefix(units: list[_SplitUnit], prefix_len: int) -> list[_SplitUnit]:
    if prefix_len <= 0:
        return [_SplitUnit(text=u.text, start=u.start, end=u.end) for u in units]

    remaining = prefix_len
    out: list[_SplitUnit] = []
    for u in units:
        u_len = len(u.text)
        if remaining >= u_len:
            remaining -= u_len
            continue
        if remaining > 0:
            out.append(
                _SplitUnit(
                    text=u.text[remaining:],
                    start=u.start + remaining,
                    end=u.end,
                )
            )
            remaining = 0
        else:
            out.append(_SplitUnit(text=u.text, start=u.start, end=u.end))
    return out


def _compute_overlap(
    current: list[_SplitUnit],
    chunk_overlap: int,
    chunk_size: int,
    next_len: int,
) -> tuple[list[_SplitUnit], int]:
    if chunk_overlap <= 0:
        return [], 0

    max_overlap = min(chunk_overlap, chunk_size - next_len)
    if max_overlap <= 0:
        return [], 0

    # Ensure overlap never keeps the entire previous chunk (so chunk.start strictly advances
    # whenever the previous chunk had >1 source char).
    prev_source_start = current[0].start
    prev_source_end = current[-1].end
    if prev_source_end - prev_source_start > 1:
        max_overlap = min(max_overlap, (prev_source_end - prev_source_start) - 1)
        if max_overlap <= 0:
            return [], 0

    window = _semantic_overlap_window(current, max_overlap + SEMANTIC_OVERLAP_LOOKBEHIND)
    if not window:
        return [], 0

    window_text = _units_text(window)
    original_window_start = max(0, len(window_text) - max_overlap)
    boundary_end, ok = find_semantic_overlap_boundary_ending_at_or_after(
        window_text, original_window_start
    )
    if not ok:
        return [], 0

    overlap = _trim_units_prefix(window, boundary_end)
    overlap_len = sum(len(u.text) for u in overlap)
    if overlap_len <= 0 or overlap_len > max_overlap or _units_text(overlap).strip() == "":
        return [], 0
    return overlap, overlap_len


def _merge_units(units: list[_SplitUnit], chunk_size: int, chunk_overlap: int) -> list[Chunk]:
    if not units:
        return []

    ht = HeaderTracker()
    chunks: list[Chunk] = []
    current: list[_SplitUnit] = []
    cur_len = 0

    for u in units:
        u_len = len(u.text)

        if u_len > ABSOLUTE_MAX_SIZE:
            if current:
                chunks.append(_build_chunk(current, len(chunks)))
                current = []
                cur_len = 0

            ht.update(u.text)

            offset = 0
            while offset < u_len:
                chunk_end = min(offset + ABSOLUTE_MAX_SIZE, u_len)
                if chunk_end < u_len:
                    floor = max(offset, chunk_end - 200)
                    for idx in range(chunk_end - 1, floor, -1):
                        if u.text[idx] in ("\n", " "):
                            chunk_end = idx + 1
                            break
                chunks.append(
                    Chunk(
                        content=u.text[offset:chunk_end],
                        seq=len(chunks),
                        start=u.start + offset,
                        end=u.start + chunk_end,
                    )
                )
                offset = chunk_end
            continue

        ht.update(u.text)
        if ht.header_ended_this_unit and current:
            chunks.append(_build_chunk(current, len(chunks)))
            current = []
            cur_len = 0

        headers = ht.get_headers()
        headers_len = len(headers)
        if headers_len > chunk_size:
            headers = ""
            headers_len = 0

        if cur_len + u_len + headers_len > chunk_size and current:
            chunks.append(_build_chunk(current, len(chunks)))
            current, cur_len = _compute_overlap(current, chunk_overlap, chunk_size, u_len)

            if headers and headers_len + u_len <= chunk_size:
                while current and cur_len + u_len + headers_len > chunk_size:
                    cur_len -= len(current[0].text)
                    current.pop(0)

                overlap_text = _units_text(current)
                if not header_already_present(headers, overlap_text, u.text) and not header_column_mismatch(
                    headers, u.text
                ):
                    start_pos = current[0].start if current else u.start
                    h_unit = _SplitUnit(text=headers, start=start_pos, end=start_pos)
                    current.insert(0, h_unit)
                    cur_len += headers_len

        if cur_len + u_len > ABSOLUTE_MAX_SIZE and current:
            chunks.append(_build_chunk(current, len(chunks)))
            current = []
            cur_len = 0

        current.append(u)
        cur_len += u_len

    if current:
        chunks.append(_build_chunk(current, len(chunks)))

    return chunks


def split_text(text: str, cfg: SplitterConfig) -> list[Chunk]:
    """Split *text* into chunks with semantic overlap, respecting protected patterns."""
    if not text:
        return []

    chunk_size = cfg.chunk_size if cfg.chunk_size > 0 else DEFAULT_CHUNK_SIZE
    chunk_overlap = max(0, cfg.chunk_overlap)
    separators = cfg.separators

    protected = protected_spans(text)
    units = _build_units_with_protection(text, protected, separators, chunk_size)
    return _merge_units(units, chunk_size, chunk_overlap)


@dataclass
class ChildChunk:
    chunk: Chunk
    parent_index: int = -1


@dataclass
class ParentChildResult:
    parents: list[Chunk] = field(default_factory=list)
    children: list[ChildChunk] = field(default_factory=list)


def map_children_to_source(parent: Chunk, children: list[Chunk]) -> list[Chunk]:
    """Translate offsets in ``parent.content`` back to document offsets."""
    offset = parent.end - len(parent.content)
    out: list[Chunk] = []
    for child in children:
        mapped_start = max(parent.start, offset + child.start)
        mapped_end = child.end + offset
        if mapped_end <= mapped_start:
            continue
        out.append(
            Chunk(
                content=child.content,
                context_header=child.context_header,
                seq=child.seq,
                start=mapped_start,
                end=mapped_end,
            )
        )
    return out


def split_text_parent_child(
    text: str,
    parent_cfg: SplitterConfig,
    child_cfg: SplitterConfig,
) -> ParentChildResult:
    """Two-level legacy parent-child chunking."""
    parents = split_text(text, parent_cfg)
    if not parents:
        return ParentChildResult()

    new_parents: list[Chunk] = []
    children: list[ChildChunk] = []
    child_seq = 0

    for parent in parents:
        subs = map_children_to_source(parent, split_text(parent.content, child_cfg))
        parent_index = -1
        if len(subs) > 1 or (len(subs) == 1 and subs[0].content != parent.content):
            parent_index = len(new_parents)
            new_parents.append(parent)

        for sub in subs:
            sub.seq = child_seq
            children.append(ChildChunk(chunk=sub, parent_index=parent_index))
            child_seq += 1

    return ParentChildResult(parents=new_parents, children=children)


# Linked Markdown image wrapper: [![alt](img_url)](outer_link_url) -> ![alt](img_url)
_LINKED_IMAGE_PATTERN = re.compile(
    r"\[(!\[[^\]]*\]\((?:[^()\s]*(?:\([^)]*\)[^()\s]*)*)\))\]\((?:[^()\s]*(?:\([^)]*\)[^()\s]*)*)\)"
)
_IMAGE_REF_PATTERN = re.compile(
    r"!\[([^\]]*)\]\(([^()\s]*(?:\([^)]*\)[^()\s]*)*)\)"
)


def unwrap_linked_images(text: str) -> str:
    """Unwrap Markdown linked images ``[![alt](img)](href)`` to ``![alt](img)``.

    Pure-Python replacement for WeKnora's ``docparser.UnwrapLinkedImages``.
    """
    if "[![" not in text:
        return text
    return _LINKED_IMAGE_PATTERN.sub(r"\1", text)


def extract_image_refs(text: str) -> list[ImageRef]:
    """Extract Markdown image references from *text*."""
    unwrapped = unwrap_linked_images(text)
    refs: list[ImageRef] = []
    for m in _IMAGE_REF_PATTERN.finditer(unwrapped):
        refs.append(
            ImageRef(
                original_ref=m.group(2),
                alt_text=m.group(1),
                start=m.start(),
                end=m.end(),
            )
        )
    return refs


def restore_text_from_chunks(
    chunks: list[Chunk],
    *,
    preserve_gaps_newline: bool = False,
) -> str:
    """Reconstruct source text from chunks using ``start``/``end`` offsets.

    Strips synthetic prepended table headers (length ``len(content) - (end - start)``)
    and skips overlapping prefixes (``last_end - start``).
    """
    if not chunks:
        return ""

    sorted_chunks = sorted(chunks, key=lambda c: (c.end, c.start))
    parts: list[str] = []
    last_end = 0

    for c in sorted_chunks:
        if c.end <= last_end:
            continue

        span_len = c.end - c.start
        header_len = max(0, len(c.content) - span_len)
        original_portion = c.content[header_len:]

        if preserve_gaps_newline and last_end > 0 and c.start > last_end and parts:
            if not parts[-1].endswith("\n") and not original_portion.startswith("\n"):
                parts.append("\n")

        new_start = max(0, last_end - c.start)
        if new_start < len(original_portion):
            parts.append(original_portion[new_start:])

        last_end = c.end

    return "".join(parts)

