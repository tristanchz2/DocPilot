import os
from fastapi import APIRouter, Depends, HTTPException, Response, status
import psycopg

from ..auth import COOKIE_NAME, create_access_token, hash_password, verify_password
from ..database import (
    create_user,
    find_user_by_email,
    update_password,
    update_profile,
    verify_user,
)
from ..dependencies import current_user, public_user
from ..schemas.auth import (
    EmailRequest,
    LoginRequest,
    ProfileUpdateRequest,
    RegisterRequest,
    ResetPasswordRequest,
    UserResponse,
    VerifyEmailRequest,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=UserResponse)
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


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest) -> dict[str, str]:
    existing_user = find_user_by_email(str(payload.email))
    if existing_user:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered")
    password_hash = hash_password(payload.password)
    try:
        create_user("", str(payload.email), password_hash)
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered") from None

    return {"message": "Registration successful. You can now sign in."}


@router.post("/verify-email")
def verify_email(payload: VerifyEmailRequest) -> dict[str, str]:
    user = find_user_by_email(str(payload.email))
    if user:
        verify_user(user["id"])
    return {"message": "Email verified. You can now sign in."}


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
def forgot_password(payload: EmailRequest) -> dict[str, str]:
    return {"message": "Password reset is available."}


@router.post("/reset-password")
def reset_password(payload: ResetPasswordRequest) -> dict[str, str]:
    user = find_user_by_email(str(payload.email))
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Email is not registered")
    update_password(user["id"], hash_password(payload.password))
    return {"message": "Password updated. You can now sign in."}


@router.get("/me", response_model=UserResponse)
def me(user: dict = Depends(current_user)) -> UserResponse:
    return public_user(user)


@router.patch("/me", response_model=UserResponse)
def patch_me(payload: ProfileUpdateRequest, user: dict = Depends(current_user)) -> UserResponse:
    updated = update_profile(user["id"], payload.username, payload.phone, payload.birthday)
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return public_user(updated)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/", samesite="lax")
