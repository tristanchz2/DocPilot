import logging
import os
import uuid
from typing import List
from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Response, UploadFile, status

from ..database import (
    create_project_document,
    delete_project_document,
    find_project_by_id,
    get_document_chunks,
    get_project_document,
    get_user_settings,
    list_project_documents,
    save_document_chunks,
    update_project_document_status,
)
from ..dependencies import current_user
from ..schemas.document import (
    DocumentChunkResponse,
    DocumentResponse,
    DocumentUploadResponse,
)
from ..services.chunking_service import chunk_markdown_with_chonkie
from ..services.embedding_service import generate_embeddings_for_chunks
from ..services.storage_service import storage_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{project_id}/documents", tags=["documents"])


def _verify_project_access(project_id: int, user_id: int):
    project = find_project_by_id(project_id, user_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )
    return project


def _process_document_in_background(
    document_id: int,
    project_id: int,
    user_id: int,
    content: str,
    chunk_size: int,
):
    try:
        raw_chunks = chunk_markdown_with_chonkie(content, chunk_size=chunk_size)
        chunk_texts = [c.text for c in raw_chunks]
        user_settings = get_user_settings(user_id)
        embeddings = generate_embeddings_for_chunks(chunk_texts, user_settings)

        chunks_to_insert = []
        for idx, c in enumerate(raw_chunks):
            emb = embeddings[idx] if idx < len(embeddings) else None
            chunks_to_insert.append({
                "chunk_index": idx,
                "content": c.text,
                "token_count": c.token_count,
                "embedding": emb,
            })
        save_document_chunks(document_id, project_id, chunks_to_insert)
        update_project_document_status(document_id, len(raw_chunks), "ready")
    except Exception as e:
        logger.exception("Background processing failed for document %s: %s", document_id, e)
        update_project_document_status(document_id, 0, "failed")


@router.get("", response_model=List[DocumentResponse])
def get_documents(
    project_id: int,
    user: dict = Depends(current_user),
) -> List[DocumentResponse]:
    _verify_project_access(project_id, user["id"])
    docs = list_project_documents(project_id, user["id"])
    return [DocumentResponse(**doc) for doc in docs]


@router.post("", response_model=DocumentUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    project_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    chunk_size: int = 512,
    user: dict = Depends(current_user),
) -> DocumentUploadResponse:
    _verify_project_access(project_id, user["id"])

    filename = file.filename or "uploaded_file.md"
    ext = os.path.splitext(filename)[1].lower()
    if ext not in (".md", ".markdown", ".txt"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file format. Only Markdown (.md) and text (.txt) files are currently supported.",
        )

    file_bytes = await file.read()
    file_size = len(file_bytes)
    try:
        content = file_bytes.decode("utf-8")
    except UnicodeDecodeError:
        content = file_bytes.decode("utf-8", errors="replace")

    # 1. Save file to S3/MinIO immediately (fast)
    unique_key = f"projects/{project_id}/{uuid.uuid4().hex[:8]}_{filename}"
    storage_key = storage_service.upload_file(
        file_bytes=file_bytes,
        key=unique_key,
        content_type=file.content_type or "text/markdown",
    )

    # 2. Create document record with status "processing"
    doc_record = create_project_document(
        project_id=project_id,
        user_id=user["id"],
        filename=filename,
        file_size=file_size,
        content_type=file.content_type or "text/markdown",
        storage_key=storage_key,
        total_chunks=0,
        status="processing",
    )

    # 3. Schedule background processing for chunking & embeddings
    background_tasks.add_task(
        _process_document_in_background,
        doc_record["id"],
        project_id,
        user["id"],
        content,
        chunk_size,
    )

    return DocumentUploadResponse(
        success=True,
        document=DocumentResponse(**doc_record),
        total_chunks=0,
        total_characters=len(content),
    )



@router.get("/{document_id}", response_model=DocumentResponse)
def get_single_document(
    project_id: int,
    document_id: int,
    user: dict = Depends(current_user),
) -> DocumentResponse:
    _verify_project_access(project_id, user["id"])
    doc = get_project_document(document_id, user["id"])
    if not doc or doc["project_id"] != project_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )
    return DocumentResponse(**doc)


@router.get("/{document_id}/chunks", response_model=List[DocumentChunkResponse])
def get_chunks_for_document(
    project_id: int,
    document_id: int,
    user: dict = Depends(current_user),
) -> List[DocumentChunkResponse]:
    _verify_project_access(project_id, user["id"])
    chunks = get_document_chunks(document_id, user["id"])
    return [DocumentChunkResponse(**chunk) for chunk in chunks]


@router.get("/{document_id}/download")
def download_document(
    project_id: int,
    document_id: int,
    user: dict = Depends(current_user),
):
    _verify_project_access(project_id, user["id"])
    doc = get_project_document(document_id, user["id"])
    if not doc or doc["project_id"] != project_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )
    try:
        data = storage_service.download_file(doc["storage_key"])
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"File could not be retrieved from storage: {e}",
        )
    return Response(
        content=data,
        media_type=doc.get("content_type", "application/octet-stream"),
        headers={"Content-Disposition": f'inline; filename="{doc["filename"]}"'},
    )


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_document(
    project_id: int,
    document_id: int,
    user: dict = Depends(current_user),
):
    _verify_project_access(project_id, user["id"])
    deleted = delete_project_document(document_id, user["id"])
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )
    # Also delete physical file from S3/MinIO
    storage_service.delete_file(deleted["storage_key"])
    return Response(status_code=status.HTTP_204_NO_CONTENT)
