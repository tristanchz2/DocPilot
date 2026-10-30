import os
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
            if "@redis:" in redis_url or "//redis:" in redis_url:
                port = os.environ.get("REDIS_PORT", "6379")
                local_url = redis_url.replace("@redis:", f"@localhost:{port}").replace("//redis:", f"//localhost:{port}")
                checks["redis"] = bool(redis.from_url(local_url).ping())
            else:
                raise
    except (KeyError, redis.RedisError):
        pass
    checks["storage"] = storage_service.is_available()
    return {"status": "ok" if all(checks.values()) else "degraded", "services": checks}
