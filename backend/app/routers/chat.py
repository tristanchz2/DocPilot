import logging
from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..database import find_project_by_id
from ..dependencies import current_user
from ..schemas.chat import ChatRequest, ChatResponse, KnowledgeExpansionRequest, KnowledgeExpansionResponse
from ..services.documents.document_chat_service import execute_project_chat
from ..services.llm.cancellable_chat_service import execute_cancellable
from ..core.document_chat import feature_enabled
from ..core.document_hierarchy import HierarchyConfig
from starlette.concurrency import run_in_threadpool
from ..agents.config import AgentConfig, enabled as agents_enabled

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{project_id}/chat", tags=["chat"])


@router.post("/expand", response_model=KnowledgeExpansionResponse)
async def expand_chat_answer(project_id: int, request: Request, payload: KnowledgeExpansionRequest,
                             user: dict = Depends(current_user)):
    await run_in_threadpool(_verify_project_access, project_id, user["id"])
    from ..services.knowledge_expansion_service import generate_knowledge_expansion
    try:
        content = await execute_cancellable(
            lambda: generate_knowledge_expansion(project_id, user["id"], payload.query, payload.answer),
            request.is_disconnected, 65,
        )
        return KnowledgeExpansionResponse(content=content)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except Exception:
        logger.exception("Knowledge expansion failed for project %s", project_id)
        raise HTTPException(status_code=500, detail="Could not generate related knowledge. Please retry.") from None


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
    Dispatch Basic/Academic/Requirement to LangGraph, retaining legacy chat for
    other experts and explicit rollback. The project record owns expert selection.
    """
    project = await run_in_threadpool(_verify_project_access, project_id, user["id"])
    try:
        if agents_enabled() and project.get("expert", "basic") in ("basic", "academic", "requirement"):
            from ..agents.runtime import execute_agent_chat
            if "application/x-ndjson" in request.headers.get("accept", ""):
                from ..services.agent_progress import progress_response
                return progress_response(
                    lambda: execute_agent_chat(project_id, user["id"], payload.query,
                                               payload.history, payload.top_k, payload.mode),
                    AgentConfig.load().total_seconds,
                )
            return await execute_cancellable(
                lambda: execute_agent_chat(project_id, user["id"], payload.query,
                                           payload.history, payload.top_k, payload.mode),
                request.is_disconnected, AgentConfig.load().total_seconds,
            )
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
        logger.warning("Chat query failed for project %s: %s", project_id, e)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        logger.exception("Unexpected error in chat for project %s: %s", project_id, e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Chat processing failed. Please retry or inspect the server logs.",
        )
