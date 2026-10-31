"""Adaptive Markdown chunking service with semantic overlap and structure awareness.

Replaces the external Chonkie dependency with a pure-Python 3-tier adaptive
chunker ported from WeKnora (Tier 1 heading-aware with breadcrumbs, Tier 2
multilingual heuristic boundaries, Tier 3 protected-span recursive splitter
with semantic overlap and table header tracking).
"""

from __future__ import annotations

from ...schemas.chunking import ChunkItem
from .chunker import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    LANG_CHINESE,
    LANG_ENGLISH,
    LANG_GERMAN,
    LANG_MIXED,
    STRATEGY_AUTO,
    SplitterConfig,
    approx_token_count,
    chars_for_token_limit,
    detect_language,
    split,
)

DEFAULT_MULTILINGUAL_SEPARATORS: tuple[str, ...] = (
    "\n\n",
    "\r\n\r\n",
    "\n",
    "\r\n",
    "。",
    "！",
    "？",
    "；",
    ". ",
    "! ",
    "? ",
    "; ",
    " ",
)


def chunk_markdown(
    content: str,
    chunk_size: int = 512,
    *,
    chunk_overlap: int | None = None,
    strategy: str = STRATEGY_AUTO,
    size_unit: str = "tokens",
) -> list[ChunkItem]:
    """Split Markdown *content* into semantically coherent :class:`ChunkItem` pieces.

    Parameters
    ----------
    content:
        Raw or normalized Markdown text. Line endings are NOT mutated in place
        so returned ``start_index`` / ``end_index`` match Python character
        slices of *content* (required by ``fulltext_service``).
    chunk_size:
        Target chunk size budget (default ``512`` tokens when ``size_unit='tokens'``).
    chunk_overlap:
        Optional overlap budget in the same unit as ``chunk_size``. ``None``
        enables semantic overlap at ~15.6% of ``chunk_size`` (matching WeKnora's
        80/512 ratio); ``0`` explicitly disables overlap.
    strategy:
        ``'auto'`` (default), ``'heading'``, ``'heuristic'``, ``'recursive'``,
        or ``'legacy'``.
    size_unit:
        ``'tokens'`` (default, compatible with existing API callers) or ``'chars'``.
    """
    if not content or not content.strip():
        return []

    sample = content[:4096]
    lang = detect_language(sample)
    langs = [LANG_ENGLISH, LANG_GERMAN, LANG_CHINESE] if lang == LANG_MIXED else [lang]

    if size_unit == "chars":
        char_budget = max(20, int(chunk_size))
    else:
        char_budget = max(20, chars_for_token_limit(int(chunk_size), lang))

    if chunk_overlap is None:
        char_overlap = round(char_budget * DEFAULT_CHUNK_OVERLAP / DEFAULT_CHUNK_SIZE)
        if lang != LANG_CHINESE:
            # Ensure small Latin-script chunks still have room to retain a whole sentence.
            char_overlap = max(char_overlap, min(char_budget // 3, 96))
    elif chunk_overlap <= 0:
        char_overlap = 0
    elif size_unit == "chars":
        char_overlap = int(chunk_overlap)
    else:
        char_overlap = max(1, chars_for_token_limit(int(chunk_overlap), lang))

    char_overlap = min(char_overlap, char_budget // 2)

    cfg = SplitterConfig(
        chunk_size=char_budget,
        chunk_overlap=char_overlap,
        separators=list(DEFAULT_MULTILINGUAL_SEPARATORS),
        strategy=strategy or STRATEGY_AUTO,
        languages=langs,
    )

    raw_chunks = split(content, cfg)

    result: list[ChunkItem] = []
    for c in raw_chunks:
        if not c.content or not c.content.strip():
            continue
        tok_count = max(1, approx_token_count(c.content, lang))
        result.append(
            ChunkItem(
                index=len(result),
                text=c.content,
                token_count=tok_count,
                start_index=c.start,
                end_index=c.end,
                context_header=c.context_header,
            )
        )

    if not result:
        tok_count = max(1, approx_token_count(content, lang))
        return [
            ChunkItem(
                index=0,
                text=content,
                token_count=tok_count,
                start_index=0,
                end_index=len(content),
                context_header="",
            )
        ]

    return result


def chunk_markdown_with_chonkie(
    content: str,
    chunk_size: int = 512,
    *,
    chunk_overlap: int | None = None,
    strategy: str = STRATEGY_AUTO,
) -> list[ChunkItem]:
    """Backward-compatible entry point delegating to :func:`chunk_markdown`."""
    return chunk_markdown(
        content,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        strategy=strategy,
    )
