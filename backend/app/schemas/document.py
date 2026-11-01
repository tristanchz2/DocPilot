from datetime import datetime
from typing import Optional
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
    category: str = "requirements"
    deleted_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class DocumentChunkResponse(BaseModel):
    embedding_profile: Optional[dict] = None
    embedding_status: str = 'unknown'
    embedding_input_hash: Optional[str] = None
    id: int
    document_id: int
    project_id: int
    chunk_index: int
    content: str
    token_count: int
    start_index: Optional[int] = None
    end_index: Optional[int] = None
    context_header: str = ""
    summary: Optional[str] = None
    created_at: datetime


class DocumentUploadResponse(BaseModel):
    success: bool
    document: DocumentResponse
    total_chunks: int
    total_characters: int
