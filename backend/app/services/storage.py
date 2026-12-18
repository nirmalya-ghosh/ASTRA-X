"""Object storage abstraction supporting local disk and S3/MinIO-compatible endpoints."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Optional

from app.config import settings

logger = logging.getLogger("astrax.storage")


class StorageBackend:
    """Abstract storage interface for observation files and model bundles."""

    def put_file(self, local_path: Path, key: str) -> str:
        raise NotImplementedError

    def delete_prefix(self, prefix: str) -> None:
        raise NotImplementedError


class LocalStorageBackend(StorageBackend):
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def put_file(self, local_path: Path, key: str) -> str:
        dest = (self.root / key).resolve()
        if not dest.is_relative_to(self.root.resolve()):
            raise ValueError("Invalid storage key path")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if local_path.resolve() != dest:
            shutil.copy2(local_path, dest)
        return str(dest)

    def delete_prefix(self, prefix: str) -> None:
        target = (self.root / prefix).resolve()
        if target.is_relative_to(self.root.resolve()) and target.exists():
            shutil.rmtree(target, ignore_errors=True)


class S3StorageBackend(StorageBackend):
    """S3 / MinIO compatible storage backend (requires boto3 when enabled)."""

    def __init__(
        self,
        bucket: str,
        endpoint_url: Optional[str],
        access_key: Optional[str],
        secret_key: Optional[str],
        local_cache: Path,
    ):
        import boto3

        self.bucket = bucket
        self.local_cache = local_cache
        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
        )

    def put_file(self, local_path: Path, key: str) -> str:
        self.client.upload_file(str(local_path), self.bucket, key)
        return f"s3://{self.bucket}/{key}"

    def delete_prefix(self, prefix: str) -> None:
        resp = self.client.list_objects_v2(Bucket=self.bucket, Prefix=prefix)
        keys = [{"Key": item["Key"]} for item in resp.get("Contents", [])]
        if keys:
            self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": keys})


def get_storage() -> StorageBackend:
    if settings.storage_backend.lower() == "s3":
        try:
            return S3StorageBackend(
                bucket=settings.s3_bucket,
                endpoint_url=settings.s3_endpoint_url,
                access_key=settings.s3_access_key,
                secret_key=settings.s3_secret_key,
                local_cache=settings.cache_dir,
            )
        except Exception as exc:
            logger.warning("S3 backend requested (%s); falling back to local storage", exc)
    return LocalStorageBackend(settings.upload_dir)
