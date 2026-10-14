import logging

from ..database import (
    base_documents,
    count_processing_documents,
    count_unanalysed_requirements,
    count_unsorted_concepts,
    find_project_by_id,
    get_document_chunks,
    get_project_document,
    get_user_settings,
    replace_document_requirements,
    save_document_concepts,
    update_project_document_status,
)
from .concept_service import embed_concepts, extract_concepts
from .concept_tree_service import organise_concepts
from .requirement_link_service import analyse_links
from .requirement_service import embed_requirements, extract_requirements

logger = logging.getLogger(__name__)

LINKING: set[int] = set()
LINK_ERRORS: dict[int, str] = {}

KIND_FOR_EXPERT = {"academic": "concepts", "requirement": "requirements"}
LABELS = {"concepts": "Concept extraction", "requirements": "Requirement extraction"}


def analysis_kind(expert: str | None) -> str | None:
    return KIND_FOR_EXPERT.get(expert or "")


def analyse_document(
    kind: str,
    document_id: int,
    project_id: int,
    chunk_ids: list[int],
    chunk_texts: list[str],
    user_settings: dict | None,
) -> int:
    if kind == "concepts":
        extracted = extract_concepts(chunk_texts, user_settings)
        embeddings = embed_concepts(extracted, user_settings)
        save_document_concepts(
            project_id,
            document_id,
            [
                {
                    "name": concept.name,
                    "name_key": concept.key,
                    "description": concept.description,
                    "embedding": embeddings[index] if index < len(embeddings) else None,
                    "chunk_ids": [chunk_ids[position] for position in sorted(concept.chunk_indices)],
                }
                for index, concept in enumerate(extracted)
            ],
        )
        return len(extracted)
    extracted = extract_requirements(chunk_texts, user_settings)
    embeddings = embed_requirements(extracted, user_settings)
    replace_document_requirements(
        project_id,
        document_id,
        [
            {
                "code": requirement.code,
                "title": requirement.title,
                "text": requirement.text,
                "kind": requirement.kind,
                "priority": requirement.priority,
                "feature": requirement.feature,
                "embedding": embeddings[index] if index < len(embeddings) else None,
                "chunk_ids": [chunk_ids[position] for position in sorted(requirement.chunk_indices)],
            }
            for index, requirement in enumerate(extracted)
        ],
    )
    return len(extracted)


def organise_when_idle(project_id: int, user_id: int) -> None:
    if count_processing_documents(project_id) or not count_unsorted_concepts(project_id):
        return
    try:
        organise_concepts(project_id, user_id, get_user_settings(user_id))
    except Exception as exc:
        logger.warning("Couldn't organise the concept map for project %s: %s", project_id, exc)


def run_link_analysis(project_id: int, user_id: int, force: bool = False) -> None:
    LINKING.add(project_id)
    try:
        analyse_links(project_id, user_id, get_user_settings(user_id), force=force)
        LINK_ERRORS.pop(project_id, None)
    except Exception as exc:
        logger.warning("Couldn't check the requirement relations for project %s: %s", project_id, exc)
        LINK_ERRORS[project_id] = str(exc)
    finally:
        LINKING.discard(project_id)


def link_when_idle(project_id: int, user_id: int) -> None:
    if project_id in LINKING or count_processing_documents(project_id) or not count_unanalysed_requirements(project_id):
        return
    run_link_analysis(project_id, user_id)


def after_analysis(project_id: int, user_id: int, label: str = "") -> None:
    organise_when_idle(project_id, user_id)
    link_when_idle(project_id, user_id)
    from .requirement_history_service import record_initial_version

    bases = base_documents(project_id)
    if bases:
        if any(doc["status"] == "processing" for doc in bases) or not any(doc["status"] == "ready" for doc in bases):
            return
        label = "Base: " + ", ".join(doc["filename"] for doc in bases if doc["status"] == "ready")
    record_initial_version(project_id, user_id, label)


def reanalyse_documents(project_id: int, user_id: int, document_ids: list[int]) -> None:
    project = find_project_by_id(project_id, user_id)
    kind = analysis_kind(project["expert"]) if project else None
    if not kind:
        return
    user_settings = get_user_settings(user_id)
    for document_id in document_ids:
        chunks = get_document_chunks(document_id, user_id)
        try:
            analyse_document(kind, document_id, project_id, [chunk["id"] for chunk in chunks], [chunk["content"] for chunk in chunks], user_settings)
            update_project_document_status(document_id, total_chunks=len(chunks), status="ready", processing_stage="completed")
        except Exception as exc:
            logger.warning("%s failed for document %s: %s", LABELS[kind], document_id, exc)
            update_project_document_status(
                document_id,
                total_chunks=len(chunks),
                status="failed",
                processing_stage=kind,
                error_message=f"{LABELS[kind]} failed: {exc}",
            )
    names = [document["filename"] for document in (get_project_document(document_id, user_id) for document_id in document_ids) if document]
    after_analysis(project_id, user_id, f"{', '.join(names)} analysed" if names else "")
