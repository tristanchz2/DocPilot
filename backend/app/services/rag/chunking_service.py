import logging
from ...schemas.chunking import ChunkItem

logger = logging.getLogger(__name__)


def chunk_markdown_with_chonkie(content: str, chunk_size: int = 512) -> list[ChunkItem]:
    if not content.strip():
        return []

    try:
        from chonkie import RecursiveChunker, RecursiveLevel, RecursiveRules

        levels = [
            RecursiveLevel(
                delimiters=["\n# ", "\n## ", "\n### ", "\n#### ", "\n##### ", "\n###### "],
                include_delim="next",
            ),
            RecursiveLevel(delimiters=["\n\n", "\r\n\r\n"], include_delim="prev"),
            RecursiveLevel(delimiters=["\n", "\r\n"], include_delim="prev"),
            RecursiveLevel(delimiters=[". ", "! ", "? "], include_delim="prev"),
            RecursiveLevel(whitespace=True),
        ]
        try:
            chunker = RecursiveChunker(tokenizer="gpt2", chunk_size=chunk_size, rules=RecursiveRules(levels=levels))
        except Exception:
            chunker = RecursiveChunker(tokenizer="word", chunk_size=chunk_size, rules=RecursiveRules(levels=levels))
        refined = chunker(content)
    except Exception as exc:
        logger.warning("RecursiveChunker with markdown rules failed, falling back to basic chunker: %s", exc)
        from chonkie import RecursiveChunker

        chunker = RecursiveChunker(chunk_size=chunk_size)
        refined = chunker(content)

    items: list[ChunkItem] = []
    current_char_offset = 0
    for idx, c in enumerate(refined):
        t = c.text
        start_idx = getattr(c, "start_index", None)
        if start_idx is None:
            start_idx = current_char_offset
        end_idx = getattr(c, "end_index", None)
        if end_idx is None:
            end_idx = start_idx + len(t)
        current_char_offset = max(current_char_offset, end_idx)

        token_cnt = getattr(c, "token_count", None)
        if token_cnt is None:
            token_cnt = max(1, len(t.split()))

        items.append(
            ChunkItem(
                index=idx,
                text=t,
                token_count=int(token_cnt),
                start_index=int(start_idx),
                end_index=int(end_idx),
            )
        )
    return items
