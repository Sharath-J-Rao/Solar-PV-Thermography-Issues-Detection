"""Shared persisted dataset stat cache `(path, mtime_ns, size, sha256, class_counts)`.

Avoids redundant disk hashing and YOLO OBB label reparsing across `dataset_index.py`,
`prepare_virtual_dataset()`, and `training_scheduler.py` (supplying O(1) cached validation
class counts to the Autonomous Copilot Supervisor).
"""
from __future__ import annotations

import json
import logging
import math
import os
from pathlib import Path
import threading
from typing import Any

from .core.filesystem import atomic_write_json
from .core.hashing import sha256_file
from .core.time_utils import utc_now_iso
from .filesystem import is_regular_nonsymlink_file

logger = logging.getLogger(__name__)

_CACHE_INSTANCES: dict[str, "DatasetStatCache"] = {}
_CACHE_REGISTRY_LOCK = threading.Lock()


def parse_strict_yolo_class_id(token: str, *, max_id: int = 255) -> int | None:
    """F-02: Parse a strict finite integral non-negative YOLO class index (rejects inf, nan, fractional, negative, overflow)."""
    clean = str(token or "").strip()
    if not clean:
        return None
    try:
        # Fast exact integer path (e.g., "0", "12")
        if clean.isdigit():
            cls_id = int(clean)
            return cls_id if 0 <= cls_id <= max_id else None
        fval = float(clean)
    except (ValueError, OverflowError):
        return None
    if not math.isfinite(fval) or not fval.is_integer():
        return None
    try:
        cls_id = int(fval)
    except (ValueError, OverflowError):
        return None
    return cls_id if 0 <= cls_id <= max_id else None


def parse_yolo_label_class_counts(label_path: str | Path) -> dict[str, int]:
    """Parse one YOLO/YOLO-OBB `.txt` label file into `{class_index_str: instance_count}`."""
    counts: dict[str, int] = {}
    p = Path(label_path)
    if not is_regular_nonsymlink_file(p):
        return counts
    try:
        for raw_line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            head = line.split(None, 1)[0]
            cls_id = parse_strict_yolo_class_id(head, max_id=255)
            if cls_id is None:
                logger.debug("Skipped malformed/non-integral YOLO class token %r in %s", head[:32], p)
                continue
            k = str(cls_id)
            counts[k] = counts.get(k, 0) + 1
    except OSError:
        logger.debug("Could not parse YOLO label file %s", p, exc_info=True)
    return counts


