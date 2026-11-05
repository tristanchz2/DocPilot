import os
from urllib.parse import urlsplit, urlunsplit
from fastapi import APIRouter
import psycopg
import redis

from ..services.documents.storage_service import storage_service

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health() -> dict[str, object]:
    checks = {"database": False, "redis": False, "storage": False}
    try:
        from ..database import connect

        with connect() as connection:
            checks["database"] = connection.execute("SELECT 1").fetchone() is not None
    except (KeyError, psycopg.Error):
        pass
    try:
        redis_url = os.environ.get("REDIS_URL", f"redis://localhost:{os.environ.get('REDIS_PORT', '6379')}/0")
        try:
            checks["redis"] = bool(redis.from_url(redis_url).ping())
        except (redis.ConnectionError, redis.TimeoutError):
            parts = urlsplit(redis_url)
            if parts.hostname == "redis":
                port = os.environ.get("REDIS_PORT", str(parts.port or 6379))
                userinfo = parts.netloc.rsplit("@", 1)[0] + "@" if "@" in parts.netloc else ""
                local_url = urlunsplit(parts._replace(netloc=f"{userinfo}localhost:{port}"))
                checks["redis"] = bool(redis.from_url(local_url).ping())
            else:
                raise
    except (KeyError, ValueError, redis.RedisError):
        pass
    checks["storage"] = storage_service.is_available()
    return {"status": "ok" if all(checks.values()) else "degraded", "services": checks}
