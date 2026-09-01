import os
import logging
import re
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from smtplib import SMTPException

import psycopg
import redis
from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field, field_validator

from .auth import COOKIE_NAME, create_access_token, create_verification_code, decode_access_token, hash_one_time_token, hash_password, verify_password
from .database import add_project_to_collection, consume_token, create_collection, create_project, create_user, delete_collection, delete_project, delete_unverified_user, find_collection_by_id, find_project_by_id, find_user_by_email, find_user_by_id, initialize_database, list_collections, list_projects, refresh_unverified_user, remove_project_from_collection, store_token, update_collection, update_password, update_profile, update_project, verify_user
from .email_service import send_email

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
    code: str = Field(pattern=r"^\d{6}$")
    password: str = Field(min_length=8, max_length=200)

    @field_validator("password")
    @classmethod
    def password_must_be_strong(cls, value: str) -> str:
        return validate_password_strength(value)


class VerifyEmailRequest(BaseModel):
    email: EmailStr
    code: str = Field(pattern=r"^\d{6}$")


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
    if not user or not user["is_active"] or not user["is_verified"]:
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
    if not user["is_verified"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Verify your email before signing in")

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
    if existing_user and existing_user["is_verified"]:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered")
    password_hash = hash_password(payload.password)
    if existing_user:
        user = refresh_unverified_user(existing_user["id"], existing_user["username"], password_hash)
    else:
        try:
            user = create_user("", str(payload.email), password_hash)
        except psycopg.errors.UniqueViolation:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered") from None

    code = create_verification_code()
    store_token(user["id"], hash_one_time_token(f'{user["id"]}:{code}'), "verify_email", datetime.now(timezone.utc) + timedelta(minutes=15))
    try:
        send_email(user["email"], "Your Knowledge Hub verification code", f"Welcome to Knowledge Hub.\n\nYour verification code is: {code}\n\nThis code expires in 15 minutes.\n")
    except (OSError, SMTPException):
        logger.exception("Unable to send registration email")
        delete_unverified_user(user["id"])
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Verification email could not be sent. Check the Gmail SMTP configuration and try again") from None
    return {"message": "Registration successful. Check your email to verify your account."}


@app.post("/api/auth/verify-email")
def verify_email(payload: VerifyEmailRequest) -> dict[str, str]:
    user = find_user_by_email(str(payload.email))
    record = consume_token(hash_one_time_token(f'{user["id"]}:{payload.code}'), "verify_email") if user else None
    if not record:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Verification code is invalid or expired")
    verify_user(record["user_id"])
    return {"message": "Email verified. You can now sign in."}


@app.post("/api/auth/forgot-password", status_code=status.HTTP_202_ACCEPTED)
def forgot_password(payload: EmailRequest) -> dict[str, str]:
    user = find_user_by_email(str(payload.email))
    if user and user["is_active"] and user["is_verified"]:
        code = create_verification_code()
        store_token(user["id"], hash_one_time_token(f'{user["id"]}:{code}'), "reset_password", datetime.now(timezone.utc) + timedelta(minutes=15))
        try:
            send_email(user["email"], "Your Knowledge Hub password reset code", f"A password reset was requested for your account.\n\nYour reset code is: {code}\n\nThis code expires in 15 minutes. Ignore this email if you did not request it.\n")
        except (OSError, SMTPException):
            logger.exception("Unable to send password reset email")
    return {"message": "If that email is registered, a 6-digit password reset code has been sent."}


@app.post("/api/auth/reset-password")
def reset_password(payload: ResetPasswordRequest) -> dict[str, str]:
    user = find_user_by_email(str(payload.email))
    record = consume_token(hash_one_time_token(f'{user["id"]}:{payload.code}'), "reset_password") if user else None
    if not record:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Reset code is invalid or expired")
    update_password(record["user_id"], hash_password(payload.password))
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
        checks["redis"] = bool(redis.from_url(os.environ["REDIS_URL"]).ping())
    except (KeyError, redis.RedisError):
        pass
    return {"status": "ok" if all(checks.values()) else "degraded", "services": checks}
