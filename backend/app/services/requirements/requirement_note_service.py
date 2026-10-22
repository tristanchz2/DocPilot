import logging

from ...database import create_requirement_note, get_project_requirement, list_requirement_links
from ..rag.embedding_service import generate_embeddings_for_chunks
from .requirement_link_service import analyse_links
from .requirement_service import MAX_TITLE_CHARS, clean, normalise_kind

logger = logging.getLogger(__name__)


def add_note(
    project_id: int,
    user_id: int,
    text: str,
    kind: str,
    code: str,
    title: str,
    user_settings: dict | None,
) -> dict:
    text = clean(text, 1200)
    title = clean(title, MAX_TITLE_CHARS) or text.split(". ")[0][:MAX_TITLE_CHARS].rstrip(" .,;:")
    embedding = generate_embeddings_for_chunks([f"{title}: {text}"], user_settings)
    row = create_requirement_note(
        project_id,
        title=title,
        text=text,
        kind=normalise_kind(kind),
        code=clean(code, 40),
        embedding=embedding[0] if embedding else None,
    )
    checked, error = True, ""
    try:
        analyse_links(project_id, user_id, user_settings, only_ids=[row["id"]])
    except Exception as exc:
        logger.warning("Couldn't check note %s against the other requirements: %s", row["id"], exc)
        checked, error = False, str(exc)
    links = [
        link
        for link in list_requirement_links(project_id, user_id, include_fr_rule=False)
        if row["id"] in (link["source_id"], link["target_id"])
    ]
    return {"requirement": get_project_requirement(row["id"], project_id, user_id), "links": links, "checked": checked, "error": error}
