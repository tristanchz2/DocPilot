from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from .chat import ChatMessageItem, ChatSourceItem
from .study import BIGINT_MAX

RequirementKind = Literal["functional", "non_functional", "business_rule", "constraint", "other"]


RequirementSource = Literal["document", "note", "manual", "import"]


class WordingIssue(BaseModel):
    rule: str
    severity: Literal["high", "medium", "low"]
    detail: str
    words: list[str] = Field(default_factory=list)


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
    position: int
    chunk_ids: list[int]
    wording: list[WordingIssue] = Field(default_factory=list)
    confirmed_at: Optional[datetime] = None
    created_at: datetime


class RequirementDocumentStatus(BaseModel):
    document_id: int
    filename: str
    status: str
    processing_stage: str
    error_message: Optional[str] = None
    deleted_at: Optional[datetime] = None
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
    kind: Literal["rule", "fr_rule"] = "rule"
    origin: Literal["model", "deterministic"] = "model"
    explanation: str
    needs_reconcile: bool = False
    resolution: str = ""
    resolution_note: str = ""
    resolved_at: Optional[datetime] = None
    created_at: datetime


class LinkResolveRequest(BaseModel):
    resolution: Resolution
    note: str = Field(default="", max_length=500)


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


class RequirementNoteResponse(BaseModel):
    requirement: RequirementResponse
    links: list[RequirementLinkResponse]
    checked: bool
    error: str = ""


class RequirementChunkResponse(BaseModel):
    id: int
    document_id: int
    filename: str
    chunk_index: int
    content: str
    token_count: int


RuleScope = Literal["fr", "global"]


RuleStrength = Literal["must", "should", "related"]


RuleStatus = Literal["active", "dismissed"]


class RuleRef(BaseModel):
    id: int
    code: str
    title: str
    text: str
    kind: RequirementKind


class RequirementRuleLink(BaseModel):
    edge_id: int
    rule: RuleRef
    scope: RuleScope
    strength: RuleStrength
    rationale: str = ""
    origin: str = "auto"
    status: str = "active"
    overridden: bool = False


class RequirementRuleResponse(BaseModel):
    id: int
    fr_id: Optional[int] = None
    rule_id: int
    scope: RuleScope
    strength: RuleStrength
    rationale: str = ""
    origin: str = "auto"
    status: str = "active"
    rule_code: str = ""
    rule_title: str = ""
    rule_text: str = ""
    rule_kind: RequirementKind
    created_at: datetime
    updated_at: datetime


class RuleFrLink(BaseModel):
    edge_id: int
    scope: RuleScope
    strength: RuleStrength
    rationale: str = ""
    origin: str = "auto"
    status: str = "active"
    fr: Optional[RuleRef] = None


class RuleConflict(BaseModel):
    """Two rules attached to the same FR, or an FR and one of its rules, that disagree."""

    link_id: int
    kind: Literal["rules", "fr_rule"] = "rules"
    relation: RequirementRelation
    explanation: str = ""
    needs_reconcile: bool = False
    source: RuleRef
    target: RuleRef


class RequirementRulesResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    fr: Optional[RuleRef] = None
    global_rules: list[RequirementRuleLink] = Field(default_factory=list, alias="global")
    rules: list[RequirementRuleLink] = Field(default_factory=list)
    conflicts: list[RuleConflict] = Field(default_factory=list)
    pending: int = 0
    running: bool = False
    error: str = ""


class RuleFrsResponse(BaseModel):
    rule: RuleRef
    links: list[RuleFrLink] = Field(default_factory=list)


class RuleAnalyseRequest(BaseModel):
    force: bool = False


class RuleMatchStatus(BaseModel):
    pending: int
    running: bool = False
    error: str = ""


class RuleResolveRequest(BaseModel):
    strength: Optional[RuleStrength] = None
    status: Optional[RuleStatus] = None


class RuleOverrideRequest(BaseModel):
    """Whether a project-wide rule applies to one functional requirement."""

    status: RuleStatus = "dismissed"


# --- The dedicated FR surface ---

class FrResponse(BaseModel):
    id: int
    project_id: int
    source: RequirementSource = "document"
    status: Literal["active", "superseded"] = "active"
    code: str = ""
    title: str
    text: str
    kind: RequirementKind = "functional"
    priority: str = ""
    document_id: Optional[int] = None
    filename: str = ""
    document_removed: bool = False
    confirmed_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    completed: bool = False
    created_at: datetime
    rule_count: int = 0
    # Project-wide rules apply to every FR without being stored as one edge per FR.
    global_rule_count: int = 0
    non_functional_count: int = 0
    business_rule_count: int = 0
    constraint_count: int = 0


class FrCounts(BaseModel):
    total: int = 0
    draft: int = 0
    confirmed: int = 0


class FrListResponse(BaseModel):
    frs: list[FrResponse] = Field(default_factory=list)
    counts: FrCounts = Field(default_factory=FrCounts)
    pending: int = 0
    running: bool = False
    error: str = ""


class FrUpdateRequest(BaseModel):
    text: Optional[str] = Field(default=None, min_length=1, max_length=1200)
    title: Optional[str] = Field(default=None, max_length=120)
    code: Optional[str] = Field(default=None, max_length=40)
    priority: Optional[str] = Field(default=None, max_length=20)
    completed: Optional[bool] = None


class FrConfirmRequest(BaseModel):
    ids: Optional[list[int]] = Field(default=None, max_length=500)


class FrConfirmResponse(BaseModel):
    confirmed: int
    ids: list[int] = Field(default_factory=list)
