"""Basic: document questions, comparisons and analysis."""
from .base import COMMON, DOCUMENT_TOOLS, Expert

BASIC = Expert(
    name="basic",
    instruction=COMMON + "\nExplain and compare the user's project documents clearly.",
    tool_names=DOCUMENT_TOOLS,
)
