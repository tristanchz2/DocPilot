import csv
import io
import json
import logging
import re
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status

from ..database import (
    count_unanalysed_requirements,
    delete_requirement_note,
    find_project_by_id,
    find_requirement,
    get_requirement_chunks,
    get_user_settings,
    list_project_requirements,
    list_requirement_documents,
    list_project_requirement_rows,
    list_requirement_links,
    reset_requirement_analysis,
    resolve_requirement_link,
    select_documents_for_analysis,
    update_project_document_status,
)
from ..dependencies import current_user
from ..schemas.requirement import (
    AnalyseRequest,
    LinkAnalyseRequest,
    LinkResolveRequest,
    QualityReport,
    QuestionsRequest,
    QuestionsResponse,
    RequirementAnswerResponse,
    RequirementAskRequest,
    RequirementNoteRequest,
    RequirementNoteResponse,
    RequirementRefResponse,
    RequirementChunkResponse,
    RequirementDocumentStatus,
    RequirementLinkResponse,
    RequirementLinksResponse,
    RequirementListResponse,
    RequirementResponse,
)
from ..services.analysis_service import LINK_ERRORS, LINKING, analysis_kind, reanalyse_documents, run_link_analysis
from ..services.requirement_chat_service import answer_question
from ..services.requirement_note_service import add_note
from ..services.requirement_quality_service import quality_report, stakeholder_questions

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


def _attachment(stem: str, extension: str, body: str, media_type: str) -> Response:
    return Response(
        content=body,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{stem}.{extension}"'},
    )


@router.get("/export")
def export_requirements(
    project_id: int,
    format: Literal["json", "csv", "links-csv"] = "json",
    user: dict = Depends(current_user),
) -> Response:
    project = _verify_project_access(project_id, user["id"])
    rows = list_project_requirements(project_id, user["id"])
    links = list_requirement_links(project_id, user["id"])
    stem = re.sub(r"[^a-z0-9]+", "-", project["title"].lower()).strip("-") or "project"
    if format == "json":
        payload = {
            "project": {"id": project["id"], "title": project["title"]},
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "requirements": [
                {key: row[key] for key in ("id", "document_id", "source", "filename", "code", "title", "text", "kind", "priority", "feature", "position", "chunk_ids")}
                for row in rows
            ],
            "links": [{key: link[key] for key in ("id", "source_id", "target_id", "relation", "explanation")} for link in links],
        }
        return _attachment(f"{stem}-requirements", "json", json.dumps(payload, ensure_ascii=False, indent=2, default=str), "application/json")
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    if format == "csv":
        writer.writerow(["id", "code", "title", "kind", "priority", "feature", "source", "filename", "text", "chunk_ids"])
        for row in rows:
            writer.writerow([row["id"], row["code"], row["title"], row["kind"], row["priority"], row["feature"], row["source"], row["filename"], row["text"], " ".join(str(chunk) for chunk in row["chunk_ids"])])
        return _attachment(f"{stem}-requirements", "csv", buffer.getvalue(), "text/csv; charset=utf-8")
    codes = {row["id"]: row["code"] or row["title"] for row in rows}
    writer.writerow(["id", "source_id", "source_code", "target_id", "target_code", "relation", "explanation"])
    for link in links:
        writer.writerow([link["id"], link["source_id"], codes.get(link["source_id"], ""), link["target_id"], codes.get(link["target_id"], ""), link["relation"], link["explanation"]])
    return _attachment(f"{stem}-relations", "csv", buffer.getvalue(), "text/csv; charset=utf-8")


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


def _links(project_id: int, user_id: int) -> RequirementLinksResponse:
    return RequirementLinksResponse(
        links=[RequirementLinkResponse(**row) for row in list_requirement_links(project_id, user_id)],
        pending=count_unanalysed_requirements(project_id),
        running=project_id in LINKING,
        error=LINK_ERRORS.get(project_id, ""),
    )


@router.get("/links", response_model=RequirementLinksResponse)
def get_links(project_id: int, user: dict = Depends(current_user)) -> RequirementLinksResponse:
    _verify_project_access(project_id, user["id"])
    return _links(project_id, user["id"])


