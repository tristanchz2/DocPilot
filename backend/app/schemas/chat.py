from typing import List, Literal, Optional
from pydantic import BaseModel, Field


class ChatMessageItem(BaseModel):
    role: Literal["user", "assistant", "system"]
    content: str


class ChatRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000)
    history: Optional[List[ChatMessageItem]] = []
    top_k: int = Field(default=4, ge=1, le=20)
    mode: Literal["hybrid", "dense", "sparse"] = "hybrid"


class ChatSourceItem(BaseModel):
    document_id: int
    filename: str
    chunk_index: int
    content: str
    score: Optional[float] = None


class ChatResponse(BaseModel):
    answer: str
    sources: List[ChatSourceItem]
    model: str
    provider: str
    answer_path: Optional[Literal["rag", "fulltext_direct", "fulltext_hierarchical", "agent"]] = None
    expert: Optional[Literal["basic", "academic"]] = None
