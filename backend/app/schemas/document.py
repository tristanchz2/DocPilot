from datetime import datetime
from typing import List, Literal, Optional
from pydantic import BaseModel


class DocumentResponse(BaseModel):
    id: int
    project_id: int
    user_id: int
    filename: str
    file_size: int
    content_type: str
    storage_key: str
    total_chunks: int
    status: str
    processing_stage: Optional[str] = "completed"
    error_message: Optional[str] = None
    summary: Optional[str] = None
    role: str = "update"
    created_at: datetime
    updated_at: datetime


class DocumentRoleRequest(BaseModel):
    role: Literal["base", "update"]


class DocumentChunkResponse(BaseModel):
    id: int
    document_id: int
    project_id: int
    chunk_index: int
    content: str
    token_count: int
    summary: Optional[str] = None
    created_at: datetime


class DocumentUploadResponse(BaseModel):
    success: bool
    document: DocumentResponse
    total_chunks: int
    total_characters: int
