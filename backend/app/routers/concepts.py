from fastapi import APIRouter, Depends, HTTPException, status

from ..database import find_concept, find_project_by_id, get_concept_chunks, list_project_concepts
from ..dependencies import current_user
from ..schemas.concept import ConceptChunkResponse, ConceptResponse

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
