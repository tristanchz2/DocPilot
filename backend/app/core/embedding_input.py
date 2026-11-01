"""Canonical document embedding input shared by ingestion and reindexing."""
import hashlib
from .embedding_identity import embedding_identity

INPUT_STRATEGY = 'chunk-context-header-body-v1'


def build_embedding_input(content: str, summary: str | None = None, context_header: str | None = None) -> str:
    parts = []
    if summary and summary.strip():
        parts.append('【Context】' + summary.strip())
    if context_header and context_header.strip():
        parts.append(context_header.strip())
    parts.append(content.strip())
    return '\n\n'.join(parts)


def chunk_embedding_input(chunk: dict) -> str:
    return build_embedding_input(chunk['content'], chunk.get('summary'), chunk.get('context_header'))


def embedding_input_hash(chunk: dict) -> str:
    return hashlib.sha256(chunk_embedding_input(chunk).encode('utf-8')).hexdigest()


def document_embedding_profile(settings, dimension=None):
    return {**embedding_identity(settings, dimension), 'input_strategy': INPUT_STRATEGY}
