"""Context-preserving Markdown table header tracking across split chunks.

Ported from WeKnora's chunker/header_tracker.go. When a large Markdown table is
split across multiple chunks, active table headers (header row + separator row)
are prepended as zero-width synthetic prefixes so subsequent chunks retain their
column definitions while Start/End offsets remain anchored to source positions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Use \A and \Z so Python's single-string matching matches Go RE2's ^ / $ without (?m).
_TABLE_START_PATTERN = re.compile(
    r"\A\s*(?:\|[^|\n]*)+[\r\n]+\s*(?:\|\s*:?-{3,}:?\s*)+\|?[\r\n]+\Z",
    re.DOTALL | re.IGNORECASE,
)
_TABLE_END_PATTERN = re.compile(
    r"\A\s*\Z|\A\s*[^|\s].*\Z",
    re.DOTALL | re.IGNORECASE,
)
_TABLE_ROW_PATTERN = re.compile(r"^\s*(?:\|[^|\n]*)+\|\s*$", re.MULTILINE)

MARKDOWN_TABLE_HOOK_PRIORITY = 15


@dataclass(frozen=True)
class HeaderTrackerHook:
    start_pattern: re.Pattern[str]
    end_pattern: re.Pattern[str]
    priority: int


DEFAULT_HEADER_HOOKS: tuple[HeaderTrackerHook, ...] = (
    HeaderTrackerHook(
        start_pattern=_TABLE_START_PATTERN,
        end_pattern=_TABLE_END_PATTERN,
        priority=MARKDOWN_TABLE_HOOK_PRIORITY,
    ),
)


def is_empty_table_header_row(header: str) -> bool:
    idx = header.find("\n")
    if idx < 0:
        return False
    row = header[:idx].strip()
    return all(ch in ("|", " ", "\t") for ch in row)


def extract_separator_line(header: str) -> str:
    for line in header.split("\n"):
        if "---" in line:
            return line + "\n"
    return ""


def split_ends_with_paragraph_break(split: str) -> bool:
    trimmed = split.rstrip(" \t\r")
    return trimmed.endswith("\n\n") or trimmed.endswith("\r\n\r\n")


def split_table_cells(line: str) -> list[str]:
    """Split a GFM table row at unescaped ``|`` cell delimiters."""
    parts: list[str] = []
    start = 0
    backslashes = 0
    for i, ch in enumerate(line):
        if ch == "\\":
            backslashes += 1
            continue
        if ch == "|" and backslashes % 2 == 0:
            parts.append(line[start:i])
            start = i + 1
        backslashes = 0
    parts.append(line[start:])
    return parts


def table_row_column_count(line: str) -> int:
    line = line.strip()
    if not line.startswith("|"):
        return 0
    parts = split_table_cells(line)
    if parts and parts[0].strip() == "":
        parts = parts[1:]
    if parts and parts[-1].strip() == "":
        parts = parts[:-1]
    return len(parts)


def first_table_row_column_count(text: str) -> int:
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped and _TABLE_ROW_PATTERN.match(stripped):
            return table_row_column_count(stripped)
    return 0


def header_table_column_count(header: str) -> int:
    for line in header.split("\n"):
        stripped = line.strip()
        if not stripped or "---" in stripped:
            continue
        n = table_row_column_count(stripped)
        if n > 0:
            return n
    return 0


def header_column_mismatch(headers: str, next_unit: str) -> bool:
    """Return True if *next_unit* starts a table with different width than *headers*."""
    header_cols = header_table_column_count(headers)
    row_cols = first_table_row_column_count(next_unit)
    return header_cols > 0 and row_cols > 0 and header_cols != row_cols


def header_column_row(header: str) -> str:
    """Extract the meaningful column-name line from *header*, or ``''``."""
    for line in header.split("\n"):
        stripped = line.strip()
        if not stripped or "---" in stripped:
            continue
        if not all(ch in ("|", " ", "\t") for ch in stripped):
            return stripped
    return ""


def header_already_present(headers: str, overlap_text: str, unit_text: str) -> bool:
    """Return True if the column-name row from *headers* is already in overlap or unit."""
    if headers in overlap_text or headers in unit_text:
        return True
    col_row = header_column_row(headers)
    if not col_row:
        return False
    return col_row in overlap_text or col_row in unit_text


class HeaderTracker:
    """Maintains active contextual headers (e.g., Markdown table headers) across units."""

    def __init__(self, hooks: tuple[HeaderTrackerHook, ...] = DEFAULT_HEADER_HOOKS) -> None:
        self.hooks = hooks
        self.active_headers: dict[int, str] = {}
        self.ended_headers: set[int] = set()
        self.pending_extend: set[int] = set()
        self.pending_table_break: bool = False
        self.header_ended_this_unit: bool = False

    def _clear_table_header(self, *, allow_new_start: bool = False) -> None:
        if not allow_new_start:
            self.ended_headers.add(MARKDOWN_TABLE_HOOK_PRIORITY)
        self.active_headers.pop(MARKDOWN_TABLE_HOOK_PRIORITY, None)
        self.pending_extend.discard(MARKDOWN_TABLE_HOOK_PRIORITY)

    def _end_table_header_on_column_mismatch(self, split: str) -> None:
        header = self.active_headers.get(MARKDOWN_TABLE_HOOK_PRIORITY)
        if header is None:
            return
        row_cols = first_table_row_column_count(split)
        header_cols = header_table_column_count(header)
        if row_cols > 0 and header_cols > 0 and row_cols != header_cols:
            self._clear_table_header(allow_new_start=True)
            self.header_ended_this_unit = True

    def update(self, split: str) -> None:
        self.header_ended_this_unit = False

        if self.pending_table_break:
            self.pending_table_break = False
            if MARKDOWN_TABLE_HOOK_PRIORITY in self.active_headers:
                if first_table_row_column_count(split) > 0:
                    self._clear_table_header(allow_new_start=True)
                    self.header_ended_this_unit = True
                else:
                    self._clear_table_header()

        # 1. Check header-end markers among active headers
        for hook in self.hooks:
            if hook.priority in self.active_headers:
                if hook.end_pattern.search(split) is not None:
                    self.ended_headers.add(hook.priority)
                    self.active_headers.pop(hook.priority, None)
                    self.pending_extend.discard(hook.priority)

        # 1b. Paragraph splits consume blank lines between tables; also detect column mismatches
        if MARKDOWN_TABLE_HOOK_PRIORITY in self.active_headers:
            if MARKDOWN_TABLE_HOOK_PRIORITY not in self.pending_extend:
                if split_ends_with_paragraph_break(split):
                    self.pending_table_break = True
                else:
                    self._end_table_header_on_column_mismatch(split)

        # 2. Rewrite empty header rows ("||") using the first data row as column names
        for p in list(self.pending_extend):
            if p in self.active_headers and _TABLE_ROW_PATTERN.search(split) is not None:
                sep = extract_separator_line(self.active_headers[p])
                self.active_headers[p] = split + sep
            self.pending_extend.discard(p)

        # 3. Check for new header-start markers
        for hook in self.hooks:
            if hook.priority in self.active_headers or hook.priority in self.ended_headers:
                continue
            m = hook.start_pattern.search(split)
            if m is not None and m.group(0):
                loc = m.group(0)
                self.active_headers[hook.priority] = loc
                if is_empty_table_header_row(loc):
                    self.pending_extend.add(hook.priority)

        # 4. Reset ended set once all active headers clear so subsequent tables are tracked
        if not self.active_headers:
            self.ended_headers.clear()

    def get_headers(self) -> str:
        if not self.active_headers:
            return ""
        sorted_entries = sorted(self.active_headers.items(), key=lambda kv: kv[0], reverse=True)
        return "\n".join(text for _, text in sorted_entries)
