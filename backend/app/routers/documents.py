import logging
import uuid
from typing import List
from urllib.parse import quote
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Response, UploadFile, status

from ..core.upload_limit import MAX_UPLOAD_BYTES, MAX_UPLOAD_MB
from ..database import (
    create_project_document,
    delete_project_document,
    find_project_by_id,
    get_document_chunks,
    get_project_document,
    list_project_documents,
    restart_failed_document,
)
from ..dependencies import current_user
from ..schemas.document import (
    DocumentChunkResponse,
    DocumentResponse,
    DocumentUploadResponse,
)
from ..services.analysis_service import analysis_kind
from ..services.documents import ingestion_service
from ..services.rag import indexing_service
from ..services.requirements.requirement_service import CATEGORIES
from ..services.documents.storage_service import StorageUnavailableError, storage_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/projects/{project_id}/documents", tags=["documents"])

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
        ingestion_service.process_document_in_background,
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
        ingestion_service.process_document_in_background,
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


@router.get("/{document_id}/embedding-index")
def embedding_index_status(project_id: int, document_id: int, user: dict = Depends(current_user)):
    try:
        return indexing_service.index_status(project_id, document_id, user['id'])
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{document_id}/embedding-index/rebuild")
def rebuild_embedding_index(project_id: int, document_id: int, user: dict = Depends(current_user)):
    try:
        return indexing_service.reindex_document(project_id, document_id, user['id'])
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except indexing_service.ReindexUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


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
