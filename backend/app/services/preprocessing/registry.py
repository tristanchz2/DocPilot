import os

from .base import FileType, Preprocessor
from .docling import DoclingServePreprocessor
from .llm_markdown import LlmMarkdownPreprocessor
from .original_markdown import OriginalMarkdownPreprocessor

FILE_TYPES: tuple[FileType, ...] = (
    FileType("pdf", "PDF", (".pdf",), "docling"),
    FileType("word", "Word", (".doc", ".docx"), "docling"),
    FileType("powerpoint", "PowerPoint", (".ppt", ".pptx"), "docling"),
    FileType("excel", "Excel", (".xls", ".xlsx"), "docling"),
    FileType("markdown", "Markdown", (".md", ".markdown", ".txt"), "llm-markdown"),
)

TOOLS: tuple[Preprocessor, ...] = (
    DoclingServePreprocessor(),
    LlmMarkdownPreprocessor(),
    OriginalMarkdownPreprocessor(),
)


def get_file_type(file_type_id: str) -> FileType | None:
    return next((file_type for file_type in FILE_TYPES if file_type.id == file_type_id), None)


def file_type_for(filename: str) -> FileType | None:
    extension = os.path.splitext(filename)[1].lower()
    return next((file_type for file_type in FILE_TYPES if extension in file_type.extensions), None)


def get_tool(tool_id: str) -> Preprocessor | None:
    return next((tool for tool in TOOLS if tool.id == tool_id), None)


def tools_for(file_type: FileType) -> list[Preprocessor]:
    tools = [tool for tool in TOOLS if file_type.id in tool.file_types]
    return sorted(tools, key=lambda tool: tool.id != file_type.default_tool)


def resolve_tool(file_type: FileType, choices: dict[str, str]) -> Preprocessor:
    chosen = get_tool(choices.get(file_type.id, ""))
    if chosen is not None and file_type.id in chosen.file_types:
        return chosen
    return get_tool(file_type.default_tool)


def unsupported_message(filename: str) -> str:
    extension = os.path.splitext(filename)[1].lower()
    supported = "; ".join(f"{file_type.label} ({', '.join(file_type.extensions)})" for file_type in FILE_TYPES)
    subject = f"'{extension}' files" if extension else "Files without an extension"
    return f"{subject} aren't supported. Upload one of these instead: {supported}."
