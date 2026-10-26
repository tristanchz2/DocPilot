import logging
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status

from ..database import (
    delete_study_item,
    find_concept,
    find_project_by_id,
    get_concept_review,
    get_study_item,
    get_user_settings,
    list_study_items,
    record_study_attempt,
    study_progress,
    update_study_item_flags,
)
from ..dependencies import current_user
from ..schemas.study import (
    BIGINT_MAX,
    ConceptProgressResponse,
    ConceptReviewRequest,
    ConceptReviewResponse,
    StudyAttemptRequest,
    StudyAttemptResponse,
    StudyGenerateRequest,
    StudyGenerateResponse,
    StudyItemResponse,
    StudyItemStats,
    StudyItemUpdateRequest,
    StudyKind,
)
from ..services.academic.review_service import explain_mistakes
from ..services.academic.study_service import (
    UnknownConceptError,
    generate_study_items,
    grade,
    mastery_score,
    public_payload,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{project_id}/study", tags=["study"])

ItemId = Annotated[int, Path(ge=1, le=BIGINT_MAX)]


def _verify_project_access(project_id: int, user_id: int):
    project = find_project_by_id(project_id, user_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


def _item_response(row: dict, reveal: bool = False) -> StudyItemResponse:
    payload = dict(row["payload"]) if reveal else public_payload(row["kind"], row["payload"])
    return StudyItemResponse(
        id=row["id"],
        project_id=row["project_id"],
        concept_id=row["concept_id"],
        concept_name=row["concept_name"],
        kind=row["kind"],
        payload=payload,
        sources=row["sources"],
        stats=StudyItemStats(
            attempts=row["attempts"],
            correct=row["correct"],
            last_correct=row["last_correct"],
            last_attempt_at=row["last_attempt_at"],
        ),
        starred=row["starred"],
        mistake=row["mistake"],
        reviewed_at=row.get("reviewed_at"),
        verified=row["verified"],
        verification=row["verification"],
        created_at=row["created_at"],
    )


def _require_item(item_id: int, project_id: int, user_id: int) -> dict:
    item = get_study_item(item_id, project_id, user_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study item not found")
    return item


@router.post("/generate", response_model=StudyGenerateResponse, status_code=status.HTTP_201_CREATED)
def generate(
    project_id: int,
    payload: StudyGenerateRequest,
    user: dict = Depends(current_user),
) -> StudyGenerateResponse:
    _verify_project_access(project_id, user["id"])
    try:
        generated = generate_study_items(
            project_id, user["id"], payload.kind, payload.concept_ids, payload.count, get_user_settings(user["id"])
        )
    except UnknownConceptError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except RuntimeError as exc:
        logger.warning("Study generation failed for project %s: %s", project_id, exc)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return StudyGenerateResponse(
        items=[_item_response(row) for row in list_study_items(project_id, user["id"], item_ids=generated.item_ids)],
        dropped=generated.dropped,
        checked=generated.checked,
    )


@router.get("/items", response_model=list[StudyItemResponse])
def get_items(
    project_id: int,
    kind: Optional[StudyKind] = None,
    concept_id: Optional[int] = None,
    user: dict = Depends(current_user),
) -> list[StudyItemResponse]:
    _verify_project_access(project_id, user["id"])
    return [_item_response(row) for row in list_study_items(project_id, user["id"], kind=kind, concept_id=concept_id)]


@router.patch("/items/{item_id}", response_model=StudyItemResponse)
def update_item(
    project_id: int,
    item_id: ItemId,
    payload: StudyItemUpdateRequest,
    user: dict = Depends(current_user),
) -> StudyItemResponse:
    _verify_project_access(project_id, user["id"])
    if payload.starred is None and payload.mistake is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Provide starred or mistake to update")
    if not update_study_item_flags(item_id, project_id, user["id"], payload.starred, payload.mistake):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study item not found")
    return _item_response(_require_item(item_id, project_id, user["id"]))


@router.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_item(project_id: int, item_id: ItemId, user: dict = Depends(current_user)):
    _verify_project_access(project_id, user["id"])
    if not delete_study_item(item_id, project_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Study item not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/items/{item_id}/attempts", response_model=StudyAttemptResponse)
def answer_item(
    project_id: int,
    item_id: ItemId,
    payload: StudyAttemptRequest,
    user: dict = Depends(current_user),
) -> StudyAttemptResponse:
    _verify_project_access(project_id, user["id"])
    item = _require_item(item_id, project_id, user["id"])
    try:
        correct, response = grade(item["kind"], item["payload"], payload.selected, payload.rating)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    record_study_attempt(item_id, user["id"], correct, response)
    refreshed = _require_item(item_id, project_id, user["id"])
    return StudyAttemptResponse(
        correct=correct,
        answer=item["payload"].get("answer") if item["kind"] == "quiz" else None,
        explanation=item["payload"].get("explanation") if item["kind"] == "quiz" else None,
        item=_item_response(refreshed, reveal=True),
    )


@router.get("/progress", response_model=list[ConceptProgressResponse])
def get_progress(project_id: int, user: dict = Depends(current_user)) -> list[ConceptProgressResponse]:
    _verify_project_access(project_id, user["id"])
    progress = []
    for row in study_progress(project_id, user["id"]):
        results = row["results"]
        progress.append(
            ConceptProgressResponse(
                concept_id=row["concept_id"],
                name=row["name"],
                chunk_count=row["chunk_count"],
                flashcards=row["flashcards"],
                quizzes=row["quizzes"],
                attempts=len(results),
                correct=sum(1 for result in results if result),
                mastery=mastery_score(results),
                last_attempt_at=row["last_attempt_at"],
            )
        )
    return progress


def _review_response(row: dict) -> ConceptReviewResponse:
    return ConceptReviewResponse(
        concept_id=row["concept_id"],
        text=row["text"],
        based_on=row["based_on"],
        wrong_count=row["wrong_count"],
        created_at=row["created_at"],
    )


@router.get("/concepts/{concept_id}/review", response_model=ConceptReviewResponse)
def get_review(project_id: int, concept_id: int, user: dict = Depends(current_user)) -> ConceptReviewResponse:
    _verify_project_access(project_id, user["id"])
    if not find_concept(concept_id, project_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Concept not found")
    review = get_concept_review(concept_id, user["id"])
    if not review:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No explanation yet")
    return _review_response(review)


@router.post("/concepts/{concept_id}/review", response_model=ConceptReviewResponse)
def create_review(
    project_id: int,
    concept_id: int,
    payload: ConceptReviewRequest | None = None,
    user: dict = Depends(current_user),
) -> ConceptReviewResponse:
    _verify_project_access(project_id, user["id"])
    try:
        review = explain_mistakes(project_id, user["id"], concept_id, get_user_settings(user["id"]), force=bool(payload and payload.force))
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except RuntimeError as exc:
        logger.warning("Mistake review failed for concept %s: %s", concept_id, exc)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return _review_response(review)


from typing import Literal
from pydantic import BaseModel
from ..services.academic import mistake_service


class MistakeStatusRequest(BaseModel):
    status: Literal["not_reviewed", "in_progress", "reviewed"]


@router.get("/mistakes")
def mistake_history(project_id: int, source: Literal["all", "flashcard", "quiz", "assessment"] = "all",
                    offset: int = Query(default=0, ge=0), limit: int = Query(default=20, ge=1, le=100),
                    user: dict = Depends(current_user)):
    _verify_project_access(project_id, user["id"])
    rows = mistake_service.list_mistakes(project_id,user["id"],source,offset,limit+1)
    return {"items": rows[:limit], "next_offset": offset+limit if len(rows)>limit else None}


@router.patch("/mistakes/{source}/{attempt_id}/{question_id}")
def mark_mistake(project_id: int, source: Literal["flashcard", "quiz", "assessment"],
                 attempt_id: ItemId, question_id: ItemId, payload: MistakeStatusRequest,
                 user: dict = Depends(current_user)):
    _verify_project_access(project_id,user["id"])
    try:
        return mistake_service.update_status(project_id,user["id"],source,attempt_id,question_id,payload.status)
    except LookupError as exc:
        raise HTTPException(404,str(exc)) from None
