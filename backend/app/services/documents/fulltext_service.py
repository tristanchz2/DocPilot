"""Versioned normalized text. Coordinates are Python character offsets in Markdown,
not PDF page positions or proof that any generated claim is supported.
"""
import hashlib
import uuid

from psycopg.types.json import Jsonb

from ...database import connect


def content_hash(markdown: str) -> str:
    return hashlib.sha256(markdown.encode('utf-8')).hexdigest()


def save_fulltext(document_id: int, result) -> str:
    version = uuid.uuid4().hex
    with connect() as connection:
        connection.execute(
            """INSERT INTO document_fulltexts
               (document_id, version, markdown, sha256, completeness, tool, notes)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (document_id) DO UPDATE SET
                 version = EXCLUDED.version, markdown = EXCLUDED.markdown,
                 sha256 = EXCLUDED.sha256, completeness = EXCLUDED.completeness,
                 tool = EXCLUDED.tool, notes = EXCLUDED.notes,
                 source_ranges = '[]'::jsonb, created_at = CURRENT_TIMESTAMP""",
            (document_id, version, result.markdown, content_hash(result.markdown),
             result.completeness, result.tool, Jsonb(result.notes)),
        )
    return version


def locate_chunks(markdown: str, chunks) -> list[dict]:
    ranges = []
    cursor = 0
    for index, chunk in enumerate(chunks):
        # Never persist a guessed offset from a splitter or a model.
        start = markdown.find(chunk.text, cursor)
        if not chunk.text or start < 0:
            raise RuntimeError('A chunk cannot be located exactly in normalized Markdown.')
        end = start + len(chunk.text)
        ranges.append({'chunk_index': index, 'start': start, 'end': end})
        cursor = end
    return ranges


def save_ranges(document_id: int, version: str, ranges: list[dict]) -> None:
    with connect() as connection:
        row = connection.execute(
            """UPDATE document_fulltexts SET source_ranges = %s
               WHERE document_id = %s AND version = %s RETURNING document_id""",
            (Jsonb(ranges), document_id, version),
        ).fetchone()
        if not row:
            raise RuntimeError('The normalized document version changed during processing.')


def get_fulltext(document_id: int, project_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """SELECT f.*, d.filename, d.status, d.processing_stage, d.total_chunks
               FROM document_fulltexts f
               JOIN project_documents d ON d.id = f.document_id
               JOIN projects p ON p.id = d.project_id
               WHERE d.id = %s AND d.project_id = %s AND p.user_id = %s""",
            (document_id, project_id, user_id),
        ).fetchone()


def validate_fulltext(record: dict, chunks: list[dict]) -> None:
    if record['status'] != 'ready' or record['processing_stage'] != 'completed':
        raise RuntimeError('The selected file is not ready.')
    if record['completeness'] != 'complete':
        raise RuntimeError('Conversion completeness is partial or unknown; a complete-file answer is unavailable.')
    markdown = record['markdown']
    if not markdown.strip() or content_hash(markdown) != record['sha256']:
        raise RuntimeError('Normalized Markdown is empty or its hash does not match.')
    ranges = record['source_ranges']
    if len(ranges) != len(chunks) or len(chunks) != record['total_chunks'] or not chunks:
        raise RuntimeError('Normalized source ranges do not match the stored chunks.')
    previous_end = 0
    for index, (span, chunk) in enumerate(zip(ranges, chunks)):
        start, end = span.get('start'), span.get('end')
        if (type(start) is not int or type(end) is not int
                or not previous_end <= start < end <= len(markdown)
                or span.get('chunk_index') != index or chunk['chunk_index'] != index
                or chunk['document_id'] != record['document_id']
                or markdown[start:end] != chunk['content']):
            raise RuntimeError('A stored source range is invalid for this document version.')
        previous_end = end
