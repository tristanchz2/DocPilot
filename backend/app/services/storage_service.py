import logging
import os
import shutil
import threading
import time
from pathlib import Path
from typing import BinaryIO

import boto3
from botocore import exceptions as botocore_errors
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger(__name__)

S3_ENDPOINT_URL = os.environ.get("S3_ENDPOINT_URL", "http://localhost:9000")
S3_ACCESS_KEY = os.environ.get("S3_ACCESS_KEY", "minioadmin")
S3_SECRET_KEY = os.environ.get("S3_SECRET_KEY", "minioadmin")
S3_BUCKET_NAME = os.environ.get("S3_BUCKET_NAME", "knowledge-hub")
S3_REGION = os.environ.get("S3_REGION", "us-east-1")
STORAGE_BACKEND = os.environ.get("STORAGE_BACKEND", "").strip().lower() or "s3"
RECONNECT_AFTER_SECONDS = 15
MISSING_OBJECT_CODES = ("404", "NoSuchKey", "NotFound")


class StorageUnavailableError(Exception):
    pass


def _get_default_upload_dir() -> Path:
    env_dir = os.environ.get("LOCAL_UPLOAD_DIR")
    if env_dir:
        return Path(env_dir)
    if os.path.exists("/app") and os.access("/app", os.W_OK):
        return Path("/app/uploads")
    # Local fallback in backend root directory
    base_dir = Path(__file__).resolve().parent.parent.parent
    return base_dir / "uploads"


def _error_code(error: ClientError) -> str:
    return str(error.response.get("Error", {}).get("Code", ""))


class StorageService:
    def __init__(
        self,
        backend: str = STORAGE_BACKEND,
        endpoint_url: str = S3_ENDPOINT_URL,
        bucket: str = S3_BUCKET_NAME,
        local_dir: Path | None = None,
    ):
        if backend not in ("s3", "local"):
            raise ValueError(f"STORAGE_BACKEND must be 's3' or 'local', not {backend!r}.")
        self.backend = backend
        self.endpoint_url = endpoint_url
        self.bucket = bucket
        self.local_dir = local_dir or _get_default_upload_dir()
        self._client = None
        self._down_since: float | None = None
        self._lock = threading.Lock()

    def upload_file(self, fileobj: BinaryIO, key: str, content_type: str = "application/octet-stream") -> str:
        if self.backend == "local":
            path = self._local_path(key)
            if path is None:
                raise ValueError(f"Storage key {key!r} points outside {self.local_dir}.")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("wb") as destination:
                shutil.copyfileobj(fileobj, destination)
            return key
        self._call("put_object", Key=key, Body=fileobj, ContentType=content_type)
        return key

    def download_file(self, key: str) -> bytes:
        if self.backend == "local":
            path = self._local_path(key)
            if path is not None and path.is_file():
                return path.read_bytes()
            raise FileNotFoundError(f"File {key} not found in local storage.")
        try:
            return self._call("get_object", Key=key)["Body"].read()
        except ClientError as e:
            if _error_code(e) not in MISSING_OBJECT_CODES:
                raise
        raise FileNotFoundError(f"File {key} not found in storage.")

    def delete_file(self, key: str) -> None:
        if self.backend == "local":
            path = self._local_path(key)
            if path is not None:
                path.unlink(missing_ok=True)
            return
        self._call("delete_object", Key=key)

    def is_available(self) -> bool:
        if self.backend == "local":
            return True
        try:
            self._call("head_bucket")
        except (StorageUnavailableError, ClientError):
            return False
        return True

    def _local_path(self, key: str) -> Path | None:
        root = self.local_dir.resolve()
        path = (root / key).resolve()
        return path if path.is_relative_to(root) else None

    def _call(self, operation: str, **params):
        client = self._connect()
        try:
            return getattr(client, operation)(Bucket=self.bucket, **params)
        except (botocore_errors.ConnectionError, botocore_errors.HTTPClientError) as e:
            with self._lock:
                self._client = None
                self._mark_down(e)
            raise StorageUnavailableError(self._unreachable_message()) from e

    def _connect(self):
        with self._lock:
            if self._client is not None:
                return self._client
            if self._down_since is not None and time.monotonic() - self._down_since < RECONNECT_AFTER_SECONDS:
                raise StorageUnavailableError(self._unreachable_message())
            client = boto3.client(
                "s3",
                endpoint_url=self.endpoint_url,
                aws_access_key_id=S3_ACCESS_KEY,
                aws_secret_access_key=S3_SECRET_KEY,
                region_name=S3_REGION,
                config=Config(signature_version="s3v4", connect_timeout=3, retries={"max_attempts": 2}),
            )
            try:
                self._ensure_bucket(client)
            except (BotoCoreError, ClientError) as e:
                self._mark_down(e)
                raise StorageUnavailableError(self._unreachable_message()) from e
            if self._down_since is not None:
                logger.info("File storage at %s is reachable again.", self.endpoint_url)
            self._client = client
            self._down_since = None
            return client

    def _ensure_bucket(self, client) -> None:
        try:
            client.head_bucket(Bucket=self.bucket)
        except ClientError as e:
            if _error_code(e) not in ("404", "NoSuchBucket"):
                raise
            client.create_bucket(Bucket=self.bucket)

    def _mark_down(self, error: Exception) -> None:
        self._down_since = time.monotonic()
        logger.error(
            "File storage at %s isn't reachable (%s). Uploads, downloads and processing will fail until it is. "
            "Next connection attempt in %s seconds.",
            self.endpoint_url,
            error,
            RECONNECT_AFTER_SECONDS,
        )

    def _unreachable_message(self) -> str:
        return f"File storage at {self.endpoint_url} isn't reachable."


storage_service = StorageService()
