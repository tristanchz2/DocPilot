from datetime import datetime
from typing import Annotated, Literal, Optional
from pydantic import BaseModel, Field

StudyKind = Literal["flashcard", "quiz"]
FlashcardRating = Literal["again", "hard", "good", "easy"]
BIGINT_MAX = 2**63 - 1
MAX_CONCEPTS_PER_REQUEST = 20

RowId = Annotated[int, Field(ge=1, le=BIGINT_MAX)]


class StudyGenerateRequest(BaseModel):
    kind: StudyKind
    concept_ids: Optional[list[RowId]] = Field(default=None, max_length=MAX_CONCEPTS_PER_REQUEST)
    count: int = Field(default=5, ge=1, le=20)


class StudySource(BaseModel):
    chunk_id: int
    document_id: int
    filename: str
    chunk_index: int
    content: str


class StudyItemStats(BaseModel):
    attempts: int
    correct: int
    last_correct: Optional[bool] = None
    last_attempt_at: Optional[datetime] = None


class StudyItemResponse(BaseModel):
    id: int
    project_id: int
    concept_id: int
    concept_name: str
    kind: StudyKind
    payload: dict
    sources: list[StudySource]
    stats: StudyItemStats
    starred: bool = False
    mistake: bool = False
    reviewed_at: Optional[datetime] = None
    verified: bool = False
    verification: str = ""
    created_at: datetime


class StudyGenerateResponse(BaseModel):
    items: list[StudyItemResponse]
    dropped: int = 0
    checked: bool = True


class ConceptReviewRequest(BaseModel):
    force: bool = False


class ConceptReviewResponse(BaseModel):
    concept_id: int
    text: str
    based_on: int
    wrong_count: int
    created_at: datetime


class StudyItemUpdateRequest(BaseModel):
    starred: Optional[bool] = None
    mistake: Optional[bool] = None


class StudyAttemptRequest(BaseModel):
    selected: Optional[int] = None
    rating: Optional[FlashcardRating] = None


class StudyAttemptResponse(BaseModel):
    correct: bool
    answer: Optional[int] = None
    explanation: Optional[str] = None
    item: StudyItemResponse


class ConceptProgressResponse(BaseModel):
    concept_id: int
    name: str
    chunk_count: int
    flashcards: int
    quizzes: int
    attempts: int
    correct: int
    mastery: Optional[float] = None
    last_attempt_at: Optional[datetime] = None


class StudyReviewedRequest(BaseModel):
    reviewed: bool = Field(strict=True)
