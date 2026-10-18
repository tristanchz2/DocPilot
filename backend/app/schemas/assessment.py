from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

QuestionKind = Literal["mcq", "true_false", "short", "long"]
AssessmentSource = Literal["builder", "template"]
AssessmentStatus = Literal["generating", "ready", "failed"]
AttemptStatus = Literal["in_progress", "submitted", "marked"]

MAX_SECTIONS = 10
MAX_PER_SECTION = 20


class BlueprintSection(BaseModel):
    kind: QuestionKind
    count: int = Field(ge=1, le=MAX_PER_SECTION)
    marks: int = Field(default=1, ge=1, le=20)
    title: str = Field(default="", max_length=120)
    instructions: str = Field(default="", max_length=300)
    options: int = Field(default=4, ge=2, le=6)
    word_limit: Optional[int] = Field(default=None, ge=10, le=2000)
    concept_ids: Optional[list[int]] = Field(default=None, max_length=20)


class Blueprint(BaseModel):
    title: str = Field(default="", max_length=200)
    duration_minutes: int = Field(default=0, ge=0, le=240)
    sections: list[BlueprintSection] = Field(min_length=1, max_length=MAX_SECTIONS)


class AssessmentCreateRequest(BaseModel):
    blueprint: Blueprint
    source: AssessmentSource = "builder"
    template_name: str = Field(default="", max_length=255)


class TemplateParseResponse(BaseModel):
    blueprint: Blueprint
    template_name: str
    notes: list[str] = Field(default_factory=list)


class AttemptSummary(BaseModel):
    id: int
    status: AttemptStatus
    started_at: datetime
    submitted_at: Optional[datetime] = None
    score: Optional[float] = None
    total: int
    late: bool = False


class AssessmentSummary(BaseModel):
    id: int
    title: str
    source: AssessmentSource
    template_name: str = ""
    status: AssessmentStatus
    error_message: str = ""
    duration_minutes: int
    question_count: int
    total_marks: int
    dropped: int = 0
    checked: bool = True
    created_at: datetime
    attempts: int = 0
    latest_attempt: Optional[AttemptSummary] = None


class QuestionPublic(BaseModel):
    id: int
    position: int
    section: int
    kind: QuestionKind
    marks: int
    concept_name: str = ""
    payload: dict


class AssessmentDetail(AssessmentSummary):
    blueprint: Blueprint
    questions: list[QuestionPublic] = Field(default_factory=list)


class AttemptAnswersRequest(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)


class QuestionSource(BaseModel):
    chunk_id: int
    filename: str
    chunk_index: int
    content: str


class QuestionMarked(QuestionPublic):
    answer: str = ""
    correct: Optional[bool] = None
    awarded: Optional[float] = None
    feedback: str = ""
    sources: list[QuestionSource] = Field(default_factory=list)
    verified: bool = False
    verification: str = ""


class AttemptResponse(BaseModel):
    id: int
    assessment_id: int
    status: AttemptStatus
    started_at: datetime
    deadline: Optional[datetime] = None
    submitted_at: Optional[datetime] = None
    answers: dict[str, str] = Field(default_factory=dict)
    score: Optional[float] = None
    total: int
    late: bool = False
    marking_error: str = ""
    questions: list[QuestionMarked] = Field(default_factory=list)
