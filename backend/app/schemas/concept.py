from datetime import datetime
from typing import Optional
from pydantic import BaseModel


class ConceptResponse(BaseModel):
    id: int
    project_id: int
    name: str
    description: str
    chunk_count: int
    document_ids: list[int]
    topic_id: Optional[int] = None
    parent_id: Optional[int] = None
    position: int = 0
    created_at: datetime
    updated_at: datetime


class ConceptTopicResponse(BaseModel):
    id: int
    project_id: int
    name: str
    position: int
    created_at: datetime


class ConceptTreeResponse(BaseModel):
    topics: list[ConceptTopicResponse]
    concepts: list[ConceptResponse]


class ConceptChunkResponse(BaseModel):
    id: int
    document_id: int
    filename: str
    chunk_index: int
    content: str
    token_count: int
