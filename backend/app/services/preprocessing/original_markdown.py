from .base import Preprocessor, PreprocessingError, PreprocessResult, decode_text


class OriginalMarkdownPreprocessor(Preprocessor):
    id = "markdown-original"
    label = "Keep original"
    description = "Uses the file exactly as written. Fastest, and no model is involved."
    file_types = frozenset({"markdown"})

    def convert(self, filename: str, data: bytes, user_settings: dict | None) -> PreprocessResult:
        text = decode_text(data)
        if not text.strip():
            raise PreprocessingError("The file is empty.")
        return PreprocessResult(markdown=text, tool=self.id, completeness="complete")
