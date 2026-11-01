"""The dedicated surface for functional requirements.

FRs are the system's anchor. They are extracted from uploaded documents as drafts and
confirmed here; only confirmed FRs are matched against rules and retrieved by the
Requirement expert. There is no separate import: a document is the single way in.
"""
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status

from ..database import (
    confirm_requirements,
    count_unmatched_requirements,
    delete_functional_requirement,
    find_project_by_id,
    get_user_settings,
    list_project_frs,
    update_functional_requirement,
)
from ..dependencies import current_user
from ..schemas.requirement import (
    FrConfirmRequest,
    FrConfirmResponse,
    FrCounts,
    FrListResponse,
    FrResponse,
    FrUpdateRequest,
)
from ..services.analysis_service import (
    RULE_ERRORS,
    RULE_MATCHING,
    after_analysis,
    analysis_kind,
)
from ..services.requirements.requirement_link_service import sync_fr_rule_conflicts

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{project_id}/frs", tags=["frs"])


def _verify_project_access(project_id: int, user_id: int, expert: str = "requirements") -> dict:
    project = find_project_by_id(project_id, user_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    if expert and analysis_kind(project["expert"]) != expert:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only Requirement projects keep functional requirements.")
    return project


def _fr(row: dict) -> FrResponse:
    return FrResponse(**row)


def _list(project_id: int, user_id: int) -> FrListResponse:
    rows = list_project_frs(project_id, user_id)
    confirmed = sum(1 for row in rows if row["confirmed_at"])
    return FrListResponse(
        frs=[_fr(row) for row in rows],
        counts=FrCounts(total=len(rows), draft=len(rows) - confirmed, confirmed=confirmed),
        pending=count_unmatched_requirements(project_id),
        running=project_id in RULE_MATCHING,
        error=RULE_ERRORS.get(project_id, ""),
    )


@router.get("", response_model=FrListResponse)
def get_frs(project_id: int, user: dict = Depends(current_user)) -> FrListResponse:
    _verify_project_access(project_id, user["id"])
    return _list(project_id, user["id"])


@router.patch("/{fr_id}", response_model=FrResponse)
def edit_fr(
    project_id: int,
    fr_id: int,
    payload: FrUpdateRequest,
    background_tasks: BackgroundTasks,
    user: dict = Depends(current_user),
) -> FrResponse:
    _verify_project_access(project_id, user["id"])
    changes = {key: value.strip() if isinstance(value, str) else value for key, value in payload.model_dump(exclude_none=True).items()}
    if "text" in changes and not changes["text"]:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The requirement text can't be empty.")
    row = update_functional_requirement(fr_id, project_id, user["id"], changes)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Functional requirement not found")
    if "text" in changes or "title" in changes:
        # Update numeric/parameter conflicts immediately. The model pass is a single FR, so it
        # can run after the response without making the edit feel slow.
        sync_fr_rule_conflicts(project_id, only_fr_ids=[fr_id])
        background_tasks.add_task(
            sync_fr_rule_conflicts,
            project_id,
            user["id"],
            get_user_settings(user["id"]),
            only_fr_ids=[fr_id],
            use_llm=True,
        )
    return _fr(row)


@router.delete("/{fr_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_fr(project_id: int, fr_id: int, user: dict = Depends(current_user)):
    _verify_project_access(project_id, user["id"])
    if not delete_functional_requirement(fr_id, project_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Functional requirement not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/confirm", response_model=FrConfirmResponse, status_code=status.HTTP_202_ACCEPTED)
def confirm(
    project_id: int,
    background_tasks: BackgroundTasks,
    payload: FrConfirmRequest | None = None,
    user: dict = Depends(current_user),
) -> FrConfirmResponse:
    _verify_project_access(project_id, user["id"])
    ids = payload.ids if payload and payload.ids else None
    confirmed = confirm_requirements(project_id, ids)
    if confirmed:
        # Newly confirmed FRs need relation checks and rule matching.
        background_tasks.add_task(after_analysis, project_id, user["id"])
    return FrConfirmResponse(confirmed=len(confirmed), ids=confirmed)
