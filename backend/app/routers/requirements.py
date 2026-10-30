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
    count_unmatched_requirements,
    delete_requirement_note,
    delete_requirement_rule,
    find_project_by_id,
    find_requirement,
    get_requirement_chunks,
    get_user_settings,
    list_fr_rules,
    list_global_rules,
    list_project_requirements,
    list_requirement_documents,
    list_project_requirement_rows,
    list_rule_frs,
    list_rule_overrides,
    embedding_neighbours,
    list_requirement_links,
    reset_requirement_analysis,
    reset_rule_matching,
    resolve_requirement_link,
    resolve_requirement_rule,
    select_documents_for_analysis,
    set_requirement_rule_override,
    update_project_document_status,
)
from ..dependencies import current_user
from ..schemas.requirement import (
    AnalyseRequest,
    LinkAnalyseRequest,
    LinkResolveRequest,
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
    RequirementRuleLink,
    RequirementRuleResponse,
    RequirementRulesResponse,
    RuleAnalyseRequest,
    RuleConflict,
    RuleFrLink,
    RuleFrsResponse,
    RuleMatchStatus,
    RuleOverrideRequest,
    RuleRef,
    RuleResolveRequest,
)
from ..services.analysis_service import (
    LINK_ERRORS,
    LINKING,
    RULE_ERRORS,
    RULE_MATCHING,
    analysis_kind,
    reanalyse_documents,
    run_link_analysis,
    run_rule_matching,
)
from ..services.requirements.requirement_chat_service import answer_question
from ..services.requirements.requirement_link_service import sync_fr_rule_conflicts, words
from ..services.requirements.requirement_note_service import add_note
from ..services.requirements.requirement_wording_service import lint_requirement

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
        requirements=[
            RequirementResponse(**row, wording=lint_requirement(row))
            for row in list_project_requirements(project_id, user["id"])
        ],
        documents=_documents(project_id, user["id"]),
    )


def _ref(row: dict) -> RequirementRefResponse:
    return RequirementRefResponse(id=row["id"], code=row["code"], title=row["title"], kind=row["kind"], filename=row["filename"])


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
                {key: row[key] for key in ("id", "document_id", "source", "status", "filename", "code", "title", "text", "kind", "priority", "position", "chunk_ids")}
                for row in rows
            ],
            "links": [{key: link[key] for key in ("id", "source_id", "target_id", "relation", "explanation")} for link in links],
        }
        return _attachment(f"{stem}-requirements", "json", json.dumps(payload, ensure_ascii=False, indent=2, default=str), "application/json")
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    if format == "csv":
        writer.writerow(["id", "code", "title", "kind", "priority", "source", "status", "filename", "text", "chunk_ids"])
        for row in rows:
            writer.writerow([row["id"], row["code"], row["title"], row["kind"], row["priority"], row["source"], row["status"], row["filename"], row["text"], " ".join(str(chunk) for chunk in row["chunk_ids"])])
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
        links=[RequirementLinkResponse(**row) for row in list_requirement_links(project_id, user_id, include_fr_rule=False)],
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
        if force or count_unanalysed_requirements(project_id):
            LINKING.add(project_id)
            LINK_ERRORS.pop(project_id, None)
            background_tasks.add_task(run_link_analysis, project_id, user["id"], force)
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
            RequirementRefResponse(id=row["id"], code=row["code"], title=row["title"], kind=row["kind"], filename=row["filename"])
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