class DatasetStatCache:
    """Thread-safe persisted stat cache keyed by canonical file path + `(mtime_ns, size)`."""

    def __init__(self, cache_path: str | Path, *, max_entries: int = 200000) -> None:
        self.cache_path = Path(cache_path)
        self.max_entries = max(1000, int(max_entries))
        self._lock = threading.RLock()
        self._entries: dict[str, dict[str, Any]] = {}
        self._dirty = False
        self._load()

    def _load(self) -> None:
        if not is_regular_nonsymlink_file(self.cache_path):
            return
        try:
            doc = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and isinstance(doc.get("entries"), dict):
                self._entries = doc["entries"]
        except (OSError, ValueError):
            logger.debug("Ignoring corrupt/unreadable dataset stat cache at %s", self.cache_path, exc_info=True)
            self._entries = {}

    def flush(self) -> bool:
        """Atomically persist any dirty cache mutations to disk."""
        with self._lock:
            if not self._dirty:
                return False
            if len(self._entries) > self.max_entries:
                excess = len(self._entries) - self.max_entries
                for k in list(self._entries.keys())[:excess]:
                    self._entries.pop(k, None)
            try:
                atomic_write_json(
                    self.cache_path,
                    {
                        "schema_version": "1.0.0",
                        "updated_utc": utc_now_iso(),
                        "entry_count": len(self._entries),
                        "entries": self._entries,
                    },
                    indent=None,
                    ensure_ascii=False,
                    mode=0o600,
                    fsync=False,
                )
                self._dirty = False
                return True
            except (OSError, PermissionError):
                logger.debug("DatasetStatCache flush skipped for %s", self.cache_path, exc_info=True)
                return False

    @staticmethod
    def _norm_key(path: str | Path) -> str:
        return os.path.normcase(os.path.realpath(str(path))).replace("\\", "/")

    def get_or_compute_sha256(self, file_path: str | Path) -> str:
        """Return cached SHA-256 when `(mtime_ns, size)` matches, otherwise stream-hash and cache."""
        p = Path(file_path)
        st = p.stat()
        key = self._norm_key(p)
        mtime_ns, size = int(st.st_mtime_ns), int(st.st_size)
        with self._lock:
            rec = self._entries.get(key)
            if (
                isinstance(rec, dict)
                and int(rec.get("mtime_ns", -1)) == mtime_ns
                and int(rec.get("size", -1)) == size
                and isinstance(rec.get("sha256"), str)
                and len(rec["sha256"]) == 64
            ):
                return rec["sha256"]
        digest = sha256_file(p)
        with self._lock:
            rec = self._entries.get(key)
            if isinstance(rec, dict) and int(rec.get("mtime_ns", -1)) == mtime_ns and int(rec.get("size", -1)) == size:
                rec["sha256"] = digest
            else:
                self._entries[key] = {"mtime_ns": mtime_ns, "size": size, "sha256": digest}
            self._dirty = True
        return digest

    def get_or_compute_label_counts(self, label_path: str | Path) -> dict[str, int]:
        """Return cached per-class instance counts for a YOLO label file keyed by `(mtime_ns, size)`."""
        p = Path(label_path)
        if not is_regular_nonsymlink_file(p):
            return {}
        try:
            st = p.stat()
        except OSError:
            return {}
        key = self._norm_key(p)
        mtime_ns, size = int(st.st_mtime_ns), int(st.st_size)
        with self._lock:
            rec = self._entries.get(key)
            if (
                isinstance(rec, dict)
                and int(rec.get("mtime_ns", -1)) == mtime_ns
                and int(rec.get("size", -1)) == size
                and isinstance(rec.get("class_counts"), dict)
            ):
                return dict(rec["class_counts"])
        counts = parse_yolo_label_class_counts(p)
        with self._lock:
            rec = self._entries.get(key)
            if isinstance(rec, dict) and int(rec.get("mtime_ns", -1)) == mtime_ns and int(rec.get("size", -1)) == size:
                rec["class_counts"] = counts
            else:
                self._entries[key] = {"mtime_ns": mtime_ns, "size": size, "class_counts": counts}
            self._dirty = True
        return dict(counts)

    def scan_split_class_counts(self, dataset_root: str | Path, *, split: str = "val") -> dict[int, int]:
        """Aggregate cached per-class instance counts across a dataset split (`labels/val` or `val/labels`)."""
        base = Path(dataset_root)
        candidates = [base / "labels" / split, base / split / "labels", base / "labels"]
        label_dir = next((c for c in candidates if c.is_dir()), None)
        if label_dir is None:
            return {}
        totals: dict[int, int] = {}
        try:
            for lbl in label_dir.rglob("*.txt"):
                if not is_regular_nonsymlink_file(lbl):
                    continue
                for cls_k, cnt in self.get_or_compute_label_counts(lbl).items():
                    cid = int(cls_k)
                    totals[cid] = totals.get(cid, 0) + int(cnt)
        except OSError:
            logger.debug("DatasetStatCache scan_split_class_counts stopped on %s", label_dir, exc_info=True)
        self.flush()
        return totals


    def invalidate_prefix(self, root_dir: str | Path) -> int:
        """HR-191-A1: Evict cached entries under root_dir (e.g. after Label Inspector edits) and flush."""
        prefix = self._norm_key(root_dir).rstrip("/")
        if not prefix:
            return 0
        prefix_slash = prefix + "/"
        removed = 0
        with self._lock:
            stale_keys = [
                k for k in list(self._entries.keys())
                if k == prefix or k.startswith(prefix_slash)
            ]
            for k in stale_keys:
                self._entries.pop(k, None)
                removed += 1
            if removed:
                self._dirty = True
        if removed:
            self.flush()
        return removed


def invalidate_dataset_stat_cache(root_dir: str | Path) -> int:
    """F-01 / HR-191-A1: Evict cached dataset stats under root_dir across all active process caches."""
    total_removed = 0
    with _CACHE_REGISTRY_LOCK:
        instances = list(_CACHE_INSTANCES.values())
    for inst in instances:
        total_removed += inst.invalidate_prefix(root_dir)
    return total_removed


def get_shared_dataset_stat_cache(app_home: str | Path) -> DatasetStatCache:
    """Return process-wide shared `DatasetStatCache` rooted under `<app_home>/cache/dataset_stat_cache.json`."""
    target = Path(app_home).expanduser().resolve() / "cache" / "dataset_stat_cache.json"
    key = str(target)
    with _CACHE_REGISTRY_LOCK:
        inst = _CACHE_INSTANCES.get(key)
        if inst is None:
            inst = DatasetStatCache(target)
            _CACHE_INSTANCES[key] = inst
        return inst
