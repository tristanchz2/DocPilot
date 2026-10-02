from datetime import datetime
from pydantic import BaseModel, Field, field_validator


class SettingsResponse(BaseModel):
    user_id: int
    embedding_provider: str
    embedding_base_url: str
    embedding_model: str
    embedding_dimension: int
    embedding_api_key: str = ""
    chat_provider: str = "ollama"
    chat_base_url: str = "http://localhost:11434"
    chat_model: str = "llama3.2"
    chat_api_key: str = ""
    created_at: datetime
    updated_at: datetime


class SettingsUpdateRequest(BaseModel):
    embedding_provider: str = Field(default="ollama", max_length=50)
    embedding_base_url: str = Field(default="http://localhost:11434", max_length=500)
    embedding_model: str = Field(min_length=1, max_length=100)
    embedding_dimension: int = Field(ge=1, le=16384)
    embedding_api_key: str = Field(default="", max_length=500)
    chat_provider: str = Field(default="ollama", max_length=50)
    chat_base_url: str = Field(default="http://localhost:11434", max_length=500)
    chat_model: str = Field(default="llama3.2", max_length=100)
    chat_api_key: str = Field(default="", max_length=500)

    @field_validator("embedding_base_url", "chat_base_url")
    @classmethod
    def validate_url(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        if not (v.startswith("http://") or v.startswith("https://")):
            raise ValueError("Base URL must start with http:// or https://")
        return v

    @field_validator("embedding_model", "chat_model")
    @classmethod
    def validate_model_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Model name cannot be empty")
        return v


class TestEmbeddingRequest(BaseModel):
    provider: str = Field(default="ollama")
    base_url: str = Field(default="http://localhost:11434")
    model: str = Field(min_length=1)
    dimension: int = Field(default=768, ge=1)
    api_key: str = Field(default="")
    test_prompt: str | None = Field(default="Knowledge Hub vector search test query")


class TestChatRequest(BaseModel):
    provider: str = Field(default="ollama")
    base_url: str = Field(default="http://localhost:11434")
    model: str = Field(min_length=1)
    prompt: str = Field(default="Respond with a short greeting and confirm Knowledge Hub LLM is connected.")
    api_key: str = Field(default="")