@router.post("/notes", response_model=RequirementNoteResponse, status_code=status.HTTP_201_CREATED)
def create_note(project_id: int, payload: RequirementNoteRequest, user: dict = Depends(current_user)) -> RequirementNoteResponse:
    project = _verify_project_access(project_id, user["id"])
    if analysis_kind(project["expert"]) != "requirements":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only Requirement projects keep requirement notes.")
    if not payload.text.strip():
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Write the requirement first.")
    result = add_note(
        project_id, user["id"], payload.text, payload.kind, payload.code, payload.title, get_user_settings(user["id"])
    )
    return RequirementNoteResponse(
        requirement=RequirementResponse(**result["requirement"], wording=lint_requirement(result["requirement"])),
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


@router.post("/rules/analyse", response_model=RuleMatchStatus, status_code=status.HTTP_202_ACCEPTED)
def analyse_rules(
    project_id: int,
    background_tasks: BackgroundTasks,
    payload: RuleAnalyseRequest | None = None,
    user: dict = Depends(current_user),
) -> RuleMatchStatus:
    project = _verify_project_access(project_id, user["id"])
    if analysis_kind(project["expert"]) != "requirements":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only Requirement projects match requirements against rules.")
    force = bool(payload and payload.force)
    if project_id not in RULE_MATCHING:
        if force:
            reset_rule_matching(project_id)
        if count_unmatched_requirements(project_id):
            RULE_MATCHING.add(project_id)
            RULE_ERRORS.pop(project_id, None)
            background_tasks.add_task(run_rule_matching, project_id, user["id"], force)
    return _rule_status(project_id)


def _rule_status(project_id: int) -> RuleMatchStatus:
    return RuleMatchStatus(pending=count_unmatched_requirements(project_id), running=project_id in RULE_MATCHING, error=RULE_ERRORS.get(project_id, ""))


def _rule_link(row: dict) -> RequirementRuleLink:
    return RequirementRuleLink(
        edge_id=row["id"],
        scope=row["scope"],
        strength=row["strength"],
        rationale=row["rationale"],
        origin=row["origin"],
        status=row["status"],
        overridden=bool(row.get("overridden")),
        rule=RuleRef(id=row["rule_id"], code=row["rule_code"], title=row["rule_title"], text=row["rule_text"], kind=row["rule_kind"]),
    )


def _rule_conflicts(project_id: int, user_id: int, fr: dict, rows: list[dict], globals_: list[dict]) -> list[RuleConflict]:
    """Relations that matter for this FR: it or two of its rules disagree.

    Duplicates and pure refinements are deliberately left out; a developer writing one
    feature should only be interrupted when two rules ask for different things.
    """
    active = {row["rule_id"]: row for row in [*rows, *globals_] if row["status"] == "active"}
    if not active:
        return []
    conflicts = []
    for link in list_requirement_links(project_id, user_id):
        if link["resolution"]:
            continue
        if link.get("kind") == "fr_rule":
            if link["source_id"] != fr["id"] or link["target_id"] not in active:
                continue
            if link["relation"] != "contradiction" and not link["needs_reconcile"]:
                continue
            conflicts.append(RuleConflict(
                link_id=link["id"],
                kind="fr_rule",
                relation=link["relation"],
                explanation=link["explanation"],
                needs_reconcile=link["needs_reconcile"],
                source=_requirement_ref(fr),
                target=_rule_link(active[link["target_id"]]).rule,
            ))
            continue
        if link["source_id"] not in active or link["target_id"] not in active:
            continue
        if link["relation"] != "contradiction" and not link["needs_reconcile"]:
            continue
        conflicts.append(RuleConflict(
            link_id=link["id"],
            kind="rules",
            relation=link["relation"],
            explanation=link["explanation"],
            needs_reconcile=link["needs_reconcile"],
            source=_rule_link(active[link["source_id"]]).rule,
            target=_rule_link(active[link["target_id"]]).rule,
        ))
    conflicts.sort(key=lambda conflict: (0 if conflict.relation == "contradiction" else 1, conflict.link_id))
    return conflicts


def _requirement_ref(row: dict) -> RuleRef:
    return RuleRef(id=row["id"], code=row["code"], title=row["title"], text=row["text"], kind=row["kind"])


@router.get("/rules", response_model=RuleFrsResponse)
def get_rule_frs(project_id: int, rule_id: int, user: dict = Depends(current_user)) -> RuleFrsResponse:
    _verify_project_access(project_id, user["id"])
    rule = find_requirement(rule_id, project_id, user["id"])
    if not rule:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
    links = []
    for row in list_rule_frs(project_id, user["id"], rule_id):
        fr = None
        if row["fr_id"] is not None:
            fr = RuleRef(id=row["fr_id"], code=row["fr_code"], title=row["fr_title"], text=row["fr_text"], kind=row["fr_kind"])
        links.append(RuleFrLink(edge_id=row["id"], scope=row["scope"], strength=row["strength"], rationale=row["rationale"], origin=row["origin"], status=row["status"], fr=fr))
    return RuleFrsResponse(rule=_requirement_ref(rule), links=links)


@router.get("/{requirement_id}/rules", response_model=RequirementRulesResponse)
def get_requirement_rules(project_id: int, requirement_id: int, user: dict = Depends(current_user)) -> RequirementRulesResponse:
    _verify_project_access(project_id, user["id"])
    fr = find_requirement(requirement_id, project_id, user["id"])
    if not fr:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Requirement not found")
    rows = list_fr_rules(project_id, user["id"], requirement_id, include_dismissed=True)
    global_rows = list_global_rules(project_id, user["id"], include_dismissed=True)
    overrides = list_rule_overrides(project_id, requirement_id)
    for row in global_rows:
        if overrides.get(row["rule_id"]) == "dismissed":
            row["status"] = "dismissed"
            row["overridden"] = True
    status_row = _rule_status(project_id)
    return RequirementRulesResponse(
        fr=_requirement_ref(fr),
        global_rules=[_rule_link(row) for row in global_rows],
        rules=[_rule_link(row) for row in rows],
        conflicts=_rule_conflicts(project_id, user["id"], fr, rows, global_rows),
        pending=status_row.pending,
        running=status_row.running,
        error=status_row.error,
    )


@router.get("/rules/global", response_model=RequirementRulesResponse)
def get_global_rules(project_id: int, user: dict = Depends(current_user)) -> RequirementRulesResponse:
    """Project-wide rules, read once for the whole project rather than per requirement.

    They are the same list for every functional requirement, so repeating them inside each
    one made unrelated requirements look as if they had fifteen rules of their own.
    """
    _verify_project_access(project_id, user["id"])
    status_row = _rule_status(project_id)
    return RequirementRulesResponse(
        global_rules=[_rule_link(row) for row in list_global_rules(project_id, user["id"], include_dismissed=True)],
        pending=status_row.pending,
        running=status_row.running,
        error=status_row.error,
    )


@router.patch("/rules/{edge_id}", response_model=RequirementRuleResponse)
def resolve_rule(project_id: int, edge_id: int, payload: RuleResolveRequest, user: dict = Depends(current_user)) -> RequirementRuleResponse:
    _verify_project_access(project_id, user["id"])
    row = resolve_requirement_rule(edge_id, project_id, user["id"], payload.strength, payload.status)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule link not found")
    return RequirementRuleResponse(
        id=row["id"],
        fr_id=row["fr_id"],
        rule_id=row["rule_id"],
        scope=row["scope"],
        strength=row["strength"],
        rationale=row["rationale"],
        origin=row["origin"],
        status=row["status"],
        rule_code=row["rule_code"],
        rule_title=row["rule_title"],
        rule_text=row["rule_text"],
        rule_kind=row["rule_kind"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


@router.patch("/{requirement_id}/rules/overrides/{rule_id}", response_model=RequirementRuleLink)
def override_global_rule(
    project_id: int,
    requirement_id: int,
    rule_id: int,
    payload: RuleOverrideRequest,
    user: dict = Depends(current_user),
) -> RequirementRuleLink:
    """Ignore or restore a project-wide rule for this FR without touching other FRs."""
    _verify_project_access(project_id, user["id"])
    if not find_requirement(requirement_id, project_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Requirement not found")
    if not set_requirement_rule_override(project_id, user["id"], requirement_id, rule_id, payload.status):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only project-wide rules can be overridden for one requirement.",
        )
    sync_fr_rule_conflicts(project_id)
    row = next(
        (entry for entry in list_global_rules(project_id, user["id"], include_dismissed=True) if entry["rule_id"] == rule_id),
        None,
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
    if payload.status == "dismissed":
        row["status"] = "dismissed"
        row["overridden"] = True
    return _rule_link(row)


@router.delete("/rule-library/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rule(project_id: int, rule_id: int, user: dict = Depends(current_user)) -> Response:
    """Delete a rule from the project, including every FR edge and relation."""
    _verify_project_access(project_id, user["id"])
    if not delete_requirement_rule(rule_id, project_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{requirement_id}/similar", response_model=list[RequirementRefResponse])
def get_similar(project_id: int, requirement_id: int, user: dict = Depends(current_user)) -> list[RequirementRefResponse]:
    _verify_project_access(project_id, user["id"])
    if not find_requirement(requirement_id, project_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Requirement not found")
    rows = [
        row for row in list_project_requirement_rows(project_id)
        if row["status"] == "active" and (row["kind"] != "functional" or row["confirmed_at"])
    ]
    by_id = {row["id"]: row for row in rows}
    target = by_id.get(requirement_id)
    if not target:
        return []
    linked = set()
    for link in list_requirement_links(project_id, user["id"]):
        if requirement_id in (link["source_id"], link["target_id"]):
            linked.add(link["source_id"])
            linked.add(link["target_id"])
    candidates = []
    if target["embedded"]:
        candidates.extend(embedding_neighbours(project_id, requirement_id, 8))
    own = words(target["text"]) | words(target["title"])
    scored = []
    for row in rows:
        if row["id"] == requirement_id or not own:
            continue
        other = words(row["text"]) | words(row["title"])
        shared = own & other
        score = len(shared) / len(own | other) if other else 0.0
        if len(shared) >= 2 and score >= 0.15:
            scored.append((score, -row["id"], row["id"]))
    candidates.extend(entry[2] for entry in sorted(scored, reverse=True)[:5])
    chosen = []
    for candidate in candidates:
        if candidate == requirement_id or candidate in linked or candidate in chosen or candidate not in by_id:
            continue
        chosen.append(candidate)
        if len(chosen) >= 6:
            break
    return [_ref(by_id[candidate]) for candidate in chosen]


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