@router.post("/links/analyse", response_model=RequirementLinksResponse, status_code=status.HTTP_202_ACCEPTED)
def analyse_links(
    project_id: int,
    background_tasks: BackgroundTasks,
    payload: LinkAnalyseRequest | None = None,
    user: dict = Depends(current_user),
) -> RequirementLinksResponse:
    project = _verify_project_access(project_id, user["id"])
    if analysis_kind(project["expert"]) != "requirements":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only Requirement projects check requirement relations.")
    force = bool(payload and payload.force)
    if project_id not in LINKING:
        if force:
            reset_requirement_analysis(project_id)
        if count_unanalysed_requirements(project_id):
            LINKING.add(project_id)
            LINK_ERRORS.pop(project_id, None)
            background_tasks.add_task(run_link_analysis, project_id, user["id"])
    return _links(project_id, user["id"])


@router.post("/ask", response_model=RequirementAnswerResponse)
def ask(project_id: int, payload: RequirementAskRequest, user: dict = Depends(current_user)) -> RequirementAnswerResponse:
    project = _verify_project_access(project_id, user["id"])
    if analysis_kind(project["expert"]) != "requirements":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only Requirement projects answer from requirements.")
    try:
        result = answer_question(project_id, user["id"], payload.question, payload.history, get_user_settings(user["id"]))
    except RuntimeError as exc:
        logger.warning("Requirement question failed for project %s: %s", project_id, exc)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return RequirementAnswerResponse(
        answer=result["answer"],
        answer_path=result["answer_path"],
        sources=result["sources"],
        requirements=[
            RequirementRefResponse(id=row["id"], code=row["code"], title=row["title"], kind=row["kind"], feature=row["feature"], filename=row["filename"])
            for row in result["requirements"]
        ],
        model=result["model"],
        provider=result["provider"],
    )


@router.patch("/links/{link_id}", response_model=RequirementLinkResponse)
def resolve_link(project_id: int, link_id: int, payload: LinkResolveRequest, user: dict = Depends(current_user)) -> RequirementLinkResponse:
    _verify_project_access(project_id, user["id"])
    row = resolve_requirement_link(link_id, project_id, user["id"], payload.resolution, payload.note.strip())
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Relation not found")
    return RequirementLinkResponse(**row)


@router.get("/quality", response_model=QualityReport)
def get_quality(project_id: int, user: dict = Depends(current_user)) -> QualityReport:
    _verify_project_access(project_id, user["id"])
    return QualityReport(**quality_report(list_project_requirement_rows(project_id)))


@router.post("/questions", response_model=QuestionsResponse)
def get_questions(project_id: int, payload: QuestionsRequest | None = None, user: dict = Depends(current_user)) -> QuestionsResponse:
    project = _verify_project_access(project_id, user["id"])
    if analysis_kind(project["expert"]) != "requirements":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only Requirement projects prepare stakeholder questions.")
    feature = payload.feature if payload else ""
    try:
        questions = stakeholder_questions(project_id, user["id"], feature, get_user_settings(user["id"]))
    except RuntimeError as exc:
        logger.warning("Stakeholder questions failed for project %s: %s", project_id, exc)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return QuestionsResponse(feature=feature.strip(), questions=questions)


@router.post("/notes", response_model=RequirementNoteResponse, status_code=status.HTTP_201_CREATED)
def create_note(project_id: int, payload: RequirementNoteRequest, user: dict = Depends(current_user)) -> RequirementNoteResponse:
    project = _verify_project_access(project_id, user["id"])
    if analysis_kind(project["expert"]) != "requirements":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only Requirement projects keep requirement notes.")
    if not payload.text.strip():
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Write the requirement first.")
    result = add_note(
        project_id, user["id"], payload.text, payload.kind, payload.feature, payload.code, payload.title, get_user_settings(user["id"])
    )
    return RequirementNoteResponse(
        requirement=RequirementResponse(**result["requirement"]),
        links=[RequirementLinkResponse(**row) for row in result["links"]],
        checked=result["checked"],
        error=result["error"],
    )


@router.delete("/notes/{requirement_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_note(project_id: int, requirement_id: int, user: dict = Depends(current_user)):
    _verify_project_access(project_id, user["id"])
    if not delete_requirement_note(requirement_id, project_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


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
