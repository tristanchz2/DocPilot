import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status

from ..database import (
    find_project_by_id,
    find_requirement,
    get_requirement_chunks,
    list_project_requirements,
    list_requirement_documents,
    select_documents_for_analysis,
    update_project_document_status,
)
from ..dependencies import current_user
from ..schemas.requirement import (
    AnalyseRequest,
    RequirementChunkResponse,
    RequirementDocumentStatus,
    RequirementListResponse,
    RequirementResponse,
)
from ..services.analysis_service import analysis_kind, reanalyse_documents

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{project_id}/requirements", tags=["requirements"])


def _verify_project_access(project_id: int, user_id: int):
    project = find_project_by_id(project_id, user_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


def _documents(project_id: int, user_id: int) -> list[RequirementDocumentStatus]:
    return [RequirementDocumentStatus(**row) for row in list_requirement_documents(project_id, user_id)]


@router.get("", response_model=RequirementListResponse)
def get_requirements(project_id: int, user: dict = Depends(current_user)) -> RequirementListResponse:
    _verify_project_access(project_id, user["id"])
    return RequirementListResponse(
        requirements=[RequirementResponse(**row) for row in list_project_requirements(project_id, user["id"])],
        documents=_documents(project_id, user["id"]),
    )


@router.post("/analyse", response_model=list[RequirementDocumentStatus], status_code=status.HTTP_202_ACCEPTED)
def analyse(
    project_id: int,
    background_tasks: BackgroundTasks,
    payload: AnalyseRequest | None = None,
    user: dict = Depends(current_user),
) -> list[RequirementDocumentStatus]:
    project = _verify_project_access(project_id, user["id"])
    if analysis_kind(project["expert"]) != "requirements":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only Requirement projects extract requirements.")
    documents = select_documents_for_analysis(project_id, user["id"], payload.ids() if payload else None)
    for document in documents:
        update_project_document_status(document["id"], total_chunks=document["total_chunks"], status="processing", processing_stage="requirements")
    if documents:
        background_tasks.add_task(reanalyse_documents, project_id, user["id"], [document["id"] for document in documents])
    return _documents(project_id, user["id"])


@router.get("/{requirement_id}/chunks", response_model=list[RequirementChunkResponse])
def get_requirement_sources(
    project_id: int,
    requirement_id: int,
    user: dict = Depends(current_user),
) -> list[RequirementChunkResponse]:
    _verify_project_access(project_id, user["id"])
    if not find_requirement(requirement_id, project_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Requirement not found")
    return [RequirementChunkResponse(**chunk) for chunk in get_requirement_chunks(requirement_id, project_id, user["id"])]
