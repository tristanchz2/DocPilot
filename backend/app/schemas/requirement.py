from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from .chat import ChatMessageItem, ChatSourceItem
from .study import BIGINT_MAX

RequirementKind = Literal["functional", "non_functional", "business_rule", "constraint", "other"]


RequirementSource = Literal["document", "note"]


class RequirementResponse(BaseModel):
    id: int
    project_id: int
    document_id: Optional[int] = None
    source: RequirementSource = "document"
    status: Literal["active", "superseded"] = "active"
    superseded_by: Optional[int] = None
    filename: str
    code: str
    title: str
    text: str
    kind: RequirementKind
    priority: str
    feature: str
    position: int
    chunk_ids: list[int]
    created_at: datetime


class RequirementDocumentStatus(BaseModel):
    document_id: int
    filename: str
    status: str
    processing_stage: str
    error_message: Optional[str] = None
    role: str = "update"
    count: int


class RequirementListResponse(BaseModel):
    requirements: list[RequirementResponse]
    documents: list[RequirementDocumentStatus]


class AnalyseRequest(BaseModel):
    document_ids: Optional[list[int]] = Field(default=None, max_length=40)

    def ids(self) -> Optional[list[int]]:
        if self.document_ids is None:
            return None
        return [document_id for document_id in self.document_ids if 1 <= document_id <= BIGINT_MAX]


RequirementRelation = Literal["duplicate", "refinement", "contradiction"]


Resolution = Literal["", "keep_source", "keep_target", "both", "dismissed"]


class RequirementLinkResponse(BaseModel):
    id: int
    source_id: int
    target_id: int
    relation: RequirementRelation
    explanation: str
    resolution: str = ""
    resolution_note: str = ""
    resolved_at: Optional[datetime] = None
    created_at: datetime


class LinkResolveRequest(BaseModel):
    resolution: Resolution
    note: str = Field(default="", max_length=500)


class QualityIssue(BaseModel):
    rule: str
    severity: Literal["high", "medium", "low"]
    detail: str
    words: list[str] = Field(default_factory=list)


class QualityItem(BaseModel):
    requirement_id: int
    code: str
    title: str
    kind: RequirementKind
    feature: str
    issues: list[QualityIssue]


class QualityReport(BaseModel):
    checked: int
    flagged: int
    score: int
    by_rule: dict[str, int]
    items: list[QualityItem]


class QuestionsRequest(BaseModel):
    feature: str = Field(default="", max_length=80)


class StakeholderQuestion(BaseModel):
    question: str
    about: str = ""
    why: str = ""


class QuestionsResponse(BaseModel):
    feature: str
    questions: list[StakeholderQuestion]


class RequirementLinksResponse(BaseModel):
    links: list[RequirementLinkResponse]
    pending: int
    running: bool = False
    error: str = ""


class LinkAnalyseRequest(BaseModel):
    force: bool = False


class RequirementAskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    history: list[ChatMessageItem] = Field(default_factory=list, max_length=20)


class RequirementRefResponse(BaseModel):
    id: int
    code: str
    title: str
    kind: RequirementKind
    feature: str
    filename: str


class RequirementAnswerResponse(BaseModel):
    answer: str
    answer_path: str
    sources: list[ChatSourceItem] = Field(default_factory=list)
    requirements: list[RequirementRefResponse] = Field(default_factory=list)
    model: str
    provider: str


class RequirementNoteRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1200)
    title: str = Field(default="", max_length=120)
    code: str = Field(default="", max_length=40)
    kind: str = Field(default="functional", max_length=40)
    feature: str = Field(default="", max_length=80)


class RequirementNoteResponse(BaseModel):
    requirement: RequirementResponse
    links: list[RequirementLinkResponse]
    checked: bool
    error: str = ""


class VersionCounts(BaseModel):
    requirements: int
    superseded: int = 0
    added: int
    removed: int
    changed: int
    links_added: int
    decided: int


class VersionRow(BaseModel):
    code: str = ""
    title: str = ""
    text: str = ""
    kind: str = ""
    feature: str = ""
    filename: str = ""
    source: str = "document"


class VersionChange(BaseModel):
    code: str = ""
    title: str = ""
    filename: str = ""
    fields: list[str]
    before: dict[str, str]
    after: dict[str, str]


class VersionLinkChange(BaseModel):
    relation: str
    a: str
    b: str
    explanation: str = ""
    resolution: str = ""
    note: str = ""


class VersionDiff(BaseModel):
    added: list[VersionRow] = Field(default_factory=list)
    removed: list[VersionRow] = Field(default_factory=list)
    changed: list[VersionChange] = Field(default_factory=list)
    links_added: list[VersionLinkChange] = Field(default_factory=list)
    links_removed: list[VersionLinkChange] = Field(default_factory=list)
    decided: list[VersionLinkChange] = Field(default_factory=list)
    reopened: list[VersionLinkChange] = Field(default_factory=list)
    superseded: list[VersionRow] = Field(default_factory=list)
    reinstated: list[VersionRow] = Field(default_factory=list)


class RequirementVersionSummary(BaseModel):
    id: int
    number: int
    trigger: str
    label: str
    created_at: datetime
    counts: VersionCounts


class SnapshotRequirement(BaseModel):
    id: int
    document_id: Optional[int] = None
    filename: str = ""
    source: str = "document"
    status: str = "active"
    superseded_by: Optional[int] = None
    code: str = ""
    title: str = ""
    text: str = ""
    kind: str = ""
    priority: str = ""
    feature: str = ""


class SnapshotLink(BaseModel):
    source_id: int
    target_id: int
    relation: str
    explanation: str = ""
    resolution: str = ""
    resolution_note: str = ""


class RequirementVersionDetail(RequirementVersionSummary):
    diff: VersionDiff
    requirements: list[SnapshotRequirement]
    links: list[SnapshotLink]


class RequirementChunkResponse(BaseModel):
    id: int
    document_id: int
    filename: str
    chunk_index: int
    content: str
    token_count: int


class ChangeCounts(BaseModel):
    decisions: int = 0
    notes: int = 0
    requirements: int = 0
    relations: int = 0


class VersionBase(BaseModel):
    id: int
    number: int
    label: str
    created_at: datetime


class PendingChanges(BaseModel):
    base: Optional[VersionBase] = None
    diff: VersionDiff
    counts: ChangeCounts
    total: int
    pending_link_ids: list[int] = Field(default_factory=list)
    pending_note_ids: list[int] = Field(default_factory=list)
    has_file_changes: bool = False
    requirements: list[SnapshotRequirement] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class CommitRequest(BaseModel):
    label: str = Field("", max_length=120)


class ReviewLink(BaseModel):
    link: RequirementLinkResponse
    other: RequirementRefResponse


class ReviewItem(BaseModel):
    requirement: RequirementResponse
    outcome: Literal["new", "duplicate", "refinement", "contradiction"]
    reviewed: bool
    links: list[ReviewLink] = Field(default_factory=list)


class DocumentReview(BaseModel):
    document_id: int
    filename: str
    status: str
    total: int
    reviewed: int
    items: list[ReviewItem] = Field(default_factory=list)


class ReviewResponse(BaseModel):
    base: list[RequirementDocumentStatus] = Field(default_factory=list)
    documents: list[DocumentReview] = Field(default_factory=list)
