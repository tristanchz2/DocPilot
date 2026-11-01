from typing import List, Optional, Literal
from pydantic import BaseModel, Field


class RetrievalQueryRequest(BaseModel):
    query: str = Field(..., description="User query text")
    top_k: int = Field(5, ge=1, le=50, description="Number of top chunks to retrieve")
    rrf_k: int = Field(60, ge=1, le=200, description="RRF rank constant k (default 60)")
    dense_weight: float = Field(1.0, ge=0.0, description="Weight factor for vector search")
    sparse_weight: float = Field(1.0, ge=0.0, description="Weight factor for keyword FTS search")
    mode: str = Field("hybrid", description="Retrieval mode: hybrid, dense, or sparse")


class RetrievedChunk(BaseModel):
    id: int
    document_id: int
    project_id: int
    filename: str
    chunk_index: int
    content: str
    token_count: int
    document_summary: Optional[str] = None
    chunk_summary: Optional[str] = None
    dense_rank: Optional[int] = None
    dense_distance: Optional[float] = None
    sparse_rank: Optional[int] = None
    sparse_score: Optional[float] = None
    rrf_score: float
    rerank_score: Optional[float] = None
    rerank_rank: Optional[int] = None
    match_sources: List[str] = Field(default_factory=list)


class RetrievalResponse(BaseModel):
    success: bool
    query: str
    mode: str
    total_retrieved: int
    chunks: List[RetrievedChunk]
    status: Literal['ok', 'empty', 'degraded', 'failed'] = 'ok'
    warnings: List[str] = Field(default_factory=list)
    active_branches: List[str] = Field(default_factory=list)
    candidate_counts: dict[str, int] = Field(default_factory=dict)
    branch_status: dict[str, str] = Field(default_factory=dict)
    reranking: dict = Field(default_factory=dict)
