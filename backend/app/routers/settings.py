from fastapi import APIRouter, Depends

from ..database import get_user_settings, update_user_settings
from ..dependencies import current_user
from ..schemas.settings import (
    SettingsResponse,
    SettingsUpdateRequest,
    TestChatRequest,
    TestEmbeddingRequest,
)
from ..services.llm.llm_service import test_chat_connection, test_embedding_connection

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("", response_model=SettingsResponse)
def get_settings(user: dict = Depends(current_user)) -> dict:
    return get_user_settings(user["id"])


@router.patch("", response_model=SettingsResponse)
def patch_settings(payload: SettingsUpdateRequest, user: dict = Depends(current_user)) -> dict:
    return update_user_settings(
        user_id=user["id"],
        embedding_provider=payload.embedding_provider,
        embedding_base_url=payload.embedding_base_url,
        embedding_model=payload.embedding_model,
        embedding_dimension=payload.embedding_dimension,
        embedding_api_key=payload.embedding_api_key,
        chat_provider=payload.chat_provider,
        chat_base_url=payload.chat_base_url,
        chat_model=payload.chat_model,
        chat_api_key=payload.chat_api_key,
    )


@router.post("/test-embedding")
def test_embedding(payload: TestEmbeddingRequest, user: dict = Depends(current_user)) -> dict:
    return test_embedding_connection(payload)


@router.post("/test-chat")
def test_chat(payload: TestChatRequest, user: dict = Depends(current_user)) -> dict:
    return test_chat_connection(payload)
