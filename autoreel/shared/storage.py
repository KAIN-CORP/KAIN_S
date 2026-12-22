"""Handoff storage: local filesystem (dev/tests) or S3-compatible object storage.

Agents never pass files to each other directly -- they write into a handoff
prefix and the Orchestrator moves the job state. Keys are POSIX-style relative
paths such as ``ready_test/<job_id>/video.mp4``.

``boto3`` is imported lazily so local/test environments do not need it.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any, Protocol

from shared.config import Settings


class HandoffStorage(Protocol):
    """Minimal object-store surface used by every agent."""

    def write_bytes(self, key: str, data: bytes) -> str: ...

    def read_bytes(self, key: str) -> bytes: ...

    def exists(self, key: str) -> bool: ...

    def list(self, prefix: str = "") -> list[str]: ...

    def delete(self, key: str) -> None: ...

    def local_path(self, key: str) -> Path | None: ...


def _safe_key(key: str) -> str:
    """Reject absolute paths and traversal in object keys."""
    if not key or key.startswith(("/", "\\")):
        raise ValueError(f"Invalid storage key: {key!r}")
    if ".." in Path(key).parts:
        raise ValueError(f"Storage key must not contain '..': {key!r}")
    return key.replace("\\", "/")


class LocalStorage:
    """Filesystem-backed handoff storage rooted at a directory."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        path = (self.root / _safe_key(key)).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError(f"Storage key escapes the root: {key!r}")
        return path

    def write_bytes(self, key: str, data: bytes) -> str:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return key

    def read_bytes(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def list(self, prefix: str = "") -> list[str]:
        prefix = _safe_key(prefix) if prefix else ""
        keys: list[str] = []
        for path in self.root.rglob("*"):
            if path.is_file():
                key = path.relative_to(self.root).as_posix()
                if key.startswith(prefix):
                    keys.append(key)
        return sorted(keys)

    def delete(self, key: str) -> None:
        path = self._path(key)
        if path.is_file():
            path.unlink()

    def local_path(self, key: str) -> Path | None:
        path = self._path(key)
        return path if path.is_file() else None


class S3Storage:
    """S3-compatible object storage (MinIO, Cloudflare R2, AWS S3)."""

    def __init__(
        self,
        bucket: str,
        *,
        endpoint_url: str | None = None,
        access_key: str | None = None,
        secret_key: str | None = None,
        region: str = "auto",
    ) -> None:
        self.bucket = bucket
        self.endpoint_url = endpoint_url
        self.access_key = access_key
        self.secret_key = secret_key
        self.region = region
        self._client: Any = None

    def _s3(self) -> Any:
        if self._client is None:
            import boto3  # local import: only needed for S3 deployments
            from botocore.config import Config

            self._client = boto3.client(
                "s3",
                endpoint_url=self.endpoint_url,
                aws_access_key_id=self.access_key,
                aws_secret_access_key=self.secret_key,
                region_name=self.region,
                config=Config(signature_version="s3v4"),
            )
        return self._client

    def write_bytes(self, key: str, data: bytes) -> str:
        self._s3().put_object(Bucket=self.bucket, Key=_safe_key(key), Body=data)
        return key

    def read_bytes(self, key: str) -> bytes:
        response = self._s3().get_object(Bucket=self.bucket, Key=_safe_key(key))
        return response["Body"].read()

    def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError

        try:
            self._s3().head_object(Bucket=self.bucket, Key=_safe_key(key))
        except ClientError:
            return False
        return True

    def list(self, prefix: str = "") -> list[str]:
        paginator = self._s3().get_paginator("list_objects_v2")
        keys: list[str] = []
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            keys.extend(item["Key"] for item in page.get("Contents", []))
        return sorted(keys)

    def delete(self, key: str) -> None:
        self._s3().delete_object(Bucket=self.bucket, Key=_safe_key(key))

    def local_path(self, key: str) -> Path | None:
        """Download to a temporary file for tools that require a local path."""
        if not self.exists(key):
            return None
        suffix = Path(key).suffix
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
            handle.write(self.read_bytes(key))
            return Path(handle.name)


def build_storage(settings: Settings) -> HandoffStorage:
    """Select storage from configuration."""
    if settings.storage_backend.lower() == "s3":
        return S3Storage(
            settings.s3_bucket,
            endpoint_url=settings.s3_endpoint_url,
            access_key=settings.s3_access_key,
            secret_key=settings.s3_secret_key,
            region=settings.s3_region,
        )
    return LocalStorage(settings.handoff_dir)
