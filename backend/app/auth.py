import os
from datetime import datetime, timedelta, timezone

import jwt
from jwt import InvalidTokenError
from pwdlib import PasswordHash

COOKIE_NAME = "knowledge_hub_session"
ALGORITHM = "HS256"
password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, encoded_hash: str) -> bool:
    return password_hash.verify(password, encoded_hash)


def create_access_token(user_id: int, remember: bool) -> tuple[str, int]:
    lifetime = timedelta(days=30) if remember else timedelta(hours=12)
    expires_at = datetime.now(timezone.utc) + lifetime
    secret = os.environ.get("AUTH_SECRET_KEY", "local-development-secret-change-before-production")
    token = jwt.encode(
        {"sub": str(user_id), "exp": expires_at, "iat": datetime.now(timezone.utc)},
        secret,
        algorithm=ALGORITHM,
    )
    return token, int(lifetime.total_seconds())


def decode_access_token(token: str) -> int | None:
    try:
        secret = os.environ.get("AUTH_SECRET_KEY", "local-development-secret-change-before-production")
        payload = jwt.decode(token, secret, algorithms=[ALGORITHM])
        return int(payload["sub"])
    except (InvalidTokenError, KeyError, TypeError, ValueError):
        return None
