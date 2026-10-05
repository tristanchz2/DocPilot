import logging
from concurrent.futures import ThreadPoolExecutor

from ...database import get_preprocessor_choices
from .base import Preprocessor, PreprocessingError, PreprocessResult, ToolStatus
from .legacy_office import upgrade_legacy_office
from .registry import FILE_TYPES, TOOLS, file_type_for, resolve_tool, tools_for, unsupported_message

logger = logging.getLogger(__name__)


def run_preprocessing(filename: str, data: bytes, user_id: int, user_settings: dict | None) -> PreprocessResult:
    file_type = file_type_for(filename)
    if file_type is None:
        raise PreprocessingError(unsupported_message(filename))
    tool = resolve_tool(file_type, get_preprocessor_choices(user_id))
    converted_name, converted_data = upgrade_legacy_office(filename, data)
    result = tool.convert(converted_name, converted_data, user_settings)
    for note in result.notes:
        logger.info("Preprocessed %s with %s: %s", filename, tool.id, note)
    return result


def _check(tool: Preprocessor, user_settings: dict | None) -> ToolStatus:
    try:
        return tool.status(user_settings)
    except Exception as exc:
        logger.warning("Status check for %s failed: %s", tool.id, exc)
        return ToolStatus(available=False, message="Couldn't check whether this tool is ready.")


def preprocessor_catalog(user_id: int, user_settings: dict | None) -> list[dict]:
    choices = get_preprocessor_choices(user_id)
    with ThreadPoolExecutor(max_workers=len(TOOLS)) as pool:
        pending = {tool.id: pool.submit(_check, tool, user_settings) for tool in TOOLS}
    statuses = {tool_id: future.result() for tool_id, future in pending.items()}

    return [
        {
            "id": file_type.id,
            "label": file_type.label,
            "extensions": list(file_type.extensions),
            "default_tool": file_type.default_tool,
            "selected_tool": resolve_tool(file_type, choices).id,
            "tools": [
                {
                    "id": tool.id,
                    "label": tool.label,
                    "description": tool.description,
                    "available": statuses[tool.id].available,
                    "status_message": statuses[tool.id].message,
                }
                for tool in tools_for(file_type)
            ],
        }
        for file_type in FILE_TYPES
    ]
