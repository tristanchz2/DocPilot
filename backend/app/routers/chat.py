import logging
from fastapi import APIRouter, Depends, HTTPException, status

from ..database import find_project_by_id
from ..dependencies import current_user
from ..schemas.chat import ChatRequest, ChatResponse
from ..services.rag_service import execute_rag_chat

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{project_id}/chat", tags=["chat"])


def _verify_project_access(project_id: int, user_id: int):
    project = find_project_by_id(project_id, user_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )
    return project


@router.post("", response_model=ChatResponse)
def project_chat_query(
    project_id: int,
    payload: ChatRequest,
    user: dict = Depends(current_user),
) -> ChatResponse:
    """
    Execute full RAG query:
    Retrieve context using hybrid search, build prompt, and query configured LLM.
    """
    _verify_project_access(project_id, user["id"])
    try:
        return execute_rag_chat(
            project_id=project_id,
            user_id=user["id"],
            query=payload.query,
            history=payload.history,
            top_k=payload.top_k,
            mode=payload.mode,
        )
    except RuntimeError as e:
        logger.warning("RAG query failed for project %s: %s", project_id, e)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        logger.exception("Unexpected error in RAG chat for project %s: %s", project_id, e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"RAG processing failed: {str(e)}",
        )
