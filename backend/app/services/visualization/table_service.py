import re

from ...database import get_document_chunks, list_project_documents
from ..rag.chunker import Chunk, restore_text_from_chunks

MAX_TABLE_ROWS = 400
NUMERIC_SHARE = 0.6
SEPARATOR = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")
CAPTION = re.compile(r"^(?:table|tab\.)\s*\d+[.:]?\s*(.*)$", re.I)
NUMBER = re.compile(r"^\(?[-+−]?\d[\d,]*(?:\.\d+)?\)?$")
SUFFIXES = {"k": 1_000, "m": 1_000_000, "mn": 1_000_000, "million": 1_000_000, "b": 1_000_000_000, "bn": 1_000_000_000, "billion": 1_000_000_000}
BLANKS = {"", "-", "—", "–", "n/a", "na", "none", "null"}


def split_row(line: str) -> list[str]:
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|"):
        body = body[:-1]
    return [cell.strip() for cell in body.split("|")]


def parse_number(cell: str) -> float | None:
    text = cell.strip().lower()
    if text in BLANKS:
        return None
    text = re.sub(r"[$€£¥]|\s", "", text)
    percent = text.endswith("%")
    if percent:
        text = text[:-1]
    multiplier = 1.0
    for suffix, factor in sorted(SUFFIXES.items(), key=lambda item: -len(item[0])):
        if text.endswith(suffix) and len(text) > len(suffix):
            multiplier = factor
            text = text[: -len(suffix)]
            break
    if not NUMBER.match(text):
        return None
    negative = text.startswith("(") and text.endswith(")") or text.startswith("-") or text.startswith("−")
    digits = text.strip("()").lstrip("-+−").replace(",", "")
    try:
        value = float(digits) * multiplier
    except ValueError:
        return None
    return -value if negative else value


def extract_tables(markdown: str) -> list[dict]:
    lines = markdown.splitlines()
    tables: list[dict] = []
    heading = ""
    index = 0
    while index < len(lines):
        line = lines[index]
        match = HEADING.match(line)
        if match:
            heading = match.group(1).strip()
            caption = CAPTION.match(heading)
            if caption and caption.group(1).strip():
                heading = caption.group(1).strip()
        if "|" in line and index + 1 < len(lines) and SEPARATOR.match(lines[index + 1]) and "|" in lines[index + 1]:
            header = split_row(line)
            rows = []
            cursor = index + 2
            while cursor < len(lines):
                if not lines[cursor].strip():
                    if cursor + 1 < len(lines) and "|" in lines[cursor + 1] and lines[cursor + 1].strip():
                        cursor += 1
                        continue
                    break
                if "|" not in lines[cursor]:
                    break
                cells = split_row(lines[cursor])
                cells = (cells + [""] * len(header))[: len(header)]
                rows.append(cells)
                cursor += 1
            title = heading
            for back in range(index - 1, max(-1, index - 4), -1):
                caption = CAPTION.match(lines[back].strip())
                if caption:
                    title = caption.group(1).strip() or title
                    break
            if len(header) >= 2 and rows:
                tables.append({"title": title, "header": header, "rows": rows[:MAX_TABLE_ROWS], "line": index})
            index = cursor
            continue
        index += 1
    return tables


def numeric_columns(table: dict) -> dict[str, list[float | None]]:
    columns: dict[str, list[float | None]] = {}
    rows = table["rows"]
    if not rows:
        return columns
    for position, name in enumerate(table["header"]):
        values = [parse_number(row[position]) for row in rows]
        if sum(value is not None for value in values) >= max(1, NUMERIC_SHARE * len(rows)):
            columns[name] = values
    return columns


def _reconstruct_document_markdown(chunks: list[dict]) -> str:
    """Reconstruct lossless Markdown from chunks, stripping overlap & repeated table headers."""
    if not chunks:
        return ""
    if all(
        type(c.get("start_index")) is int and type(c.get("end_index")) is int
        for c in chunks
    ):
        chunk_objs = [
            Chunk(
                content=c.get("content", ""),
                context_header=c.get("context_header") or "",
                seq=c.get("chunk_index", idx),
                start=c["start_index"],
                end=c["end_index"],
            )
            for idx, c in enumerate(chunks)
        ]
        return restore_text_from_chunks(chunk_objs, preserve_gaps_newline=True)
    return "\n".join(chunk["content"] for chunk in chunks)


def document_tables(document: dict, user_id: int) -> list[dict]:
    chunks = get_document_chunks(document["id"], user_id)
    text = _reconstruct_document_markdown(chunks)
    tables = []
    for position, table in enumerate(extract_tables(text)):
        header_line = "|".join(table["header"])
        chunk_index = next((chunk["chunk_index"] for chunk in chunks if header_line in chunk["content"].replace(" ", "") or table["header"][0] in chunk["content"]), 0)
        tables.append(
            {
                **table,
                "index": position,
                "document_id": document["id"],
                "filename": document["filename"],
                "chunk_index": chunk_index,
                "numeric": list(numeric_columns(table)),
            }
        )
    return tables


def project_tables(project_id: int, user_id: int) -> list[dict]:
    tables = []
    for document in list_project_documents(project_id, user_id):
        if document["status"] != "ready":
            continue
        tables.extend(document_tables(document, user_id))
    return tables
