"""Compatibility imports; SQL retrieval now lives in app.repositories.retrieval."""
from ...repositories.retrieval import RetrievalSearchError, search

__all__ = ['RetrievalSearchError', 'search']
