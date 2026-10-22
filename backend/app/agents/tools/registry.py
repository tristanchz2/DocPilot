"""Resolve each expert's explicit tool allowlist against available implementations."""
from ..context import AgentContext
from ..experts.base import Expert
from ...core.document_chat import feature_enabled
from .academic import academic_tools
from .base import Tool
from .documents import document_tools
from .requirement import requirement_tools


def make_tools(ctx: AgentContext, expert: Expert) -> dict[str, Tool]:
    definitions = [*document_tools(ctx), *academic_tools(ctx), *requirement_tools(ctx)]
    available = {tool.name: tool for tool in definitions}
    if len(available) != len(definitions):
        raise RuntimeError("Duplicate agent tool registration.")
    if len(set(expert.tool_names)) != len(expert.tool_names):
        raise RuntimeError(f"Duplicate tools in expert {expert.name}.")
    missing = set(expert.tool_names) - available.keys()
    if missing:
        raise RuntimeError(f"Unknown tools in expert {expert.name}: {', '.join(sorted(missing))}.")
    disabled = set()
    if not feature_enabled("DOCUMENT_FULLTEXT_CHAT_ENABLED"):
        disabled.update(("read_document", "analyze_document"))
    if not feature_enabled("DOCUMENT_CHAT_ROUTING_ENABLED"):
        disabled.add("analyze_document")
    return {name: available[name] for name in expert.tool_names if name not in disabled}
