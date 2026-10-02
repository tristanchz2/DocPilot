from pydantic import BaseModel, Field


class ChunkItem(BaseModel):
    index: int
    text: str
    token_count: int
    start_index: int
    end_index: int


class ChunkRequest(BaseModel):
    filename: str
    content: str
    chunk_size: int = Field(default=512, ge=20, le=8192)


class ChunkResponse(BaseModel):
    success: bool = True
    filename: str
    total_chunks: int
    total_characters: int
    chunks: list[ChunkItem]
