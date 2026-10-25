import logging
from fastapi import APIRouter, Depends, HTTPException, status

from ..database import find_project_by_id
from ..dependencies import current_user
from ..schemas.retrieval import RetrievalQueryRequest, RetrievalResponse
from ..services.rag.retrieval_service import retrieve_project_chunks
from ..core.retrieval_errors import RetrievalUnavailableError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{project_id}/retrieval", tags=["retrieval"])


def _verify_project_access(project_id: int, user_id: int):
    project = find_project_by_id(project_id, user_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )
    return project


@router.post("", response_model=RetrievalResponse)
def execute_hybrid_retrieval(
    project_id: int,
    payload: RetrievalQueryRequest,
    user: dict = Depends(current_user),
) -> RetrievalResponse:
    """
    Execute hybrid retrieval (Dense Semantic + Sparse Keyword FTS with Document Summary)
    ranked via Reciprocal Rank Fusion (RRF).
    """
    _verify_project_access(project_id, user["id"])
    try:
        return retrieve_project_chunks(
            project_id=project_id, user_id=user["id"], query=payload.query,
            top_k=payload.top_k, rrf_k=payload.rrf_k,
            dense_weight=payload.dense_weight, sparse_weight=payload.sparse_weight, mode=payload.mode,
        )
    except RetrievalUnavailableError as error:
        raise HTTPException(status_code=503, detail={"code": error.code, "message": str(error)}) from None
