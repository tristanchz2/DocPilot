import logging
import uuid
from typing import List
from urllib.parse import quote
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Response, UploadFile, status

from ..core.upload_limit import MAX_UPLOAD_BYTES, MAX_UPLOAD_MB
from ..database import (
    create_project_document,
    delete_project_document,
    fail_unfinished_documents,
    find_project_by_id,
    get_document_chunks,
    get_project_document,
    get_user_settings,
    list_project_documents,
    restart_failed_document,
    save_document_chunks,
    update_project_document_status,
)
from ..dependencies import current_user
from ..schemas.document import (
    DocumentChunkResponse,
    DocumentResponse,
    DocumentUploadResponse,
)
from ..services.rag.chunking_service import chunk_markdown_with_chonkie
from ..services.analysis_service import LABELS, after_analysis, analyse_document, analysis_kind
from ..services.rag.embedding_service import generate_embeddings_for_chunks
from ..services.preprocessing import PreprocessingError, run_preprocessing
from ..services.llm.llm_trace import call_context
from ..services.requirements.requirement_service import CATEGORIES
from ..services.documents.storage_service import StorageUnavailableError, storage_service
from ..core.document_chat import feature_enabled
from ..services.documents.fulltext_service import save_fulltext, locate_chunks, save_ranges
from ..services.documents.summary_service import (
    check_llm_configured,
    generate_chunk_summaries,
    generate_document_summary,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{project_id}/documents", tags=["documents"])

INTERRUPTED_MESSAGE = (
    "Processing stopped because the server shut down before it finished. Retry to process the file again."
)


def fail_interrupted_documents() -> None:
    interrupted = fail_unfinished_documents(INTERRUPTED_MESSAGE)
    if interrupted:
        logger.warning("Marked %d document(s) cut off by the last shutdown as failed: %s", len(interrupted), interrupted)


def _storage_name(filename: str) -> str:
    return filename.replace("\\", "/").rsplit("/", 1)[-1] or "uploaded_file"


def _clean_category(raw: str) -> str:
    """Validate the upload channel: requirements documents or supporting documents."""
    value = (raw or "").strip().lower()
    if value not in CATEGORIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"category must be one of: {', '.join(CATEGORIES)}",
        )
    return value


def _storage_unreachable(consequence: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"File storage at {storage_service.endpoint_url} isn't reachable, so {consequence}",
    )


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
    storage_key: str,
    filename: str,
    chunk_size: int = 512,
):
    try:
        _process_document(document_id, project_id, user_id, storage_key, filename, chunk_size)
    except Exception as e:
        logger.exception("Processing of document %s stopped unexpectedly", document_id)
        fail_unfinished_documents(
            f"Processing stopped unexpectedly ({e}). Retry to process the file again.", document_id
        )
    after_analysis(project_id, user_id)


def _process_document(
    document_id: int,
    project_id: int,
    user_id: int,
    storage_key: str,
    filename: str,
    chunk_size: int,
):
    logger.info("Document %s (%s) started for project %s", document_id, filename, project_id)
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
        file_bytes = storage_service.download_file(storage_key)
    except (StorageUnavailableError, FileNotFoundError) as e:
        if isinstance(e, StorageUnavailableError):
            err = (
                f"Preprocessing failed: file storage at {storage_service.endpoint_url} isn't reachable, "
                "so the file couldn't be read. Retry once the storage service is running."
            )
        else:
            err = "Preprocessing failed: the original file is missing from storage. Delete this file and upload it again."
        logger.warning("Document %s failed at preprocessing: %s", document_id, err)
        update_project_document_status(
            document_id,
            total_chunks=0,
            status="failed",
            processing_stage="preprocessing",
            error_message=err,
        )
        return
    try:
        preprocessed = run_preprocessing(filename, file_bytes, user_id, user_settings)
        content = preprocessed.markdown
        fulltext_version = save_fulltext(document_id, preprocessed) if feature_enabled("DOCUMENT_FULLTEXT_ENABLED") else None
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
        if fulltext_version:
            save_ranges(document_id, fulltext_version, locate_chunks(content, raw_chunks))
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

    try:
        chunk_summaries = generate_chunk_summaries(
            content,
            chunk_texts,
            filename=filename,
            user_settings=user_settings,
        )
    except Exception as e:
        logger.warning("Chunk summary generation failed for document %s: %s", document_id, e)
        chunk_summaries = ["" for _ in raw_chunks]

    embedding_texts = []
    for idx, c in enumerate(raw_chunks):
        summ = (chunk_summaries[idx] if idx < len(chunk_summaries) else "") or ""
        summ = summ.strip()
        ctx = (getattr(c, "context_header", "") or "").strip()
        parts = []
        if summ:
            parts.append(f"【Context】{summ}")
        if ctx:
            parts.append(ctx)
        parts.append(c.text.strip())
        embedding_texts.append("\n\n".join(parts) if parts else c.text)

    # ── Stage 4: Embedding ──
    update_project_document_status(
        document_id,
        total_chunks=len(raw_chunks),
        status="processing",
        processing_stage="embedding",
        summary=doc_summary,
    )
    try:
        with call_context("chunk embeddings"):
            embeddings = generate_embeddings_for_chunks(embedding_texts, user_settings)
        chunks_to_insert = []
        for idx, c in enumerate(raw_chunks):
            emb = embeddings[idx] if idx < len(embeddings) else None
            summ = chunk_summaries[idx] if idx < len(chunk_summaries) and chunk_summaries[idx] else None
            chunks_to_insert.append({
                "chunk_index": idx,
                "content": c.text,
                "token_count": c.token_count,
                "start_index": getattr(c, "start_index", None),
                "end_index": getattr(c, "end_index", None),
                "context_header": getattr(c, "context_header", "") or "",
                "embedding": emb,
                "summary": summ,
            })
        chunk_ids = save_document_chunks(document_id, project_id, chunks_to_insert)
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

    # ── Stage 5: Analysis (what the project's expert needs) ──
    project = find_project_by_id(project_id, user_id)
    kind = analysis_kind(project["expert"] if project else None)
    if kind:
        document = get_project_document(document_id, user_id)
        category = (document or {}).get("category") or "requirements"
        update_project_document_status(
            document_id,
            total_chunks=len(raw_chunks),
            status="processing",
            processing_stage=kind,
            summary=doc_summary,
        )
        try:
            analyse_document(kind, document_id, project_id, chunk_ids, chunk_texts, user_settings, category=category)
        except Exception as e:
            if isinstance(e, RuntimeError):
                logger.warning("%s failed for document %s: %s", LABELS[kind], document_id, e)
            else:
                logger.exception("%s failed for document %s", LABELS[kind], document_id)
            update_project_document_status(
                document_id,
                total_chunks=len(raw_chunks),
                status="failed",
                processing_stage=kind,
                summary=doc_summary,
                error_message=f"{LABELS[kind]} failed: {e}",
            )
            return

    # ── Stage 6: Completed ──
    update_project_document_status(
        document_id,
        total_chunks=len(raw_chunks),
        status="ready",
        processing_stage="completed",
        summary=doc_summary,
    )
    logger.info("Document %s (%s) is ready", document_id, filename)


