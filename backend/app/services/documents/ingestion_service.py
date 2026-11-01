"""Document ingestion orchestration, independent of HTTP routing.

The background entry point handles unexpected failures and runs project-level
post-analysis. The processing entry point owns the existing ordered stages and
stage-specific status updates. Both uploads and retries use this same pipeline.
"""
import logging

from ...database import (
    fail_unfinished_documents, find_project_by_id, get_project_document,
    get_user_settings, save_document_chunks, update_project_document_status,
)
from ...core.document_chat import feature_enabled
from ...core.embedding_input import build_embedding_input, document_embedding_profile
from ...core.embedding_identity import valid_vector
from ..analysis_service import LABELS, after_analysis, analyse_document, analysis_kind
from ..preprocessing import PreprocessingError, run_preprocessing
from ..rag.chunking_service import chunk_markdown_with_chonkie
from ..rag.embedding_service import generate_embeddings_for_chunks
from ..llm.llm_trace import call_context
from .storage_service import StorageUnavailableError, storage_service
from .fulltext_service import save_fulltext, locate_chunks, save_ranges
from .summary_service import check_llm_configured, generate_chunk_summaries

logger = logging.getLogger(__name__)

INTERRUPTED_MESSAGE = (
    "Processing stopped because the server shut down before it finished. Retry to process the file again."
)


def fail_interrupted_documents() -> None:
    interrupted = fail_unfinished_documents(INTERRUPTED_MESSAGE)
    if interrupted:
        logger.warning("Marked %d document(s) cut off by the last shutdown as failed: %s", len(interrupted), interrupted)


def process_document_in_background(
    document_id: int,
    project_id: int,
    user_id: int,
    storage_key: str,
    filename: str,
    chunk_size: int = 512,
):
    try:
        process_document(document_id, project_id, user_id, storage_key, filename, chunk_size)
    except Exception as e:
        logger.exception("Processing of document %s stopped unexpectedly", document_id)
        fail_unfinished_documents(
            f"Processing stopped unexpectedly ({e}). Retry to process the file again.", document_id
        )
    after_analysis(project_id, user_id)


def process_document(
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
        chunk_summaries = generate_chunk_summaries(
            content,
            chunk_texts,
            filename=filename,
            user_settings=user_settings,
        )
    except Exception as e:
        logger.warning("Chunk summary generation failed for document %s: %s", document_id, e)
        chunk_summaries = ["" for _ in raw_chunks]

    embedding_texts = [build_embedding_input(
        c.text, chunk_summaries[idx] if idx < len(chunk_summaries) else None,
        getattr(c, "context_header", ""),
    ) for idx, c in enumerate(raw_chunks)]

    # ── Stage 4: Embedding ──
    update_project_document_status(
        document_id,
        total_chunks=len(raw_chunks),
        status="processing",
        processing_stage="embedding",
    )
    try:
        with call_context("chunk embeddings"):
            embeddings = generate_embeddings_for_chunks(embedding_texts, user_settings)
        chunks_to_insert = []
        for idx, c in enumerate(raw_chunks):
            emb = embeddings[idx] if idx < len(embeddings) else None
            if not valid_vector(emb):
                emb = None
            summ = chunk_summaries[idx] if idx < len(chunk_summaries) and chunk_summaries[idx] else None
            chunks_to_insert.append({
                "chunk_index": idx,
                "content": c.text,
                "token_count": c.token_count,
                "start_index": getattr(c, "start_index", None),
                "end_index": getattr(c, "end_index", None),
                "context_header": getattr(c, "context_header", "") or "",
                "embedding": emb,
                "embedding_profile": document_embedding_profile(user_settings, len(emb)) if emb else None,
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
                error_message=f"{LABELS[kind]} failed: {e}",
            )
            return

    # ── Stage 6: Completed ──
    update_project_document_status(
        document_id,
        total_chunks=len(raw_chunks),
        status="ready",
        processing_stage="completed",
    )
    logger.info("Document %s (%s) is ready", document_id, filename)


