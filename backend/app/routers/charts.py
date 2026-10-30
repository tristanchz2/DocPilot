import logging

from fastapi import APIRouter, Depends, HTTPException, status

from ..database import find_project_by_id, get_user_settings
from ..dependencies import current_user
from ..schemas.chart import ChartRequest, ChartResponse, TableSummary
from ..services.visualization.chart_service import NoTableError, build_chart
from ..services.visualization.table_service import project_tables

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{project_id}", tags=["charts"])


def _verify_project_access(project_id: int, user_id: int):
    project = find_project_by_id(project_id, user_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


@router.get("/tables", response_model=list[TableSummary])
def get_tables(project_id: int, user: dict = Depends(current_user)) -> list[TableSummary]:
    _verify_project_access(project_id, user["id"])
    return [
        TableSummary(
            document_id=table["document_id"],
            filename=table["filename"],
            index=table["index"],
            title=table["title"],
            header=table["header"],
            numeric=table["numeric"],
            rows=len(table["rows"]),
            chunk_index=table["chunk_index"],
        )
        for table in project_tables(project_id, user["id"])
    ]


@router.post("/charts", response_model=ChartResponse)
def make_chart(project_id: int, payload: ChartRequest, user: dict = Depends(current_user)) -> ChartResponse:
    _verify_project_access(project_id, user["id"])
    try:
        chart = build_chart(
            project_id, user["id"], payload.question, get_user_settings(user["id"]), payload.document_id, payload.table_index
        )
    except NoTableError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except RuntimeError as exc:
        logger.warning("Chart failed for project %s: %s", project_id, exc)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return ChartResponse(**chart)
