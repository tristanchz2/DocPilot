"""Versioned, repository-owned instructions for the Academic expert."""
from pathlib import Path


def review_mistakes_instructions() -> str:
    text = (Path(__file__).parent / "review-mistakes" / "SKILL.md").read_text(encoding="utf-8")
    # Only this fixed repository path is trusted; never load user-supplied skill paths.
    _, frontmatter, body = text.split("---", 2)
    return body.strip()
