from typing import List, Literal, Optional
from pydantic import BaseModel, Field
from .verification import VerificationReport
from .retrieval_grading import RetrievalGrade


class ChatMessageItem(BaseModel):
    role: Literal["user", "assistant", "system"]
    content: str


class ChatRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000)
    history: Optional[List[ChatMessageItem]] = []
    top_k: int = Field(default=5, ge=1, le=20)
    mode: Literal["hybrid", "dense", "sparse"] = "hybrid"


class KnowledgeExpansionRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    answer: str = Field(min_length=1, max_length=24000)


class KnowledgeExpansionResponse(BaseModel):
    content: str
    basis: Literal["model_general_knowledge"] = "model_general_knowledge"
    web_verified: Literal[False] = False


class ChatSourceItem(BaseModel):
    document_id: int
    filename: str
    chunk_index: int
    content: str
    score: Optional[float] = None


class ChatRequirementRef(BaseModel):
    id: int
    code: str
    title: str
    kind: str
    filename: str


class ChatResponse(BaseModel):
    answer: str
    sources: List[ChatSourceItem]
    requirements: List[ChatRequirementRef] = Field(default_factory=list)
    model: str
    provider: str
    answer_path: Optional[Literal["rag", "fulltext_direct", "fulltext_hierarchical", "agent"]] = None
    expert: Optional[Literal["basic", "academic", "requirement"]] = None
    verification: Optional[VerificationReport] = None
    retrieval_grading: Optional[RetrievalGrade] = None
