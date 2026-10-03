import logging
import os
from pathlib import Path
import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

S3_ENDPOINT_URL = os.environ.get("S3_ENDPOINT_URL", "http://localhost:9000")
S3_ACCESS_KEY = os.environ.get("S3_ACCESS_KEY", "minioadmin")
S3_SECRET_KEY = os.environ.get("S3_SECRET_KEY", "minioadmin")
S3_BUCKET_NAME = os.environ.get("S3_BUCKET_NAME", "knowledge-hub")
S3_REGION = os.environ.get("S3_REGION", "us-east-1")


def _get_default_upload_dir() -> Path:
    env_dir = os.environ.get("LOCAL_UPLOAD_DIR")
    if env_dir:
        return Path(env_dir)
    if os.path.exists("/app") and os.access("/app", os.W_OK):
        return Path("/app/uploads")
    # Local fallback in backend root directory
    base_dir = Path(__file__).resolve().parent.parent.parent
    return base_dir / "uploads"


class StorageService:
    def __init__(self):
        self.bucket = S3_BUCKET_NAME
        self.endpoint_url = S3_ENDPOINT_URL
        self.local_dir = _get_default_upload_dir()
        try:
            self.local_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            import tempfile
            self.local_dir = Path(tempfile.gettempdir()) / "knowledge_hub_uploads"
            self.local_dir.mkdir(parents=True, exist_ok=True)
        self._s3_client = None
        self._s3_available = False
        self._init_s3()


    def _init_s3(self):
        try:
            self._s3_client = boto3.client(
                "s3",
                endpoint_url=self.endpoint_url,
                aws_access_key_id=S3_ACCESS_KEY,
                aws_secret_access_key=S3_SECRET_KEY,
                region_name=S3_REGION,
                config=Config(signature_version="s3v4", connect_timeout=3, retries={"max_attempts": 2}),
            )
            # Check or create bucket
            try:
                self._s3_client.head_bucket(Bucket=self.bucket)
                self._s3_available = True
            except ClientError as e:
                error_code = e.response.get("Error", {}).get("Code")
                if error_code in ("404", "NoSuchBucket"):
                    self._s3_client.create_bucket(Bucket=self.bucket)
                    self._s3_available = True
                else:
                    logger.warning("MinIO/S3 bucket check failed: %s. Using local fallback.", e)
                    self._s3_available = False
        except Exception as ex:
            logger.warning("MinIO/S3 client initialization failed: %s. Using local fallback.", ex)
            self._s3_available = False

    def upload_file(self, file_bytes: bytes, key: str, content_type: str = "text/markdown") -> str:
        """Uploads file bytes to S3/MinIO if available, or local filesystem fallback."""
        if not self._s3_available:
            self._init_s3()

        if self._s3_available and self._s3_client:
            try:
                self._s3_client.put_object(
                    Bucket=self.bucket,
                    Key=key,
                    Body=file_bytes,
                    ContentType=content_type,
                )
                return key
            except Exception as e:
                logger.warning("Failed to upload to S3 (%s), writing to local storage.", e)

        # Local storage fallback
        dest = self.local_dir / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(file_bytes)
        return key

    def download_file(self, key: str) -> bytes:
        """Downloads file bytes from S3/MinIO or local filesystem fallback."""
        if not self._s3_available:
            self._init_s3()

        if self._s3_available and self._s3_client:
            try:
                response = self._s3_client.get_object(Bucket=self.bucket, Key=key)
                return response["Body"].read()
            except Exception as e:
                logger.warning("Failed to read from S3 (%s), trying local storage.", e)

        dest = self.local_dir / key
        if dest.exists():
            return dest.read_bytes()
        raise FileNotFoundError(f"File {key} not found in storage.")

    def delete_file(self, key: str) -> bool:
        """Deletes file from S3/MinIO and local filesystem."""
        deleted = False
        if not self._s3_available:
            self._init_s3()

        if self._s3_available and self._s3_client:
            try:
                self._s3_client.delete_object(Bucket=self.bucket, Key=key)
                deleted = True
            except Exception as e:
                logger.warning("Failed to delete from S3 (%s).", e)

        dest = self.local_dir / key
        if dest.exists():
            dest.unlink(missing_ok=True)
            deleted = True
        return deleted


storage_service = StorageService()
