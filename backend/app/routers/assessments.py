import logging
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Path, Response, UploadFile, status

from ..database import (
    create_assessment,
    create_assessment_attempt,
    delete_assessment,
    find_project_by_id,
    get_assessment,
    get_assessment_attempt,
    get_chunks_by_ids,
    get_user_settings,
    list_assessment_attempts,
    list_assessment_questions,
    list_assessments,
    save_attempt_answers,
    submit_attempt,
)
from ..dependencies import current_user
from ..schemas.assessment import (
    AssessmentCreateRequest,
    AssessmentDetail,
    AssessmentSummary,
    AttemptAnswersRequest,
    AttemptResponse,
    AttemptSummary,
    QuestionMarked,
    QuestionPublic,
    QuestionSource,
    TemplateParseResponse,
)
from ..schemas.study import BIGINT_MAX
from ..services.academic.assessment_service import (
    AssessmentGenerationError,
    generate_assessment,
    is_late,
    mark_written,
    objective_mark,
    parse_template,
    public_payload,
)
from ..services.llm.llm_json import JsonReplyError
from ..services.preprocessing import PreprocessingError, run_preprocessing

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{project_id}/study/assessments", tags=["assessments"])

RowId = Annotated[int, Path(ge=1, le=BIGINT_MAX)]
MAX_TEMPLATE_BYTES = 20 * 1024 * 1024


