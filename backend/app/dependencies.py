from fastapi import Cookie, HTTPException, status

from .auth import COOKIE_NAME, decode_access_token
from .database import find_user_by_id
from .schemas.auth import UserResponse


def public_user(user: dict) -> UserResponse:
    return UserResponse(
        id=user["id"],
        username=user["username"],
        email=user["email"],
        phone=user.get("phone"),
        birthday=user.get("birthday"),
    )


def current_user(session: str | None = Cookie(default=None, alias=COOKIE_NAME)) -> dict:
    user_id = decode_access_token(session) if session else None
    user = find_user_by_id(user_id) if user_id is not None else None
    if not user or not user["is_active"]:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    return user
