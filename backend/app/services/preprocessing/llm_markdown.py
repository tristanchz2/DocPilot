import re
from collections import Counter
from dataclasses import dataclass

from ..llm.llm_service import chat_complete
from ..llm.llm_trace import call_context
from ..documents.summary_service import check_llm_configured
from .base import Preprocessor, PreprocessingError, PreprocessResult, ToolStatus, decode_text

SECTION_CHARS = 2500
CALL_TIMEOUT_SECONDS = 180

SYSTEM_PROMPT = """You turn human-written Markdown into clean, standard Markdown.

Keep the content exactly as written: every word, number, link, URL and symbol, in the same order and the same language. Do not add, remove, summarise, translate or correct anything.

Change only the formatting:
- Headings use #, ##, ### and so on. Keep the levels consistent and do not skip a level.
- A short line that is clearly acting as a heading, such as a bold line on its own, becomes a heading.
- Bullet lists use "-". Numbered lists use "1.", "2.", "3.". Indent nested items under their parent.
- Tables become pipe tables. If a table has no header row, use its first row as the header.
- Leave inline code, links, images and emphasis inside sentences as they are.
- Separate blocks with one blank line.

Tokens like ⟦CODE_0⟧ stand for code blocks. Copy each one unchanged on its own line, in the same place.

Reply with the Markdown only, without explanations and without wrapping it in a code fence."""

_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_HEADING = re.compile(r"^ {0,3}#{1,6}\s")
_WRAPPED_REPLY = re.compile(r"^\s*```(?:markdown|md)?[ \t]*\n(.*?)\n```\s*$", re.DOTALL | re.IGNORECASE)
_WORD = re.compile(r"[^\W_]+")
_LIST_MARKER = re.compile(r"^[ \t>]*(?:[-*+]|\d{1,9}[.)])[ \t]+", re.MULTILINE)


@dataclass
class Block:
    text: str
    protected: bool = False

    @property
    def is_heading(self) -> bool:
        return not self.protected and bool(_HEADING.match(self.text))


def split_blocks(text: str) -> list[Block]:
    lines = text.split("\n")
    blocks: list[Block] = []
    paragraph: list[str] = []
    index = 0

    def flush_paragraph() -> None:
        if paragraph:
            blocks.append(Block("\n".join(paragraph)))
            paragraph.clear()

    if lines and lines[0].strip() == "---":
        for end in range(1, len(lines)):
            if lines[end].strip() in ("---", "..."):
                blocks.append(Block("\n".join(lines[: end + 1]), protected=True))
                index = end + 1
                break

    while index < len(lines):
        line = lines[index]
        fence = _FENCE_OPEN.match(line)
        if fence:
            flush_paragraph()
            marker = fence.group(1)
            closing = re.compile(rf"^ {{0,3}}{re.escape(marker[0])}{{{len(marker)},}}\s*$")
            end = index + 1
            while end < len(lines) and not closing.match(lines[end]):
                end += 1
            blocks.append(Block("\n".join(lines[index : end + 1]), protected=True))
            index = end + 1
            continue
        if line.strip():
            paragraph.append(line)
        else:
            flush_paragraph()
        index += 1
    flush_paragraph()
    return blocks


def group_sections(blocks: list[Block], max_chars: int = SECTION_CHARS) -> list[list[Block]]:
    sections: list[list[Block]] = []
    current: list[Block] = []
    size = 0
    for block in blocks:
        starts_new = current and (
            size + len(block.text) > max_chars or (block.is_heading and size >= max_chars // 3)
        )
        if starts_new:
            sections.append(current)
            current, size = [], 0
        current.append(block)
        size += len(block.text)
    if current:
        sections.append(current)
    return sections


def content_tokens(text: str) -> Counter:
    tokens: Counter = Counter()
    for word in _WORD.findall(_LIST_MARKER.sub("", text)):
        if word.isascii():
            tokens[word.lower()] += 1
        else:
            tokens.update(word)
    return tokens


def preserves_content(original: str, rewritten: str) -> bool:
    before = content_tokens(original)
    after = content_tokens(rewritten)
    allowed = sum(before.values()) // 100
    missing = sum((before - after).values())
    added = sum((after - before).values())
    return missing <= allowed and added <= allowed


def unwrap_reply(reply: str) -> str:
    match = _WRAPPED_REPLY.match(reply)
    return (match.group(1) if match else reply).strip()


class LlmMarkdownPreprocessor(Preprocessor):
    id = "llm-markdown"
    label = "LLM normalization"
    description = (
        "Your chat model reformats headings, lists and tables into standard Markdown without changing the wording. "
        "Any section whose wording would change is kept as written."
    )
    file_types = frozenset({"markdown"})

    def status(self, user_settings: dict | None) -> ToolStatus:
        ready, message = check_llm_configured(user_settings)
        return ToolStatus(available=ready, message="" if ready else message)

    def convert(self, filename: str, data: bytes, user_settings: dict | None) -> PreprocessResult:
        text = decode_text(data)
        if not text.strip():
            raise PreprocessingError("The file is empty.")

        sections = group_sections(split_blocks(text))
        output: list[str] = []
        kept_as_written = 0
        for section in sections:
            normalized = self._normalize_section(section, user_settings)
            if normalized is None:
                kept_as_written += 1
                normalized = "\n\n".join(block.text for block in section)
            output.append(normalized)

        notes = []
        rewritable = sum(1 for section in sections if any(not block.protected for block in section))
        if kept_as_written:
            notes.append(f"{kept_as_written} of {rewritable} sections were kept as written so their wording stays exactly as uploaded.")
        return PreprocessResult(markdown="\n\n".join(output).strip() + "\n", tool=self.id, notes=notes, completeness="complete")

    def _normalize_section(self, section: list[Block], user_settings: dict | None) -> str | None:
        if all(block.protected for block in section):
            return "\n\n".join(block.text for block in section)

        protected: dict[str, str] = {}
        masked_parts = []
        for block in section:
            if block.protected:
                token = f"⟦CODE_{len(protected)}⟧"
                protected[token] = block.text
                masked_parts.append(token)
            else:
                masked_parts.append(block.text)
        masked = "\n\n".join(masked_parts)
        if len(masked) > SECTION_CHARS * 2:
            return None

        try:
            with call_context("markdown normalization"):
                reply = unwrap_reply(chat_complete(SYSTEM_PROMPT, masked, user_settings, timeout=CALL_TIMEOUT_SECONDS))
        except RuntimeError as exc:
            raise PreprocessingError(
                f"{exc} Check your chat model in Settings, or choose “Keep original” for Markdown files."
            ) from None

        if any(reply.count(token) != 1 for token in protected):
            return None
        if any(_FENCE_OPEN.match(line) for line in reply.split("\n")):
            return None
        if not preserves_content(masked, reply):
            return None
        for token, original in protected.items():
            reply = reply.replace(token, original)
        return reply