def _verify_project_access(project_id: int, user_id: int):
    project = find_project_by_id(project_id, user_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


def _require_assessment(assessment_id: int, project_id: int, user_id: int) -> dict:
    row = get_assessment(assessment_id, project_id, user_id)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assessment not found")
    return row


def _require_attempt(attempt_id: int, assessment_id: int, user_id: int) -> dict:
    row = get_assessment_attempt(attempt_id, assessment_id, user_id)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attempt not found")
    return row


def _attempt_summary(row: dict) -> AttemptSummary:
    return AttemptSummary(
        id=row["id"], status=row["status"], started_at=row["started_at"], submitted_at=row["submitted_at"],
        score=float(row["score"]) if row["score"] is not None else None, total=row["total"], late=row["late"],
    )


def _summary(row: dict, user_id: int) -> AssessmentSummary:
    attempts = list_assessment_attempts(row["id"], user_id)
    return AssessmentSummary(
        id=row["id"], title=row["title"], source=row["source"], template_name=row["template_name"], status=row["status"],
        error_message=row["error_message"], duration_minutes=row["duration_minutes"], question_count=row["question_count"],
        total_marks=row["total_marks"], dropped=row["dropped"], checked=row["checked"], created_at=row["created_at"],
        attempts=len(attempts), latest_attempt=_attempt_summary(attempts[0]) if attempts else None,
    )


def _public(question: dict) -> QuestionPublic:
    return QuestionPublic(
        id=question["id"], position=question["position"], section=question["section"], kind=question["kind"], marks=question["marks"],
        concept_name=question["concept_name"], payload=public_payload(question["kind"], question["payload"]),
    )


def _detail(row: dict, user_id: int) -> AssessmentDetail:
    questions = list_assessment_questions(row["id"]) if row["status"] == "ready" else []
    return AssessmentDetail(**_summary(row, user_id).model_dump(), blueprint=row["blueprint"], questions=[_public(question) for question in questions])


def _attempt_response(attempt: dict, assessment: dict, project_id: int) -> AttemptResponse:
    questions = list_assessment_questions(assessment["id"])
    marked = attempt["status"] == "marked" or attempt["status"] == "submitted"
    passages = get_chunks_by_ids(project_id, sorted({chunk for question in questions for chunk in question["sources"]})) if marked else {}
    rows = []
    for question in questions:
        public = _public(question)
        if not marked:
            rows.append(QuestionMarked(**public.model_dump(), answer=attempt["answers"].get(str(question["id"]), "")))
            continue
        verdict = attempt["marking"].get(str(question["id"]), {})
        rows.append(
            QuestionMarked(
                **public.model_dump(),
                answer=attempt["answers"].get(str(question["id"]), ""),
                correct=verdict.get("correct"),
                awarded=verdict.get("awarded"),
                feedback=verdict.get("feedback", ""),
                sources=[
                    QuestionSource(chunk_id=chunk, filename=passages[chunk]["filename"], chunk_index=passages[chunk]["chunk_index"], content=passages[chunk]["content"])
                    for chunk in question["sources"] if chunk in passages
                ],
                verified=question["verified"],
                verification=question["verification"],
            )
        )
        rows[-1].payload = dict(question["payload"])
    return AttemptResponse(
        id=attempt["id"], assessment_id=attempt["assessment_id"], status=attempt["status"], started_at=attempt["started_at"],
        deadline=attempt["deadline"], submitted_at=attempt["submitted_at"], answers=dict(attempt["answers"]),
        score=float(attempt["score"]) if attempt["score"] is not None else None, total=attempt["total"], late=attempt["late"],
        marking_error=attempt["marking_error"], questions=rows,
    )


@router.post("", response_model=AssessmentDetail, status_code=status.HTTP_201_CREATED)
def create(project_id: int, payload: AssessmentCreateRequest, background_tasks: BackgroundTasks, user: dict = Depends(current_user)) -> AssessmentDetail:
    _verify_project_access(project_id, user["id"])
    blueprint = payload.blueprint.model_dump()
    title = payload.blueprint.title.strip() or (f"From {payload.template_name}" if payload.template_name else f"Mock assessment {datetime.now(timezone.utc):%Y-%m-%d %H:%M}")
    row = create_assessment(project_id, user["id"], title, payload.source, payload.template_name.strip(), blueprint, payload.blueprint.duration_minutes)
    background_tasks.add_task(generate_assessment, row["id"], project_id, user["id"], blueprint, get_user_settings(user["id"]))
    return _detail(_require_assessment(row["id"], project_id, user["id"]), user["id"])


@router.post("/template", response_model=TemplateParseResponse)
def read_template(project_id: int, file: UploadFile = File(...), user: dict = Depends(current_user)) -> TemplateParseResponse:
    _verify_project_access(project_id, user["id"])
    filename = file.filename or "template"
    data = file.file.read(MAX_TEMPLATE_BYTES + 1)
    if len(data) > MAX_TEMPLATE_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Templates can be at most 20 MB.")
    settings = get_user_settings(user["id"])
    try:
        markdown = run_preprocessing(filename, data, user["id"], settings).markdown
        blueprint, notes = parse_template(markdown, filename, settings)
    except PreprocessingError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    except (AssessmentGenerationError, JsonReplyError, RuntimeError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return TemplateParseResponse(blueprint=blueprint, template_name=filename, notes=notes)


@router.get("", response_model=list[AssessmentSummary])
def list_all(project_id: int, user: dict = Depends(current_user)) -> list[AssessmentSummary]:
    _verify_project_access(project_id, user["id"])
    return [_summary(row, user["id"]) for row in list_assessments(project_id, user["id"])]


@router.get("/{assessment_id}", response_model=AssessmentDetail)
def get_one(project_id: int, assessment_id: RowId, user: dict = Depends(current_user)) -> AssessmentDetail:
    _verify_project_access(project_id, user["id"])
    return _detail(_require_assessment(assessment_id, project_id, user["id"]), user["id"])


@router.delete("/{assessment_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove(project_id: int, assessment_id: RowId, user: dict = Depends(current_user)):
    _verify_project_access(project_id, user["id"])
    if not delete_assessment(assessment_id, project_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assessment not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{assessment_id}/attempts", response_model=AttemptResponse, status_code=status.HTTP_201_CREATED)
def start_attempt(project_id: int, assessment_id: RowId, user: dict = Depends(current_user)) -> AttemptResponse:
    _verify_project_access(project_id, user["id"])
    assessment = _require_assessment(assessment_id, project_id, user["id"])
    if assessment["status"] != "ready":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This assessment isn't ready to take yet.")
    attempt = create_assessment_attempt(assessment_id, user["id"], assessment["total_marks"], assessment["duration_minutes"])
    return _attempt_response(attempt, assessment, project_id)


@router.get("/{assessment_id}/attempts", response_model=list[AttemptSummary])
def list_attempts(project_id: int, assessment_id: RowId, user: dict = Depends(current_user)) -> list[AttemptSummary]:
    _verify_project_access(project_id, user["id"])
    _require_assessment(assessment_id, project_id, user["id"])
    return [_attempt_summary(row) for row in list_assessment_attempts(assessment_id, user["id"])]


@router.get("/{assessment_id}/attempts/{attempt_id}", response_model=AttemptResponse)
def get_attempt(project_id: int, assessment_id: RowId, attempt_id: RowId, user: dict = Depends(current_user)) -> AttemptResponse:
    _verify_project_access(project_id, user["id"])
    assessment = _require_assessment(assessment_id, project_id, user["id"])
    return _attempt_response(_require_attempt(attempt_id, assessment_id, user["id"]), assessment, project_id)


@router.patch("/{assessment_id}/attempts/{attempt_id}", response_model=AttemptResponse)
def save_answers(project_id: int, assessment_id: RowId, attempt_id: RowId, payload: AttemptAnswersRequest, user: dict = Depends(current_user)) -> AttemptResponse:
    _verify_project_access(project_id, user["id"])
    assessment = _require_assessment(assessment_id, project_id, user["id"])
    attempt = _require_attempt(attempt_id, assessment_id, user["id"])
    if attempt["status"] != "in_progress":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This attempt has already been submitted.")
    saved = save_attempt_answers(attempt_id, payload.answers)
    return _attempt_response(saved or attempt, assessment, project_id)


def _mark(attempt: dict, assessment: dict, project_id: int, answers: dict[str, str], user_id: int) -> dict:
    questions = list_assessment_questions(assessment["id"])
    marking = dict(attempt["marking"])
    for question in questions:
        if question["kind"] in ("mcq", "true_false"):
            marking[str(question["id"])] = objective_mark(question, answers.get(str(question["id"]), ""))
    written = [question for question in questions if question["kind"] in ("short", "long") and str(question["id"]) not in marking]
    passages = get_chunks_by_ids(project_id, sorted({chunk for question in written for chunk in question["sources"]}))
    results, error = mark_written(written, answers, passages, get_user_settings(user_id))
    for question_id, verdict in results.items():
        marking[str(question_id)] = verdict
    complete = all(str(question["id"]) in marking for question in questions)
    score = round(sum(float(verdict.get("awarded") or 0) for verdict in marking.values()), 2) if complete else None
    submitted_at = attempt["submitted_at"] or datetime.now(timezone.utc)
    late = attempt["late"] or is_late(attempt["deadline"], submitted_at)
    return submit_attempt(attempt["id"], answers, marking, score, late, "" if complete else error, "marked" if complete else "submitted")


@router.post("/{assessment_id}/attempts/{attempt_id}/submit", response_model=AttemptResponse)
def submit(project_id: int, assessment_id: RowId, attempt_id: RowId, payload: AttemptAnswersRequest, user: dict = Depends(current_user)) -> AttemptResponse:
    _verify_project_access(project_id, user["id"])
    assessment = _require_assessment(assessment_id, project_id, user["id"])
    attempt = _require_attempt(attempt_id, assessment_id, user["id"])
    if attempt["status"] != "in_progress":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This attempt has already been submitted.")
    answers = {**attempt["answers"], **payload.answers}
    return _attempt_response(_mark(attempt, assessment, project_id, answers, user["id"]), assessment, project_id)


@router.post("/{assessment_id}/attempts/{attempt_id}/mark", response_model=AttemptResponse)
def mark_again(project_id: int, assessment_id: RowId, attempt_id: RowId, user: dict = Depends(current_user)) -> AttemptResponse:
    _verify_project_access(project_id, user["id"])
    assessment = _require_assessment(assessment_id, project_id, user["id"])
    attempt = _require_attempt(attempt_id, assessment_id, user["id"])
    if attempt["status"] == "in_progress":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Submit the attempt before marking it.")
    if attempt["status"] == "marked":
        return _attempt_response(attempt, assessment, project_id)
    return _attempt_response(_mark(attempt, assessment, project_id, dict(attempt["answers"]), user["id"]), assessment, project_id)
