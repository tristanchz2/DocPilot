import logging
from ..schemas.chunking import ChunkItem

logger = logging.getLogger(__name__)


def chunk_markdown_with_chonkie(content: str, chunk_size: int = 512) -> list[ChunkItem]:
    if not content.strip():
        return []

    try:
        from chonkie import MarkdownChef

        chef = MarkdownChef()
        doc = chef.parse(content)
        raw_chunks = doc.chunks if doc and doc.chunks else []
    except Exception as exc:
        logger.warning("MarkdownChef failed, falling back to RecursiveChunker: %s", exc)
        raw_chunks = []

    from chonkie import RecursiveChunker

    chunker = RecursiveChunker(chunk_size=chunk_size)
    if not raw_chunks:
        raw_chunks = chunker(content)

    refined = []
    for c in raw_chunks:
        if len(c.text) > chunk_size:
            sub = chunker(c.text)
            refined.extend(sub)
        else:
            refined.append(c)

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
