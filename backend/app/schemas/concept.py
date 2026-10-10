from datetime import datetime
from pydantic import BaseModel


class ConceptResponse(BaseModel):
    id: int
    project_id: int
    name: str
    description: str
    chunk_count: int
    document_ids: list[int]
    created_at: datetime
    updated_at: datetime


class ConceptChunkResponse(BaseModel):
    id: int
    document_id: int
    filename: str
    chunk_index: int
    content: str
    token_count: int
