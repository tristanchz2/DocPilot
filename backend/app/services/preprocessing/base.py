from abc import ABC, abstractmethod
from dataclasses import dataclass, field


class PreprocessingError(Exception):
    pass


@dataclass(frozen=True)
class FileType:
    id: str
    label: str
    extensions: tuple[str, ...]
    default_tool: str


@dataclass(frozen=True)
class ToolStatus:
    available: bool
    message: str = ""


@dataclass
class PreprocessResult:
    markdown: str
    tool: str
    notes: list[str] = field(default_factory=list)
    completeness: str = "unknown"


class Preprocessor(ABC):
    id: str
    label: str
    description: str
    file_types: frozenset[str]

    def status(self, user_settings: dict | None) -> ToolStatus:
        return ToolStatus(available=True)

    @abstractmethod
    def convert(self, filename: str, data: bytes, user_settings: dict | None) -> PreprocessResult:
        raise NotImplementedError


def decode_text(data: bytes) -> str:
    text = data.decode("utf-8-sig", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")
