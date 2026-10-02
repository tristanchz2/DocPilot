import json
import logging
import os
import re
import ssl
import time
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone

def get_ssl_context() -> ssl.SSLContext:
    # 1. Allow developer to explicitly bypass SSL verification in .env if using proxies/self-signed certs
    if os.getenv("SSL_VERIFY", "true").lower() in ("false", "0", "no", "off"):
        ctx = ssl._create_unverified_context()
        return ctx

    # 2. Check if user specified a custom CA bundle in .env
    custom_ca = os.getenv("SSL_CERT_FILE") or os.getenv("REQUESTS_CA_BUNDLE")
    if custom_ca and os.path.exists(custom_ca):
        try:
            return ssl.create_default_context(cafile=custom_ca)
        except Exception:
            pass

    # 3. Default to Mozilla root certificates via certifi
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        try:
            return ssl.create_default_context()
        except Exception:
            return ssl._create_unverified_context()


import psycopg
import redis
from fastapi import Cookie, Depends, FastAPI, File, HTTPException, Request, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field, field_validator

from .auth import COOKIE_NAME, create_access_token, decode_access_token, hash_password, verify_password
from .database import (
    add_project_to_collection,
    create_collection,
    create_project,
    create_user,
    delete_collection,
    delete_project,
    find_collection_by_id,
    find_project_by_id,
    find_user_by_email,
    find_user_by_id,
    get_user_settings,
    initialize_database,
    list_collections,
    list_projects,
    remove_project_from_collection,
    update_collection,
    update_password,
    update_profile,
    update_project,
    update_user_settings,
    verify_user,
)

logger = logging.getLogger(__name__)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    remember: bool = False


class UserResponse(BaseModel):
    id: int
    username: str
    email: str
    phone: str | None
    birthday: date | None


class ProfileUpdateRequest(BaseModel):
    username: str = Field(min_length=1, max_length=60)
    phone: str | None = Field(default=None, max_length=30)
    birthday: date | None = None

    @field_validator("username")
    @classmethod
    def username_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Nickname cannot be blank")
        return value.strip()

    @field_validator("phone")
    @classmethod
    def phone_must_look_like_a_number(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip()
        if not re.fullmatch(r"[0-9+()\-\s]{6,30}", cleaned):
            raise ValueError("Phone number may only contain digits, spaces and + - ( )")
        return cleaned

    @field_validator("birthday")
    @classmethod
    def birthday_must_be_a_past_date(cls, value: date | None) -> date | None:
        if value is None:
            return None
        if value > date.today():
            raise ValueError("Birthday cannot be in the future")
        if value.year < 1900:
            raise ValueError("Birthday is not a realistic date")
        return value


class ProjectCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Project title cannot be blank")
        return value.strip()


class ProjectUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    is_pinned: bool | None = None
    is_archived: bool | None = None

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.strip():
            raise ValueError("Project title cannot be blank")
        return value.strip()


class ProjectResponse(BaseModel):
    id: int
    title: str
    is_pinned: bool
    is_archived: bool
    created_at: datetime
    updated_at: datetime


class CollectionCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Collection title cannot be blank")
        return value.strip()


class CollectionUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.strip():
            raise ValueError("Collection title cannot be blank")
        return value.strip()


class CollectionProjectRequest(BaseModel):
    project_id: int


class CollectionResponse(BaseModel):
    id: int
    title: str
    project_ids: list[int]
    created_at: datetime
    updated_at: datetime


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)

    @field_validator("password")
    @classmethod
    def password_must_be_strong(cls, value: str) -> str:
        return validate_password_strength(value)


class EmailRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    code: str | None = Field(default=None)
    password: str = Field(min_length=8, max_length=200)

    @field_validator("password")
    @classmethod
    def password_must_be_strong(cls, value: str) -> str:
        return validate_password_strength(value)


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


class VerifyEmailRequest(BaseModel):
    email: EmailStr
    code: str = Field(default="")


class ChunkItem(BaseModel):
    index: int
    text: str
    token_count: int
    start_index: int
    end_index: int


class ChunkRequest(BaseModel):
    filename: str
    content: str
    chunk_size: int = Field(default=512, ge=20, le=8192)


class ChunkResponse(BaseModel):
    success: bool = True
    filename: str
    total_chunks: int
    total_characters: int
    chunks: list[ChunkItem]


