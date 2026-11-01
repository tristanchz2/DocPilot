from contextlib import asynccontextmanager
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .core.logging_config import setup_logging
from .core.security import get_ssl_context, validate_password_strength
from .core.upload_limit import RequestSizeLimit
from .database import initialize_database
from .dependencies import current_user, public_user
from .routers import (
    assessments_router,
    auth_router,
    chat_router,
    chunking_router,
    collections_router,
    charts_router,
    concepts_router,
    requirements_router,
    documents_router,
    frs_router,
    health_router,
    preprocessors_router,
    projects_router,
    retrieval_router,
    settings_router,
    study_router,
)
from .services.documents.ingestion_service import fail_interrupted_documents
from .schemas import (
    ChunkItem,
    ChunkRequest,
    ChunkResponse,
    CollectionCreateRequest,
    CollectionProjectRequest,
    CollectionResponse,
    CollectionUpdateRequest,
    EmailRequest,
    LoginRequest,
    ProfileUpdateRequest,
    ProjectCreateRequest,
    ProjectResponse,
    ProjectUpdateRequest,
    RegisterRequest,
    ResetPasswordRequest,
    SettingsResponse,
    SettingsUpdateRequest,
    TestChatRequest,
    TestEmbeddingRequest,
    UserResponse,
    VerifyEmailRequest,
)
from .services import (
    chunk_markdown,
    chunk_markdown_with_chonkie,
    test_chat_connection,
    test_embedding_connection,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    setup_logging()
    initialize_database()
    fail_interrupted_documents()
    yield


app = FastAPI(title="ELEC5623 Multi-Expert Knowledge Assistant", lifespan=lifespan)
app.add_middleware(RequestSizeLimit)

origins = [value.strip() for value in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)

app.include_router(auth_router)
app.include_router(settings_router)
app.include_router(preprocessors_router)
app.include_router(projects_router)
app.include_router(collections_router)
app.include_router(documents_router)
app.include_router(charts_router)
app.include_router(concepts_router)
app.include_router(requirements_router)
app.include_router(frs_router)
app.include_router(study_router)
app.include_router(assessments_router)
app.include_router(retrieval_router)
app.include_router(chat_router)
app.include_router(chunking_router)
app.include_router(health_router)


__all__ = [
    "app",
    "lifespan",
    "current_user",
    "public_user",
    "get_ssl_context",
    "validate_password_strength",
    "chunk_markdown",
    "chunk_markdown_with_chonkie",
    "test_embedding_connection",
    "test_chat_connection",
    "LoginRequest",
    "UserResponse",
    "ProfileUpdateRequest",
    "ProjectCreateRequest",
    "ProjectUpdateRequest",
    "ProjectResponse",
    "CollectionCreateRequest",
    "CollectionUpdateRequest",
    "CollectionProjectRequest",
    "CollectionResponse",
    "RegisterRequest",
    "EmailRequest",
    "ResetPasswordRequest",
    "VerifyEmailRequest",
    "SettingsResponse",
    "SettingsUpdateRequest",
    "TestEmbeddingRequest",
    "TestChatRequest",
    "ChunkItem",
    "ChunkRequest",
    "ChunkResponse",
]
