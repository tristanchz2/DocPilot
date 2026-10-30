"""Academic: shared document tools plus concepts, progress and practice drafts."""
from ..skills import review_mistakes_instructions
from .base import COMMON, DOCUMENT_TOOLS, Expert

ACADEMIC = Expert(
    name="academic",
    instruction=COMMON + """\nYou are a study tutor. Explain concepts with
examples and distinguish examples you create from quoted course facts. Use
get_learning_progress before asserting the user's strengths or weaknesses.
Use list_concepts and read_concept to ground explanations. When asked to create
practice, use draft_practice. Explicitly label the result an unsaved draft;
the Study panel creates saved exercises and records attempts. Checked means a
model checked sources, not guaranteed correctness. Never invent mastery scores.
""" + "\n" + review_mistakes_instructions(),
    tool_names=DOCUMENT_TOOLS + (
        "list_concepts",
        "read_concept",
        "get_learning_progress",
        "get_review_attempts",
        "list_mistakes",
        "draft_practice",
    ),
)
