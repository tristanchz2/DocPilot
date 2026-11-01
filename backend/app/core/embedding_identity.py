"""Embedding-space identity shared by indexing, storage and retrieval."""
import hashlib
import math


def valid_vector(value):
    return (isinstance(value, list) and bool(value)
            and all(isinstance(x, (int, float)) and not isinstance(x, bool)
                    and math.isfinite(x) for x in value)
            and any(x != 0 for x in value))


def embedding_identity(settings, dimension=None):
    settings = settings or {}
    endpoint = (settings.get('embedding_base_url') or 'http://localhost:11434').strip().rstrip('/')
    identity = {
        'version': 1,
        'provider': (settings.get('embedding_provider') or 'ollama').strip().lower(),
        'model': (settings.get('embedding_model') or 'nomic-embed-text').strip(),
        # Distinguish deployments without storing URLs, credentials or API keys.
        'endpoint_hash': hashlib.sha256(endpoint.encode()).hexdigest(),
    }
    if dimension is not None:
        identity['dimension'] = dimension
    return identity
