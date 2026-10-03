from .auth import router as auth_router
from .chunking import router as chunking_router
from .collections import router as collections_router
from .documents import router as documents_router
from .health import router as health_router
from .projects import router as projects_router
from .retrieval import router as retrieval_router
from .settings import router as settings_router

__all__ = [
    "auth_router",
    "chunking_router",
    "collections_router",
    "documents_router",
    "health_router",
    "projects_router",
    "retrieval_router",
    "settings_router",
]

