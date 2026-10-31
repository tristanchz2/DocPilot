"""Tracks top-level backtick and tilde fences during line-oriented Markdown scans.

Ported from WeKnora's chunker/fenced_code.go.
"""

from __future__ import annotations


class MarkdownFence:
    """Tracks top-level backtick (```) and tilde (~~~) fenced code blocks.

    Deliberately does not parse Markdown container blocks (lists/quotes).
    """

    __slots__ = ("marker", "length")

    def __init__(self) -> None:
        self.marker: str = ""
        self.length: int = 0

    def consume(self, line: str) -> tuple[bool, bool]:
        """Report whether *line* belongs to fenced code, including delimiters.

        Returns ``(code, delimiter)`` where *delimiter* identifies opening or
        closing fence lines so callers like the profiler can count code content
        without counting fence delimiters. An unclosed fence stays active
        through the end of the scan.
        """
        inside = self.length > 0
        # Scanners split on LF; remove trailing CR for CRLF documents.
        if line.endswith("\r"):
            line = line[:-1]

        indent = 0
        n = len(line)
        while indent < n and line[indent] == " ":
            indent += 1
        if indent > 3 or indent == n:
            return inside, False

        stripped = line[indent:]
        marker = stripped[0]
        if marker not in ("`", "~"):
            return inside, False

        length = 0
        m = len(stripped)
        while length < m and stripped[length] == marker:
            length += 1
        if length < 3:
            return inside, False

        rest = stripped[length:]
        if inside:
            if marker == self.marker and length >= self.length and rest.strip(" \t") == "":
                self.marker = ""
                self.length = 0
                return True, True
            return True, False

        # CommonMark: backtick info strings cannot themselves contain backticks.
        if marker == "`" and "`" in rest:
            return False, False

        self.marker = marker
        self.length = length
        return True, True

