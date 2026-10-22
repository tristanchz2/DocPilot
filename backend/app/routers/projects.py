import logging

from fastapi import APIRouter, Depends, HTTPException, status

from ..database import (
    create_project,
    delete_project,
    find_project_by_id,
    list_project_documents,
    list_projects,
    update_project,
)
from ..dependencies import current_user
from ..schemas.project import (
    ProjectCreateRequest,
    ProjectResponse,
    ProjectUpdateRequest,
)
from ..services.documents.storage_service import storage_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.get("", response_model=list[ProjectResponse])
def get_projects(user: dict = Depends(current_user)) -> list[dict]:
    return list_projects(user["id"])


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def post_project(payload: ProjectCreateRequest, user: dict = Depends(current_user)) -> dict:
    return create_project(user["id"], payload.title, payload.expert)


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(project_id: int, user: dict = Depends(current_user)) -> dict:
    project = find_project_by_id(project_id, user["id"])
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


@router.patch("/{project_id}", response_model=ProjectResponse)
def patch_project(project_id: int, payload: ProjectUpdateRequest, user: dict = Depends(current_user)) -> dict:
    if payload.title is None and payload.expert is None and payload.is_pinned is None and payload.is_archived is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide a title, pinned state or archived state to update",
        )
    existing = find_project_by_id(project_id, user["id"])
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    if payload.expert is not None and payload.expert != existing["expert"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Project mode cannot be changed once created.",
        )
    project = update_project(project_id, user["id"], payload.title, payload.is_pinned, payload.is_archived, None)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_project(project_id: int, user: dict = Depends(current_user)) -> None:
    storage_keys = [doc["storage_key"] for doc in list_project_documents(project_id, user["id"])]
    if not delete_project(project_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    for key in storage_keys:
        try:
            storage_service.delete_file(key)
        except Exception:
            logger.warning("Project %s was deleted, but its file %s couldn't be removed from storage", project_id, key, exc_info=True)
