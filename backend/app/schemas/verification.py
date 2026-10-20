"""Public, evidence-based verification records (never private reasoning)."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class EvidenceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: int = Field(ge=1)
    chunk_index: int = Field(ge=0)
    quote: str = Field(min_length=1, max_length=2000)


class VerifiedClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim: str = Field(min_length=1, max_length=2000)
    classification: Literal["supported", "partially_supported", "insufficient", "unsupported", "contradicted"]
    evidence: list[EvidenceRef] = Field(default_factory=list, max_length=12)
    explanation: str = Field(min_length=1, max_length=2000)
    resolution: str = Field(default="", max_length=2000)
    blocking: bool = True
    source_conflict: bool = False


class VerificationDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    classification: Literal["supported", "partially_supported", "insufficient", "contradicted"] | None = None
    status: Literal["pass", "needs_revision", "unverifiable", "disputed", "failed", "unavailable"]
    evidence_sufficiency: Literal["sufficient", "insufficient", "undetermined"] = "undetermined"
    summary: str = Field(min_length=1, max_length=2000)
    claims: list[VerifiedClaim] = Field(max_length=40)
    # Optional legacy fields; no longer requested or used to gate verification.
    complete: bool = False
    completeness_explanation: str = Field(default="", max_length=2000)
    unresolved: list[str] = Field(default_factory=list, max_length=20)


class VerificationRound(BaseModel):
    version: int
    origin_agent: str
    answer: str
    decision: VerificationDecision
    response: str = ""


class VerificationAction(BaseModel):
    version: int
    tool: str
    arguments: dict
    outcome: str


class VerificationReport(VerificationDecision):
    revision_count: int = Field(default=0, ge=0, le=3)
    query: str = ""
    scope: str = "Checks support in authorized project documents, not independent real-world truth."
    termination_reason: str
    rounds: list[VerificationRound] = Field(default_factory=list)
    actions: list[VerificationAction] = Field(default_factory=list)
