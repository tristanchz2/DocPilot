"""Inspect and rebuild document vectors without rerunning document analysis."""
from ..llm.model_errors import ModelRequestCancelled
from ... import database as db
from ...core.embedding_identity import embedding_identity, valid_vector
from ...core.embedding_input import chunk_embedding_input, document_embedding_profile
from .embedding_service import generate_embeddings_for_chunks


class ReindexUnavailable(ValueError):
    pass


def document_for_indexing(project_id, document_id, user_id):
    document = db.get_project_document(document_id, user_id)
    if not document or document['project_id'] != project_id:
        raise LookupError('Document not found.')
    return document


def index_status(project_id, document_id, user_id):
    document_for_indexing(project_id, document_id, user_id)
    target = document_embedding_profile(db.get_user_settings(user_id))
    groups = db.document_embedding_inventory(document_id, user_id)
    total = sum(group['chunks'] for group in groups)
    compatible = sum(group['chunks'] for group in groups if group['has_vector']
                     and group['status'] == 'ready' and group['profile'] and group.get('input_matches', False)
                     and {k: v for k, v in group['profile'].items() if k != 'dimension'} == target)
    dimensions = sorted({group['profile']['dimension'] for group in groups
                         if group['profile'] and 'dimension' in group['profile']})
    return dict(document_id=document_id, target=target, total_chunks=total,
                configured_model_chunks=compatible, dimensions=dimensions, groups=groups,
                reindex_required=total == 0 or compatible != total or len(dimensions) > 1,
                dimension_verified=False)


def reindex_document(project_id, document_id, user_id):
    document = document_for_indexing(project_id, document_id, user_id)
    if document['status'] != 'ready' or document['processing_stage'] != 'completed':
        raise RuntimeError('Only completed, ready documents can be reindexed.')
    settings = db.get_user_settings(user_id)
    chunks = sorted(db.get_document_chunks(document_id, user_id), key=lambda c: (c['chunk_index'], c['id']))
    if not chunks:
        raise ReindexUnavailable('This document has no chunks to reindex.')
    try:
        vectors = generate_embeddings_for_chunks([chunk_embedding_input(c) for c in chunks], settings)
    except ModelRequestCancelled:
        raise
    except Exception as exc:
        raise ReindexUnavailable('Embedding generation failed; existing index retained.') from exc
    if not isinstance(vectors, list) or len(vectors) != len(chunks) or any(not valid_vector(v) for v in vectors):
        raise ReindexUnavailable('Embedding generation failed for one or more chunks; existing index retained.')
    if len({len(v) for v in vectors}) != 1:
        raise ReindexUnavailable('Embedding dimensions changed within this batch; existing index retained.')
    profile = document_embedding_profile(settings, len(vectors[0]))
    if embedding_identity(db.get_user_settings(user_id)) != embedding_identity(settings):
        raise RuntimeError('Embedding settings changed during reindexing; retry with the current settings.')
    db.replace_chunk_embeddings(document_id, project_id, user_id, document['updated_at'], chunks, vectors, profile)
    return dict(success=True, document_id=document_id, indexed_chunks=len(chunks), profile=profile)
