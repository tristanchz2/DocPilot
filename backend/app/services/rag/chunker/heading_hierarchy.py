"""Markdown heading stack for context-breadcrumb generation.

Ported from WeKnora's chunker/heading_hierarchy.go.
"""

from __future__ import annotations

from .patterns import MARKDOWN_HEADING_PATTERN


class HeadingHierarchy:
    """Maintains a stack of active Markdown headings indexed by level (1..6).

    Pushing a level-N heading clears every entry of level >= N because previous
    siblings and descendants are no longer in scope.
    """

    __slots__ = ("_stack", "_depth")

    def __init__(self) -> None:
        self._stack: list[str] = ["", "", "", "", "", ""]
        self._depth: int = 0

    def copy(self) -> HeadingHierarchy:
        clone = HeadingHierarchy()
        clone._stack = list(self._stack)
        clone._depth = self._depth
        return clone

    def observe(self, line: str) -> tuple[int, str]:
        """Parse *line* and update the hierarchy if it is an ATX Markdown heading."""
        clean = line[:-1] if line.endswith("\r") else line
        m = MARKDOWN_HEADING_PATTERN.match(clean)
        if m is None:
            return 0, ""
        level = len(m.group(1))
        if level < 1 or level > 6:
            return 0, ""
        heading = m.group(2).strip()
        self._stack[level - 1] = heading
        for i in range(level, 6):
            self._stack[i] = ""

        if level > self._depth:
            self._depth = level
        else:
            self._depth = 0
            for i in range(6):
                if self._stack[i] != "":
                    self._depth = i + 1
        return level, heading

    def breadcrumb(self) -> str:
        """Return active headings joined by ``' > '`` (empty string if none)."""
        if self._depth == 0:
            return ""
        parts = [self._stack[i] for i in range(self._depth) if self._stack[i]]
        return " > ".join(parts)

    def breadcrumb_with_hashes(self) -> str:
        """Return active headings with ``#`` prefixes separated by newlines."""
        if self._depth == 0:
            return ""
        lines: list[str] = []
        for i in range(self._depth):
            if self._stack[i]:
                lines.append(f"{'#' * (i + 1)} {self._stack[i]}")
        return "\n".join(lines)

    @property
    def depth(self) -> int:
        return self._depth

    def reset(self) -> None:
        for i in range(6):
            self._stack[i] = ""
        self._depth = 0

