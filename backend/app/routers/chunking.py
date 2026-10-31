import os
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from ..dependencies import current_user
from ..schemas.chunking import ChunkRequest, ChunkResponse
from ..services.rag.chunking_service import chunk_markdown_with_chonkie

router = APIRouter(prefix="/api/chunking", tags=["chunking"])


@router.post("", response_model=ChunkResponse)
def chunk_document(
    request: ChunkRequest,
    user: dict = Depends(current_user),
) -> ChunkResponse:
    filename = request.filename.strip()
    ext = os.path.splitext(filename)[1].lower()
    if ext not in (".md", ".markdown"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file format. Only Markdown (.md) files are currently supported for chunking.",
        )
    extra_kwargs = {}
    if request.chunk_overlap is not None:
        extra_kwargs["chunk_overlap"] = request.chunk_overlap
    if request.strategy != "auto":
        extra_kwargs["strategy"] = request.strategy
    chunks = chunk_markdown_with_chonkie(
        request.content,
        chunk_size=request.chunk_size,
        **extra_kwargs,
    )
    return ChunkResponse(
        success=True,
        filename=filename,
        total_chunks=len(chunks),
        total_characters=len(request.content),
        chunks=chunks,
    )


@router.post("/file", response_model=ChunkResponse)
async def chunk_uploaded_file(
    file: UploadFile = File(...),
    chunk_size: int = 512,
    user: dict = Depends(current_user),
) -> ChunkResponse:
    filename = file.filename or "unknown.txt"
    ext = os.path.splitext(filename)[1].lower()
    if ext not in (".md", ".markdown"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file format. Only Markdown (.md) files are currently supported for chunking.",
        )
    content_bytes = await file.read()
    try:
        content = content_bytes.decode("utf-8")
    except UnicodeDecodeError:
        content = content_bytes.decode("utf-8", errors="replace")

    chunks = chunk_markdown_with_chonkie(content, chunk_size=chunk_size)
    return ChunkResponse(
        success=True,
        filename=filename,
        total_chunks=len(chunks),
        total_characters=len(content),
        chunks=chunks,
    )
