from typing import Literal, Optional

from pydantic import BaseModel, Field

from .study import BIGINT_MAX

ChartForm = Literal["bar", "grouped_bar", "line", "stat"]


class ChartRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    document_id: Optional[int] = Field(default=None, ge=1, le=BIGINT_MAX)
    table_index: Optional[int] = Field(default=None, ge=0, le=10000)


class ChartAxis(BaseModel):
    name: str
    values: list[str]


class ChartSeries(BaseModel):
    name: str
    values: list[Optional[float]]


class ChartSource(BaseModel):
    document_id: int
    filename: str
    table_index: int
    table_title: str
    chunk_index: int
    rows: int
    header: list[str]
    table: list[list[str]]


class ChartResponse(BaseModel):
    title: str
    form: ChartForm
    x: ChartAxis
    series: list[ChartSeries]
    note: str = ""
    source: ChartSource


class TableSummary(BaseModel):
    document_id: int
    filename: str
    index: int
    title: str
    header: list[str]
    numeric: list[str]
    rows: int
    chunk_index: int
