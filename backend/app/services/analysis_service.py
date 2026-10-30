import logging
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from ..database import (
    count_processing_documents,
    count_unanalysed_requirements,
    count_unmatched_requirements,
    count_unsorted_concepts,
    find_project_by_id,
    get_document_chunks,
    get_project_document,
    get_user_settings,
    replace_document_requirements,
    save_document_concepts,
    update_project_document_status,
)
from .academic.concept_service import embed_concepts, extract_concepts
from .academic.concept_tree_service import organise_concepts
from .requirements.requirement_link_service import analyse_links, sync_fr_rule_conflicts
from .requirements.requirement_rule_service import match_rules
from .requirements.requirement_service import embed_requirements, extract_requirements

logger = logging.getLogger(__name__)

LINKING: set[int] = set()
LINK_ERRORS: dict[int, str] = {}
RULE_MATCHING: set[int] = set()
RULE_ERRORS: dict[int, str] = {}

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
    category: str = "requirements",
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
    extracted = extract_requirements(chunk_texts, user_settings, category=category)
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
                # Functional requirements land as drafts: a human confirms them in the FR
                # panel before they take part in matching or retrieval. Rules are trusted.
                "confirmed": requirement.kind != "functional",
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
        user_settings = get_user_settings(user_id)
        analyse_links(project_id, user_id, user_settings, force=force)
        # A forced "compare everything" should also re-check FR<->rule agreements. The
        # normal pass leaves that to the matching workflow, which knows which FRs changed.
        sync_fr_rule_conflicts(project_id, user_id, user_settings, use_llm=force)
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


def run_rule_matching(project_id: int, user_id: int, force: bool = False) -> None:
    RULE_MATCHING.add(project_id)
    try:
        user_settings = get_user_settings(user_id)
        result = match_rules(project_id, user_id, user_settings, force=force)
        # The model pass only needs the FRs whose edges were just judged. The deterministic
        # pass is cheap and covers every FR because a new global rule applies to all of them.
        matched = sorted({
            edge["fr_id"] for edge in result.get("edges", [])
            if edge.get("fr_id") is not None
        })
        if result.get("edges"):
            # A new global rule can disagree with any FR, so the cheap deterministic pass
            # covers the whole project. The model pass only looks at FRs that were just
            # matched: the attached edge already says the rule is relevant to them.
            sync_fr_rule_conflicts(project_id)
            if matched:
                sync_fr_rule_conflicts(
                    project_id,
                    user_id,
                    user_settings,
                    only_fr_ids=matched,
                    use_llm=True,
                )
        RULE_ERRORS.pop(project_id, None)
    except Exception as exc:
        logger.warning("Couldn't match requirements against their rules for project %s: %s", project_id, exc)
        RULE_ERRORS[project_id] = str(exc)
    finally:
        RULE_MATCHING.discard(project_id)


def match_when_idle(project_id: int, user_id: int) -> None:
    if project_id in RULE_MATCHING or count_processing_documents(project_id) or not count_unmatched_requirements(project_id):
        return
    run_rule_matching(project_id, user_id)


def after_analysis(project_id: int, user_id: int) -> None:
    """Run the post-analysis pipeline as a LangGraph graph.

    START -> organise -> link -> match -> END

    Each step is a no-op when its work does not apply (concept projects skip
    linking/matching; requirement projects skip concept organisation), so one
    graph serves both experts.
    """
    POST_ANALYSIS_GRAPH.invoke({"project_id": project_id, "user_id": user_id})


class PostAnalysisState(TypedDict, total=False):
    project_id: int
    user_id: int


def _organise_node(state: PostAnalysisState) -> dict:
    organise_when_idle(state["project_id"], state["user_id"])
    return {}


def _link_node(state: PostAnalysisState) -> dict:
    link_when_idle(state["project_id"], state["user_id"])
    return {}


def _match_node(state: PostAnalysisState) -> dict:
    match_when_idle(state["project_id"], state["user_id"])
    return {}


def _build_post_analysis_graph():
    graph = StateGraph(PostAnalysisState)
    graph.add_node("organise", _organise_node)
    graph.add_node("link", _link_node)
    graph.add_node("match", _match_node)
    graph.add_edge(START, "organise")
    graph.add_edge("organise", "link")
    graph.add_edge("link", "match")
    graph.add_edge("match", END)
    return graph.compile()


POST_ANALYSIS_GRAPH = _build_post_analysis_graph()


def reanalyse_documents(project_id: int, user_id: int, document_ids: list[int]) -> None:
    project = find_project_by_id(project_id, user_id)
    kind = analysis_kind(project["expert"]) if project else None
    if not kind:
        return
    user_settings = get_user_settings(user_id)
    for document_id in document_ids:
        chunks = get_document_chunks(document_id, user_id)
        document = get_project_document(document_id, user_id)
        category = (document or {}).get("category") or "requirements"
        try:
            analyse_document(kind, document_id, project_id, [chunk["id"] for chunk in chunks], [chunk["content"] for chunk in chunks], user_settings, category=category)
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
    after_analysis(project_id, user_id)
