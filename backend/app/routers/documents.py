import logging
import urllib.request
import uuid
from typing import List
from urllib.parse import quote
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
from ..services.preprocessing import PreprocessingError, run_preprocessing
from ..services.storage_service import storage_service
from ..services.summary_service import check_llm_configured, generate_document_summary

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{project_id}/documents", tags=["documents"])


def _content_disposition(filename: str) -> str:
    fallback = "".join(
        ch for ch in filename.encode("ascii", "ignore").decode() if ch.isprintable() and ch not in '"\\'
    ).strip() or "download"
    return f"inline; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename)}"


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
    file_bytes: bytes,
    filename: str,
    chunk_size: int = 512,
):
    # ── Stage 1: Preprocessing ──
    # Unsupported files MUST report their error at this stage, not during upload.
    update_project_document_status(
        document_id,
        total_chunks=0,
        status="processing",
        processing_stage="preprocessing",
    )
    user_settings = get_user_settings(user_id)
    try:
        content = run_preprocessing(filename, file_bytes, user_id, user_settings).markdown
    except Exception as e:
        if isinstance(e, PreprocessingError):
            err = f"Preprocessing failed: {e}"
            logger.warning("Document %s failed at preprocessing: %s", document_id, err)
        else:
            err = f"Preprocessing failed: unexpected error ({e})."
            logger.exception("Document %s failed at preprocessing", document_id)
        update_project_document_status(
            document_id,
            total_chunks=0,
            status="failed",
            processing_stage="preprocessing",
            error_message=err,
        )
        return

    # ── Stage 2: Chunking ──
    update_project_document_status(
        document_id,
        total_chunks=0,
        status="processing",
        processing_stage="chunking",
    )
    try:
        raw_chunks = chunk_markdown_with_chonkie(content, chunk_size=chunk_size)
    except Exception as e:
        logger.exception("Chunking failed for document %s: %s", document_id, e)
        update_project_document_status(
            document_id,
            total_chunks=0,
            status="failed",
            processing_stage="chunking",
            error_message=f"Chunking failed: {e}",
        )
        return

    chunk_texts = [c.text for c in raw_chunks]

    # ── Stage 3: Summary ──
    update_project_document_status(
        document_id,
        total_chunks=len(raw_chunks),
        status="processing",
        processing_stage="summary",
    )
    is_ok, err_msg = check_llm_configured(user_settings)
    if not is_ok:
        logger.warning("Summary stage failed: LLM not configured for user %s: %s", user_id, err_msg)
        update_project_document_status(
            document_id,
            total_chunks=len(raw_chunks),
            status="failed",
            processing_stage="summary",
            error_message=f"Summary failed: {err_msg}",
        )
        return

    try:
        doc_summary = generate_document_summary(content, filename=filename, user_settings=user_settings)
    except Exception as e:
        logger.exception("Summary generation failed for document %s: %s", document_id, e)
        update_project_document_status(
            document_id,
            total_chunks=len(raw_chunks),
            status="failed",
            processing_stage="summary",
            error_message=f"Summary generation failed: {e}",
        )
        return

    # ── Stage 4: Embedding ──
    update_project_document_status(
        document_id,
        total_chunks=len(raw_chunks),
        status="processing",
        processing_stage="embedding",
        summary=doc_summary,
    )
    try:
        embeddings = generate_embeddings_for_chunks(chunk_texts, user_settings)
        chunks_to_insert = []
        for idx, c in enumerate(raw_chunks):
            emb = embeddings[idx] if idx < len(embeddings) else None
            chunks_to_insert.append({
                "chunk_index": idx,
                "content": c.text,
                "token_count": c.token_count,
                "embedding": emb,
                "summary": None,
            })
        save_document_chunks(document_id, project_id, chunks_to_insert)
    except Exception as e:
        logger.exception("Embedding failed for document %s: %s", document_id, e)
        update_project_document_status(
            document_id,
            total_chunks=len(raw_chunks),
            status="failed",
            processing_stage="embedding",
            summary=doc_summary,
            error_message=f"Embedding failed: {e}",
        )
        return

    # ── Stage 5: Completed ──
    update_project_document_status(
        document_id,
        total_chunks=len(raw_chunks),
        status="ready",
        processing_stage="completed",
        summary=doc_summary,
    )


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

    filename = file.filename or "uploaded_file"
    file_bytes = await file.read()
    file_size = len(file_bytes)

    # 1. Save file to S3/MinIO immediately (fast)
    unique_key = f"projects/{project_id}/{uuid.uuid4().hex[:8]}_{filename}"
    content_type = file.content_type or "application/octet-stream"
    storage_key = storage_service.upload_file(
        file_bytes=file_bytes,
        key=unique_key,
        content_type=content_type,
    )

    # 2. Create document record with status "processing" and stage "preprocessing"
    doc_record = create_project_document(
        project_id=project_id,
        user_id=user["id"],
        filename=filename,
        file_size=file_size,
        content_type=content_type,
        storage_key=storage_key,
        total_chunks=0,
        status="processing",
        processing_stage="preprocessing",
    )

    # 3. Schedule background processing for preprocessing, chunking, summary & embeddings
    background_tasks.add_task(
        _process_document_in_background,
        doc_record["id"],
        project_id,
        user["id"],
        file_bytes,
        filename,
        chunk_size,
    )

    return DocumentUploadResponse(
        success=True,
        document=DocumentResponse(**doc_record),
        total_chunks=0,
        total_characters=file_size,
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
        headers={"Content-Disposition": _content_disposition(doc["filename"])},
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
