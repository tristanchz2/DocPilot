"""Embedding provenance and atomic replacement without changing source chunks."""
import json
from psycopg.types.json import Jsonb
from ..core.embedding_identity import valid_vector
from ..core.embedding_input import embedding_input_hash, INPUT_STRATEGY
from .common import lock_project, vector_literal


def document_embedding_inventory(document_id: int, user_id: int, *, connection_factory) -> list[dict]:
    """Group index provenance and check it still describes the saved input text."""
    with connection_factory() as connection:
        chunks = connection.execute(
            """SELECT c.content, c.summary, c.context_header, c.embedding_profile,
                      c.embedding_status, c.embedding_input_hash, (c.embedding IS NOT NULL) AS has_vector
               FROM document_chunks c JOIN project_documents d ON d.id = c.document_id
               JOIN projects p ON p.id = d.project_id
               WHERE d.id = %s AND p.user_id = %s AND d.deleted_at IS NULL""",
            (document_id, user_id),
        ).fetchall()
    groups = {}
    for chunk in chunks:
        profile = chunk['embedding_profile']
        matches = chunk['embedding_input_hash'] == embedding_input_hash(chunk)
        key = (json.dumps(profile, sort_keys=True), chunk['embedding_status'], chunk['has_vector'], matches)
        item = groups.setdefault(key, dict(profile=profile, status=chunk['embedding_status'],
                                          has_vector=chunk['has_vector'], input_matches=matches, chunks=0))
        item['chunks'] += 1
    return list(groups.values())


def replace_chunk_embeddings(document_id, project_id, user_id, version, chunks, vectors, profile, *, connection_factory):
    """Commit one complete generation, preserving IDs, raw text, summaries and offsets."""
    if (not vectors or len(chunks) != len(vectors) or profile.get('input_strategy') != INPUT_STRATEGY
            or any(not valid_vector(v) or len(v) != profile.get('dimension') for v in vectors)):
        raise ValueError('A complete, dimension-consistent embedding generation is required.')
    with connection_factory() as connection:
        lock_project(connection, project_id)
        document = connection.execute(
            """SELECT d.updated_at, d.status, d.processing_stage FROM project_documents d
               JOIN projects p ON p.id = d.project_id
               WHERE d.id = %s AND d.project_id = %s AND p.user_id = %s
                 AND d.deleted_at IS NULL FOR UPDATE OF d""",
            (document_id, project_id, user_id),
        ).fetchone()
        if (not document or document['updated_at'] != version or document['status'] != 'ready'
                or document['processing_stage'] != 'completed'):
            raise RuntimeError('Document changed during reindexing; retry with the current document.')
        current = connection.execute(
            """SELECT id, content, summary, context_header FROM document_chunks
               WHERE document_id = %s ORDER BY chunk_index, id FOR UPDATE""", (document_id,),
        ).fetchall()
        def snapshot(rows):
            return [(c['id'], c['content'], c.get('summary'), c.get('context_header') or '') for c in rows]
        if snapshot(current) != snapshot(chunks):
            raise RuntimeError('Chunk text or context changed during reindexing; retry.')
        for chunk, vector in zip(chunks, vectors):
            connection.execute(
                """UPDATE document_chunks SET embedding = %s, embedding_profile = %s,
                       embedding_status = 'ready', embedding_input_hash = %s
                   WHERE id = %s AND document_id = %s""",
                (vector_literal(vector), Jsonb(profile), embedding_input_hash(chunk), chunk['id'], document_id),
            )
        connection.execute('UPDATE project_documents SET updated_at = CURRENT_TIMESTAMP WHERE id = %s', (document_id,))
