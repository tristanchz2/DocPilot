"""Original chunk content and embedding writes; no HTTP or model calls."""
from psycopg.types.json import Jsonb
from ..core.embedding_identity import valid_vector
from ..core.embedding_input import embedding_input_hash, INPUT_STRATEGY


def save_document_chunks(document_id: int, project_id: int, chunks: list[dict], *, connection_factory) -> list[int]:
    if not chunks:
        return []
    dimensions = {len(c['embedding']) for c in chunks if valid_vector(c.get('embedding'))}
    if len(dimensions) > 1:
        raise ValueError('Embedding dimensions changed within the upload batch.')
    chunk_ids = []
    with connection_factory() as connection:
        for chunk in chunks:
            chunk_index = chunk.get("chunk_index", 0)
            content = chunk.get("content", "")
            token_count = chunk.get("token_count", 0)
            start_index = chunk.get("start_index")
            end_index = chunk.get("end_index")
            context_header = chunk.get("context_header") or ""
            embedding = chunk.get("embedding")
            summary = chunk.get("summary")
            profile = chunk.get('embedding_profile')
            if valid_vector(embedding) and profile and (
                profile.get('dimension') != len(embedding) or profile.get('input_strategy') != INPUT_STRATEGY
            ):
                raise ValueError('Embedding profile does not match the vector or input strategy.')

            if valid_vector(embedding):
                vec_str = f"[{','.join(str(float(x)) for x in embedding)}]"
            else:
                vec_str = None

            row = connection.execute(
                """INSERT INTO document_chunks (
                       document_id, project_id, chunk_index, content, token_count,
                       start_index, end_index, context_header, embedding, summary,
                       embedding_profile, embedding_status, embedding_input_hash
                   ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                   RETURNING id""",
                (
                    document_id,
                    project_id,
                    chunk_index,
                    content,
                    token_count,
                    start_index,
                    end_index,
                    context_header,
                    vec_str,
                    summary,
                    Jsonb(profile) if vec_str and profile else None,
                    'ready' if vec_str and profile else ('unknown' if vec_str else 'failed'),
                    embedding_input_hash(chunk) if vec_str and profile else None,
                ),
            ).fetchone()
            chunk_ids.append(row["id"])
    return chunk_ids


def get_document_chunks(document_id: int, user_id: int, *, connection_factory) -> list[dict]:
    with connection_factory() as connection:
        return connection.execute(
            """SELECT c.id, c.document_id, c.project_id, c.chunk_index,
                      c.content, c.token_count, c.start_index, c.end_index,
                      c.context_header, c.summary, c.created_at,
                      c.embedding_profile, c.embedding_status, c.embedding_input_hash
               FROM document_chunks c
               JOIN project_documents d ON d.id = c.document_id
               JOIN projects p ON p.id = d.project_id
               WHERE c.document_id = %s AND p.user_id = %s
               ORDER BY c.chunk_index ASC""",
            (document_id, user_id),
        ).fetchall()


def get_chunks_by_ids(project_id: int, chunk_ids: list[int], *, connection_factory) -> dict[int, dict]:
    if not chunk_ids:
        return {}
    with connection_factory() as connection:
        rows = connection.execute(
            """SELECT ch.id AS chunk_id, d.filename, ch.chunk_index, ch.content
               FROM document_chunks ch
               JOIN project_documents d ON d.id = ch.document_id
               WHERE ch.project_id = %s AND ch.id = ANY(%s::bigint[])""",
            (project_id, chunk_ids),
        ).fetchall()
    return {row["chunk_id"]: row for row in rows}
