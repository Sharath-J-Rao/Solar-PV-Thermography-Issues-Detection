"""Unified object storage abstraction for local, Amazon S3 (s3://), and GCS (gs://)."""
from __future__ import annotations

import os
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from .core.filesystem import atomic_replace_with_retry
from typing import Any, Protocol
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname

from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file, reject_linked_path_components, resolve_within_root


class ObjectStorageError(RuntimeError):
    """Raised when an object URI, credential, or transfer operation fails."""


@dataclass(frozen=True)
class ObjectLocation:
    """Parsed local or cloud object location."""

    scheme: str
    bucket: str
    key: str
    raw_uri: str

    @property
    def is_remote(self) -> bool:
        """Execute is remote on ``ObjectLocation``."""
        return self.scheme in {"s3", "gs"}


def parse_object_uri(uri: str | Path) -> ObjectLocation:
    """Parse ``s3://``, ``gs://``, ``file://``, or local filesystem paths."""
    raw = str(uri or "").strip()
    if not raw:
        raise ObjectStorageError("Object storage URI cannot be empty.")
    parsed = urlsplit(raw)
    scheme = parsed.scheme.casefold()
    if scheme in {"s3", "gs"}:
        bucket = parsed.netloc.strip()
        key = parsed.path.lstrip("/")
        if not bucket or not key or ".." in Path(key).parts:
            raise ObjectStorageError(f"Invalid {scheme}:// object URI: {raw}")
        return ObjectLocation(scheme=scheme, bucket=bucket, key=key, raw_uri=raw)
    if scheme in {"", "file"} or (len(raw) >= 2 and raw[1] == ":" and raw[0].isalpha()):
        local_path = url2pathname(unquote(parsed.path)) if scheme == "file" else raw
        return ObjectLocation(scheme="local", bucket="", key=local_path, raw_uri=raw)
    raise ObjectStorageError(f"Unsupported object storage scheme {scheme!r}; use local paths, s3://, or gs://.")


class ObjectStorageBackend(Protocol):
    """Storage backend contract for staging, publishing, metadata, and presigned URLs."""

    def exists(self, location: ObjectLocation) -> bool: ...
    def head(self, location: ObjectLocation) -> dict[str, Any]: ...
    def download_file(self, location: ObjectLocation, destination: Path) -> Path: ...
    def upload_file(self, source: Path, location: ObjectLocation) -> str: ...
    def presign_url(self, location: ObjectLocation, *, method: str = "GET", expires_seconds: int = 3600) -> str: ...


