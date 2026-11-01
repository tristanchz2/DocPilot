"""Bounded SQL retrieval with explicit branch outcomes and deterministic RRF."""
import psycopg
from psycopg.types.json import Jsonb
from ..core.embedding_identity import valid_vector


class RetrievalSearchError(RuntimeError):
    """No requested retrieval branch could execute successfully."""


def search(connect, sparse_query, project_id, user_id, query_text, query_vector=None,
           limit=5, rrf_k=60, dense_weight=1., sparse_weight=1., document_ids=None,
           expansion_terms=(), query_profile=None, diagnostics=None):
    info = diagnostics if diagnostics is not None else {}
    info.update(active_branches=[], candidate_counts={}, warnings=[], branch_status={})
    if document_ids == [] or not query_text.strip():
        return []
    limit, rrf_k = max(1, min(100, limit)), max(1, rrf_k)
    candidate_limit = max(limit * 5, 40)
    dense = dense_weight > 0 and valid_vector(query_vector)
    sparse = sparse_query(query_text, expansion_terms) if sparse_weight > 0 else ''
    if dense_weight > 0 and not dense:
        info['warnings'].append('dense_embedding_unavailable')
        info['branch_status']['dense'] = 'unavailable'
    if sparse_weight > 0 and not sparse:
        info['warnings'].append('sparse_query_unavailable')
        info['branch_status']['sparse'] = 'unavailable'
    if not dense and not sparse:
        raise RetrievalSearchError('No requested retrieval branch is available.')
    scope = "c.project_id = %s AND p.user_id = %s AND d.deleted_at IS NULL AND d.status = 'ready' AND d.processing_stage = 'completed'"
    scope_args = (project_id, user_id)
    if document_ids is not None:
        scope += ' AND c.document_id = ANY(%s::bigint[])'
        scope_args += (document_ids,)
    tables = 'FROM document_chunks c JOIN project_documents d ON d.id=c.document_id JOIN projects p ON p.id=d.project_id'
    fields = 'c.id,c.document_id,c.project_id,c.chunk_index,c.content,c.token_count,c.summary AS chunk_summary,d.filename,NULL AS document_summary'
    pools = {}
    try:
        with connect() as connection:
            if dense and query_profile:
                try:
                    coverage = connection.execute(
                        f"SELECT count(*) AS total, count(*) FILTER (WHERE c.embedding IS NOT NULL AND c.embedding_status='ready' AND c.embedding_profile=%s) AS compatible {tables} WHERE {scope}",
                        (Jsonb(query_profile), *scope_args),
                    ).fetchone()
                    info['index_coverage'] = dict(coverage)
                    if coverage['compatible'] < coverage['total']:
                        info['warnings'].append('embedding_reindex_required')
                    if coverage['total'] and not coverage['compatible']:
                        dense = False
                        info['branch_status']['dense'] = 'unavailable'
                except psycopg.Error:
                    connection.rollback()
                    dense = False
                    info['warnings'].append('dense_index_inspection_failed')
                    info['branch_status']['dense'] = 'failed'
            if dense:
                dim = len(query_vector)
                distance = f'CASE WHEN vector_dims(c.embedding)={dim} THEN c.embedding <=> %s END'
                profile_sql = " AND c.embedding_status='ready' AND c.embedding_profile=%s" if query_profile else ''
                params = ('[' + ','.join(str(float(x)) for x in query_vector) + ']', *scope_args)
                if query_profile:
                    params += (Jsonb(query_profile),)
                try:
                    pools['dense'] = connection.execute(
                        f'SELECT {fields}, {distance} AS distance {tables} WHERE {scope}{profile_sql} AND c.embedding IS NOT NULL AND vector_dims(c.embedding)={dim} ORDER BY distance,c.id LIMIT %s',
                        (*params, candidate_limit),
                    ).fetchall()
                    info['branch_status']['dense'] = 'ok'
                except psycopg.Error:
                    connection.rollback()
                    info['warnings'].append('dense_search_failed')
                    info['branch_status']['dense'] = 'failed'
            if sparse:
                expression = "to_tsvector('english', c.content || ' ' || COALESCE(c.context_header, '') || ' ' || COALESCE(c.summary, ''))"
                try:
                    pools['sparse'] = connection.execute(
                        f"SELECT {fields}, ts_rank_cd({expression},to_tsquery('english',%s)) AS score {tables} WHERE {scope} AND {expression} @@ to_tsquery('english',%s) ORDER BY score DESC,c.id LIMIT %s",
                        (sparse, *scope_args, sparse, candidate_limit),
                    ).fetchall()
                    info['branch_status']['sparse'] = 'ok'
                except psycopg.Error:
                    connection.rollback()
                    info['warnings'].append('sparse_search_failed')
                    info['branch_status']['sparse'] = 'failed'
    except psycopg.Error as exc:
        raise RetrievalSearchError('Retrieval storage is unavailable.') from exc
    if not pools:
        raise RetrievalSearchError('All requested retrieval branches are unavailable.')
    info['active_branches'] = list(pools)
    info['candidate_counts'] = {branch: len(rows) for branch, rows in pools.items()}
    merged = {}
    for branch, rows in pools.items():
        for rank, row in enumerate(rows, 1):
            item = merged.setdefault(row['id'], {**row, 'dense_rank': None, 'dense_distance': None,
                'sparse_rank': None, 'sparse_score': None, 'rrf_score': 0.})
            item[branch + '_rank'] = rank
            item['dense_distance' if branch == 'dense' else 'sparse_score'] = float(row['distance' if branch == 'dense' else 'score'])
            item['rrf_score'] += (dense_weight if branch == 'dense' else sparse_weight) / (rrf_k + rank)
    return sorted(merged.values(), key=lambda row: (-row['rrf_score'], row['id']))[:limit]


# Legacy API retained for compatibility; the primary path uses search().
def search_project_chunks(
    project_id: int,
    user_id: int,
    query_vector: list[float],
    limit: int = 5,
    *, connection_factory,
) -> list[dict]:
    vec_str = f"[{','.join(str(float(x)) for x in query_vector)}]"
    with connection_factory() as connection:
        try:
            return connection.execute(
                """SELECT c.id, c.document_id, c.project_id, c.chunk_index,
                          c.content, c.token_count, c.summary AS chunk_summary, d.filename, NULL AS document_summary,
                          (c.embedding <=> %s) AS distance
                   FROM document_chunks c
                   JOIN project_documents d ON d.id = c.document_id
                   JOIN projects p ON p.id = d.project_id
                   WHERE c.project_id = %s AND p.user_id = %s AND c.embedding IS NOT NULL
                   ORDER BY distance ASC
                   LIMIT %s""",
                (vec_str, project_id, user_id, limit),
            ).fetchall()
        except Exception:
            return []
