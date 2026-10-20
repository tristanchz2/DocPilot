from .assessments import router as assessments_router
from .auth import router as auth_router
from .charts import router as charts_router
from .chat import router as chat_router
from .chunking import router as chunking_router
from .collections import router as collections_router
from .concepts import router as concepts_router
from .documents import router as documents_router
from .frs import router as frs_router
from .health import router as health_router
from .preprocessors import router as preprocessors_router
from .projects import router as projects_router
from .requirements import router as requirements_router
from .retrieval import router as retrieval_router
from .settings import router as settings_router
from .study import router as study_router

__all__ = [
    "assessments_router",
    "auth_router",
    "charts_router",
    "chat_router",
    "chunking_router",
    "collections_router",
    "concepts_router",
    "documents_router",
    "frs_router",
    "health_router",
    "preprocessors_router",
    "projects_router",
    "requirements_router",
    "retrieval_router",
    "settings_router",
    "study_router",
]