def validate_password_strength(value: str) -> str:
    if not any(character.islower() for character in value):
        raise ValueError("Password must contain a lowercase letter")
    if not any(character.isupper() for character in value):
        raise ValueError("Password must contain an uppercase letter")
    if not any(character.isdigit() for character in value):
        raise ValueError("Password must contain a number")
    return value


def public_user(user: dict) -> UserResponse:
    return UserResponse(id=user["id"], username=user["username"], email=user["email"], phone=user.get("phone"), birthday=user.get("birthday"))


def current_user(session: str | None = Cookie(default=None, alias=COOKIE_NAME)) -> dict:
    user_id = decode_access_token(session) if session else None
    user = find_user_by_id(user_id) if user_id is not None else None
    if not user or not user["is_active"]:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    return user


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    yield


app = FastAPI(title="ELEC5623 Multi-Expert Knowledge Assistant", lifespan=lifespan)
origins = [value.strip() for value in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)


@app.post("/api/auth/login", response_model=UserResponse)
def login(payload: LoginRequest, response: Response) -> UserResponse:
    user = find_user_by_email(str(payload.email))
    if not user or not user["is_active"] or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    token, max_age = create_access_token(user["id"], payload.remember)
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        secure=os.getenv("AUTH_COOKIE_SECURE", "false").lower() == "true",
        samesite="lax",
        max_age=max_age if payload.remember else None,
        path="/",
    )
    return public_user(user)