class LocalObjectStorage:
    """Path-jailed local filesystem backend."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()

    def _resolve(self, location: ObjectLocation, *, must_exist: bool = False) -> Path:
        raw_cand = Path(location.key).expanduser()
        target = raw_cand if raw_cand.is_absolute() else (self.root / raw_cand)
        reject_linked_path_components(self.root, target, label="Local object storage")
        return resolve_within_root(self.root, target, label="Local object storage", must_exist=must_exist)

    def exists(self, location: ObjectLocation) -> bool:
        """Execute exists on ``LocalObjectStorage``."""
        try:
            target = self._resolve(location, must_exist=True)
            return is_regular_nonsymlink_file(target)
        except Exception:
            return False

    def head(self, location: ObjectLocation) -> dict[str, Any]:
        """Execute head on ``LocalObjectStorage``."""
        target = self._resolve(location, must_exist=True)
        if not is_regular_nonsymlink_file(target):
            raise ObjectStorageError(f"Local object is not a regular file: {target}")
        stat = target.stat()
        return {"scheme": "local", "path": str(target), "size_bytes": int(stat.st_size), "mtime": float(stat.st_mtime)}

    def download_file(self, location: ObjectLocation, destination: Path) -> Path:
        """Execute download file on ``LocalObjectStorage``."""
        import uuid
        source = self._resolve(location, must_exist=True)
        if not is_regular_nonsymlink_file(source):
            raise ObjectStorageError("Source object must be a regular, non-linked file.")
        dest = Path(destination)
        if is_link_or_reparse_point(dest) or is_link_or_reparse_point(dest.parent):
            raise ObjectStorageError("Destination path cannot be a link or reparse point.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if source != dest.resolve(strict=False):
            tmp = dest.with_name(f".{dest.name}.{uuid.uuid4().hex}.tmp")
            try:
                shutil.copy2(source, tmp)
                if is_link_or_reparse_point(dest):
                    raise ObjectStorageError("Destination path became a link before publication.")
                atomic_replace_with_retry(tmp, dest)
            finally:
                tmp.unlink(missing_ok=True)
        return dest

    def upload_file(self, source: Path, location: ObjectLocation) -> str:
        """Execute upload file on ``LocalObjectStorage``."""
        import uuid
        src = Path(source)
        if is_link_or_reparse_point(src) or not is_regular_nonsymlink_file(src):
            raise ObjectStorageError("Upload source must be a regular, non-linked file.")
        target = self._resolve(location, must_exist=False)
        if is_link_or_reparse_point(target) or is_link_or_reparse_point(target.parent):
            raise ObjectStorageError("Target object path cannot be a link or reparse point.")
        target.parent.mkdir(parents=True, exist_ok=True)
        reject_linked_path_components(self.root, target, label="Local object storage")
        if src.resolve(strict=True) != target:
            tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
            try:
                shutil.copy2(src, tmp)
                if is_link_or_reparse_point(target):
                    raise ObjectStorageError("Target object path became a link before publication.")
                atomic_replace_with_retry(tmp, target)
            finally:
                tmp.unlink(missing_ok=True)
        return str(target)

    def presign_url(self, location: ObjectLocation, *, method: str = "GET", expires_seconds: int = 3600) -> str:
        """Execute presign url on ``LocalObjectStorage``."""
        target = self._resolve(location, must_exist=(method.upper() == "GET"))
        return target.as_uri()


class S3ObjectStorage:
    """Amazon S3 backend via optional ``boto3``."""

    _client_cache: dict[str | None, Any] = {}
    _client_lock = threading.Lock()

    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    def _s3(self) -> Any:
        if self._client is not None:
            return self._client
        endpoint_url = (os.getenv("S3_ENDPOINT_URL") or "").strip() or None
        with self._client_lock:
            cached = self._client_cache.get(endpoint_url)
            if cached is not None:
                self._client = cached
                return cached
            try:
                import boto3
            except ImportError as exc:
                raise ObjectStorageError("Amazon S3 (s3://) requires the optional 'boto3' package.") from exc
            client = boto3.client("s3", endpoint_url=endpoint_url) if endpoint_url else boto3.client("s3")
            self._client_cache[endpoint_url] = client
            self._client = client
            return client

    def exists(self, location: ObjectLocation) -> bool:
        """Execute exists on ``S3ObjectStorage``."""
        try:
            self.head(location)
            return True
        except ObjectStorageError:
            return False

    def head(self, location: ObjectLocation) -> dict[str, Any]:
        """Execute head on ``S3ObjectStorage``."""
        try:
            meta = self._s3().head_object(Bucket=location.bucket, Key=location.key)
            return {
                "scheme": "s3",
                "bucket": location.bucket,
                "key": location.key,
                "size_bytes": int(meta.get("ContentLength", 0)),
                "etag": meta.get("ETag"),
            }
        except Exception as exc:
            raise ObjectStorageError(f"S3 head_object failed for {location.raw_uri}: {exc}") from exc

    def download_file(self, location: ObjectLocation, destination: Path) -> Path:
        """Execute download file on ``S3ObjectStorage``."""
        import tempfile as _tf
        dest = Path(destination)
        if is_link_or_reparse_point(dest) or any(is_link_or_reparse_point(p) for p in (dest.parent, *dest.parent.parents) if p.exists()):
            raise ObjectStorageError("Destination path or parent directory cannot be a link or reparse point.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if is_link_or_reparse_point(dest.parent):
            raise ObjectStorageError("Destination parent directory cannot be a link or reparse point.")
        fd, tmp_name = _tf.mkstemp(prefix=f".{dest.name}.", suffix=".part", dir=str(dest.parent))
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            self._s3().download_file(location.bucket, location.key, str(tmp_path))
            if is_link_or_reparse_point(dest) or is_link_or_reparse_point(tmp_path):
                raise ObjectStorageError("Destination became a link during S3 download.")
            atomic_replace_with_retry(tmp_path, dest)
            return dest
        except ObjectStorageError:
            raise
        except Exception as exc:
            raise ObjectStorageError(f"S3 download failed for {location.raw_uri}: {exc}") from exc
        finally:
            tmp_path.unlink(missing_ok=True)

    def upload_file(self, source: Path, location: ObjectLocation) -> str:
        """Execute upload file on ``S3ObjectStorage``."""
        src = Path(source)
        if is_link_or_reparse_point(src) or not is_regular_nonsymlink_file(src):
            raise ObjectStorageError("Upload source must be a regular, non-linked file.")
        try:
            self._s3().upload_file(str(src), location.bucket, location.key)
            return location.raw_uri
        except Exception as exc:
            raise ObjectStorageError(f"S3 upload failed for {location.raw_uri}: {exc}") from exc

    def presign_url(self, location: ObjectLocation, *, method: str = "GET", expires_seconds: int = 3600) -> str:
        """Execute presign url on ``S3ObjectStorage``."""
        verb = str(method or "GET").strip().upper()
        op_map = {"GET": "get_object", "HEAD": "head_object", "PUT": "put_object"}
        if verb not in op_map:
            raise ObjectStorageError(f"Unsupported S3 presign HTTP method: {method!r}; allowed: GET, HEAD, PUT.")
        op = op_map[verb]
        ttl = max(60, min(604800, int(expires_seconds)))
        try:
            return str(self._s3().generate_presigned_url(
                op, Params={"Bucket": location.bucket, "Key": location.key}, ExpiresIn=ttl
            ))
        except Exception as exc:
            raise ObjectStorageError(f"S3 presign failed for {location.raw_uri}: {exc}") from exc


class GCSObjectStorage:
    """Google Cloud Storage backend via optional ``google-cloud-storage``."""

    _client_cache: Any | None = None
    _client_lock = threading.Lock()

    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    def _gcs(self) -> Any:
        if self._client is not None:
            return self._client
        with self._client_lock:
            if GCSObjectStorage._client_cache is not None:
                self._client = GCSObjectStorage._client_cache
                return self._client
            try:
                from google.cloud import storage
            except ImportError as exc:
                raise ObjectStorageError(
                    "Google Cloud Storage (gs://) requires the optional 'google-cloud-storage' package."
                ) from exc
            client = storage.Client()
            GCSObjectStorage._client_cache = client
            self._client = client
            return client

    def _blob(self, location: ObjectLocation) -> Any:
        return self._gcs().bucket(location.bucket).blob(location.key)

    def exists(self, location: ObjectLocation) -> bool:
        """Execute exists on ``GCSObjectStorage``."""
        try:
            return bool(self._blob(location).exists())
        except Exception:
            return False

    def head(self, location: ObjectLocation) -> dict[str, Any]:
        """Execute head on ``GCSObjectStorage``."""
        try:
            blob = self._blob(location)
            blob.reload()
            return {
                "scheme": "gs",
                "bucket": location.bucket,
                "key": location.key,
                "size_bytes": int(blob.size or 0),
                "etag": blob.etag,
            }
        except Exception as exc:
            raise ObjectStorageError(f"GCS metadata lookup failed for {location.raw_uri}: {exc}") from exc

    def download_file(self, location: ObjectLocation, destination: Path) -> Path:
        """Execute download file on ``GCSObjectStorage``."""
        import tempfile as _tf
        dest = Path(destination)
        if is_link_or_reparse_point(dest) or any(is_link_or_reparse_point(p) for p in (dest.parent, *dest.parent.parents) if p.exists()):
            raise ObjectStorageError("Destination path or parent directory cannot be a link or reparse point.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if is_link_or_reparse_point(dest.parent):
            raise ObjectStorageError("Destination parent directory cannot be a link or reparse point.")
        fd, tmp_name = _tf.mkstemp(prefix=f".{dest.name}.", suffix=".part", dir=str(dest.parent))
        os.close(fd)
        tmp_path = Path(tmp_name)
        try:
            self._blob(location).download_to_filename(str(tmp_path))
            if is_link_or_reparse_point(dest) or is_link_or_reparse_point(tmp_path):
                raise ObjectStorageError("Destination became a link during GCS download.")
            atomic_replace_with_retry(tmp_path, dest)
            return dest
        except ObjectStorageError:
            raise
        except Exception as exc:
            raise ObjectStorageError(f"GCS download failed for {location.raw_uri}: {exc}") from exc
        finally:
            tmp_path.unlink(missing_ok=True)

    def upload_file(self, source: Path, location: ObjectLocation) -> str:
        """Execute upload file on ``GCSObjectStorage``."""
        src = Path(source)
        if is_link_or_reparse_point(src) or not is_regular_nonsymlink_file(src):
            raise ObjectStorageError("Upload source must be a regular, non-linked file.")
        try:
            self._blob(location).upload_from_filename(str(src))
            return location.raw_uri
        except Exception as exc:
            raise ObjectStorageError(f"GCS upload failed for {location.raw_uri}: {exc}") from exc

    def presign_url(self, location: ObjectLocation, *, method: str = "GET", expires_seconds: int = 3600) -> str:
        """Execute presign url on ``GCSObjectStorage``."""
        from datetime import timedelta

        verb = str(method or "GET").strip().upper()
        if verb not in {"GET", "HEAD", "PUT"}:
            raise ObjectStorageError(f"Unsupported GCS presign HTTP method: {method!r}; allowed: GET, HEAD, PUT.")
        method = verb
        ttl = max(60, min(604800, int(expires_seconds)))
        try:
            return str(self._blob(location).generate_signed_url(
                version="v4", expiration=timedelta(seconds=ttl), method=method.upper()
            ))
        except Exception as exc:
            raise ObjectStorageError(f"GCS signed URL generation failed for {location.raw_uri}: {exc}") from exc


def get_storage_backend(location: ObjectLocation, *, local_root: str | Path = ".") -> ObjectStorageBackend:
    """Select the appropriate backend for a parsed ``ObjectLocation``."""
    if location.scheme == "s3":
        return S3ObjectStorage()
    if location.scheme == "gs":
        return GCSObjectStorage()
    return LocalObjectStorage(local_root)
