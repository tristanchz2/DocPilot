"""Post-split output validator for tier fallback decisions.

Ported from WeKnora's chunker/validator.go.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .splitter import Chunk


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    reason: str = ""


def validate_chunks(chunks: list[Chunk], total_chars: int, chunk_size: int) -> ValidationResult:
    """Check whether *chunks* form a usable result for *total_chars* and *chunk_size*."""
    if not chunks:
        return ValidationResult(ok=False, reason="no chunks produced")

    if len(chunks) == 1 and total_chars > 2 * chunk_size:
        return ValidationResult(ok=False, reason="single chunk for large document")

    max_len = 0
    for c in chunks:
        length = len(c.content)
        if length > max_len:
            max_len = length

    tiny_count = 0
    last_idx = len(chunks) - 1
    for i, c in enumerate(chunks):
        if i == last_idx:
            continue
        if len(c.content) < 50:
            tiny_count += 1
    if tiny_count > len(chunks) // 4 and tiny_count > 2:
        return ValidationResult(ok=False, reason="too many tiny chunks")

    if max_len < chunk_size // 4 and total_chars > chunk_size:
        return ValidationResult(ok=False, reason="all chunks far below target size")

    if chunk_size > 0 and max_len > 2 * chunk_size:
        return ValidationResult(ok=False, reason="chunk exceeds 2x target size")

    return ValidationResult(ok=True)