@app.post("/api/auth/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest) -> dict[str, str]:
    existing_user = find_user_by_email(str(payload.email))
    if existing_user:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered")
    password_hash = hash_password(payload.password)
    try:
        user = create_user("", str(payload.email), password_hash)
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered") from None

    return {"message": "Registration successful. You can now sign in."}


@app.post("/api/auth/verify-email")
def verify_email(payload: VerifyEmailRequest) -> dict[str, str]:
    user = find_user_by_email(str(payload.email))
    if user:
        verify_user(user["id"])
    return {"message": "Email verified. You can now sign in."}


@app.post("/api/auth/forgot-password", status_code=status.HTTP_202_ACCEPTED)
def forgot_password(payload: EmailRequest) -> dict[str, str]:
    return {"message": "Password reset is available."}


@app.post("/api/auth/reset-password")
def reset_password(payload: ResetPasswordRequest) -> dict[str, str]:
    user = find_user_by_email(str(payload.email))
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Email is not registered")
    update_password(user["id"], hash_password(payload.password))
    return {"message": "Password updated. You can now sign in."}


@app.get("/api/auth/me", response_model=UserResponse)
def me(user: dict = Depends(current_user)) -> UserResponse:
    return public_user(user)


@app.patch("/api/auth/me", response_model=UserResponse)
def patch_me(payload: ProfileUpdateRequest, user: dict = Depends(current_user)) -> UserResponse:
    updated = update_profile(user["id"], payload.username, payload.phone, payload.birthday)
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return public_user(updated)


@app.get("/api/settings", response_model=SettingsResponse)
def get_settings(user: dict = Depends(current_user)) -> dict:
    return get_user_settings(user["id"])


@app.patch("/api/settings", response_model=SettingsResponse)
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


@app.post("/api/settings/test-embedding")
def test_embedding(payload: TestEmbeddingRequest, user: dict = Depends(current_user)) -> dict:
    provider = payload.provider.strip().lower()
    base_url = payload.base_url.strip().rstrip("/")
    model = payload.model.strip()
    test_prompt = (payload.test_prompt or "").strip() or "Knowledge Hub vector search test query"

    if provider == "ollama":
        available_models = []
        try:
            req = urllib.request.Request(f"{base_url}/api/tags", headers={"User-Agent": "KnowledgeHub/1.0"})
            with urllib.request.urlopen(req, timeout=5) as response:
                tags_data = json.loads(response.read().decode("utf-8"))
                available_models = [m.get("name", "") for m in tags_data.get("models", [])]
        except urllib.error.URLError:
            hint = ""
            if "localhost" in base_url or "127.0.0.1" in base_url:
                hint = " If running backend inside Docker, try using 'http://host.docker.internal:11434'."
            return {
                "success": False,
                "status": "failed",
                "message": f"Cannot connect to Ollama at {base_url}. Make sure Ollama is running ('ollama serve').{hint}",
                "available_models": [],
                "raw_output": f"Connection refused to {base_url}/api/tags.{hint}",
            }
        except Exception as e:
            return {
                "success": False,
                "status": "failed",
                "message": f"Error contacting Ollama: {str(e)}",
                "available_models": [],
                "raw_output": str(e),
            }

        start_time = time.time()
        used_model = model or (available_models[0] if available_models else "nomic-embed-text")
        embed_endpoints = [
            (f"{base_url}/api/embeddings", {"model": used_model, "prompt": test_prompt}),
            (f"{base_url}/api/embed", {"model": used_model, "input": test_prompt}),
        ]
        last_error = None
        detected_dim = None
        sample_vector = None

        for endpoint, body in embed_endpoints:
            try:
                data_bytes = json.dumps(body).encode("utf-8")
                req = urllib.request.Request(
                    endpoint,
                    data=data_bytes,
                    headers={"Content-Type": "application/json", "User-Agent": "KnowledgeHub/1.0"},
                )
                with urllib.request.urlopen(req, timeout=15) as response:
                    res = json.loads(response.read().decode("utf-8"))
                    raw_vec = None
                    if "embedding" in res and isinstance(res["embedding"], list):
                        raw_vec = res["embedding"]
                    elif "embeddings" in res and isinstance(res["embeddings"], list) and len(res["embeddings"]) > 0:
                        raw_vec = res["embeddings"][0]

                    if raw_vec is not None:
                        detected_dim = len(raw_vec)
                        sample_vector = [round(float(v), 5) for v in raw_vec[:8]]
                        break
            except urllib.error.HTTPError as e:
                try:
                    err_payload = json.loads(e.read().decode("utf-8"))
                    last_error = err_payload.get("error", e.reason)
                except Exception:
                    last_error = str(e.reason)
            except Exception as e:
                last_error = str(e)

        latency_ms = round((time.time() - start_time) * 1000, 1)

        if detected_dim is not None:
            dim_match = detected_dim == payload.dimension
            msg = (
                f"Model '{used_model}' returned {detected_dim}-dimensional vector ({latency_ms}ms)."
                if dim_match
                else f"Model generated {detected_dim} dimensions, but configured is {payload.dimension}."
            )
            raw_out = (
                f"> Endpoint: {base_url}/api/embeddings\n"
                f"> Model: {used_model}\n"
                f"> Prompt: \"{test_prompt}\"\n"
                f"> Status: 200 OK ({latency_ms}ms)\n"
                f"> Dimension: {detected_dim} floats [{'MATCH' if dim_match else 'MISMATCH - configured ' + str(payload.dimension)}]\n"
                f"> Sample Vector [0..7]:\n  {sample_vector}"
            )
            return {
                "success": True,
                "status": "verified" if dim_match else "mismatch",
                "message": msg,
                "detected_dimension": detected_dim,
                "dimension_match": dim_match,
                "latency_ms": latency_ms,
                "available_models": available_models,
                "detected_model": used_model,
                "sample_vector": sample_vector,
                "tested_prompt": test_prompt,
                "raw_output": raw_out,
            }
        elif available_models:
            raw_out = (
                f"> Endpoint: {base_url}/api/tags\n"
                f"> Status: 200 OK\n"
                f"> Available models in Ollama: {available_models}\n"
                f"> Note: '{used_model}' did not return embeddings ({last_error or 'not an embedding model'}).\n"
                f"> Tip: Run 'ollama pull nomic-embed-text' if you need a dedicated embedding model."
            )
            return {
                "success": True,
                "status": "models_found",
                "message": f"Connected to Ollama! Found {len(available_models)} model(s). Model '{used_model}' did not generate embeddings ({last_error or 'pull or select an embedding model'}).",
                "available_models": available_models,
                "detected_model": used_model,
                "raw_output": raw_out,
            }
        else:
            return {
                "success": False,
                "status": "failed",
                "message": f"Failed generating test embedding with '{model}': {last_error or 'unknown error'}.",
                "available_models": available_models,
                "raw_output": f"Embedding error: {last_error or 'unknown error'}",
            }

    elif provider in ("openai", "custom", "online"):
        if not payload.api_key.strip():
            return {
                "success": False,
                "status": "failed",
                "message": "API Key is required for online models. Please enter your API Key.",
                "available_models": [],
                "raw_output": "Error: Missing API Key for online model endpoint.",
            }
        start_time = time.time()
        endpoint = base_url if base_url.endswith("/embeddings") else f"{base_url}/embeddings"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {payload.api_key.strip()}",
            "User-Agent": "KnowledgeHub/1.0",
        }
        body = json.dumps({"model": model, "input": test_prompt}).encode("utf-8")
        req = urllib.request.Request(endpoint, data=body, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=15, context=get_ssl_context()) as response:
                res = json.loads(response.read().decode("utf-8"))
                embedding = res.get("data", [{}])[0].get("embedding", [])
                detected_dim = len(embedding)
                sample_vector = [round(float(v), 5) for v in embedding[:8]]
                latency_ms = round((time.time() - start_time) * 1000, 1)
                dim_match = detected_dim == payload.dimension
                raw_out = (
                    f"> Endpoint: {endpoint}\n"
                    f"> Model: {model}\n"
                    f"> Prompt: \"{test_prompt}\"\n"
                    f"> Status: 200 OK ({latency_ms}ms)\n"
                    f"> Dimension: {detected_dim} floats [{'MATCH' if dim_match else 'MISMATCH'}]\n"
                    f"> Sample Vector [0..7]:\n  {sample_vector}"
                )
                return {
                    "success": True,
                    "status": "verified" if dim_match else "mismatch",
                    "message": f"Connection successful! Model '{model}' returned {detected_dim}-dimensional vector ({latency_ms}ms).",
                    "detected_dimension": detected_dim,
                    "dimension_match": dim_match,
                    "latency_ms": latency_ms,
                    "available_models": [],
                    "detected_model": model,
                    "sample_vector": sample_vector,
                    "tested_prompt": test_prompt,
                    "raw_output": raw_out,
                }
        except urllib.error.HTTPError as e:
            try:
                raw_err = e.read().decode("utf-8")
                parsed = json.loads(raw_err)
                if isinstance(parsed, dict) and "error" in parsed:
                    err_msg = parsed["error"].get("message", raw_err) if isinstance(parsed["error"], dict) else str(parsed["error"])
                elif isinstance(parsed, list) and len(parsed) > 0 and "error" in parsed[0]:
                    err_msg = parsed[0]["error"].get("message", raw_err) if isinstance(parsed[0]["error"], dict) else str(parsed[0]["error"])
                else:
                    err_msg = raw_err
            except Exception:
                err_msg = str(e)
            return {
                "success": False,
                "status": "failed",
                "message": f"API error ({e.code}): {err_msg}",
                "available_models": [],
                "raw_output": f"HTTP {e.code} Error:\n{err_msg}",
            }
        except Exception as e:
            return {
                "success": False,
                "status": "failed",
                "message": f"Connection failed: {str(e)}",
                "available_models": [],
                "raw_output": str(e),
            }

    return {
        "success": False,
        "status": "failed",
        "message": f"Unsupported provider: {provider}",
        "available_models": [],
        "raw_output": f"Unsupported provider: {provider}",
    }


