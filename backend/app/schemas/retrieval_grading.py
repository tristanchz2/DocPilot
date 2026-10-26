"""Retrieval assessments are separate from answer verification and ranking scores."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class PassageGrade(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    document_id: int = Field(ge=1)
    chunk_index: int = Field(ge=0)
    relevance: Literal["relevant", "partial", "irrelevant"]


class GradingReply(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    coverage: Literal["sufficient", "partial", "insufficient"]
    summary: str = Field(min_length=1, max_length=240)
    passages: list[PassageGrade] = Field(max_length=20)
    missing_aspects: list[str] = Field(max_length=3)
    suggested_query: str = Field(default="", max_length=240)


class RetrievalGrade(BaseModel):
    coverage: Literal["sufficient", "partial", "insufficient", "unavailable"]
    summary: str
    passages: list[PassageGrade] = Field(default_factory=list)
    missing_aspects: list[str] = Field(default_factory=list)
    suggested_query: str = ""
    graded_passages: int = 0
    total_passages: int = 0
    reason: str = "graded"
