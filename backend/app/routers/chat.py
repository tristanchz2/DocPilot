import logging
from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..database import find_project_by_id
from ..dependencies import current_user
from ..schemas.chat import ChatRequest, ChatResponse
from ..services.document_chat_service import execute_project_chat
from ..services.cancellable_chat_service import execute_cancellable
from ..core.document_chat import feature_enabled
from ..core.document_hierarchy import HierarchyConfig
from starlette.concurrency import run_in_threadpool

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
async def project_chat_query(
    project_id: int,
    request: Request,
    payload: ChatRequest,
    user: dict = Depends(current_user),
) -> ChatResponse:
    """
    Execute full RAG query:
    Retrieve context using hybrid search, build prompt, and query configured LLM.
    """
    await run_in_threadpool(_verify_project_access, project_id, user["id"])
    try:
        operation = lambda: execute_project_chat(
            project_id=project_id,
            user_id=user["id"],
            query=payload.query,
            history=payload.history,
            top_k=payload.top_k,
            mode=payload.mode,
        )
        if feature_enabled('DOCUMENT_CHAT_ROUTING_ENABLED'):
            timeout = 180
            if feature_enabled('DOCUMENT_HIERARCHY_ENABLED'):
                try:
                    timeout = HierarchyConfig.load().total_seconds
                except RuntimeError:
                    pass  # Invalid hierarchy config is reported only on that path.
            return await execute_cancellable(operation, request.is_disconnected, timeout)
        return await run_in_threadpool(operation)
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
