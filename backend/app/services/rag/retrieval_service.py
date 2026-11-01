from ..llm.model_errors import ModelRequestCancelled
import logging
from typing import List, Optional

from ...database import get_user_settings, hybrid_search_chunks, RetrievalSearchError
from ...schemas.retrieval import RetrievalResponse, RetrievedChunk
from .embedding_service import generate_query_embedding
from .query_expansion_service import search_text
from ...core.embedding_identity import valid_vector
from ...core.embedding_input import document_embedding_profile
from . import reranker_service

logger = logging.getLogger(__name__)


def retrieve_project_chunks(
    project_id: int,
    user_id: int,
    query: str,
    top_k: int = 5,
    rrf_k: int = 60,
    dense_weight: float = 1.0,
    sparse_weight: float = 1.0,
    mode: str = "hybrid",
    document_ids: list[int] | None = None,
    expansion_terms: tuple[str, ...] = (),
) -> RetrievalResponse:
    """
    Execute bounded hybrid retrieval and optional reranking of original evidence.
    
    Modes:
    - 'hybrid': executes dense search and sparse FTS (body + header + chunk summary), fused via RRF.
    - 'dense': executes vector search only (dense_weight=1.0, sparse_weight=0.0).
    - 'sparse': executes keyword full-text search only (dense_weight=0.0, sparse_weight=1.0).
    """
    top_k = max(1, min(50, top_k))
    clean_query = (query or "").strip()
    user_settings = get_user_settings(user_id)

    # 1. Adjust weights based on mode
    mode = mode.lower().strip()
    if mode == "dense":
        d_weight, s_weight = 1.0, 0.0
    elif mode == "sparse":
        d_weight, s_weight = 0.0, 1.0
    else:
        mode = "hybrid"
        d_weight, s_weight = max(0.0, dense_weight), max(0.0, sparse_weight)

    # 2. Generate embedding for query if dense search is enabled
    query_vector: Optional[List[float]] = None
    if d_weight > 0 and clean_query and document_ids != []:
        try:
            query_vector = generate_query_embedding(search_text(clean_query, expansion_terms), user_settings)
        except ModelRequestCancelled:
            raise
        except Exception as e:
            logger.warning("Failed to generate query embedding: %s", e)
        if not valid_vector(query_vector):
            query_vector = None

    # 3. Perform hybrid search
    diagnostics = {}
    try:
        raw_results = hybrid_search_chunks(
            project_id=project_id,
            user_id=user_id,
            query_text=clean_query,
            query_vector=query_vector,
            limit=reranker_service.candidate_count(top_k) if reranker_service.settings()[0] else top_k,
            rrf_k=rrf_k,
            dense_weight=d_weight,
            sparse_weight=s_weight,
            document_ids=document_ids,
            diagnostics=diagnostics,
            **({"query_profile": document_embedding_profile(user_settings, len(query_vector))} if query_vector else {}),
            **({"expansion_terms": expansion_terms} if expansion_terms else {}),
        )
    except RetrievalSearchError:
        return RetrievalResponse(success=False, query=clean_query, mode=mode, total_retrieved=0,
            chunks=[], status='failed', warnings=[*diagnostics.get('warnings', []), 'retrieval_failed'],
            branch_status=diagnostics.get('branch_status', {}))
    raw_results, reranking = reranker_service.rerank(clean_query, raw_results, top_k, mode)
    warnings = list(diagnostics.get('warnings', []))
    if reranking['status'] == 'unavailable':
        warnings.append('reranker_unavailable')

    # 4. Format into RetrievedChunk models
    formatted_chunks: List[RetrievedChunk] = []
    for r in raw_results:
        match_sources = []
        if r.get("dense_rank") is not None:
            match_sources.append("dense_semantic")
        if r.get("sparse_rank") is not None:
            match_sources.append("sparse_keyword")
        if not match_sources:
            match_sources.append("fallback")

        formatted_chunks.append(
            RetrievedChunk(
                id=r["id"],
                document_id=r["document_id"],
                project_id=r["project_id"],
                filename=r.get("filename", ""),
                chunk_index=r.get("chunk_index", 0),
                content=r.get("content", ""),
                token_count=r.get("token_count", 0),
                document_summary=r.get("document_summary"),
                chunk_summary=r.get("chunk_summary"),
                rerank_score=r.get("rerank_score"),
                rerank_rank=r.get("rerank_rank"),
                dense_rank=r.get("dense_rank"),
                dense_distance=r.get("dense_distance"),
                sparse_rank=r.get("sparse_rank"),
                sparse_score=r.get("sparse_score"),
                rrf_score=float(r.get("rrf_score") or 0.0),
                match_sources=match_sources,
            )
        )

    return RetrievalResponse(
        success=True,
        query=clean_query,
        mode=mode,
        total_retrieved=len(formatted_chunks),
        chunks=formatted_chunks,
        status='degraded' if warnings else ('ok' if formatted_chunks else 'empty'),
        warnings=warnings,
        active_branches=diagnostics.get('active_branches', []),
        candidate_counts=diagnostics.get('candidate_counts', {}),
        branch_status=diagnostics.get('branch_status', {}),
        reranking=reranking,
    )
