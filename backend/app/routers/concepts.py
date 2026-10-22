import logging

from fastapi import APIRouter, Depends, HTTPException, status

from ..database import (
    find_concept,
    find_project_by_id,
    get_concept_chunks,
    get_user_settings,
    list_concept_topics,
    list_project_concepts,
)
from ..dependencies import current_user
from ..schemas.concept import ConceptChunkResponse, ConceptResponse, ConceptTopicResponse, ConceptTreeResponse
from ..services.academic.concept_tree_service import organise_concepts

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{project_id}/concepts", tags=["concepts"])


def _verify_project_access(project_id: int, user_id: int):
    project = find_project_by_id(project_id, user_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


@router.get("", response_model=list[ConceptResponse])
def get_concepts(project_id: int, user: dict = Depends(current_user)) -> list[ConceptResponse]:
    _verify_project_access(project_id, user["id"])
    return [ConceptResponse(**concept) for concept in list_project_concepts(project_id, user["id"])]


@router.get("/topics", response_model=list[ConceptTopicResponse])
def get_topics(project_id: int, user: dict = Depends(current_user)) -> list[ConceptTopicResponse]:
    _verify_project_access(project_id, user["id"])
    return [ConceptTopicResponse(**topic) for topic in list_concept_topics(project_id, user["id"])]


@router.post("/organise", response_model=ConceptTreeResponse)
def organise(project_id: int, user: dict = Depends(current_user)) -> ConceptTreeResponse:
    _verify_project_access(project_id, user["id"])
    try:
        tree = organise_concepts(project_id, user["id"], get_user_settings(user["id"]))
    except RuntimeError as exc:
        logger.warning("Organising the concept map failed for project %s: %s", project_id, exc)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return ConceptTreeResponse(
        topics=[ConceptTopicResponse(**topic) for topic in tree["topics"]],
        concepts=[ConceptResponse(**concept) for concept in tree["concepts"]],
    )


@router.get("/{concept_id}/chunks", response_model=list[ConceptChunkResponse])
def get_concept_sources(
    project_id: int,
    concept_id: int,
    user: dict = Depends(current_user),
) -> list[ConceptChunkResponse]:
    _verify_project_access(project_id, user["id"])
    if not find_concept(concept_id, project_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Concept not found")
    return [ConceptChunkResponse(**chunk) for chunk in get_concept_chunks(concept_id, project_id, user["id"])]