@app.post("/api/settings/test-chat")
def test_chat(payload: TestChatRequest, user: dict = Depends(current_user)) -> dict:
    provider = payload.provider.strip().lower()
    base_url = payload.base_url.strip().rstrip("/")
    model = payload.model.strip()
    prompt = payload.prompt.strip() or "Respond with a short greeting and confirm Knowledge Hub LLM is connected."

    start_time = time.time()
    if provider == "ollama":
        endpoint = f"{base_url}/api/generate"
        body = json.dumps({"model": model, "prompt": prompt, "stream": False}).encode("utf-8")
        req = urllib.request.Request(endpoint, data=body, headers={"Content-Type": "application/json", "User-Agent": "KnowledgeHub/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                res = json.loads(response.read().decode("utf-8"))
                latency_ms = round((time.time() - start_time) * 1000, 1)
                reply = res.get("response", "").strip()
                raw_out = (
                    f"> Endpoint: {endpoint}\n"
                    f"> Model: {model}\n"
                    f"> Prompt: \"{prompt}\"\n"
                    f"> Status: 200 OK ({latency_ms}ms)\n"
                    f"> Output:\n{reply}"
                )
                return {
                    "success": True,
                    "status": "verified",
                    "message": f"LLM responded in {latency_ms}ms.",
                    "response_text": reply,
                    "latency_ms": latency_ms,
                    "model": model,
                    "raw_output": raw_out,
                }
        except urllib.error.HTTPError as e:
            try:
                err_text = e.read().decode("utf-8")
            except Exception:
                err_text = str(e)
            return {"success": False, "status": "failed", "message": f"Ollama error: {err_text}", "raw_output": err_text}
        except Exception as e:
            return {"success": False, "status": "failed", "message": f"Failed contacting Ollama: {str(e)}", "raw_output": str(e)}

    elif provider in ("openai", "custom", "online"):
        if not payload.api_key.strip():
            return {
                "success": False,
                "status": "failed",
                "message": "API Key is required for online models. Please enter your API Key.",
                "raw_output": "Error: Missing API Key for online model endpoint.",
            }
        endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {payload.api_key.strip()}",
            "User-Agent": "KnowledgeHub/1.0",
        }
        body = json.dumps({
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 80,
        }).encode("utf-8")
        req = urllib.request.Request(endpoint, data=body, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30, context=get_ssl_context()) as response:
                res = json.loads(response.read().decode("utf-8"))
                latency_ms = round((time.time() - start_time) * 1000, 1)
                reply = res.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
                raw_out = (
                    f"> Endpoint: {endpoint}\n"
                    f"> Model: {model}\n"
                    f"> Prompt: \"{prompt}\"\n"
                    f"> Status: 200 OK ({latency_ms}ms)\n"
                    f"> Output:\n{reply}"
                )
                return {
                    "success": True,
                    "status": "verified",
                    "message": f"LLM responded in {latency_ms}ms.",
                    "response_text": reply,
                    "latency_ms": latency_ms,
                    "model": model,
                    "raw_output": raw_out,
                }
        except urllib.error.HTTPError as e:
            try:
                raw_err = e.read().decode("utf-8")
                parsed = json.loads(raw_err)
                if isinstance(parsed, dict) and "error" in parsed:
                    err_msg = parsed["error"].get("message", raw_err) if isinstance(parsed["error"], dict) else str(parsed["error"])
                elif isinstance(parsed, list) and len(parsed) > 0 and "error" in parsed[0]:
                    err_msg = parsed[0]["error"].get("message", raw_err) if isinstance(parsed[0]["error"], dict) else str(parsed[0]["error"])
                else:
                    err_msg = raw_err
            except Exception:
                err_msg = str(e)
            return {"success": False, "status": "failed", "message": f"API error ({e.code}): {err_msg}", "raw_output": f"HTTP {e.code} Error:\n{err_msg}"}
        except Exception as e:
            return {"success": False, "status": "failed", "message": f"Connection failed: {str(e)}", "raw_output": str(e)}

    return {"success": False, "status": "failed", "message": f"Unsupported provider: {provider}", "raw_output": f"Unsupported provider: {provider}"}


@app.post("/api/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/", samesite="lax")


@app.get("/api/projects", response_model=list[ProjectResponse])
def get_projects(user: dict = Depends(current_user)) -> list[dict]:
    return list_projects(user["id"])


@app.post("/api/projects", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def post_project(payload: ProjectCreateRequest, user: dict = Depends(current_user)) -> dict:
    return create_project(user["id"], payload.title)


@app.get("/api/projects/{project_id}", response_model=ProjectResponse)
def get_project(project_id: int, user: dict = Depends(current_user)) -> dict:
    project = find_project_by_id(project_id, user["id"])
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


@app.patch("/api/projects/{project_id}", response_model=ProjectResponse)
def patch_project(project_id: int, payload: ProjectUpdateRequest, user: dict = Depends(current_user)) -> dict:
    if payload.title is None and payload.is_pinned is None and payload.is_archived is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Provide a title, pinned state or archived state to update")
    project = update_project(project_id, user["id"], payload.title, payload.is_pinned, payload.is_archived)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


@app.delete("/api/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_project(project_id: int, user: dict = Depends(current_user)) -> None:
    if not delete_project(project_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")


@app.get("/api/collections", response_model=list[CollectionResponse])
def get_collections(user: dict = Depends(current_user)) -> list[dict]:
    return list_collections(user["id"])


@app.post("/api/collections", response_model=CollectionResponse, status_code=status.HTTP_201_CREATED)
def post_collection(payload: CollectionCreateRequest, user: dict = Depends(current_user)) -> dict:
    return create_collection(user["id"], payload.title)


@app.patch("/api/collections/{collection_id}", response_model=CollectionResponse)
def patch_collection(collection_id: int, payload: CollectionUpdateRequest, user: dict = Depends(current_user)) -> dict:
    collection = update_collection(collection_id, user["id"], payload.title)
    if not collection:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")
    return collection


@app.delete("/api/collections/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_collection(collection_id: int, user: dict = Depends(current_user)) -> None:
    if not delete_collection(collection_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")


@app.post("/api/collections/{collection_id}/projects", response_model=CollectionResponse)
def post_collection_project(collection_id: int, payload: CollectionProjectRequest, user: dict = Depends(current_user)) -> dict:
    if not add_project_to_collection(collection_id, payload.project_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection or project not found")
    return find_collection_by_id(collection_id, user["id"])


@app.delete("/api/collections/{collection_id}/projects/{project_id}", response_model=CollectionResponse)
def delete_collection_project(collection_id: int, project_id: int, user: dict = Depends(current_user)) -> dict:
    if not remove_project_from_collection(collection_id, project_id, user["id"]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found")
    return find_collection_by_id(collection_id, user["id"])


def chunk_markdown_with_chonkie(content: str, chunk_size: int = 512) -> list[ChunkItem]:
    if not content.strip():
        return []

    try:
        from chonkie import MarkdownChef
        chef = MarkdownChef()
        doc = chef.parse(content)
        raw_chunks = doc.chunks if doc and doc.chunks else []
    except Exception as exc:
        logger.warning("MarkdownChef failed, falling back to RecursiveChunker: %s", exc)
        raw_chunks = []

    from chonkie import RecursiveChunker
    chunker = RecursiveChunker(chunk_size=chunk_size)
    if not raw_chunks:
        raw_chunks = chunker(content)

    refined = []
    for c in raw_chunks:
        if len(c.text) > chunk_size:
            sub = chunker(c.text)
            refined.extend(sub)
        else:
            refined.append(c)

    items: list[ChunkItem] = []
    current_char_offset = 0
    for idx, c in enumerate(refined):
        t = c.text
        start_idx = getattr(c, "start_index", None)
        if start_idx is None:
            start_idx = current_char_offset
        end_idx = getattr(c, "end_index", None)
        if end_idx is None:
            end_idx = start_idx + len(t)
        current_char_offset = max(current_char_offset, end_idx)

        token_cnt = getattr(c, "token_count", None)
        if token_cnt is None:
            token_cnt = max(1, len(t.split()))

        items.append(
            ChunkItem(
                index=idx,
                text=t,
                token_count=int(token_cnt),
                start_index=int(start_idx),
                end_index=int(end_idx),
            )
        )
    return items


@app.post("/api/chunking", response_model=ChunkResponse)
def chunk_document(
    request: ChunkRequest,
    user: dict = Depends(current_user),
) -> ChunkResponse:
    filename = request.filename.strip()
    ext = os.path.splitext(filename)[1].lower()
    if ext not in (".md", ".markdown"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file format. Only Markdown (.md) files are currently supported for chunking.",
        )
    chunks = chunk_markdown_with_chonkie(request.content, chunk_size=request.chunk_size)
    return ChunkResponse(
        success=True,
        filename=filename,
        total_chunks=len(chunks),
        total_characters=len(request.content),
        chunks=chunks,
    )


@app.post("/api/chunking/file", response_model=ChunkResponse)
async def chunk_uploaded_file(
    file: UploadFile = File(...),
    chunk_size: int = 512,
    user: dict = Depends(current_user),
) -> ChunkResponse:
    filename = file.filename or "unknown.txt"
    ext = os.path.splitext(filename)[1].lower()
    if ext not in (".md", ".markdown"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file format. Only Markdown (.md) files are currently supported for chunking.",
        )
    content_bytes = await file.read()
    try:
        content = content_bytes.decode("utf-8")
    except UnicodeDecodeError:
        content = content_bytes.decode("utf-8", errors="replace")

    chunks = chunk_markdown_with_chonkie(content, chunk_size=chunk_size)
    return ChunkResponse(
        success=True,
        filename=filename,
        total_chunks=len(chunks),
        total_characters=len(content),
        chunks=chunks,
    )


@app.get("/api/health")
def health() -> dict[str, object]:
    checks = {"database": False, "redis": False}
    try:
        from .database import connect
        with connect() as connection:
            checks["database"] = connection.execute("SELECT 1").fetchone() is not None
    except (KeyError, psycopg.Error):
        pass
    try:
        redis_url = os.environ.get("REDIS_URL", f"redis://localhost:{os.environ.get('REDIS_PORT', '6379')}/0")
        try:
            checks["redis"] = bool(redis.from_url(redis_url).ping())
        except (redis.ConnectionError, redis.TimeoutError):
            if "@redis:" in redis_url or "//redis:" in redis_url:
                port = os.environ.get("REDIS_PORT", "6379")
                local_url = redis_url.replace("@redis:", f"@localhost:{port}").replace("//redis:", f"//localhost:{port}")
                checks["redis"] = bool(redis.from_url(local_url).ping())
            else:
                raise
    except (KeyError, redis.RedisError):
        pass
    return {"status": "ok" if all(checks.values()) else "degraded", "services": checks}
