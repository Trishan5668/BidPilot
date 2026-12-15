import logging
import os
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from typing import Protocol
from functools import lru_cache

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class StorageError(Exception):
    pass


class StorageObjectNotFound(StorageError):
    pass


class StorageUnavailable(StorageError):
    pass


class PrivateStorage(Protocol):
    def put_bytes(self, key: str, data: bytes, content_type: str) -> None: ...

    def get_bytes(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...


def _validate_key(key: str) -> PurePosixPath:
    path = PurePosixPath(key)
    if (
        not key
        or "\\" in key
        or "\x00" in key
        or path.is_absolute()
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise StorageUnavailable("Invalid private storage key")
    return path


class LocalPrivateStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def _path(self, key: str) -> Path:
        object_path = self.root.joinpath(*_validate_key(key).parts).resolve()
        if not object_path.is_relative_to(self.root):
            raise StorageUnavailable("Invalid private storage key")
        return object_path

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        del content_type
        destination = self._path(key)
        temporary_path: Path | None = None
        try:
            destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=destination.parent, delete=False) as temporary:
                temporary_path = Path(temporary.name)
                temporary.write(data)
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_path, destination)
            temporary_path = None
            if os.name != "nt":
                destination.chmod(0o600)
        except OSError as exc:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    logger.exception("Could not remove temporary document object")
            raise StorageUnavailable("Private document storage write failed") from exc

    def get_bytes(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError as exc:
            raise StorageObjectNotFound("Stored document was not found") from exc
        except OSError as exc:
            raise StorageUnavailable("Private document storage read failed") from exc

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink(missing_ok=True)
        except OSError as exc:
            raise StorageUnavailable("Private document storage cleanup failed") from exc


class S3PrivateStorage:
    def __init__(
        self,
        bucket: str,
        region: str,
        access_key: str,
        secret_key: str,
        endpoint_url: str | None,
    ) -> None:
        self.bucket = bucket
        self.client = boto3.client(
            "s3",
            region_name=region,
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            config=BotoConfig(
                signature_version="s3v4",
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        _validate_key(key)
        try:
            self.client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
            )
        except (BotoCoreError, ClientError) as exc:
            raise StorageUnavailable("Private document storage write failed") from exc

    def get_bytes(self, key: str) -> bytes:
        _validate_key(key)
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
            return response["Body"].read()
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code")
            if error_code in {"404", "NoSuchKey", "NotFound"}:
                raise StorageObjectNotFound("Stored document was not found") from exc
            raise StorageUnavailable("Private document storage read failed") from exc
        except BotoCoreError as exc:
            raise StorageUnavailable("Private document storage read failed") from exc

    def delete(self, key: str) -> None:
        _validate_key(key)
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except (BotoCoreError, ClientError) as exc:
            raise StorageUnavailable("Private document storage cleanup failed") from exc


@lru_cache
def get_storage() -> PrivateStorage:
    settings = get_settings()
    if settings.storage_backend == "local":
        if settings.app_env == "production":
            raise RuntimeError("Local document storage is disabled in production")
        return LocalPrivateStorage(settings.storage_local_root)
    if not settings.storage_bucket or not settings.storage_access_key or not settings.storage_secret_key:
        raise RuntimeError("S3 storage configuration is incomplete")
    return S3PrivateStorage(
        bucket=settings.storage_bucket,
        region=settings.storage_region,
        access_key=settings.storage_access_key,
        secret_key=settings.storage_secret_key,
        endpoint_url=settings.storage_endpoint_url,
    )