@router.get("", response_model=List[DocumentResponse])
def get_documents(
    project_id: int,
    user: dict = Depends(current_user),
) -> List[DocumentResponse]:
    _verify_project_access(project_id, user["id"])
    docs = list_project_documents(project_id, user["id"])
    return [DocumentResponse(**doc) for doc in docs]


@router.post("", response_model=DocumentUploadResponse, status_code=status.HTTP_201_CREATED)
def upload_document(
    project_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    category: str = Form("requirements"),
    chunk_size: int = 512,
    user: dict = Depends(current_user),
) -> DocumentUploadResponse:
    project = _verify_project_access(project_id, user["id"])
    if analysis_kind(project["expert"]) != "requirements":
        # Only requirement projects have upload channels; other experts ignore it.
        document_category = "requirements"
    else:
        document_category = _clean_category(category)

    filename = file.filename or "uploaded_file"
    file_size = file.size or 0
    if file_size > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"“{filename}” is {file_size / (1024 * 1024):.1f} MB. Files can be at most {MAX_UPLOAD_MB} MB.",
        )

    # 1. Save file to S3/MinIO immediately (fast)
    unique_key = f"projects/{project_id}/{uuid.uuid4().hex[:8]}_{_storage_name(filename)}"
    content_type = file.content_type or "application/octet-stream"
    try:
        storage_key = storage_service.upload_file(file.file, key=unique_key, content_type=content_type)
    except StorageUnavailableError:
        raise _storage_unreachable(
            f"“{filename}” wasn't uploaded. Check that the storage service is running, then try again."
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
        category=document_category,
    )

    # 3. Schedule background processing for preprocessing, chunking, summary & embeddings
    background_tasks.add_task(
        _process_document_in_background,
        doc_record["id"],
        project_id,
        user["id"],
        storage_key,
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


@router.post("/{document_id}/retry", response_model=DocumentResponse, status_code=status.HTTP_202_ACCEPTED)
def retry_document(
    project_id: int,
    document_id: int,
    background_tasks: BackgroundTasks,
    chunk_size: int = 512,
    user: dict = Depends(current_user),
) -> DocumentResponse:
    _verify_project_access(project_id, user["id"])
    doc = get_project_document(document_id, user["id"])
    if not doc or doc["project_id"] != project_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )
    restarted = restart_failed_document(document_id)
    if not restarted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only files that failed can be retried.",
        )
    background_tasks.add_task(
        _process_document_in_background,
        document_id,
        project_id,
        user["id"],
        restarted["storage_key"],
        restarted["filename"],
        chunk_size,
    )
    return DocumentResponse(**restarted)


@router.get("/{document_id}/chunks", response_model=List[DocumentChunkResponse])
def get_chunks_for_document(
    project_id: int,
    document_id: int,
    user: dict = Depends(current_user),
) -> List[DocumentChunkResponse]:
    _verify_project_access(project_id, user["id"])
    doc = get_project_document(document_id, user["id"])
    if not doc or doc["project_id"] != project_id:
        raise HTTPException(status_code=404, detail="Document not found")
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
    except StorageUnavailableError:
        raise _storage_unreachable("the file can't be downloaded right now. Try again once it's running.")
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
    delete_rules: bool = False,
    delete_frs: bool = False,
    user: dict = Depends(current_user),
):
    """Remove a document.

    What it extracted is kept by default: the rules and FRs stay, still tagged with
    the document they came from. Pass ``delete_rules`` and/or ``delete_frs`` to take
    them with the document.
    """
    _verify_project_access(project_id, user["id"])
    doc = get_project_document(document_id, user["id"])
    deleted = (
        delete_project_document(document_id, user["id"], delete_rules=delete_rules, delete_frs=delete_frs)
        if doc and doc["project_id"] == project_id
        else None
    )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )
    # Also delete physical file from S3/MinIO
    try:
        storage_service.delete_file(deleted["storage_key"])
    except Exception:
        logger.warning(
            "Document %s was deleted, but its file %s couldn't be removed from storage",
            document_id,
            deleted["storage_key"],
            exc_info=True,
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
