"""Incremental, metadata-only filesystem index for SolarPV datasets.

The index records file identity and small raster headers. It never copies or
loads raster pixels. Each scan has a hard entry cap so very large directories
cannot turn a request into unbounded memory or I/O work.
"""
from __future__ import annotations

from datetime import datetime, timezone
from contextlib import closing
import json
import math
import os
from pathlib import Path
import sqlite3
import threading
import uuid
from typing import Any

from .filesystem import (
    PathBoundaryError,
    is_link_or_reparse_point,
    is_link_or_reparse_stat,
    is_real_directory,
    reject_linked_path_components,
    resolve_within_root,
)

MAX_INDEX_ENTRIES = 50_000
MAX_SCAN_ERRORS = 100
_RASTER_SUFFIXES = {".tif", ".tiff", ".btf", ".cog", ".mbtiles"}
_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
_VECTOR_SUFFIXES = {".geojson", ".gpkg", ".shp"}


class DatasetIndexError(ValueError):
    """The requested root or scan violates indexing bounds or path policy."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def resolve_index_root(root: str | Path, *, allowed_root: str | Path | None = None) -> Path:
    """Validate an explicitly supplied root and reject linked path components."""
    candidate = Path(root).expanduser()
    if not candidate.is_absolute():
        raise DatasetIndexError("Dataset index root must be an explicit absolute directory path.")
    anchor = Path(candidate.anchor)
    try:
        if allowed_root is not None:
            reject_linked_path_components(allowed_root, candidate, label="Dataset index root")
            resolved = resolve_within_root(allowed_root, candidate, label="Dataset index root", must_exist=True)
        else:
            reject_linked_path_components(anchor, candidate, label="Dataset index root")
            resolved = candidate.resolve(strict=True)
    except PathBoundaryError as exc:
        raise DatasetIndexError(str(exc)) from exc
    if is_link_or_reparse_point(resolved) or not is_real_directory(resolved):
        raise DatasetIndexError("Dataset index root must be a real directory, not a link or reparse point.")
    return resolved


def _kind(path: Path) -> str:
    suffix = path.suffix.casefold()
    if suffix in _RASTER_SUFFIXES:
        return "raster"
    if suffix in _IMAGE_SUFFIXES:
        return "image"
    if suffix in _VECTOR_SUFFIXES:
        return "vector"
    if suffix in {".yaml", ".yml"}:
        return "dataset_config"
    if suffix in {".txt", ".csv", ".json"}:
        return "metadata"
    return "other"


def _raster_metadata(path: Path) -> tuple[dict[str, Any] | None, str, str | None]:
    try:
        import rasterio
    except ImportError:
        return None, "unavailable", "Rasterio is not installed."
    try:
        with rasterio.open(path) as dataset:
            return {
                "width": int(dataset.width),
                "height": int(dataset.height),
                "band_count": int(dataset.count),
                "dtypes": list(dataset.dtypes),
                "crs": dataset.crs.to_string() if dataset.crs else None,
                "transform": [float(value) for value in dataset.transform[:6]],
                "nodata": (float(dataset.nodata) if dataset.nodata is not None
                           and math.isfinite(float(dataset.nodata)) else None),
                "driver": str(dataset.driver),
            }, "read", None
    except Exception as exc:
        return None, "error", f"{type(exc).__name__}: {exc}"


class DatasetIndexService:
    """Incrementally index safe file metadata under an explicitly chosen root."""

    def __init__(self, store: Any, *, allowed_root: str | Path | None = None,
                 max_entries: int = MAX_INDEX_ENTRIES):
        self.store = store
        self.allowed_root = Path(allowed_root).expanduser().resolve(strict=True) if allowed_root else None
        self.max_entries = int(max_entries)
        if not 1 <= self.max_entries <= MAX_INDEX_ENTRIES:
            raise ValueError(f"max_entries must be in [1, {MAX_INDEX_ENTRIES}].")
        self._lock = threading.RLock()

    def scan(self, root: str | Path) -> dict[str, Any]:
        """Walk once, refresh changed files, and mark missing files after a complete scan.

        A scan with permission errors is recorded as ``partial`` and does not
        mark unseen files missing, because the service cannot safely distinguish
        inaccessible content from deletion.
        """
        resolved_root = resolve_index_root(root, allowed_root=self.allowed_root)
        root_key = os.path.normcase(str(resolved_root)).casefold()
        with self._lock:
            return self._scan_locked(resolved_root, root_key)

    def _scan_locked(self, root: Path, root_key: str) -> dict[str, Any]:
        scan_id = uuid.uuid4().hex
        started = _now()
        previous: dict[str, dict[str, Any]] = {}
        with closing(self.store.connect()) as connection:
            rows = connection.execute(
                "SELECT relative_path,size_bytes,mtime_ns,metadata_json,metadata_status,metadata_error "
                "FROM dataset_index_files WHERE root_path=? AND present=1 LIMIT ?",
                (root_key, self.max_entries + 1),
            ).fetchall()
        if len(rows) > self.max_entries:
            raise DatasetIndexError(
                "This root already exceeds the configured index cap; increase the server-side cap or select a narrower folder."
            )
        previous = {str(row["relative_path"]): dict(row) for row in rows}
        self._record_scan_start(root_key, scan_id, started)

        from .dataset_stat_cache import get_shared_dataset_stat_cache
        _cache_home = getattr(self.store, "path", None) or getattr(self.store, "db_path", None)
        _stat_cache = get_shared_dataset_stat_cache(_cache_home.parent if isinstance(_cache_home, Path) else root)
        errors: list[dict[str, str]] = []
        discovered: list[dict[str, Any]] = []
        visited_entries = 0
        directories = [root]
        try:
            while directories:
                current = directories.pop()
                try:
                    reject_linked_path_components(root, current, label="Dataset index directory")
                    with os.scandir(current) as entries:
                        for entry in entries:
                            visited_entries += 1
                            if visited_entries > self.max_entries:
                                raise DatasetIndexError(
                                    f"Directory scan exceeded the {self.max_entries:,}-entry safety limit; no index changes were committed."
                                )
                            try:
                                info = entry.stat(follow_symlinks=False)
                                if is_link_or_reparse_stat(info):
                                    continue
                                candidate = Path(entry.path)
                                if entry.is_dir(follow_symlinks=False):
                                    directories.append(candidate)
                                    continue
                                if not entry.is_file(follow_symlinks=False):
                                    continue
                                relative = candidate.relative_to(root).as_posix()
                                size = int(info.st_size)
                                mtime_ns = int(info.st_mtime_ns)
                                prior = previous.get(relative)
                                unchanged = bool(prior and int(prior["size_bytes"]) == size
                                                 and int(prior["mtime_ns"]) == mtime_ns)
                                kind = _kind(candidate)
                                metadata: dict[str, Any] = {"suffix": candidate.suffix.casefold()}
                                metadata_status = "not_applicable"
                                metadata_error = None
                                if unchanged and prior["metadata_status"] not in {"error", "unavailable"}:
                                    metadata = json.loads(prior["metadata_json"] or "{}")
                                    metadata_status = str(prior["metadata_status"] or "not_applicable")
                                    metadata_error = prior["metadata_error"]
                                elif kind == "raster":
                                    raster, metadata_status, metadata_error = _raster_metadata(candidate)
                                    if raster is not None:
                                        metadata.update(raster)
                                elif candidate.suffix.casefold() == ".txt" and "labels" in {pt.casefold() for pt in candidate.parts[:-1]}:
                                    lbl_counts = _stat_cache.get_or_compute_label_counts(candidate)
                                    if lbl_counts:
                                        metadata["class_counts"] = lbl_counts
                                        metadata_status = "ok"
                                discovered.append({
                                    "relative_path": relative,
                                    "kind": kind,
                                    "size_bytes": size,
                                    "mtime_ns": mtime_ns,
                                    "metadata_json": json.dumps(metadata, ensure_ascii=False, allow_nan=False,
                                                                 separators=(",", ":")),
                                    "metadata_status": metadata_status,
                                    "metadata_error": metadata_error,
                                    "unchanged": unchanged,
                                })
                            except DatasetIndexError:
                                raise
                            except OSError as exc:
                                if len(errors) < MAX_SCAN_ERRORS:
                                    try:
                                        name = Path(entry.path).relative_to(root).as_posix()
                                    except Exception:
                                        name = "<unreadable>"
                                    errors.append({"path": name, "error": f"{type(exc).__name__}: {exc}"})
                except DatasetIndexError:
                    raise
                except (OSError, PathBoundaryError) as exc:
                    if len(errors) < MAX_SCAN_ERRORS:
                        errors.append({"path": str(current.relative_to(root) or "."),
                                       "error": f"{type(exc).__name__}: {exc}"})
        except Exception as exc:
            self._record_scan_failure(root_key, scan_id, started, str(exc))
            raise

        _stat_cache.flush()
        now = _now()
        status = "partial" if errors else "completed"
        changed_count = sum(not item["unchanged"] for item in discovered)
        with self.store.maintenance_lock, self.store.transaction() as connection:
            # A superseded scan must never publish stale file metadata or missing flags.
            owner = connection.execute("SELECT last_scan_id FROM dataset_index_roots WHERE root_path=?", (root_key,)).fetchone()
            if owner is None or owner["last_scan_id"] != scan_id:
                raise DatasetIndexError("Dataset scan was superseded by another scan.")
            for offset in range(0, len(discovered), 500):
                batch = discovered[offset:offset + 500]
                connection.executemany(
                    "INSERT INTO dataset_index_files(root_path,relative_path,kind,size_bytes,mtime_ns,metadata_json,metadata_status,metadata_error,scan_id,first_seen,last_seen,present) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,1) ON CONFLICT(root_path,relative_path) DO UPDATE SET "
                    "kind=excluded.kind,size_bytes=excluded.size_bytes,mtime_ns=excluded.mtime_ns,"
                    "metadata_json=excluded.metadata_json,metadata_status=excluded.metadata_status,"
                    "metadata_error=excluded.metadata_error,scan_id=excluded.scan_id,last_seen=excluded.last_seen,present=1",
                    [(root_key, item["relative_path"], item["kind"], item["size_bytes"], item["mtime_ns"],
                      item["metadata_json"], item["metadata_status"], item["metadata_error"], scan_id, now, now)
                     for item in batch],
                )
            missing_count = 0
            if not errors:
                cursor = connection.execute(
                    "UPDATE dataset_index_files SET present=0,last_seen=? WHERE root_path=? AND present=1 AND scan_id<>?",
                    (now, root_key, scan_id),
                )
                missing_count = int(cursor.rowcount)
            connection.execute(
                "UPDATE dataset_index_scans SET status=?,finished_at=?,entry_count=?,file_count=?,changed_count=?,missing_count=?,error_count=?,errors_json=? WHERE id=?",
                (status, now, visited_entries, len(discovered), changed_count, missing_count, len(errors),
                 json.dumps(errors[:MAX_SCAN_ERRORS], ensure_ascii=False), scan_id),
            )
            connection.execute(
                "INSERT INTO dataset_index_roots(root_path,last_scan_id,status,started_at,completed_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(root_path) DO UPDATE SET last_scan_id=excluded.last_scan_id,status=excluded.status,"
                "started_at=excluded.started_at,completed_at=excluded.completed_at",
                (root_key, scan_id, status, started, now),
            )
        return {
            "scan_id": scan_id,
            "root": str(root),
            "status": status,
            "entry_count": visited_entries,
            "file_count": len(discovered),
            "changed_count": changed_count,
            "missing_count": missing_count,
            "error_count": len(errors),
            "errors": errors[:MAX_SCAN_ERRORS],
        }

    def _record_scan_start(self, root_key: str, scan_id: str, started: str) -> None:
        """Publish a scan ID before filesystem work so another request can poll it."""
        now = _now()
        with self.store.maintenance_lock, self.store.transaction() as connection:
            previous = connection.execute(
                "SELECT last_scan_id,status FROM dataset_index_roots WHERE root_path=?", (root_key,)
            ).fetchone()
            if previous and previous["status"] == "running" and previous["last_scan_id"]:
                connection.execute(
                    "UPDATE dataset_index_scans SET status='failed',finished_at=?,error_count=1,errors_json=? "
                    "WHERE id=? AND status='running'",
                    (now, json.dumps([{"path": ".", "error": "Previous scan process stopped before completion."}]),
                     previous["last_scan_id"]),
                )
            connection.execute(
                "INSERT INTO dataset_index_scans(id,root_path,status,started_at) VALUES(?,?, 'running',?)",
                (scan_id, root_key, started),
            )
            connection.execute(
                "INSERT INTO dataset_index_roots(root_path,last_scan_id,status,started_at,completed_at) VALUES(?,?, 'running',?,NULL) "
                "ON CONFLICT(root_path) DO UPDATE SET last_scan_id=excluded.last_scan_id,status='running',"
                "started_at=excluded.started_at,completed_at=NULL",
                (root_key, scan_id, started),
            )

    def _record_scan_failure(self, root_key: str, scan_id: str, started: str, error: str) -> None:
        now = _now()
        payload = json.dumps([{"path": ".", "error": error}], ensure_ascii=False)
        with self.store.maintenance_lock, self.store.transaction() as connection:
            connection.execute(
                "UPDATE dataset_index_scans SET status='failed',finished_at=?,error_count=1,errors_json=? WHERE id=?",
                (now, payload, scan_id),
            )
            connection.execute(
                "UPDATE dataset_index_roots SET last_scan_id=?,status='failed',started_at=?,completed_at=? WHERE root_path=? AND last_scan_id=?",
                (scan_id, started, now, root_key, scan_id),
            )

    def get_root_status(self, root: str | Path) -> dict[str, Any] | None:
        """Execute get root status on ``DatasetIndexService``."""
        resolved_root = resolve_index_root(root, allowed_root=self.allowed_root)
        root_key = os.path.normcase(str(resolved_root)).casefold()
        with closing(self.store.connect()) as connection:
            row = connection.execute(
                "SELECT r.root_path,r.last_scan_id,r.status,r.started_at,r.completed_at,s.entry_count,s.file_count,"
                "s.changed_count,s.missing_count,s.error_count,s.errors_json FROM dataset_index_roots r "
                "LEFT JOIN dataset_index_scans s ON s.id=r.last_scan_id WHERE r.root_path=?", (root_key,)
            ).fetchone()
        if row is None:
            return None
        return self._serialize_scan(row)

    def get_scan(self, scan_id: str) -> dict[str, Any] | None:
        """Execute get scan on ``DatasetIndexService``."""
        with closing(self.store.connect()) as connection:
            row = connection.execute("SELECT * FROM dataset_index_scans WHERE id=?", (scan_id,)).fetchone()
        return self._serialize_scan(row) if row else None

    def list_files(self, root: str | Path, *, offset: int = 0, limit: int = 100,
                   include_missing: bool = False) -> dict[str, Any]:
        """Execute list files on ``DatasetIndexService``."""
        resolved_root = resolve_index_root(root, allowed_root=self.allowed_root)
        root_key = os.path.normcase(str(resolved_root)).casefold()
        offset = max(0, int(offset))
        limit = min(200, max(1, int(limit)))
        with closing(self.store.connect()) as connection:
            if include_missing:
                count = int(connection.execute(
                    "SELECT COUNT(*) FROM dataset_index_files WHERE root_path=?", (root_key,)
                ).fetchone()[0])
                rows = connection.execute(
                    "SELECT relative_path,kind,size_bytes,mtime_ns,metadata_json,metadata_status,metadata_error,present,first_seen,last_seen "
                    "FROM dataset_index_files WHERE root_path=? ORDER BY relative_path LIMIT ? OFFSET ?",
                    (root_key, limit, offset),
                ).fetchall()
            else:
                count = int(connection.execute(
                    "SELECT COUNT(*) FROM dataset_index_files WHERE root_path=? AND present=1", (root_key,)
                ).fetchone()[0])
                rows = connection.execute(
                    "SELECT relative_path,kind,size_bytes,mtime_ns,metadata_json,metadata_status,metadata_error,present,first_seen,last_seen "
                    "FROM dataset_index_files WHERE root_path=? AND present=1 ORDER BY relative_path LIMIT ? OFFSET ?",
                    (root_key, limit, offset),
                ).fetchall()
        return {"root": str(resolved_root), "offset": offset, "limit": limit, "total": count,
                "items": [{**dict(row), "metadata": json.loads(row["metadata_json"] or "{}")}
                          for row in rows]}

    @staticmethod
    def _serialize_scan(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["errors"] = json.loads(result.pop("errors_json", "[]") or "[]")
        return result

