from datetime import datetime
from typing import List, Optional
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
    created_at: datetime
    updated_at: datetime


class DocumentChunkResponse(BaseModel):
    id: int
    document_id: int
    project_id: int
    chunk_index: int
    content: str
    token_count: int
    created_at: datetime


class DocumentUploadResponse(BaseModel):
    success: bool
    document: DocumentResponse
    total_chunks: int
    total_characters: int
