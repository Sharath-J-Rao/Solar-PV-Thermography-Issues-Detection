"""SQLite persistence for local projects, assets, runs, detections and production history."""
from __future__ import annotations

from .config import inference_display_name

from contextlib import contextmanager, closing, nullcontext
from pathlib import Path
import hashlib
import base64
import math
import json
import sqlite3
import uuid
import weakref
import os
import errno
import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Iterator, Any, Sequence


SCHEMA_VERSION = 13
CURRENT_TAXONOMY_PROFILE = "solar_pv_qc_full_taxonomy_v2"
DEFAULT_PROJECT_ID = "00000000-0000-4000-8000-000000000041"



def _asset_kind(asset: dict[str, Any]) -> str:
    """Identify raster assets without treating every raw thermal TIFF as an orthomosaic."""
    source = str(asset.get("source_type", "")).lower()
    return "raster" if ("ortho" in source or source == "primary_map" or
                        asset.get("kind") == "raster" or bool(asset.get("crs"))) else "image"


def process_identity_for_pid(pid: int | str | None) -> str | None:
    """Return a stable identity for a live process, not merely its reusable PID.

    Windows uses the OS process creation FILETIME. Linux uses the boot ID plus
    the process start-time tick count from /proc. On other platforms, psutil is
    used when installed; unsupported/unreadable processes return None.
    """
    try:
        process_id = int(pid)
    except (TypeError, ValueError, OverflowError):
        return None
    if process_id <= 0:
        return None

    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class _FileTime(ctypes.Structure):
                _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.GetProcessTimes.argtypes = [
                wintypes.HANDLE, ctypes.POINTER(_FileTime), ctypes.POINTER(_FileTime),
                ctypes.POINTER(_FileTime), ctypes.POINTER(_FileTime),
            ]
            kernel32.GetProcessTimes.restype = wintypes.BOOL
            kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            kernel32.GetExitCodeProcess.restype = wintypes.BOOL
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle.restype = wintypes.BOOL
            handle = kernel32.OpenProcess(0x1000, False, process_id)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return None
            try:
                exit_code = wintypes.DWORD(0)
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)) and int(exit_code.value) != 259:
                    # STILL_ACTIVE == 259; a zombie process whose handle is still open has already exited.
                    return None
                created, exited, kernel_time, user_time = (_FileTime() for _ in range(4))
                if not kernel32.GetProcessTimes(
                    handle, ctypes.byref(created), ctypes.byref(exited),
                    ctypes.byref(kernel_time), ctypes.byref(user_time),
                ):
                    return None
                ticks = (int(created.dwHighDateTime) << 32) | int(created.dwLowDateTime)
                return f"windows-filetime:{ticks}"
            finally:
                kernel32.CloseHandle(handle)
        except (AttributeError, OSError, ValueError):
            return None

    proc_stat = Path(f"/proc/{process_id}/stat")
    if proc_stat.is_file():
        try:
            raw = proc_stat.read_text(encoding="utf-8")
            closing = raw.rfind(")")
            fields = raw[closing + 2:].split() if closing >= 0 else []
            # Field 22 (starttime) follows the command name; the remainder
            # begins at field 3, so starttime is index 19.
            start_ticks = fields[19]
            boot_id = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
            if start_ticks.isdigit() and boot_id:
                return f"linux-proc:{boot_id}:{start_ticks}"
        except (OSError, IndexError, UnicodeDecodeError):
            return None

    try:
        import psutil  # Optional; only needed on non-Windows, non-Linux systems.
        return f"psutil-create-time:{psutil.Process(process_id).create_time():.6f}"
    except Exception:
        return None

# This is the original v1 schema. It is intentionally retained so existing
# installations can be identified and upgraded deterministically.
_SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    id INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL,
    checksum TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    profile TEXT NOT NULL CHECK(profile IN ('solar_pv_module_front_face_thermal_v1')),
    settings_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    kind TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    calibration_state TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(project_id, sha256)
);
CREATE INDEX IF NOT EXISTS idx_assets_project ON assets(project_id);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    mode TEXT NOT NULL CHECK(mode IN ('ortho_only','hybrid_ortho_frames','images_only_batch')),
    model_id TEXT,
    status TEXT NOT NULL CHECK(status IN ('queued','running','completed','failed','cancelled','interrupted')),
    config_json TEXT NOT NULL,
    output_path TEXT,
    error_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runs_project_created ON runs(project_id, created_at);
CREATE TABLE IF NOT EXISTS detections (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    asset_id TEXT REFERENCES assets(id) ON DELETE SET NULL,
    model_index INTEGER NOT NULL CHECK(model_index BETWEEN 0 AND 3),
    class_id INTEGER NOT NULL,
    confidence REAL NOT NULL CHECK(confidence BETWEEN 0 AND 1),
    geometry_json TEXT NOT NULL,
    measurement_json TEXT NOT NULL,
    severity_json TEXT NOT NULL,
    review_status TEXT NOT NULL CHECK(review_status IN ('pending','approved','rejected','needs_review')),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_detections_run ON detections(run_id);
CREATE INDEX IF NOT EXISTS idx_detections_review ON detections(review_status);
CREATE TABLE IF NOT EXISTS review_events (
    id TEXT PRIMARY KEY,
    detection_id TEXT NOT NULL REFERENCES detections(id) ON DELETE CASCADE,
    action TEXT NOT NULL,
    old_value_json TEXT,
    new_value_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

# Migration v2 removes obsolete taxonomy restrictions and adds durable
# production-workflow records. File bytes remain outside SQLite.
_MIGRATION_V2 = """
projects:remove-single-profile-check
assets:allow-missing-content-hash
runs:add-training-mode
runs:preserve-existing-run-records
 detections:allow-41-class-indices-and-current-review-values
add:datasets,model_versions,jobs,run_assets,exports
"""

_MIGRATION_V3 = """
detections:remove-severity-column
 detections:store-review-notes-directly
review_events:remove-severity-values
"""

_MIGRATION_V4 = """
add:review_annotations
add:review_annotation_events
reviewed_missed_issues:training_only_41_class_obb_dataset
"""

_MIGRATION_V5 = """
add:run_datasets_explicit_dataset_lineage
add:job_events_append_only_lifecycle_and_progress_history
backfill:training_run_dataset_links_from_existing_model_versions
backfill:job_event_snapshot_for_existing_jobs
"""

_MIGRATION_V6 = """
add:detections.retired_at_soft_reconciliation_state
add:idx_detections_run_active
preserve:all_existing_detection_and_review_event_rows
"""

_MIGRATION_V7 = """
add:run_assets.retired_at_soft_reconciliation_state
add:idx_run_assets_run_active
preserve:all_existing_run_asset_links_and_lineage
"""

_MIGRATION_V8 = """
add:detections.excluded_at_soft_exclusion_state
add:idx_detections_run_excluded
preserve:all_detection_and_review_event_history
"""

_MIGRATION_V9 = """
add:idx_detections_run_created_keyset_pagination
preserve:all_detection_and_review_event_history
"""

_MIGRATION_V10 = """
add:ai_training_recommendations_audit
preserve:existing_jobs_runs_and_models
"""

_MIGRATION_V11 = """
add:incremental_dataset_file_index_and_scan_history
preserve:source_datasets_and_file_bytes
"""

_MIGRATION_V12 = """
add:bounded_sqlite_backed_ai_copilot_conversation_history
retain:last_100_messages_per_conversation_and_90_days
"""

_MIGRATION_V13 = """
add:single_use_claims_for_ai_training_recommendations
prevent:concurrent_duplicate_training_starts
"""


class StoreError(RuntimeError):
    """Raised when a persisted object is missing or violates a store invariant."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _load(value: str | None, default: Any = None) -> Any:
    if value is None:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


class _PooledSQLiteConnection:
    """Thin proxy over a thread-local SQLite connection; `.close()` returns it to the pool cleanly."""

    __slots__ = ("_conn", "_store", "_closed")

    def __init__(self, conn: sqlite3.Connection, store: "SQLiteStore") -> None:
        self._conn = conn
        self._store = store
        self._closed = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)

    def __enter__(self) -> "_PooledSQLiteConnection":
        self._conn.__enter__()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return self._conn.__exit__(exc_type, exc_val, exc_tb)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._store._release_pooled_connection(self._conn)


class _ThreadSQLiteConnHolder:
    """Thread-local slot whose finalizer closes & evicts its pooled SQLite connection on thread exit."""

    def __init__(self, conn: sqlite3.Connection, gen: int) -> None:
        self.conn = conn
        self.gen = gen


def _evict_single_pooled_conn(
    pool_lock: threading.Lock,
    conns: set[sqlite3.Connection],
    conn_threads: dict[sqlite3.Connection, threading.Thread],
    conn: sqlite3.Connection,
) -> None:
    with pool_lock:
        was_present = conn in conns
        conns.discard(conn)
        conn_threads.pop(conn, None)
    if was_present:
        try:
            conn.close()
        except sqlite3.Error:
            logging.getLogger(__name__).debug("Ignored SQLite close error during thread-exit cleanup")


def _close_sqlite_pool_set(
    pool_lock: threading.Lock,
    conns: set[sqlite3.Connection],
    conn_threads: dict[sqlite3.Connection, threading.Thread] | None = None,
) -> None:
    with pool_lock:
        snapshot = list(conns)
        conns.clear()
        if conn_threads is not None:
            conn_threads.clear()
    for conn in snapshot:
        try:
            conn.close()
        except sqlite3.Error:
            logging.getLogger(__name__).debug("Ignored SQLite pool close error during finalization")


class SQLiteStore:
    """Encapsulates sqlite store state and operations."""
    def __init__(self, path: str | Path, *, busy_timeout_ms: int = 30000):
        self.path = Path(path)
        self.busy_timeout_ms = int(busy_timeout_ms)
        if self.busy_timeout_ms < 1:
            raise ValueError("busy_timeout_ms must be positive")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # All in-process mutations and backup/restore maintenance share this lock.
        # SQLite still provides cross-process locking through its own transaction layer.
        self.maintenance_lock = threading.RLock()
        self._tx_local = threading.local()
        self._pool_local = threading.local()
        self._pool_lock = threading.Lock()
        self._pooled_conns: set[sqlite3.Connection] = set()
        self._pooled_conn_threads: dict[sqlite3.Connection, threading.Thread] = {}
        self._pool_generation: int = 0
        self._pool_finalizer = weakref.finalize(
            self, _close_sqlite_pool_set, self._pool_lock, self._pooled_conns, self._pooled_conn_threads
        )
        self.initialize()

    def _open_raw_connection(self) -> sqlite3.Connection:
        # Keep each connection thread-local for queries, but permit maintenance/finalizers
        # to close idle handles from another thread (required for Windows WAL replacement).
        conn = sqlite3.connect(self.path, timeout=self.busy_timeout_ms / 1000.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-65536")
        conn.execute("PRAGMA mmap_size=268435456")
        conn.execute(f"PRAGMA busy_timeout={self.busy_timeout_ms}")
        return conn

    def _release_pooled_connection(self, conn: sqlite3.Connection) -> None:
        try:
            if conn.in_transaction:
                conn.rollback()
        except sqlite3.Error:
            with self._pool_lock:
                self._pooled_conns.discard(conn)
                self._pooled_conn_threads.pop(conn, None)
            try:
                conn.close()
            except sqlite3.Error:
                logging.getLogger(__name__).debug("Failed to close broken pooled SQLite connection")
            if getattr(self._pool_local, "conn", None) is conn:
                self._pool_local.conn = None
                self._pool_local.holder = None
            return
        with self._pool_lock:
            still_tracked = conn in self._pooled_conns
        if not still_tracked:
            try:
                conn.close()
            except sqlite3.Error:
                logging.getLogger(__name__).debug("Failed to close evicted SQLite connection")

    def close_pooled_connections(self) -> None:
        """Close all thread-local pooled SQLite connections (required before restore/file replacement)."""
        with self._pool_lock:
            self._pool_generation += 1
            snapshot = list(self._pooled_conns)
            self._pooled_conns.clear()
            self._pooled_conn_threads.clear()
        self._pool_local.conn = None
        self._pool_local.holder = None
        for conn in snapshot:
            try:
                conn.close()
            except sqlite3.Error:
                logging.getLogger(__name__).debug("Ignored SQLite close error while draining connection pool")

    def close(self) -> None:
        """Execute close on ``SQLiteStore``."""
        self.close_pooled_connections()

    def connect(self, *, pooled: bool = True) -> sqlite3.Connection:
        """Execute connect on ``SQLiteStore``."""
        if not pooled:
            return self._open_raw_connection()
        gen = self._pool_generation
        cached = getattr(self._pool_local, "conn", None)
        cached_gen = getattr(self._pool_local, "gen", -1)
        if cached is not None and cached_gen == gen:
            with self._pool_lock:
                tracked = cached in self._pooled_conns
            if tracked:
                return _PooledSQLiteConnection(cached, self)  # type: ignore[return-value]
        # Reap any pooled connections belonging to threads that have already exited.
        dead_conns: list[sqlite3.Connection] = []
        with self._pool_lock:
            for tracked_conn, owner_th in list(self._pooled_conn_threads.items()):
                if not owner_th.is_alive():
                    dead_conns.append(tracked_conn)
                    self._pooled_conns.discard(tracked_conn)
                    self._pooled_conn_threads.pop(tracked_conn, None)
        for dead_conn in dead_conns:
            try:
                dead_conn.close()
            except sqlite3.Error:
                logging.getLogger(__name__).debug("Ignored SQLite close error while reaping dead-thread connection")
        conn = self._open_raw_connection()
        cur_thread = threading.current_thread()
        with self._pool_lock:
            self._pooled_conns.add(conn)
            self._pooled_conn_threads[conn] = cur_thread
            cur_gen = self._pool_generation
        holder = _ThreadSQLiteConnHolder(conn, cur_gen)
        weakref.finalize(holder, _evict_single_pooled_conn, self._pool_lock, self._pooled_conns, self._pooled_conn_threads, conn)
        self._pool_local.conn = conn
        self._pool_local.gen = cur_gen
        self._pool_local.holder = holder
        return _PooledSQLiteConnection(conn, self)  # type: ignore[return-value]

    def initialize(self) -> None:
        """Create legacy tables if needed and apply forward-only migrations."""
        v1_checksum = hashlib.sha256(_SCHEMA_V1.encode("utf-8")).hexdigest()
        v2_checksum = hashlib.sha256(_MIGRATION_V2.encode("utf-8")).hexdigest()
        expected_checksums = {
            1: v1_checksum,
            2: v2_checksum,
            3: hashlib.sha256(_MIGRATION_V3.encode("utf-8")).hexdigest(),
            4: hashlib.sha256(_MIGRATION_V4.encode("utf-8")).hexdigest(),
            5: hashlib.sha256(_MIGRATION_V5.encode("utf-8")).hexdigest(),
            6: hashlib.sha256(_MIGRATION_V6.encode("utf-8")).hexdigest(),
            7: hashlib.sha256(_MIGRATION_V7.encode("utf-8")).hexdigest(),
            8: hashlib.sha256(_MIGRATION_V8.encode("utf-8")).hexdigest(),
            9: hashlib.sha256(_MIGRATION_V9.encode("utf-8")).hexdigest(),
            10: hashlib.sha256(_MIGRATION_V10.encode("utf-8")).hexdigest(),
            11: hashlib.sha256(_MIGRATION_V11.encode("utf-8")).hexdigest(),
            12: hashlib.sha256(_MIGRATION_V12.encode("utf-8")).hexdigest(),
            13: hashlib.sha256(_MIGRATION_V13.encode("utf-8")).hexdigest(),
        }
        required_indexes = {
            "idx_exports_job_id",
            "idx_exports_run_id",
            "idx_review_annotations_job_id",
            "idx_review_annotations_run_id",
            "idx_jobs_run_id",
            "idx_jobs_project_kind_status",
            "idx_review_events_detection_id",
        }
        with closing(self.connect()) as conn, conn:
            # HR-93-SQLITE-LOCK-FREE-INIT: On an already-migrated WAL database, verify
            # checksums and indexes with pure SELECTs so startup never acquires a write lock.
            try:
                cur_mode = str((conn.execute("PRAGMA journal_mode").fetchone() or [""])[0] or "").strip().lower()
                mig_tbl = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
                ).fetchone()
                if cur_mode == "wal" and mig_tbl is not None:
                    applied_map = {
                        int(r["id"]): str(r["checksum"])
                        for r in conn.execute("SELECT id, checksum FROM schema_migrations").fetchall()
                    }
                    for mid, exp_cs in expected_checksums.items():
                        if mid in applied_map and applied_map[mid] != exp_cs:
                            if mid == 1:
                                raise StoreError("Original schema migration checksum mismatch; database was modified unexpectedly")
                            raise StoreError(f"Schema migration v{mid} checksum mismatch; refusing to change an applied migration")
                    if all(mid in applied_map for mid in expected_checksums):
                        existing_idx = {
                            str(r[0])
                            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
                        }
                        rd_row = conn.execute(
                            "SELECT sql FROM sqlite_master WHERE type='table' AND name='run_datasets'"
                        ).fetchone()
                        rd_ok = bool(rd_row and rd_row["sql"] and "reviewed_confirmed_positives" in str(rd_row["sql"]))
                        if required_indexes.issubset(existing_idx) and rd_ok:
                            return
            except StoreError:
                raise
            except sqlite3.OperationalError:
                logging.getLogger(__name__).debug("Fast-path read-only schema check fell back to full migration path", exc_info=True)
            cur_mode = str((conn.execute("PRAGMA journal_mode").fetchone() or [""])[0] or "").strip().lower()
            if cur_mode != "wal":
                conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_SCHEMA_V1)
            applied_v1 = conn.execute("SELECT checksum FROM schema_migrations WHERE id=1").fetchone()
            if applied_v1 and applied_v1["checksum"] != v1_checksum:
                raise StoreError("Original schema migration checksum mismatch; database was modified unexpectedly")
            if not applied_v1:
                conn.execute("INSERT INTO schema_migrations(id,applied_at,checksum) VALUES(1,?,?)", (_now(), v1_checksum))
                conn.commit()
            applied_v2 = conn.execute("SELECT checksum FROM schema_migrations WHERE id=2").fetchone()
            if applied_v2 and applied_v2["checksum"] != v2_checksum:
                raise StoreError("Schema migration v2 checksum mismatch; refusing to change an applied migration")
            if not applied_v2:
                self._apply_v2(conn, migration_record=(2, v2_checksum))

            v3_checksum = hashlib.sha256(_MIGRATION_V3.encode("utf-8")).hexdigest()
            applied_v3 = conn.execute("SELECT checksum FROM schema_migrations WHERE id=3").fetchone()
            if applied_v3 and applied_v3["checksum"] != v3_checksum:
                raise StoreError("Schema migration v3 checksum mismatch; refusing to change an applied migration")
            if not applied_v3:
                self._apply_v3(conn, migration_record=(3, v3_checksum))

            v4_checksum = hashlib.sha256(_MIGRATION_V4.encode("utf-8")).hexdigest()
            applied_v4 = conn.execute("SELECT checksum FROM schema_migrations WHERE id=4").fetchone()
            if applied_v4 and applied_v4["checksum"] != v4_checksum:
                raise StoreError("Schema migration v4 checksum mismatch; refusing to change an applied migration")
            if not applied_v4:
                self._apply_v4(conn, migration_record=(4, v4_checksum))

            v5_checksum = hashlib.sha256(_MIGRATION_V5.encode("utf-8")).hexdigest()
            applied_v5 = conn.execute("SELECT checksum FROM schema_migrations WHERE id=5").fetchone()
            if applied_v5 and applied_v5["checksum"] != v5_checksum:
                raise StoreError("Schema migration v5 checksum mismatch; refusing to change an applied migration")
            if not applied_v5:
                self._apply_v5(conn, migration_record=(5, v5_checksum))

            v6_checksum = hashlib.sha256(_MIGRATION_V6.encode("utf-8")).hexdigest()
            applied_v6 = conn.execute("SELECT checksum FROM schema_migrations WHERE id=6").fetchone()
            if applied_v6 and applied_v6["checksum"] != v6_checksum:
                raise StoreError("Schema migration v6 checksum mismatch; refusing to change an applied migration")
            if not applied_v6:
                self._apply_v6(conn, migration_record=(6, v6_checksum))

            v7_checksum = hashlib.sha256(_MIGRATION_V7.encode("utf-8")).hexdigest()
            applied_v7 = conn.execute("SELECT checksum FROM schema_migrations WHERE id=7").fetchone()
            if applied_v7 and applied_v7["checksum"] != v7_checksum:
                raise StoreError("Schema migration v7 checksum mismatch; refusing to change an applied migration")
            if not applied_v7:
                self._apply_v7(conn, migration_record=(7, v7_checksum))

            v8_checksum = hashlib.sha256(_MIGRATION_V8.encode("utf-8")).hexdigest()
            applied_v8 = conn.execute("SELECT checksum FROM schema_migrations WHERE id=8").fetchone()
            if applied_v8 and applied_v8["checksum"] != v8_checksum:
                raise StoreError("Schema migration v8 checksum mismatch; refusing to change an applied migration")
            if not applied_v8:
                self._apply_v8(conn, migration_record=(8, v8_checksum))

            v9_checksum = hashlib.sha256(_MIGRATION_V9.encode("utf-8")).hexdigest()
            applied_v9 = conn.execute("SELECT checksum FROM schema_migrations WHERE id=9").fetchone()
            if applied_v9 and applied_v9["checksum"] != v9_checksum:
                raise StoreError("Schema migration v9 checksum mismatch; refusing to change an applied migration")
            if not applied_v9:
                self._apply_v9(conn, migration_record=(9, v9_checksum))

            v10_checksum = hashlib.sha256(_MIGRATION_V10.encode("utf-8")).hexdigest()
            applied_v10 = conn.execute("SELECT checksum FROM schema_migrations WHERE id=10").fetchone()
            if applied_v10 and applied_v10["checksum"] != v10_checksum:
                raise StoreError("Schema migration v10 checksum mismatch; refusing to change an applied migration")
            if not applied_v10:
                self._apply_v10(conn, migration_record=(10, v10_checksum))

            v11_checksum = hashlib.sha256(_MIGRATION_V11.encode("utf-8")).hexdigest()
            applied_v11 = conn.execute("SELECT checksum FROM schema_migrations WHERE id=11").fetchone()
            if applied_v11 and applied_v11["checksum"] != v11_checksum:
                raise StoreError("Schema migration v11 checksum mismatch; refusing to change an applied migration")
            if not applied_v11:
                self._apply_v11(conn, migration_record=(11, v11_checksum))

            v12_checksum = hashlib.sha256(_MIGRATION_V12.encode("utf-8")).hexdigest()
            applied_v12 = conn.execute("SELECT checksum FROM schema_migrations WHERE id=12").fetchone()
            if applied_v12 and applied_v12["checksum"] != v12_checksum:
                raise StoreError("Schema migration v12 checksum mismatch; refusing to change an applied migration")
            if not applied_v12:
                self._apply_v12(conn, migration_record=(12, v12_checksum))

            v13_checksum = hashlib.sha256(_MIGRATION_V13.encode("utf-8")).hexdigest()
            applied_v13 = conn.execute("SELECT checksum FROM schema_migrations WHERE id=13").fetchone()
            if applied_v13 and applied_v13["checksum"] != v13_checksum:
                raise StoreError("Schema migration v13 checksum mismatch; refusing to change an applied migration")
            if not applied_v13:
                self._apply_v13(conn, migration_record=(13, v13_checksum))

            # HR-66-INDEXED-BULK-CLEANUP: Ensure FK & historical cleanup indexes exist idempotently
            # without altering schema_migrations version 13 (preserves full backup/restore compatibility).
            conn.execute("CREATE INDEX IF NOT EXISTS idx_exports_job_id ON exports(job_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_exports_run_id ON exports(run_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_review_annotations_job_id ON review_annotations(job_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_review_annotations_run_id ON review_annotations(run_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_run_id ON jobs(run_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_project_kind_status ON jobs(project_id,kind,status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_review_events_detection_id ON review_events(detection_id)")
            conn.commit()
            self._ensure_run_datasets_lineage_roles(conn)
            self._ensure_detection_vlm_audit_columns(conn)

    @staticmethod
    def _ensure_detection_vlm_audit_columns(conn: sqlite3.Connection) -> None:
        """VLM-02: Idempotently add VLM audit & immutable YOLO baseline columns to detections without breaking v13 migration checksum."""
        existing = {str(r["name"]) for r in conn.execute("PRAGMA table_info(detections)").fetchall()}
        additions = (
            ("yolo_original_class_index", "INTEGER"),
            ("yolo_original_class_name", "TEXT"),
            ("vlm_reviewed", "INTEGER DEFAULT 0"),
            ("vlm_changed", "INTEGER DEFAULT 0"),
            ("vlm_action", "TEXT"),
            ("vlm_change_summary", "TEXT"),
            ("vlm_confidence", "REAL"),
            ("vlm_model", "TEXT"),
            ("vlm_rationale", "TEXT"),
        )
        added_any = False
        for col_name, col_type in additions:
            if col_name not in existing:
                conn.execute(f"ALTER TABLE detections ADD COLUMN {col_name} {col_type}")
                added_any = True
        if added_any:
            conn.commit()

    @staticmethod
    def _ensure_run_datasets_lineage_roles(conn: sqlite3.Connection) -> None:
        """Idempotently widen run_datasets.role CHECK constraint to include reviewed_confirmed_positives."""
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='run_datasets'"
        ).fetchone()
        if row is None or not row["sql"] or "reviewed_confirmed_positives" in str(row["sql"]):
            return
        if conn.in_transaction:
            conn.commit()
        conn.execute("PRAGMA foreign_keys=OFF")
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("DROP TABLE IF EXISTS run_datasets_v73_new")
                conn.execute("""CREATE TABLE run_datasets_v73_new (
                    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                    dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
                    role TEXT NOT NULL CHECK(role IN (
                        'training','validation','source',
                        'reviewed_missed_issues','reviewed_confirmed_positives',
                        'negative_samples','model_dataset'
                    )),
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(run_id,dataset_id,role)
                )""")
                conn.execute(
                    "INSERT INTO run_datasets_v73_new(run_id,dataset_id,role,metadata_json,created_at) "
                    "SELECT run_id,dataset_id,role,metadata_json,created_at FROM run_datasets"
                )
                conn.execute("DROP TABLE run_datasets")
                conn.execute("ALTER TABLE run_datasets_v73_new RENAME TO run_datasets")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_run_datasets_dataset ON run_datasets(dataset_id,created_at)")
                conn.commit()
            except Exception:
                if conn.in_transaction:
                    conn.rollback()
                raise
        finally:
            conn.execute("PRAGMA foreign_keys=ON")

    @staticmethod
    def _apply_v9(conn: sqlite3.Connection, migration_record: tuple[int, str] | None = None) -> None:
        """Add a composite index for stable keyset paging of a run's detections."""
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_detections_run_created "
                "ON detections(run_id,created_at,id)"
            )
            if migration_record is not None:
                conn.execute("INSERT INTO schema_migrations(id,applied_at,checksum) VALUES(?,?,?)", (migration_record[0], _now(), migration_record[1]))
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    @staticmethod
    def _apply_v10(conn: sqlite3.Connection, migration_record: tuple[int, str] | None = None) -> None:
        """Persist AI-assisted training recommendations and their approval/job link."""
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("""CREATE TABLE IF NOT EXISTS ai_training_recommendations (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                dataset_fingerprint TEXT NOT NULL,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                recommendation_json TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('proposed','started','rejected')),
                job_id TEXT REFERENCES jobs(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ai_recommendations_project_created "
                         "ON ai_training_recommendations(project_id,created_at,id)")
            if migration_record is not None:
                conn.execute("INSERT INTO schema_migrations(id,applied_at,checksum) VALUES(?,?,?)", (migration_record[0], _now(), migration_record[1]))
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    @staticmethod
    def _apply_v11(conn: sqlite3.Connection, migration_record: tuple[int, str] | None = None) -> None:
        """Persist bounded directory-index metadata and scan status, never file bytes."""
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("""CREATE TABLE IF NOT EXISTS dataset_index_scans (
                id TEXT PRIMARY KEY,
                root_path TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('running','completed','partial','failed')),
                started_at TEXT NOT NULL,
                finished_at TEXT,
                entry_count INTEGER NOT NULL DEFAULT 0,
                file_count INTEGER NOT NULL DEFAULT 0,
                changed_count INTEGER NOT NULL DEFAULT 0,
                missing_count INTEGER NOT NULL DEFAULT 0,
                error_count INTEGER NOT NULL DEFAULT 0,
                errors_json TEXT NOT NULL DEFAULT '[]'
            )""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dataset_index_scans_root_started "
                         "ON dataset_index_scans(root_path,started_at DESC)")
            conn.execute("""CREATE TABLE IF NOT EXISTS dataset_index_roots (
                root_path TEXT PRIMARY KEY,
                last_scan_id TEXT REFERENCES dataset_index_scans(id) ON DELETE SET NULL,
                status TEXT NOT NULL CHECK(status IN ('running','completed','partial','failed')),
                started_at TEXT NOT NULL,
                completed_at TEXT
            )""")
            conn.execute("""CREATE TABLE IF NOT EXISTS dataset_index_files (
                root_path TEXT NOT NULL,
                relative_path TEXT NOT NULL,
                kind TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                mtime_ns INTEGER NOT NULL,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                metadata_status TEXT NOT NULL DEFAULT 'not_applicable',
                metadata_error TEXT,
                scan_id TEXT,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                present INTEGER NOT NULL DEFAULT 1 CHECK(present IN (0,1)),
                PRIMARY KEY(root_path,relative_path)
            )""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_dataset_index_files_present "
                         "ON dataset_index_files(root_path,present,relative_path)")
            if migration_record is not None:
                conn.execute("INSERT INTO schema_migrations(id,applied_at,checksum) VALUES(?,?,?)", (migration_record[0], _now(), migration_record[1]))
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    @staticmethod
    def _apply_v12(conn: sqlite3.Connection, migration_record: tuple[int, str] | None = None) -> None:
        """Create compact, bounded conversation storage without retaining attachments."""
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("""CREATE TABLE IF NOT EXISTS ai_chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('user','assistant')),
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ai_chat_messages_conversation "
                         "ON ai_chat_messages(conversation_id,id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ai_chat_messages_created "
                         "ON ai_chat_messages(created_at)")
            if migration_record is not None:
                conn.execute("INSERT INTO schema_migrations(id,applied_at,checksum) VALUES(?,?,?)", (migration_record[0], _now(), migration_record[1]))
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    def append_ai_chat_message(
        self, conversation_id: str, role: str, content: str, *, max_messages: int = 100,
    ) -> None:
        """Append a bounded text-only Co-Pilot message and prune old rows."""
        conversation = str(conversation_id).strip()
        message_role = str(role).strip().lower()
        message = str(content).strip()
        if not conversation or len(conversation) > 64:
            raise ValueError("Invalid AI conversation identifier.")
        if message_role not in {"user", "assistant"}:
            raise ValueError("Invalid AI conversation message role.")
        if not message:
            return
        if isinstance(max_messages, bool) or not 2 <= int(max_messages) <= 500:
            raise ValueError("AI conversation retention limit must be between 2 and 500 messages.")
        now = _now()
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO ai_chat_messages(conversation_id,role,content,created_at) VALUES(?,?,?,?)",
                (conversation, message_role, message[:12000], now),
            )
            conn.execute(
                "DELETE FROM ai_chat_messages WHERE conversation_id=? AND id NOT IN "
                "(SELECT id FROM ai_chat_messages WHERE conversation_id=? ORDER BY id DESC LIMIT ?)",
                (conversation, conversation, int(max_messages)),
            )
            # Expire inactive conversation messages after 90 days to keep the application DB bounded.
            conn.execute(
                "DELETE FROM ai_chat_messages WHERE created_at < ?",
                ((datetime.now(timezone.utc) - timedelta(days=90)).isoformat(),),
            )

    def get_ai_chat_messages(self, conversation_id: str, *, limit: int = 48) -> list[dict[str, str]]:
        """Return recent text-only messages in chronological order for one conversation."""
        conversation = str(conversation_id).strip()
        if not conversation or len(conversation) > 64:
            raise ValueError("Invalid AI conversation identifier.")
        if isinstance(limit, bool) or not 1 <= int(limit) <= 100:
            raise ValueError("AI conversation read limit must be between 1 and 100 messages.")
        with self.transaction() as conn:
            # Expire inactive conversations on restore as well as on the next append.
            conn.execute(
                "DELETE FROM ai_chat_messages WHERE created_at < ?",
                ((datetime.now(timezone.utc) - timedelta(days=90)).isoformat(),),
            )
            rows = conn.execute(
                "SELECT role,content FROM ai_chat_messages WHERE conversation_id=? ORDER BY id DESC LIMIT ?",
                (conversation, int(limit)),
            ).fetchall()
        return [{"role": str(row["role"]), "content": str(row["content"])} for row in reversed(rows)]

    def clear_ai_chat_messages(self, conversation_id: str) -> int:
        """Delete all stored AI Advisor chat messages for one conversation."""
        conversation = str(conversation_id).strip()
        if not conversation or len(conversation) > 64:
            raise ValueError("Invalid AI conversation identifier.")
        with self.transaction() as conn:
            cur = conn.execute("DELETE FROM ai_chat_messages WHERE conversation_id=?", (conversation,))
            return int(cur.rowcount or 0)

    def create_ai_training_recommendation(
        self, recommendation_id: str, project_id: str, dataset_fingerprint: str,
        provider: str, model: str, recommendation: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute create ai training recommendation on ``SQLiteStore``."""
        now = _now()
        with self.transaction() as conn:
            if not conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
                raise StoreError(f"Unknown project: {project_id}")
            conn.execute(
                "INSERT INTO ai_training_recommendations(id,project_id,dataset_fingerprint,provider,model,"
                "recommendation_json,status,created_at,updated_at) VALUES(?,?,?,?,?,?,'proposed',?,?)",
                (recommendation_id, project_id, dataset_fingerprint, provider, model, _json(recommendation), now, now),
            )
        return self.get_ai_training_recommendation(recommendation_id) or {}

    def get_ai_training_recommendation(self, recommendation_id: str) -> dict[str, Any] | None:
        """Execute get ai training recommendation on ``SQLiteStore``."""
        with closing(self.connect()) as conn, conn:
            row = conn.execute("SELECT * FROM ai_training_recommendations WHERE id=?", (recommendation_id,)).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["recommendation"] = _load(item.pop("recommendation_json"), {})
        return item

    def claim_ai_training_recommendation(
        self, recommendation_id: str, project_id: str, dataset_fingerprint: str,
    ) -> bool:
        """Atomically claim a proposed recommendation so concurrent approvals cannot start duplicate jobs."""
        with self.transaction() as conn:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO ai_training_recommendation_claims(recommendation_id,claimed_at,status) "
                "SELECT id,?,'starting' FROM ai_training_recommendations "
                "WHERE id=? AND project_id=? AND dataset_fingerprint=? AND status='proposed'",
                (_now(), recommendation_id, project_id, dataset_fingerprint),
            )
            return cursor.rowcount == 1

    def complete_ai_training_recommendation_claim(self, recommendation_id: str, job_id: str) -> bool:
        """Commit the single-use claim and link the queued training job atomically."""
        now = _now()
        with self.transaction() as conn:
            claim = conn.execute(
                "UPDATE ai_training_recommendation_claims SET status='started' "
                "WHERE recommendation_id=? AND status='starting'", (recommendation_id,),
            )
            if claim.rowcount != 1:
                return False
            recommendation = conn.execute(
                "UPDATE ai_training_recommendations SET status='started',job_id=?,updated_at=? "
                "WHERE id=? AND status='proposed'", (job_id, now, recommendation_id),
            )
            if recommendation.rowcount != 1:
                raise StoreError("AI training recommendation could not be finalized after starting.")
            return True

    def fail_ai_training_recommendation_claim(self, recommendation_id: str) -> None:
        """Mark a claimed recommendation as failed/rejected so it cannot start twice."""
        with self.transaction() as conn:
            conn.execute(
                "UPDATE ai_training_recommendation_claims SET status='failed' "
                "WHERE recommendation_id=? AND status='starting'", (recommendation_id,),
            )
            conn.execute(
                "UPDATE ai_training_recommendations SET status='rejected',updated_at=? "
                "WHERE id=? AND status='proposed'", (_now(), recommendation_id),
            )

    def update_ai_training_recommendation(
        self, recommendation_id: str, *, status: str, job_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Execute update ai training recommendation on ``SQLiteStore``."""
        if status not in {"proposed", "started", "rejected"}:
            raise StoreError("Invalid AI training recommendation status.")
        with self.transaction() as conn:
            conn.execute("UPDATE ai_training_recommendations SET status=?,job_id=COALESCE(?,job_id),updated_at=? WHERE id=?",
                         (status, job_id, _now(), recommendation_id))
        return self.get_ai_training_recommendation(recommendation_id)

    @staticmethod
    def _apply_v13(conn: sqlite3.Connection, migration_record: tuple[int, str] | None = None) -> None:
        """Store atomic one-time claims for AI-recommended training starts."""
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS ai_training_recommendation_claims ("
                "recommendation_id TEXT PRIMARY KEY REFERENCES ai_training_recommendations(id) ON DELETE CASCADE,"
                "claimed_at TEXT NOT NULL,"
                "status TEXT NOT NULL CHECK(status IN ('starting','started','failed'))"
                ")"
            )
            if migration_record is not None:
                conn.execute("INSERT INTO schema_migrations(id,applied_at,checksum) VALUES(?,?,?)", (migration_record[0], _now(), migration_record[1]))
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    @staticmethod
    def _apply_v3(conn: sqlite3.Connection, migration_record: tuple[int, str] | None = None) -> None:
        """Remove the unused severity feature while preserving review notes/history."""
        conn.commit()
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN IMMEDIATE")
        try:
            rows = conn.execute("SELECT * FROM detections ORDER BY id").fetchall()
            conn.execute("""CREATE TABLE detections_v3 (
                id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                asset_id TEXT REFERENCES assets(id) ON DELETE SET NULL,
                model_index INTEGER NOT NULL CHECK(model_index BETWEEN 0 AND 40),
                class_id INTEGER NOT NULL,
                confidence REAL NOT NULL CHECK(confidence BETWEEN 0 AND 1),
                geometry_json TEXT NOT NULL,
                measurement_json TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                review_status TEXT NOT NULL CHECK(review_status IN ('pending','approved','rejected','needs_review','confirmed','unclassified')),
                created_at TEXT NOT NULL
            )""")
            for row in rows:
                legacy_review = _load(row["severity_json"], {})
                notes = legacy_review.get("notes", "") if isinstance(legacy_review, dict) else ""
                conn.execute(
                    "INSERT INTO detections_v3(id,run_id,asset_id,model_index,class_id,confidence,geometry_json,measurement_json,notes,review_status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (row["id"], row["run_id"], row["asset_id"], row["model_index"], row["class_id"],
                     row["confidence"], row["geometry_json"], row["measurement_json"], str(notes or ""),
                     row["review_status"], row["created_at"]),
                )
            conn.execute("DROP TABLE detections")
            conn.execute("ALTER TABLE detections_v3 RENAME TO detections")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_detections_run ON detections(run_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_detections_review ON detections(review_status)")

            # Existing review audit events remain, but obsolete severity keys are removed.
            for event in conn.execute("SELECT id,old_value_json,new_value_json FROM review_events").fetchall():
                cleaned = []
                for raw in (event["old_value_json"], event["new_value_json"]):
                    value = _load(raw, None)
                    if isinstance(value, dict):
                        value = {key: item for key, item in value.items() if "severity" not in key.casefold()}
                    cleaned.append(_json(value) if value is not None else None)
                conn.execute("UPDATE review_events SET old_value_json=?,new_value_json=? WHERE id=?",
                             (cleaned[0], cleaned[1], event["id"]))
            if migration_record is not None:
                conn.execute("INSERT INTO schema_migrations(id,applied_at,checksum) VALUES(?,?,?)", (migration_record[0], _now(), migration_record[1]))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.execute("PRAGMA foreign_keys=ON")

    @staticmethod
    def _apply_v2(conn: sqlite3.Connection, migration_record: tuple[int, str] | None = None) -> None:
        """Rebuild only constrained tables; preserve all existing row values."""
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN IMMEDIATE")
        try:
            # Projects: retain old profile strings for historical records, while
            # allowing new 41-class profile identifiers going forward.
            conn.execute("CREATE TABLE projects_v2 (id TEXT PRIMARY KEY, name TEXT NOT NULL, profile TEXT NOT NULL, settings_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
            conn.execute("INSERT INTO projects_v2 SELECT id,name,profile,settings_json,created_at,updated_at FROM projects")
            conn.execute("DROP TABLE projects")
            conn.execute("ALTER TABLE projects_v2 RENAME TO projects")

            # Run modes include the three existing inference workflows plus training.
            # Rebuild the table while preserving all historical run identifiers and data.
            conn.execute("CREATE TABLE runs_v2 (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, mode TEXT NOT NULL CHECK(mode IN ('ortho_only','hybrid_ortho_frames','images_only_batch','training')), model_id TEXT, status TEXT NOT NULL CHECK(status IN ('queued','running','completed','failed','cancelled','interrupted')), config_json TEXT NOT NULL, output_path TEXT, error_json TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
            conn.execute("INSERT INTO runs_v2 SELECT id,project_id,mode,model_id,status,config_json,output_path,error_json,created_at,updated_at FROM runs")
            conn.execute("DROP TABLE runs")
            conn.execute("ALTER TABLE runs_v2 RENAME TO runs")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_project_created ON runs(project_id,created_at)")

            # Assets: SHA-256 is optional for raw frames where hashing every
            # source file would impose unnecessary IO. The path remains recorded.
            conn.execute("CREATE TABLE assets_v2 (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, path TEXT NOT NULL, sha256 TEXT, kind TEXT NOT NULL, metadata_json TEXT NOT NULL, calibration_state TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(project_id,sha256))")
            conn.execute("INSERT INTO assets_v2 SELECT id,project_id,path,sha256,kind,metadata_json,calibration_state,created_at FROM assets")
            conn.execute("DROP TABLE assets")
            conn.execute("ALTER TABLE assets_v2 RENAME TO assets")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_assets_project ON assets(project_id)")

            # Detections: the prior 0..3 limit is replaced by the canonical
            # 0..40 model-index range. Review values cover current UI terms and
            # legacy values so existing records remain valid.
            conn.execute("CREATE TABLE detections_v2 (id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE, asset_id TEXT REFERENCES assets(id) ON DELETE SET NULL, model_index INTEGER NOT NULL CHECK(model_index BETWEEN 0 AND 40), class_id INTEGER NOT NULL, confidence REAL NOT NULL CHECK(confidence BETWEEN 0 AND 1), geometry_json TEXT NOT NULL, measurement_json TEXT NOT NULL, severity_json TEXT NOT NULL, review_status TEXT NOT NULL CHECK(review_status IN ('pending','approved','rejected','needs_review','confirmed','unclassified')), created_at TEXT NOT NULL)")
            conn.execute("INSERT INTO detections_v2 SELECT id,run_id,asset_id,model_index,class_id,confidence,geometry_json,measurement_json,severity_json,review_status,created_at FROM detections")
            conn.execute("DROP TABLE detections")
            conn.execute("ALTER TABLE detections_v2 RENAME TO detections")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_detections_run ON detections(run_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_detections_review ON detections(review_status)")

            # Dataset and model registries store metadata and file references;
            # large rasters, images and checkpoints remain on disk.
            conn.execute("""CREATE TABLE datasets (
                id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                name TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT, taxonomy_profile TEXT NOT NULL,
                summary_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            )""")
            conn.execute("CREATE INDEX idx_datasets_project ON datasets(project_id,created_at)")
            conn.execute("""CREATE TABLE model_versions (
                id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                dataset_id TEXT REFERENCES datasets(id) ON DELETE SET NULL, name TEXT NOT NULL,
                variant TEXT, framework TEXT NOT NULL, weights_path TEXT NOT NULL, sha256 TEXT,
                taxonomy_profile TEXT NOT NULL, class_map_sha256 TEXT, metadata_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )""")
            conn.execute("CREATE INDEX idx_model_versions_project ON model_versions(project_id,created_at)")
            conn.execute("""CREATE TABLE jobs (
                id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                run_id TEXT REFERENCES runs(id) ON DELETE SET NULL, kind TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('queued','running','completed','failed','cancelled','interrupted')),
                phase TEXT NOT NULL, message TEXT NOT NULL, progress_json TEXT NOT NULL,
                request_json TEXT NOT NULL, result_json TEXT, error_json TEXT,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL, started_at TEXT, ended_at TEXT
            )""")
            conn.execute("CREATE INDEX idx_jobs_project_updated ON jobs(project_id,updated_at)")
            conn.execute("CREATE INDEX idx_jobs_status ON jobs(status)")
            conn.execute("""CREATE TABLE run_assets (
                run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
                role TEXT NOT NULL DEFAULT 'input', metadata_json TEXT NOT NULL,
                PRIMARY KEY(run_id,asset_id,role)
            )""")
            conn.execute("""CREATE TABLE exports (
                id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                run_id TEXT REFERENCES runs(id) ON DELETE SET NULL,
                job_id TEXT REFERENCES jobs(id) ON DELETE SET NULL,
                export_type TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT,
                metadata_json TEXT NOT NULL, created_at TEXT NOT NULL
            )""")
            conn.execute("CREATE INDEX idx_exports_project ON exports(project_id,created_at)")
            if migration_record is not None:
                conn.execute("INSERT INTO schema_migrations(id,applied_at,checksum) VALUES(?,?,?)", (migration_record[0], _now(), migration_record[1]))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.execute("PRAGMA foreign_keys=ON")

    @staticmethod
    def _apply_v4(conn: sqlite3.Connection, migration_record: tuple[int, str] | None = None) -> None:
        """Add persistent reviewer-created missed-issue annotations and history."""
        with conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS review_annotations (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
                dataset_id TEXT REFERENCES datasets(id) ON DELETE SET NULL,
                client_annotation_id TEXT NOT NULL,
                model_index INTEGER NOT NULL CHECK(model_index BETWEEN 0 AND 40),
                class_id INTEGER NOT NULL,
                source_polygon_json TEXT NOT NULL,
                coordinate_space TEXT NOT NULL,
                source_width INTEGER NOT NULL CHECK(source_width > 0),
                source_height INTEGER NOT NULL CHECK(source_height > 0),
                sample_image_path TEXT NOT NULL,
                sample_label_path TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                review_status TEXT NOT NULL CHECK(review_status IN ('confirmed','rejected','needs_review','unclassified')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(job_id,asset_id,client_annotation_id)
            )""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_review_annotations_project ON review_annotations(project_id,created_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_review_annotations_dataset ON review_annotations(dataset_id,created_at)")
            conn.execute("""CREATE TABLE IF NOT EXISTS review_annotation_events (
                id TEXT PRIMARY KEY,
                annotation_id TEXT NOT NULL REFERENCES review_annotations(id) ON DELETE CASCADE,
                action TEXT NOT NULL,
                old_value_json TEXT,
                new_value_json TEXT,
                created_at TEXT NOT NULL
            )""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_review_annotation_events_annotation ON review_annotation_events(annotation_id,created_at)")
            if migration_record is not None:
                conn.execute("INSERT INTO schema_migrations(id,applied_at,checksum) VALUES(?,?,?)", (migration_record[0], _now(), migration_record[1]))

    @staticmethod
    def _apply_v5(conn: sqlite3.Connection, migration_record: tuple[int, str] | None = None) -> None:
        """Add explicit dataset lineage and durable job-event history without rebuilding records."""
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("""CREATE TABLE IF NOT EXISTS run_datasets (
                run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK(role IN ('training','validation','source','reviewed_missed_issues','reviewed_confirmed_positives','negative_samples','model_dataset')),
                metadata_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY(run_id,dataset_id,role)
            )""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_run_datasets_dataset ON run_datasets(dataset_id,created_at)")
            conn.execute("""CREATE TABLE IF NOT EXISTS job_events (
                id TEXT PRIMARY KEY,
                job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                event_type TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('queued','running','completed','failed','cancelled','interrupted')),
                phase TEXT NOT NULL,
                message TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_job_events_job_created ON job_events(job_id,created_at,id)")
            # SQLite rowid preserves transactional insertion order even for equal timestamps.
            conn.execute("CREATE INDEX IF NOT EXISTS idx_job_events_job ON job_events(job_id)")

            # Recover explicit dataset lineage for older training runs from the existing model registry.
            lineage_rows = conn.execute(
                "SELECT r.id AS run_id,m.dataset_id FROM runs r "
                "JOIN model_versions m ON m.id=r.model_id "
                "WHERE r.mode='training' AND m.dataset_id IS NOT NULL"
            ).fetchall()
            for row in lineage_rows:
                conn.execute(
                    "INSERT OR IGNORE INTO run_datasets(run_id,dataset_id,role,metadata_json,created_at) VALUES(?,?,?,?,?)",
                    (row["run_id"], row["dataset_id"], "training", _json({"backfilled_from_model_registry": True}), _now()),
                )

            # Existing jobs receive a baseline snapshot; later transitions/progress are append-only events.
            existing_jobs = conn.execute(
                "SELECT id,status,phase,message,progress_json,created_at FROM jobs"
            ).fetchall()
            for row in existing_jobs:
                if conn.execute("SELECT 1 FROM job_events WHERE job_id=? LIMIT 1", (row["id"],)).fetchone():
                    continue
                conn.execute(
                    "INSERT INTO job_events(id,job_id,event_type,status,phase,message,payload_json,created_at) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (str(uuid.uuid4()), row["id"], "migration_snapshot", row["status"], row["phase"],
                     row["message"], row["progress_json"] or "{}", row["created_at"] or _now()),
                )
            if migration_record is not None:
                conn.execute("INSERT INTO schema_migrations(id,applied_at,checksum) VALUES(?,?,?)", (migration_record[0], _now(), migration_record[1]))
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    @staticmethod
    def _apply_v6(conn: sqlite3.Connection, migration_record: tuple[int, str] | None = None) -> None:
        """Add soft-retirement metadata without deleting detections or review history.

        The migration is idempotent so an installation interrupted after ALTER TABLE
        but before schema_migrations is committed can safely resume on next startup.
        """
        conn.execute("BEGIN IMMEDIATE")
        try:
            columns = {str(row["name"]) for row in conn.execute("PRAGMA table_info(detections)")}
            if "retired_at" not in columns:
                conn.execute("ALTER TABLE detections ADD COLUMN retired_at TEXT")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_detections_run_asset_active "
                "ON detections(run_id,asset_id,retired_at)"
            )
            if migration_record is not None:
                conn.execute("INSERT INTO schema_migrations(id,applied_at,checksum) VALUES(?,?,?)", (migration_record[0], _now(), migration_record[1]))
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    @staticmethod
    def _apply_v7(conn: sqlite3.Connection, migration_record: tuple[int, str] | None = None) -> None:
        """Allow run-input links to be reconciled without deleting lineage history."""
        conn.execute("BEGIN IMMEDIATE")
        try:
            columns = {str(row["name"]) for row in conn.execute("PRAGMA table_info(run_assets)")}
            if "retired_at" not in columns:
                conn.execute("ALTER TABLE run_assets ADD COLUMN retired_at TEXT")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_run_assets_run_active "
                "ON run_assets(run_id,retired_at,asset_id)"
            )
            if migration_record is not None:
                conn.execute("INSERT INTO schema_migrations(id,applied_at,checksum) VALUES(?,?,?)", (migration_record[0], _now(), migration_record[1]))
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    @staticmethod
    def _apply_v8(conn: sqlite3.Connection, migration_record: tuple[int, str] | None = None) -> None:
        """Add reversible soft exclusion without deleting review or detection records."""
        conn.execute("BEGIN IMMEDIATE")
        try:
            columns = {str(row["name"]) for row in conn.execute("PRAGMA table_info(detections)")}
            if "excluded_at" not in columns:
                conn.execute("ALTER TABLE detections ADD COLUMN excluded_at TEXT")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_detections_run_excluded "
                "ON detections(run_id,excluded_at,retired_at)"
            )
            if migration_record is not None:
                conn.execute("INSERT INTO schema_migrations(id,applied_at,checksum) VALUES(?,?,?)", (migration_record[0], _now(), migration_record[1]))
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    @staticmethod
    def _append_job_event(
        conn: sqlite3.Connection, job_id: str, event_type: str, status: str,
        phase: str, message: str, payload: dict[str, Any] | None = None,
        *, created_at: str | None = None,
    ) -> None:
        """Append a compact durable job event within the caller's transaction."""
        event_uid = uuid.uuid4()
        conn.execute(
            "INSERT INTO job_events(id,job_id,event_type,status,phase,message,payload_json,created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (str(event_uid), job_id, str(event_type), str(status), str(phase), str(message),
             _json(payload or {}), created_at or _now()),
        )
        if (event_uid.int & 63) == 0:
            event_count = conn.execute("SELECT COUNT(*) FROM job_events WHERE job_id=?", (job_id,)).fetchone()[0]
            if int(event_count or 0) > 10000:
                conn.execute(
                    "DELETE FROM job_events WHERE job_id=? AND id NOT IN ("
                    "SELECT id FROM job_events WHERE job_id=? ORDER BY rowid DESC LIMIT 9000)",
                    (job_id, job_id),
                )

    @contextmanager
    def transaction(self, *, timeout_ms: int | None = None, max_attempts: int = 3) -> Iterator[sqlite3.Connection]:
        # Prevent a restore from replacing the database while an application write
        # transaction is active, and prevent new writes during the replacement.
        # Reuse an active transaction connection on the same thread so nested
        # store calls cannot self-deadlock on SQLite's write lock.
        """Execute transaction on ``SQLiteStore``."""
        import time
        with self.maintenance_lock:
            existing = getattr(self._tx_local, "conn", None)
            if existing is not None:
                yield existing
                return
            conn = self.connect()
            if timeout_ms is not None and int(timeout_ms) > 0:
                conn.execute(f"PRAGMA busy_timeout={int(timeout_ms)}")
            self._tx_local.conn = conn
            attempts = max(1, int(max_attempts))
            try:
                for attempt in range(attempts):
                    try:
                        conn.execute("BEGIN IMMEDIATE")
                        break
                    except sqlite3.OperationalError as exc:
                        err_low = str(exc).lower()
                        if ("locked" not in err_low and "busy" not in err_low) or attempt == attempts - 1:
                            raise
                        time.sleep(0.15 * (2 ** attempt))
                yield conn
                conn.commit()
            except Exception:
                if conn.in_transaction:
                    conn.rollback()
                raise
            finally:
                if timeout_ms is not None and int(timeout_ms) > 0:
                    try:
                        conn.execute(f"PRAGMA busy_timeout={self.busy_timeout_ms}")
                    except sqlite3.Error:
                        logging.getLogger(__name__).debug("Failed to reset pooled busy_timeout")
                self._tx_local.conn = None
                conn.close()

    def create_project(self, name: str, settings: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute create project on ``SQLiteStore``."""
        clean_name = str(name).strip()
        if not clean_name or len(clean_name) > 160:
            raise ValueError("Project name must contain 1..160 non-whitespace characters")
        now = _now()
        project = {"id": str(uuid.uuid4()), "name": clean_name, "profile": CURRENT_TAXONOMY_PROFILE,
                   "settings": settings or {}, "created_at": now, "updated_at": now}
        with self.transaction() as conn:
            conn.execute("INSERT INTO projects(id,name,profile,settings_json,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                         (project["id"], project["name"], project["profile"], _json(project["settings"]), now, now))
        return project

    def ensure_default_project(self) -> dict[str, Any]:
        """Return a stable local workspace project for workflows started without a selected project."""
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id=?", (DEFAULT_PROJECT_ID,)).fetchone()
            if row is None:
                now = _now()
                settings = {"system_default": True, "purpose": "automatic local inference workspace"}
                conn.execute("INSERT INTO projects(id,name,profile,settings_json,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                             (DEFAULT_PROJECT_ID, "Local Workspace", CURRENT_TAXONOMY_PROFILE, _json(settings), now, now))
                return {"id": DEFAULT_PROJECT_ID, "name": "Local Workspace", "profile": CURRENT_TAXONOMY_PROFILE,
                        "settings": settings, "created_at": now, "updated_at": now}
            return {"id": row["id"], "name": row["name"], "profile": row["profile"],
                    "settings": _load(row["settings_json"], {}), "created_at": row["created_at"], "updated_at": row["updated_at"]}

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        """Return one project record by ID (or ``None`` if absent)."""
        pid = str(project_id or "").strip()
        if not pid:
            return None
        with closing(self.connect()) as conn, conn:
            row = conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "name": row["name"],
            "profile": row["profile"],
            "settings": _load(row["settings_json"], {}),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def get_detection_project_id(self, detection_id: str) -> str | None:
        """Resolve the owning ``project_id`` for a detection ID via ``runs`` (or ``None``)."""
        did = str(detection_id or "").strip()
        if not did:
            return None
        with closing(self.connect()) as conn, conn:
            row = conn.execute(
                "SELECT r.project_id FROM detections d JOIN runs r ON r.id = d.run_id WHERE d.id = ? LIMIT 1",
                (did,),
            ).fetchone()
        return str(row["project_id"]) if row is not None and row["project_id"] else None

    def list_projects(self) -> list[dict[str, Any]]:
        """List all projects ordered newest-first."""
        with closing(self.connect()) as conn, conn:
            rows = conn.execute("SELECT * FROM projects ORDER BY created_at DESC").fetchall()
        return [{"id": r["id"], "name": r["name"], "profile": r["profile"],
                 "settings": _load(r["settings_json"], {}), "created_at": r["created_at"],
                 "updated_at": r["updated_at"]} for r in rows]

    def create_run(self, project_id: str, mode: str, config: dict[str, Any], model_id: str | None = None) -> str:
        """Execute create run on ``SQLiteStore``."""
        allowed = {"ortho_only", "hybrid_ortho_frames", "images_only_batch", "training"}
        if mode not in allowed:
            raise ValueError(f"Unsupported run mode: {mode}")
        run_id = str(uuid.uuid4())
        now = _now()
        with self.transaction() as conn:
            exists = conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone()
            if not exists:
                raise StoreError(f"Unknown project: {project_id}")
            conn.execute("INSERT INTO runs(id,project_id,mode,model_id,status,config_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                         (run_id, project_id, mode, model_id, "queued", _json(config), now, now))
        return run_id

    @staticmethod
    def _file_sha256(path: str | Path, chunk_size: int = 1024 * 1024) -> str | None:
        candidate = Path(path)
        if not candidate.is_file():
            return None
        digest = hashlib.sha256()
        with candidate.open("rb") as stream:
            while chunk := stream.read(chunk_size):
                digest.update(chunk)
        return digest.hexdigest()

    def register_dataset(self, project_id: str, name: str, path: str | Path, *,
                         taxonomy_profile: str = CURRENT_TAXONOMY_PROFILE,
                         sha256: str | None = None, summary: dict[str, Any] | None = None, connection: sqlite3.Connection | None = None) -> str:
        """Register dataset metadata and a path; dataset files remain outside SQLite."""
        clean_name = str(name).strip() or Path(path).name or "Dataset"
        resolved = str(Path(path).expanduser().resolve())
        if not Path(resolved).exists():
            raise StoreError(f"Dataset path does not exist: {resolved}")
        digest = str(sha256 or "").strip() or (self._file_sha256(resolved) if Path(resolved).is_file() else None)
        now = _now()
        with (nullcontext(connection) if connection is not None else self.transaction()) as conn:
            if conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone() is None:
                raise StoreError(f"Unknown project: {project_id}")
            row = conn.execute("SELECT id FROM datasets WHERE project_id=? AND path=? ORDER BY created_at DESC LIMIT 1",
                               (project_id, resolved)).fetchone()
            if row:
                conn.execute("UPDATE datasets SET name=?,sha256=?,taxonomy_profile=?,summary_json=?,updated_at=? WHERE id=?",
                             (clean_name, digest, taxonomy_profile, _json(summary or {}), now, row["id"]))
                return str(row["id"])
            dataset_id = str(uuid.uuid4())
            conn.execute("INSERT INTO datasets(id,project_id,name,path,sha256,taxonomy_profile,summary_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                         (dataset_id, project_id, clean_name, resolved, digest, taxonomy_profile,
                          _json(summary or {}), now, now))
            return dataset_id

    def link_run_dataset(self, run_id: str, dataset_id: str, *, role: str = "training",
                         metadata: dict[str, Any] | None = None, connection: sqlite3.Connection | None = None) -> None:
        """Attach a dataset to a run with a validated, queryable lineage role."""
        allowed_roles = {"training", "validation", "source", "reviewed_missed_issues",
                         "reviewed_confirmed_positives", "negative_samples", "model_dataset"}
        if role not in allowed_roles:
            raise ValueError(f"Unsupported run/dataset lineage role: {role}")
        now = _now()
        with (nullcontext(connection) if connection is not None else self.transaction()) as conn:
            run = conn.execute("SELECT project_id FROM runs WHERE id=?", (run_id,)).fetchone()
            dataset = conn.execute("SELECT project_id FROM datasets WHERE id=?", (dataset_id,)).fetchone()
            if run is None:
                raise StoreError(f"Unknown run: {run_id}")
            if dataset is None:
                raise StoreError(f"Unknown dataset: {dataset_id}")
            if run["project_id"] != dataset["project_id"]:
                raise StoreError("A run can only link datasets belonging to the same project")
            conn.execute(
                "INSERT INTO run_datasets(run_id,dataset_id,role,metadata_json,created_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(run_id,dataset_id,role) DO UPDATE SET metadata_json=excluded.metadata_json",
                (run_id, dataset_id, role, _json(metadata or {}), now),
            )

    def register_model_version(self, project_id: str, name: str, weights_path: str | Path, *,
                               framework: str, variant: str | None = None, dataset_id: str | None = None,
                               taxonomy_profile: str = CURRENT_TAXONOMY_PROFILE,
                               class_map_sha256: str | None = None, sha256: str | None = None,
                               metadata: dict[str, Any] | None = None,
                               taxonomy_path: str | Path | None = None, connection: sqlite3.Connection | None = None) -> str:
        """Register a model artifact using its verified file hash and stable lineage metadata."""
        resolved_path = Path(weights_path).expanduser().resolve(strict=True)
        if not resolved_path.is_file():
            raise StoreError(f"Model artifact does not exist: {resolved_path}")
        clean_name = str(name).strip()
        clean_framework = str(framework).strip()
        if not clean_name or not clean_framework:
            raise ValueError("Model name and framework are required")
        supplied_digest = str(sha256 or "").strip().lower() or None
        computed_digest = supplied_digest if (supplied_digest and connection is not None) else self._file_sha256(resolved_path)
        if supplied_digest and computed_digest and supplied_digest != computed_digest:
            raise StoreError("Model checkpoint checksum does not match the file on disk")
        digest = computed_digest or supplied_digest
        # Recognize the archived thermal taxonomy by its exact checksum.
        from .config import load_legacy_v1_class_map
        if class_map_sha256 and taxonomy_path is None:
            legacy_map = load_legacy_v1_class_map()
            if class_map_sha256 == legacy_map.hash:
                taxonomy_profile = legacy_map.profile
        new_metadata = dict(metadata or {})
        # Only validated taxonomy snapshots may enter the reserved metadata field.
        if "model_taxonomy" in new_metadata:
            raise StoreError("Use taxonomy_path to register a validated model taxonomy")
        if taxonomy_path is not None:
            from .config import load_model_class_map
            class_map = load_model_class_map(taxonomy_path)
            if taxonomy_profile != class_map.profile:
                raise StoreError("Model taxonomy profile does not match the supplied taxonomy")
            if class_map_sha256 and class_map_sha256 != class_map.hash:
                raise StoreError("Model taxonomy checksum does not match the supplied taxonomy")
            class_map_sha256 = class_map.hash
            new_metadata["model_taxonomy"] = {
                "profile": class_map.profile,
                "schema_version": class_map.schema_version,
                "hash": class_map.hash,
                "classes": [dict(class_map.model_by_index[i]) for i in range(len(class_map.model_by_index))],
            }
        now = _now()
        with (nullcontext(connection) if connection is not None else self.transaction()) as conn:
            if conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone() is None:
                raise StoreError(f"Unknown project: {project_id}")
            if dataset_id and conn.execute(
                "SELECT 1 FROM datasets WHERE id=? AND project_id=?", (dataset_id, project_id)
            ).fetchone() is None:
                raise StoreError(f"Dataset {dataset_id} does not belong to project {project_id}")
            existing = conn.execute(
                "SELECT * FROM model_versions WHERE project_id=? AND weights_path=? "
                "AND COALESCE(sha256,'')=COALESCE(?,'') ORDER BY created_at DESC LIMIT 1",
                (project_id, str(resolved_path), digest),
            ).fetchone()
            if existing:
                if taxonomy_profile == "unverified" and not class_map_sha256:
                    taxonomy_profile = existing["taxonomy_profile"]
                    class_map_sha256 = existing["class_map_sha256"]
                promote_taxonomy = (
                    existing["taxonomy_profile"] == "unverified"
                    and not existing["class_map_sha256"]
                    and taxonomy_profile != "unverified"
                    and bool(class_map_sha256)
                )
                if existing["taxonomy_profile"] != taxonomy_profile and not promote_taxonomy:
                    raise StoreError("The same model artifact is already registered with a different taxonomy profile")
                existing_class_hash = existing["class_map_sha256"]
                if existing_class_hash and class_map_sha256 and existing_class_hash != class_map_sha256:
                    raise StoreError("The same model artifact is already registered with a different class-map hash")
                _onnx_frameworks = {"onnx-export", "onnxruntime-yolo26-obb"}
                existing_fw = str(existing["framework"] or "").strip()
                same_onnx_family = existing_fw in _onnx_frameworks and clean_framework in _onnx_frameworks
                if existing_fw != clean_framework and not same_onnx_family:
                    raise StoreError("The same model artifact cannot be registered under a different framework")
                effective_framework = (
                    "onnxruntime-yolo26-obb"
                    if same_onnx_family and "onnxruntime-yolo26-obb" in (existing_fw, clean_framework)
                    else clean_framework
                )
                stored_metadata = _load(existing["metadata_json"], {})
                stored_metadata = stored_metadata if isinstance(stored_metadata, dict) else {}
                merged = {**stored_metadata, **new_metadata}
                for plural, singular in (("training_run_ids", "training_run_id"),
                                         ("training_job_ids", "training_job_id"),
                                         ("dataset_ids", "dataset_id")):
                    history = list(stored_metadata.get(plural) or [])
                    for candidate in (stored_metadata.get(singular), new_metadata.get(singular),
                                      stored_metadata.get(plural), new_metadata.get(plural)):
                        values = candidate if isinstance(candidate, list) else [candidate]
                        for value in values:
                            if value is not None and str(value) not in {str(item) for item in history}:
                                history.append(str(value))
                    if history:
                        merged[plural] = history
                conn.execute(
                    "UPDATE model_versions SET framework=?,metadata_json=?,dataset_id=COALESCE(dataset_id,?),"
                    "class_map_sha256=COALESCE(class_map_sha256,?),taxonomy_profile=? WHERE id=?",
                    (effective_framework, _json(merged), dataset_id, class_map_sha256, taxonomy_profile, existing["id"]),
                )
                return str(existing["id"])
            model_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO model_versions(id,project_id,dataset_id,name,variant,framework,weights_path,sha256,"
                "taxonomy_profile,class_map_sha256,metadata_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (model_id, project_id, dataset_id, clean_name, variant, clean_framework, str(resolved_path),
                 digest, taxonomy_profile, class_map_sha256, _json(new_metadata), now),
            )
            return model_id

    def link_run_model(self, run_id: str, model_id: str, *, output_path: str | Path | None = None, connection: sqlite3.Connection | None = None) -> None:
        """Execute link run model on ``SQLiteStore``."""
        with (nullcontext(connection) if connection is not None else self.transaction()) as conn:
            run = conn.execute("SELECT project_id FROM runs WHERE id=?", (run_id,)).fetchone()
            model = conn.execute("SELECT project_id FROM model_versions WHERE id=?", (model_id,)).fetchone()
            if run is None:
                raise StoreError(f"Unknown run: {run_id}")
            if model is None:
                raise StoreError(f"Unknown model version: {model_id}")
            if run["project_id"] != model["project_id"]:
                raise StoreError("A run can only link model versions belonging to the same project")
            fields = ["model_id=?", "updated_at=?"]
            values: list[Any] = [model_id, _now()]
            if output_path is not None:
                fields.append("output_path=?")
                values.append(str(Path(output_path).expanduser().resolve()))
            _ALLOWED_RUN_MODEL_ASSIGNMENTS: frozenset[str] = frozenset({"model_id=?", "updated_at=?", "output_path=?"})
            if not set(fields).issubset(_ALLOWED_RUN_MODEL_ASSIGNMENTS):
                raise StoreError("Disallowed column assignment in update_run_model")
            values.append(run_id)
            conn.execute(f"UPDATE runs SET {','.join(fields)} WHERE id=?", values)

    def list_copilot_detection_input_references(self) -> list[str]:
        """Return only run/asset path strings referencing ``ai_detection_inputs`` without decoding full tables."""
        needle = "%ai_detection_inputs%"
        refs: list[str] = []
        with closing(self.connect()) as conn, conn:
            for row in conn.execute("SELECT path FROM assets WHERE path LIKE ?", (needle,)).fetchall():
                if row["path"]:
                    refs.append(str(row["path"]))
            for row in conn.execute("SELECT config_json FROM runs WHERE config_json LIKE ?", (needle,)).fetchall():
                cfg = _load(row["config_json"], {})
                if isinstance(cfg, dict):
                    for key in ("asset_path", "raw_folder_path"):
                        if cfg.get(key):
                            refs.append(str(cfg[key]))
        return refs

    def prune_inference_jobs(
        self,
        project_id: str,
        *,
        older_than_hours: float | None = 12.0,
        clear_all: bool = False,
        keep_job_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        """Remove finished inference jobs while protecting active jobs and reviewer missed-issue annotations."""
        protected = {str(x).strip() for x in (keep_job_ids or set()) if str(x).strip()}
        cutoff_ts: float | None = None
        if not clear_all:
            hours = 12.0 if older_than_hours is None else float(older_than_hours)
            if hours < 0:
                raise ValueError("older_than_hours must be non-negative.")
            cutoff_ts = (datetime.now(timezone.utc) - timedelta(hours=hours)).timestamp()

        def _parse_job_ts(raw_ts: Any) -> float | None:
            txt_ts = str(raw_ts or "").strip()
            if not txt_ts:
                return None
            if txt_ts.endswith("Z"):
                txt_ts = txt_ts[:-1] + "+00:00"
            try:
                dt = datetime.fromisoformat(txt_ts)
            except ValueError:
                return None
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()

        with self.transaction() as conn:
            if conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone() is None:
                raise StoreError(f"Unknown project: {project_id}")
            annot_rows = conn.execute(
                "SELECT DISTINCT job_id FROM review_annotations WHERE project_id=?",
                (project_id,),
            ).fetchall()
            protected_annotations = {str(r[0]) for r in annot_rows if r[0]}
            rows = conn.execute(
                "SELECT id, run_id, status, COALESCE(ended_at, updated_at, created_at) AS ts "
                "FROM jobs WHERE project_id=? AND kind IN ('inference','detection','detect')",
                (project_id,),
            ).fetchall()
            removed_ids: list[str] = []
            candidate_run_ids: set[str] = set()
            skipped_active = 0
            skipped_protected = 0
            retained = 0
            for row in rows:
                jid = str(row["id"])
                st = str(row["status"] or "").lower()
                if st in {"queued", "running", "cancelling"}:
                    skipped_active += 1
                    retained += 1
                    continue
                if jid in protected or jid in protected_annotations:
                    skipped_protected += 1
                    retained += 1
                    continue
                if cutoff_ts is not None:
                    parsed_ts = _parse_job_ts(row["ts"])
                    if parsed_ts is None or parsed_ts >= cutoff_ts:
                        retained += 1
                        continue
                removed_ids.append(jid)
                if row["run_id"]:
                    candidate_run_ids.add(str(row["run_id"]))

            for b_start in range(0, len(removed_ids), 200):
                chunk_ids = removed_ids[b_start:b_start + 200]
                ph = ",".join("?" for _ in chunk_ids)
                conn.execute(f"DELETE FROM jobs WHERE id IN ({ph})", chunk_ids)
            removed_runs = 0
            cand_run_list = sorted(candidate_run_ids)
            for b_start in range(0, len(cand_run_list), 200):
                chunk_rids = cand_run_list[b_start:b_start + 200]
                ph_r = ",".join("?" for _ in chunk_rids)
                cur = conn.execute(
                    f"DELETE FROM runs WHERE id IN ({ph_r}) AND mode!='training' "
                    "AND status NOT IN ('queued','running') "
                    "AND NOT EXISTS (SELECT 1 FROM jobs WHERE jobs.run_id = runs.id) "
                    "AND NOT EXISTS (SELECT 1 FROM review_annotations WHERE review_annotations.run_id = runs.id)",
                    chunk_rids,
                )
                removed_runs += int(cur.rowcount or 0)

        return {
            "removed_job_ids": removed_ids,
            "removed_count": len(removed_ids),
            "removed_runs": removed_runs,
            "retained_count": retained,
            "skipped_active": skipped_active,
            "skipped_protected": skipped_protected,
        }

    def list_completed_batch_jobs_by_asset(self, project_id: str) -> dict[str, list[dict[str, Any]]]:
        """Return completed inference jobs indexed by normalized asset_path (newest first) for skip-if-done checks."""
        by_asset: dict[str, list[dict[str, Any]]] = {}
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT j.id AS job_id, j.run_id AS run_id, j.request_json AS req_json, "
                "j.result_json AS res_json, r.config_json AS cfg_json "
                "FROM jobs AS j LEFT JOIN runs AS r ON r.id = j.run_id "
                "WHERE j.project_id=? AND j.kind IN ('inference','detection','detect') "
                "AND lower(COALESCE(j.status, ''))='completed' "
                "ORDER BY COALESCE(j.updated_at, j.created_at) DESC",
                (str(project_id),),
            ).fetchall()
        for row in rows:
            jid = str(row["job_id"] or "").strip()
            rid = str(row["run_id"] or "").strip()
            if not jid or not rid:
                continue
            req_doc = _load(row["req_json"], {})
            cfg_doc = _load(row["cfg_json"], {})
            res_doc = _load(row["res_json"], {})
            if not isinstance(req_doc, dict):
                req_doc = {}
            if not isinstance(cfg_doc, dict):
                cfg_doc = {}
            if not isinstance(res_doc, dict):
                res_doc = {}
            doc = req_doc if req_doc else cfg_doc
            cand_ap = str(doc.get("asset_path") or cfg_doc.get("asset_path") or "").strip()
            if not cand_ap:
                assets_res = res_doc.get("assets")
                if isinstance(assets_res, list) and assets_res and isinstance(assets_res[0], dict):
                    cand_ap = str(assets_res[0].get("asset_path") or assets_res[0].get("path") or "").strip()
            if not cand_ap:
                continue
            norm_ap = str(Path(cand_ap).expanduser().resolve(strict=False)).replace("\\", "/").casefold()
            cmp_sum = res_doc.get("batch_geojson_compare_summary")
            if not isinstance(cmp_sum, dict):
                cmp_sum = {}
            bgc = doc.get("batch_geojson_compare")
            if not isinstance(bgc, dict):
                bgc = cfg_doc.get("batch_geojson_compare") if isinstance(cfg_doc.get("batch_geojson_compare"), dict) else {}
            img_zip = res_doc.get("image_detection_zip")
            storage_name = str(img_zip.get("storage_name") or "").strip() if isinstance(img_zip, dict) else ""
            iss_sha = str(
                cmp_sum.get("issues_sha256")
                or doc.get("issues_sha256")
                or bgc.get("issues_sha256")
                or cfg_doc.get("issues_sha256")
                or ""
            ).strip().lower()
            has_geo = bool(
                cmp_sum.get("geojson_path")
                or bgc.get("geojson_path")
                or doc.get("batch_reference_geojson")
                or iss_sha
            )
            by_asset.setdefault(norm_ap, []).append({
                "job_id": jid,
                "run_id": rid,
                "batch_reuse_key": doc.get("batch_reuse_key") or cfg_doc.get("batch_reuse_key"),
                "issues_sha256": iss_sha,
                "has_geojson": has_geo,
                "storage_name": storage_name,
                "weights_path": str(doc.get("weights_path") or cfg_doc.get("weights_path") or "").strip(),
            })
        return by_asset

    def supersede_prior_batch_runs_for_asset(
        self,
        project_id: str,
        asset_path: str | Path,
        *,
        keep_run_id: str,
        keep_job_id: str,
        exports_dir: Path | None = None,
        keep_export_path: Path | None = None,
        issues_sha256: str | None = None,
    ) -> dict[str, Any]:
        """Remove finished prior batch runs, jobs, detections, and stale export rows for the same orthomosaic."""
        # HR-60-RERUN-REPLACE: Ensure re-running batch detection on an orthomosaic replaces prior batch outputs cleanly.
        norm_target = str(Path(str(asset_path)).expanduser().resolve(strict=False)).replace("\\", "/").casefold()
        keep_exp_resolved = keep_export_path.resolve(strict=False) if keep_export_path is not None else None
        exp_root_resolved = exports_dir.resolve(strict=False) if exports_dir is not None else None

        stale_export_paths: list[Path] = []
        removed_job_ids: list[str] = []
        removed_run_ids: list[str] = []
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT j.id AS job_id, j.run_id AS run_id, j.status AS status, j.request_json AS req_json, "
                "r.config_json AS cfg_json "
                "FROM jobs AS j LEFT JOIN runs AS r ON r.id = j.run_id "
                "WHERE j.project_id=? AND j.kind IN ('inference','detection','detect')",
                (str(project_id),),
            ).fetchall()
            for row in rows:
                jid = str(row["job_id"] or "")
                rid = str(row["run_id"] or "")
                st = str(row["status"] or "").lower()
                if not jid or jid == str(keep_job_id) or rid == str(keep_run_id):
                    continue
                if st in {"queued", "running", "cancelling"}:
                    continue
                req_doc = _load(row["req_json"], {})
                cfg_doc = _load(row["cfg_json"], {})
                doc = req_doc if isinstance(req_doc, dict) and req_doc else (cfg_doc if isinstance(cfg_doc, dict) else {})
                is_batch = bool(
                    doc.get("batch_id")
                    or ("batch_reference_geojson" in doc)
                    or ("batch_geojson_compare" in doc)
                )
                if not is_batch:
                    continue
                cand_ap = str(doc.get("asset_path") or "").strip()
                if not cand_ap:
                    continue
                cand_norm = str(Path(cand_ap).expanduser().resolve(strict=False)).replace("\\", "/").casefold()
                if cand_norm != norm_target:
                    continue
                want_iss = str(issues_sha256 or "").strip().lower()
                cand_iss = str(
                    doc.get("issues_sha256")
                    or (doc.get("batch_geojson_compare") or {}).get("issues_sha256")
                    or ""
                ).strip().lower()
                if want_iss and cand_iss and cand_iss != want_iss:
                    continue
                removed_job_ids.append(jid)
                if rid:
                    removed_run_ids.append(rid)

            if removed_job_ids:
                for b_start in range(0, len(removed_job_ids), 200):
                    chunk = removed_job_ids[b_start:b_start + 200]
                    ph = ",".join("?" for _ in chunk)
                    exp_rows = conn.execute(f"SELECT path FROM exports WHERE job_id IN ({ph})", chunk).fetchall()
                    for er in exp_rows:
                        if er["path"]:
                            stale_export_paths.append(Path(str(er["path"])))
                    conn.execute(f"DELETE FROM exports WHERE job_id IN ({ph})", chunk)
                    conn.execute(f"DELETE FROM review_annotations WHERE job_id IN ({ph})", chunk)
                    conn.execute(f"DELETE FROM jobs WHERE id IN ({ph})", chunk)
            if removed_run_ids:
                uniq_rids = sorted(set(removed_run_ids))
                for b_start in range(0, len(uniq_rids), 200):
                    chunk_r = uniq_rids[b_start:b_start + 200]
                    ph_r = ",".join("?" for _ in chunk_r)
                    exp_rows_r = conn.execute(f"SELECT path FROM exports WHERE run_id IN ({ph_r})", chunk_r).fetchall()
                    for er in exp_rows_r:
                        if er["path"]:
                            stale_export_paths.append(Path(str(er["path"])))
                    conn.execute(f"DELETE FROM exports WHERE run_id IN ({ph_r})", chunk_r)
                    conn.execute(f"DELETE FROM review_annotations WHERE run_id IN ({ph_r})", chunk_r)
                    conn.execute(
                        f"DELETE FROM runs WHERE id IN ({ph_r}) AND status NOT IN ('queued','running') "
                        "AND NOT EXISTS (SELECT 1 FROM jobs WHERE jobs.run_id = runs.id)",
                        chunk_r,
                    )

        unlinked_files = 0
        for sp in stale_export_paths:
            try:
                sp_res = sp.resolve(strict=False)
                if keep_exp_resolved is not None and sp_res == keep_exp_resolved:
                    continue
                if exp_root_resolved is not None and exp_root_resolved not in sp_res.parents:
                    continue
                if sp_res.is_file() and not sp_res.is_symlink():
                    sp_res.unlink(missing_ok=True)
                    unlinked_files += 1
            except OSError:
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/store.py:1788", exc_info=True)
                continue
        return {
            "superseded_jobs": len(removed_job_ids),
            "superseded_runs": len(set(removed_run_ids)),
            "unlinked_exports": unlinked_files,
        }

    def clear_queued_inference_jobs(self, project_id: str | None = None) -> dict[str, Any]:
        """Atomically cancel all unclaimed queued inference jobs (optionally scoped to one project)."""
        # HR-62-BATCH-QUEUE-CLEAR: Drain pending queued inference jobs cleanly before worker dispatch.
        with closing(self.connect()) as conn:
            if project_id and str(project_id).strip():
                rows = conn.execute(
                    "SELECT id FROM jobs WHERE project_id=? AND kind='inference' AND status='queued' AND phase='queued' "
                    "ORDER BY created_at, rowid",
                    (str(project_id).strip(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id FROM jobs WHERE kind='inference' AND status='queued' AND phase='queued' "
                    "ORDER BY created_at, rowid"
                ).fetchall()
        cancelled_ids: list[str] = []
        for r in rows:
            jid = str(r["id"] or "")
            if jid and self.cancel_queued_job(jid):
                cancelled_ids.append(jid)
        return {
            "cancelled_job_ids": cancelled_ids,
            "cancelled_count": len(cancelled_ids),
        }

    def cancel_queued_job(self, job_id: str) -> bool:
        """Atomically cancel any unclaimed queued job (training, inference, or dataset) and release its run slot."""
        now = _now()
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT id, run_id, kind, status, phase, progress_json FROM jobs "
                "WHERE id=? AND kind IN ('training','inference','dataset') AND status='queued' AND phase='queued'",
                (str(job_id),),
            ).fetchone()
            if row is None:
                return False
            prog = _load(row["progress_json"], {})
            if isinstance(prog, dict) and (prog.get("dispatch_owner") or prog.get("worker_pid")):
                return False
            msg = f"{str(row['kind']).capitalize()} cancelled before worker dispatch."
            cur = conn.execute(
                "UPDATE jobs SET status='cancelled', phase='cancelled', message=?, updated_at=?, ended_at=? "
                "WHERE id=? AND status='queued' AND phase='queued'",
                (msg, now, now, str(job_id)),
            )
            if int(cur.rowcount or 0) != 1:
                return False
            if row["run_id"]:
                conn.execute(
                    "UPDATE runs SET status='cancelled', updated_at=? WHERE id=?",
                    (now, str(row["run_id"])),
                )
            self._append_job_event(
                conn, str(job_id), "status_changed", "cancelled", "cancelled",
                msg, {"kind": row["kind"], "cancelled_before_claim": True}, created_at=now,
            )
            return True

    def list_jobs(self, project_id: str, *, limit: int = 50, include_large_results: bool = False) -> list[dict[str, Any]]:
        """Return up to ``limit`` persisted jobs for ``project_id`` via O(limit) SQL pagination."""
        cap = max(1, min(1000, int(limit)))
        with closing(self.connect()) as conn:
            if conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone() is None:
                raise StoreError(f"Unknown project: {project_id}")
            res_expr = "result_json" if include_large_results else "CASE WHEN LENGTH(result_json) <= 262144 THEN result_json ELSE NULL END AS result_json"
            rows = conn.execute(
                f"SELECT id, project_id, run_id, kind, status, phase, message, "
                f"progress_json, request_json, {res_expr}, error_json, created_at, updated_at "
                "FROM jobs WHERE project_id=? "
                "ORDER BY COALESCE(updated_at, created_at) DESC, created_at DESC LIMIT ?",
                (project_id, cap),
            ).fetchall()
        output: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["progress"] = _load(item.pop("progress_json", None), {})
            item["request"] = _load(item.pop("request_json", None), {})
            item["result"] = _load(item.pop("result_json", None))
            item["error"] = _load(item.pop("error_json", None))
            output.append(item)
        return output

    def list_jobs_for_retention(self, project_id: str) -> list[dict[str, Any]]:
        """Return job metadata & file-path references for retention sweeps without hydrating huge detection arrays."""
        with closing(self.connect()) as conn:
            if conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone() is None:
                raise StoreError(f"Unknown project: {project_id}")
            try:
                rows = conn.execute(
                    "SELECT id, project_id, run_id, kind, status, phase, request_json, progress_json, ended_at, "
                    "CASE "
                    "  WHEN result_json IS NULL OR result_json = '' THEN NULL "
                    "  WHEN LENGTH(result_json) <= 32768 THEN result_json "
                    "  WHEN json_valid(result_json) THEN json_object("
                    "    'asset_path', json_extract(result_json, '$.asset_path'),"
                    "    'raw_folder_path', json_extract(result_json, '$.raw_folder_path'),"
                    "    'review_image_zip_task', json_extract(result_json, '$.review_image_zip_task'),"
                    "    'image_detection_evidence_ref', json_extract(result_json, '$.image_detection_evidence_ref'),"
                    "    'image_detection_zip', json_extract(result_json, '$.image_detection_zip'),"
                    "    'image_zip_source_root', json_extract(result_json, '$.image_zip_source_root'),"
                    "    'asset_paths', json((SELECT json_group_array(json_extract(value, '$.asset_path')) "
                    "                         FROM json_each(jobs.result_json, '$.assets') "
                    "                         WHERE json_extract(value, '$.asset_path') IS NOT NULL))"
                    "  ) "
                    "  ELSE result_json "
                    "END AS slim_result_json "
                    "FROM jobs WHERE project_id=? ORDER BY created_at DESC",
                    (project_id,),
                ).fetchall()
            except sqlite3.OperationalError:
                logging.getLogger(__name__).debug("SQLite JSON1 unavailable in list_jobs_for_retention; using standard query")
                return self.list_project_records(project_id, "jobs")
        out: list[dict[str, Any]] = []
        for row in rows:
            req = _load(row["request_json"], {})
            prog = _load(row["progress_json"], {})
            res = _load(row["slim_result_json"]) if row["slim_result_json"] else None
            out.append({
                "id": str(row["id"]),
                "project_id": str(row["project_id"]),
                "run_id": row["run_id"],
                "kind": str(row["kind"] or ""),
                "status": str(row["status"] or ""),
                 "phase": str(row["phase"] or ""),
                "ended_at": row["ended_at"],
                "request": req if isinstance(req, dict) else {},
                "progress": prog if isinstance(prog, dict) else {},
                "result": res,
            })
        return out

    def list_retryable_job_dataset_refs(
        self,
        project_id: str,
        *,
        exclude_job_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return lightweight request/progress dicts ONLY for retryable/active jobs without SELECT * or result_json."""
        with closing(self.connect()) as conn:
            if conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone() is None:
                raise StoreError(f"Unknown project: {project_id}")
            if exclude_job_id:
                rows = conn.execute(
                    "SELECT id, status, request_json, progress_json FROM jobs "
                    "WHERE project_id=? AND status IN ('queued','running','cancelling','interrupted') AND id!=?",
                    (project_id, str(exclude_job_id)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, status, request_json, progress_json FROM jobs "
                    "WHERE project_id=? AND status IN ('queued','running','cancelling','interrupted')",
                    (project_id,),
                ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            req = _load(row["request_json"], {})
            prog = _load(row["progress_json"], {})
            out.append({
                "id": str(row["id"]),
                "status": str(row["status"] or ""),
                "request": req if isinstance(req, dict) else {},
                "progress": prog if isinstance(prog, dict) else {},
            })
        return out

    def list_project_records(self, project_id: str, record_type: str, *, connection: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
        """List project datasets, model versions, jobs, runs or exports with decoded metadata."""
        table_columns = {
            "assets": ("assets", "metadata_json"),
            "datasets": ("datasets", "summary_json"),
            "models": ("model_versions", "metadata_json"),
            "jobs": ("jobs", "progress_json"),
            "runs": ("runs", "config_json"),
            "exports": ("exports", "metadata_json"),
            "run_datasets": ("run_datasets", "metadata_json"),
        }
        if record_type not in table_columns:
            raise ValueError(f"Unsupported project record type: {record_type}")
        table, json_column = table_columns[record_type]
        with (nullcontext(connection) if connection is not None else closing(self.connect())) as conn:
            if conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone() is None:
                raise StoreError(f"Unknown project: {project_id}")
            run_det_counts: dict[str, int] = {}
            if record_type == "run_datasets":
                rows = conn.execute(
                    "SELECT rd.* FROM run_datasets rd JOIN runs r ON r.id=rd.run_id "
                    "WHERE r.project_id=? ORDER BY rd.created_at DESC", (project_id,)
                ).fetchall()
            else:
                _ALLOWED_PROJECT_RECORD_TABLES: frozenset[str] = frozenset({"assets", "datasets", "model_versions", "jobs", "runs", "exports"})
                if table not in _ALLOWED_PROJECT_RECORD_TABLES:
                    raise ValueError(f"Disallowed project record table: {table}")
                rows = conn.execute(f"SELECT * FROM {table} WHERE project_id=? ORDER BY created_at DESC", (project_id,)).fetchall()
                if record_type == "runs" and rows:
                    run_det_counts = {
                        str(r["run_id"]): int(r["cnt"])
                        for r in conn.execute(
                            "SELECT d.run_id, COUNT(*) AS cnt FROM detections d "
                            "JOIN runs r ON r.id=d.run_id "
                            "WHERE r.project_id=? AND d.retired_at IS NULL AND d.excluded_at IS NULL "
                            "GROUP BY d.run_id",
                            (project_id,),
                        ).fetchall()
                    }
        output = []
        for row in rows:
            item = dict(row)
            decoded = _load(item.pop(json_column), {})
            if record_type == "datasets":
                item["summary"] = decoded
            elif record_type == "models":
                item["metadata"] = decoded
            elif record_type == "jobs":
                item["progress"] = decoded
                item["request"] = _load(item.pop("request_json", None), {})
                item["result"] = _load(item.pop("result_json", None))
                item["error"] = _load(item.pop("error_json", None))
            elif record_type == "runs":
                item["config"] = decoded
                item["error"] = _load(item.pop("error_json", None))
                item["detection_count"] = int(run_det_counts.get(str(item.get("id") or ""), 0))
            elif record_type == "run_datasets":
                item["metadata"] = decoded
            else:
                item["metadata"] = decoded
            output.append(item)
        _lpr_out = output
        if table == 'exports' and isinstance(_lpr_out, list):
            return self.annotate_exports_staleness(_lpr_out)
        return _lpr_out

    def get_project_summary(self, project_id: str) -> dict[str, Any]:
        """Return aggregated project counts, job status breakdown, and detection review stats."""
        with closing(self.connect()) as conn, conn:
            project = conn.execute(
                "SELECT id,name,created_at FROM projects WHERE id=?", (project_id,)
            ).fetchone()
            if project is None:
                raise StoreError(f"Unknown project: {project_id}")
            c_row = conn.execute(
                "SELECT "
                "(SELECT COUNT(*) FROM assets WHERE project_id=?) AS assets_c, "
                "(SELECT COUNT(*) FROM datasets WHERE project_id=?) AS datasets_c, "
                "(SELECT COUNT(*) FROM model_versions WHERE project_id=?) AS models_c, "
                "(SELECT COUNT(*) FROM runs WHERE project_id=?) AS runs_c, "
                "(SELECT COUNT(*) FROM jobs WHERE project_id=?) AS jobs_c, "
                "(SELECT COUNT(*) FROM exports WHERE project_id=?) AS exports_c",
                (project_id, project_id, project_id, project_id, project_id, project_id),
            ).fetchone()
            counts = {
                "assets": int(c_row["assets_c"]),
                "datasets": int(c_row["datasets_c"]),
                "models": int(c_row["models_c"]),
                "runs": int(c_row["runs_c"]),
                "jobs": int(c_row["jobs_c"]),
                "exports": int(c_row["exports_c"]),
            }
            jobs_by_status = {
                str(row["status"]): int(row["total"])
                for row in conn.execute(
                    "SELECT status, COUNT(*) AS total FROM jobs WHERE project_id=? GROUP BY status",
                    (project_id,),
                ).fetchall()
            }
            det_row = conn.execute(
                "SELECT COUNT(*) AS total, "
                "SUM(CASE WHEN d.excluded_at IS NOT NULL THEN 1 ELSE 0 END) AS excluded, "
                "SUM(CASE WHEN d.excluded_at IS NULL AND d.review_status='confirmed' THEN 1 ELSE 0 END) AS confirmed, "
                "SUM(CASE WHEN d.excluded_at IS NULL AND d.review_status='rejected' THEN 1 ELSE 0 END) AS rejected, "
                "SUM(CASE WHEN d.excluded_at IS NULL AND d.review_status IN ('needs_review','unclassified') THEN 1 ELSE 0 END) AS needs_review "
                "FROM detections d JOIN runs r ON r.id=d.run_id "
                "WHERE r.project_id=? AND d.retired_at IS NULL",
                (project_id,),
            ).fetchone()
        return {
            "project": dict(project),
            "counts": counts,
            "jobs_by_status": jobs_by_status,
            "detections": {
                "total_active": int((det_row["total"] if det_row else 0) or 0),
                "confirmed": int((det_row["confirmed"] if det_row else 0) or 0),
                "rejected": int((det_row["rejected"] if det_row else 0) or 0),
                "needs_review": int((det_row["needs_review"] if det_row else 0) or 0),
                "excluded": int((det_row["excluded"] if det_row else 0) or 0),
            },
        }

    def create_job(self, job_id: str, project_id: str, run_id: str | None, kind: str,
                   request: dict[str, Any], *, phase: str = "queued", message: str = "Queued",
                   exclusive_kind: str | None = None) -> None:
        """Execute create job on ``SQLiteStore``."""
        now = _now()
        with self.transaction() as conn:
            if exclusive_kind is not None:
                if exclusive_kind != kind:
                    raise StoreError("Exclusive job reservation must match its kind.")
                active = conn.execute(
                    "SELECT id FROM jobs WHERE kind=? AND status IN ('queued','running') LIMIT 1",
                    (exclusive_kind,),
                ).fetchone()
                if active is not None:
                    raise StoreError(f"An active {kind} job already exists: {active['id']}")
            project = conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone()
            if project is None:
                raise StoreError(f"Unknown project: {project_id}")
            if run_id:
                run = conn.execute("SELECT project_id FROM runs WHERE id=?", (run_id,)).fetchone()
                if run is None or run["project_id"] != project_id:
                    raise StoreError("The job run must belong to the selected project")
            conn.execute(
                "INSERT INTO jobs(id,project_id,run_id,kind,status,phase,message,progress_json,request_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, project_id, run_id, kind, "queued", phase, message, "{}", _json(request), now, now),
            )
            self._append_job_event(conn, job_id, "created", "queued", phase, message, {"kind": kind}, created_at=now)

    def create_training_run_job_if_idle(self, job_id: str, project_id: str,
                                        request: dict[str, Any]) -> str:
        """Atomically reserve the single training slot and create its run/job records."""
        now = _now()
        run_id = str(uuid.uuid4())
        with self.transaction() as conn:
            active = conn.execute(
                "SELECT id,kind FROM jobs WHERE kind IN ('training','inference','vlm_training') "
                "AND status IN ('queued','running') ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
            if active:
                raise StoreError(f"Accelerator is reserved by {active['kind']} job {active['id']}.")
            if not conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
                raise StoreError(f"Unknown project: {project_id}")
            conn.execute(
                "INSERT INTO runs(id,project_id,mode,model_id,status,config_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (run_id, project_id, "training", None, "queued", _json(request), now, now),
            )
            conn.execute(
                "INSERT INTO jobs(id,project_id,run_id,kind,status,phase,message,progress_json,request_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, project_id, run_id, "training", "queued", "queued",
                 "Training worker queued…", "{}", _json(request), now, now),
            )
            self._append_job_event(conn, job_id, "created", "queued", "queued", "Training worker queued…", {"kind": "training"}, created_at=now)
        return run_id

    def enqueue_hosted_inference_job(
        self, job_id: str, project_id: str, mode: str,
        model_id: str | None, request: dict[str, Any],
    ) -> tuple[str, str, bool]:
        """Atomically enqueue one GPU job or return its existing active duplicate.

        Duplicate matching is restricted to the same project and the exact canonical
        configuration. No active job is overwritten, and different submissions queue
        independently. An SQLite write transaction serializes concurrent requests.
        """
        now = _now()
        encoded = _json(request)
        with self.transaction() as conn:
            if conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone() is None:
                raise StoreError(f"Unknown project: {project_id}")
            rows = conn.execute(
                "SELECT j.id,j.run_id,j.request_json,r.model_id FROM jobs AS j "
                "LEFT JOIN runs AS r ON r.id=j.run_id WHERE j.project_id=? "
                "AND j.kind='inference' AND j.status IN ('queued','running') "
                "ORDER BY j.created_at,j.rowid", (project_id,),
            ).fetchall()
            for row in rows:
                try:
                    same_request = _load(row["request_json"], None) == request
                except (ValueError, TypeError):
                    same_request = False
                if same_request and row["run_id"] and row["model_id"] == model_id:
                    return str(row["id"]), str(row["run_id"]), True
            run_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO runs(id,project_id,mode,model_id,status,config_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (run_id, project_id, mode, model_id, "queued", encoded, now, now),
            )
            conn.execute(
                "INSERT INTO jobs(id,project_id,run_id,kind,status,phase,message,progress_json,request_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, project_id, run_id, "inference", "queued", "queued",
                 "Waiting for the shared accelerator.", "{}", encoded, now, now),
            )
            self._append_job_event(conn, job_id, "created", "queued", "queued",
                                   "Waiting for the shared accelerator.",
                                   {"kind": "inference", "mode": mode}, created_at=now)
            return job_id, run_id, False

    def reserve_vlm_accelerator(self, job_id: str, project_id: str, *, queue_if_busy: bool = False) -> str:
        """Atomically admit a local VLM job into the shared single-GPU queue."""
        now = _now()
        supervisor = os.getpid()
        progress = {"worker_type": "vlm_training_process", "supervisor_pid": supervisor,
                    "supervisor_identity": process_identity_for_pid(supervisor)}
        if not progress["supervisor_identity"]:
            raise StoreError("Cannot establish VLM supervisor process identity.")
        with self.transaction() as conn:
            active = conn.execute(
                "SELECT id,kind FROM jobs WHERE kind IN ('training','inference','vlm_training') "
                "AND status IN ('queued','running') ORDER BY created_at,rowid LIMIT 1"
            ).fetchone()
            if active and not queue_if_busy:
                raise StoreError(f"Accelerator is reserved by {active['kind']} job {active['id']}.")
            if conn.execute("SELECT 1 FROM jobs WHERE kind='vlm_training' AND status IN ('queued','running')").fetchone():
                raise StoreError("Another VLM training job is already queued or running.")
            if not conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
                raise StoreError(f"Unknown project: {project_id}")
            status, phase = ("queued", "queued") if active else ("running", "preparing")
            message = "Waiting for the shared accelerator." if active else "VLM training reserved the shared accelerator."
            conn.execute(
                "INSERT INTO jobs(id,project_id,kind,status,phase,message,progress_json,request_json,created_at,updated_at,started_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, project_id, "vlm_training", status, phase, message,
                 _json(progress), "{}", now, now, now if status == "running" else None),
            )
            self._append_job_event(conn, job_id, "created", status, phase, message, {"kind": "vlm_training"}, created_at=now)
            return status

    def claim_vlm_accelerator(self, job_id: str) -> bool:
        """Claim exactly the head of the durable queue from the recorded local supervisor."""
        now = _now()
        with self.transaction() as conn:
            if conn.execute("SELECT 1 FROM jobs WHERE kind IN ('inference','training','vlm_training') AND status='running' LIMIT 1").fetchone():
                return False
            row = conn.execute(
                "SELECT id,kind,progress_json FROM jobs WHERE kind IN ('inference','training','vlm_training') "
                "AND status='queued' ORDER BY created_at,rowid LIMIT 1"
            ).fetchone()
            if row is None or row["id"] != job_id or row["kind"] != "vlm_training":
                return False
            progress = _load(row["progress_json"], {})
            if progress.get("supervisor_pid") != os.getpid() or progress.get("supervisor_identity") != process_identity_for_pid(os.getpid()):
                raise StoreError("VLM queue claim requires its original supervisor.")
            message = "VLM training reserved the shared accelerator."
            conn.execute("UPDATE jobs SET status='running',phase='preparing',message=?,updated_at=?,started_at=? WHERE id=?",
                         (message, now, now, job_id))
            self._append_job_event(conn, job_id, "worker_claimed", "running", "preparing", message, {}, created_at=now)
            return True

    def get_accelerator_queue(self, *, limit: int = 250) -> dict[str, Any]:
        """Expose bounded, ordered queue state without private job requests/paths."""
        if not 1 <= limit <= 500:
            raise ValueError("Queue limit must be between 1 and 500")
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT id,kind,project_id,run_id,status,phase,message,created_at,started_at "
                "FROM jobs WHERE kind IN ('inference','training','vlm_training') "
                "AND status IN ('queued','running') "
                "ORDER BY created_at,rowid LIMIT ?", (limit + 1,),
            ).fetchall()
            totals = conn.execute(
                "SELECT SUM(CASE WHEN status='queued' THEN 1 ELSE 0 END), "
                "SUM(CASE WHEN status='running' THEN 1 ELSE 0 END) "
                "FROM jobs WHERE kind IN ('inference','training','vlm_training') "
                "AND status IN ('queued','running')"
            ).fetchone()
        entries = []
        position = 0
        for row in rows[:limit]:
            if row["status"] == "queued":
                position += 1
            entries.append({
                "job_id": row["id"], "kind": row["kind"], "project_id": row["project_id"],
                "run_id": row["run_id"], "status": row["status"], "phase": row["phase"],
                "message": row["message"], "created_at": row["created_at"],
                "started_at": row["started_at"],
                "queue_position": position if row["status"] == "queued" else None,
            })
        return {
            "jobs": entries, "queued_count": int(totals[0] or 0),
            "running_count": int(totals[1] or 0),
            "has_more": len(rows) > limit,
            "shared_accelerator": True,
        }

    def create_inference_run_job_if_idle(self, job_id: str, project_id: str, mode: str,
                                         model_id: str | None, request: dict[str, Any]) -> str:
        """Atomically reserve the shared accelerator slot and create inference run/job records."""
        now = _now()
        run_id = str(uuid.uuid4())
        with self.transaction() as conn:
            active = conn.execute(
                "SELECT id,kind FROM jobs WHERE kind IN ('training','inference','vlm_training') "
                "AND status IN ('queued','running') ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
            if active:
                raise StoreError(f"Accelerator is reserved by {active['kind']} job {active['id']}.")
            if not conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
                raise StoreError(f"Unknown project: {project_id}")
            conn.execute(
                "INSERT INTO runs(id,project_id,mode,model_id,status,config_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (run_id, project_id, mode, model_id, "queued", _json(request), now, now),
            )
            conn.execute(
                "INSERT INTO jobs(id,project_id,run_id,kind,status,phase,message,progress_json,request_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (job_id, project_id, run_id, "inference", "queued", "queued",
                 "Inference worker queued…", "{}", _json(request), now, now),
            )
            self._append_job_event(conn, job_id, "created", "queued", "queued", "Inference worker queued…", {"kind": "inference", "mode": mode}, created_at=now)
        return run_id

    def claim_worker_job(self, job_id: str, owner: str, *, kind: str = "inference") -> bool:
        """Atomically claim one specific queued job without stealing an older queue entry."""
        if kind not in {"inference", "training"}:
            raise ValueError("Unsupported worker kind")
        if not isinstance(owner, str) or not owner.strip() or len(owner) > 128:
            raise ValueError("Worker owner must contain 1..128 characters")
        now = _now()
        with self.transaction() as conn:
            # Preserve the single shared accelerator reservation across inference and training.
            if conn.execute(
                "SELECT 1 FROM jobs WHERE kind IN ('inference','training','vlm_training') AND status='running' LIMIT 1"
            ).fetchone():
                return False
            head = conn.execute(
                "SELECT id FROM jobs WHERE kind IN ('inference','training','vlm_training') AND status='queued' ORDER BY created_at,rowid LIMIT 1"
            ).fetchone()
            if head is None or head["id"] != job_id:
                return False
            row = conn.execute(
                "SELECT run_id,progress_json FROM jobs WHERE id=? AND kind=? AND status='queued' AND phase='queued'",
                (job_id, kind),
            ).fetchone()
            if row is None:
                return False
            progress = _load(row["progress_json"], {})
            if not isinstance(progress, dict) or progress.get("cancel_requested"):
                return False
            progress.update({"dispatch_owner": owner, "dispatch_claimed_utc": now})
            conn.execute(
                "UPDATE jobs SET status='running',phase='worker_starting',message=?,progress_json=?,updated_at=?,"
                "started_at=COALESCE(started_at,?) WHERE id=? AND status='queued'",
                ("Independent worker claimed job.", _json(progress), now, now, job_id),
            )
            if row["run_id"]:
                conn.execute("UPDATE runs SET status='running',updated_at=? WHERE id=?", (now, row["run_id"]))
            self._append_job_event(conn, job_id, "worker_claimed", "running", "worker_starting",
                                   "Independent worker claimed job.", {"dispatch_owner": owner}, created_at=now)
            return True

    def cancel_queued_inference_job(self, job_id: str) -> bool:
        """Atomically cancel an unclaimed inference job without racing its worker."""
        now = _now()
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT id,run_id FROM jobs WHERE id=? AND kind='inference' "
                "AND status='queued' AND phase='queued'", (job_id,),
            ).fetchone()
            if row is None:
                return False
            message = "Inference cancelled before an independent worker claimed it."
            changed = conn.execute(
                "UPDATE jobs SET status='cancelled',phase='cancelled',message=?,"
                "updated_at=?,ended_at=? WHERE id=? AND status='queued' AND phase='queued'",
                (message, now, now, job_id),
            )
            if changed.rowcount != 1:
                return False
            if row["run_id"]:
                conn.execute("UPDATE runs SET status='cancelled',updated_at=? WHERE id=?",
                             (now, row["run_id"]))
            self._append_job_event(conn, job_id, "status_changed", "cancelled",
                                   "cancelled", message, {"cancelled_before_claim": True}, created_at=now)
            return True

    def claim_queued_worker_job(self, kind: str, owner: str) -> str | None:
        """Atomically claim one queued job for an independent worker.

        This is a durable ownership primitive, not an automatic retry policy.
        A claimed job is never reassigned solely because a timeout elapsed.
        """
        if kind not in {"inference", "training"}:
            raise ValueError("Unsupported worker kind")
        if not isinstance(owner, str) or not owner.strip() or len(owner) > 128:
            raise ValueError("Worker owner must contain 1..128 characters")
        now = _now()
        with self.transaction() as conn:
            # Preserve the existing shared accelerator reservation.
            if conn.execute(
                "SELECT 1 FROM jobs WHERE kind IN ('inference','training','vlm_training') AND status='running' LIMIT 1"
            ).fetchone():
                return None
            # One shared accelerator queue: an inference worker must not skip
            # an older queued training request (or vice versa).
            row = conn.execute(
                "SELECT id,run_id,progress_json,kind FROM jobs "
                "WHERE kind IN ('inference','training','vlm_training') AND status='queued' "
                "AND phase='queued' ORDER BY created_at,rowid LIMIT 1"
            ).fetchone()
            if row is not None and row["kind"] != kind:
                return None
            if row is None:
                return None
            progress = _load(row["progress_json"], {})
            if not isinstance(progress, dict):
                raise StoreError("Invalid queued job progress")
            if progress.get("cancel_requested"):
                return None
            progress.update({"dispatch_owner": owner, "dispatch_claimed_utc": now})
            conn.execute(
                "UPDATE jobs SET status='running',phase='worker_starting',message=?,"
                "progress_json=?,updated_at=?,started_at=COALESCE(started_at,?) WHERE id=?",
                ("Independent worker claimed job.", _json(progress), now, now, row["id"]),
            )
            if row["run_id"]:
                conn.execute("UPDATE runs SET status='running',updated_at=? WHERE id=?",
                             (now, row["run_id"]))
            self._append_job_event(conn, row["id"], "worker_claimed", "running",
                                   "worker_starting", "Independent worker claimed job.",
                                   {"dispatch_owner": owner}, created_at=now)
            return str(row["id"])

    def interrupt_worker_claim(self, job_id: str, owner: str) -> bool:
        """Retire a claim after the supervisor has confirmed worker termination.

        Never call based solely on heartbeat age: a slow GPU operation may
        still be running. Interrupted jobs are not automatically retried.
        """
        if not isinstance(owner, str) or not owner.strip():
            return False
        now = _now()
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT status,run_id,progress_json FROM jobs WHERE id=?", (job_id,),
            ).fetchone()
            if row is None or row["status"] != "running":
                return False
            progress = _load(row["progress_json"], {})
            if not isinstance(progress, dict) or progress.get("dispatch_owner") != owner:
                return False
            message = "Independent worker terminated before completing the job."
            conn.execute(
                "UPDATE jobs SET status='interrupted',phase='interrupted',message=?,"
                "updated_at=?,ended_at=? WHERE id=?", (message, now, now, job_id),
            )
            if row["run_id"]:
                conn.execute("UPDATE runs SET status='interrupted',updated_at=? WHERE id=?",
                             (now, row["run_id"]))
            self._append_job_event(conn, job_id, "worker_interrupted", "interrupted",
                                   "interrupted", message, {"dispatch_owner": owner}, created_at=now)
            return True

    def heartbeat_worker_claim(self, job_id: str, owner: str) -> bool:
        """Refresh an active claim without replacing concurrent progress fields.

        False means ownership was lost or the job is no longer running.
        Heartbeats are diagnostic until fenced recovery is enabled.
        """
        if not isinstance(owner, str) or not owner.strip():
            return False
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT status,progress_json FROM jobs WHERE id=?", (job_id,),
            ).fetchone()
            if row is None or row["status"] != "running":
                return False
            progress = _load(row["progress_json"], {})
            if not isinstance(progress, dict) or progress.get("dispatch_owner") != owner:
                return False
            progress["dispatch_heartbeat_utc"] = _now()
            # Do not change phase, cancellation flags or pipeline progress.
            conn.execute("UPDATE jobs SET progress_json=? WHERE id=?",
                         (_json(progress), job_id))
            return True

    def attach_worker_process(self, job_id: str, worker_type: str, pid: int,
                              identity: str | None, *, metadata: dict[str, Any] | None = None,
                              dispatch_owner: str | None = None) -> dict[str, Any]:
        """Persist child-process identity without overwriting a fast worker's state.

        The worker may update or even finish its job between Popen() and the
        parent's first database write. This method merges process metadata and
        only changes queued jobs to running, never regressing a terminal state.
        """
        now = _now()
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT run_id,status,progress_json FROM jobs WHERE id=?", (job_id,)
            ).fetchone()
            if row is None:
                raise StoreError(f"Unknown job: {job_id}")
            progress = _load(row["progress_json"], {})
            if not isinstance(progress, dict):
                progress = {}
            persisted_owner = str(progress.get("dispatch_owner") or "")
            if persisted_owner and (not dispatch_owner or dispatch_owner != persisted_owner):
                raise StoreError("Worker process attachment rejected: dispatch ownership mismatch.")
            if dispatch_owner and dispatch_owner != persisted_owner:
                raise StoreError("Worker process attachment rejected: dispatch claim was lost.")
            # A very fast worker may finish before the parent records its PID.
            # Matching ownership is sufficient; attachment only merges process metadata
            # and must never move a terminal job back to running.
            progress.update(metadata or {})
            progress.update({
                "worker_type": str(worker_type),
                "worker_pid": int(pid),
                "worker_identity": identity,
                "worker_attached_utc": now,
            })
            if row["status"] == "queued":
                conn.execute(
                    "UPDATE jobs SET status='running',phase='worker_starting',"
                    "message='Isolated worker process started.',progress_json=?,updated_at=?,started_at=COALESCE(started_at,?) WHERE id=?",
                    (_json(progress), now, now, job_id),
                )
                if row["run_id"]:
                    conn.execute("UPDATE runs SET status='running',updated_at=? WHERE id=?", (now, row["run_id"]))
            else:
                conn.execute("UPDATE jobs SET progress_json=?,updated_at=? WHERE id=?",
                             (_json(progress), now, job_id))
            current = conn.execute("SELECT status,phase,message FROM jobs WHERE id=?", (job_id,)).fetchone()
            self._append_job_event(
                conn, job_id, "worker_attached", current["status"], current["phase"], current["message"],
                {"worker_type": worker_type, "worker_pid": int(pid), "worker_identity": identity}, created_at=now,
            )
            return {"job_id": job_id, "status": row["status"], "progress": progress}

    def update_job(self, job_id: str, *, dispatch_owner: str | None = None, connection: sqlite3.Connection | None = None, **updates: Any) -> None:
        """Persist a valid job transition and append its lifecycle/progress event."""
        now = _now()
        allowed = {"status", "phase", "message", "progress", "result", "error"}
        unknown = set(updates) - allowed
        if unknown:
            raise ValueError(f"Unsupported job fields: {sorted(unknown)}")
        valid_statuses = {"queued", "running", "completed", "failed", "cancelled", "interrupted"}
        terminal_statuses = {"completed", "failed", "cancelled", "interrupted"}
        with (nullcontext(connection) if connection is not None else self.transaction()) as conn:
            current = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if current is None:
                raise StoreError(f"Unknown job: {job_id}")
            # Independent workers must supply their claim token for fenced writes.
            # Legacy callers and administrative updates retain their existing API.
            if dispatch_owner is not None:
                progress = _load(current["progress_json"], {})
                same_completed_owner_refresh = (
                    current["status"] == "completed"
                    and str(updates.get("status", "completed")) == "completed"
                    and set(updates.keys()).issubset({"status", "phase", "message", "result"})
                )
                if (not dispatch_owner or (current["status"] != "running" and not same_completed_owner_refresh)
                        or not isinstance(progress, dict)
                        or progress.get("dispatch_owner") != dispatch_owner):
                    raise StoreError(f"Worker claim is no longer active for job {job_id}")
            old_status = str(current["status"])
            new_status = str(updates.get("status", old_status))
            if new_status not in valid_statuses:
                raise StoreError(f"Unsupported job status: {new_status}")
            if old_status in terminal_statuses and new_status != old_status:
                raise StoreError(f"Terminal job {job_id} cannot transition from {old_status} to {new_status}")
            if old_status == "queued" and new_status not in {"queued", "running", "completed", "failed", "cancelled", "interrupted"}:
                raise StoreError(f"Invalid job transition: {old_status} -> {new_status}")
            if old_status == "running" and new_status not in {"running", "completed", "failed", "cancelled", "interrupted"}:
                raise StoreError(f"Invalid job transition: {old_status} -> {new_status}")
            if old_status in terminal_statuses and "status" not in updates and "result" not in updates:
                # Ignore late progress after a terminal state; a reviewed export snapshot
                # may still be refreshed while preserving the terminal lifecycle status.
                return

            fields: dict[str, Any] = {"updated_at": now}
            for key, value in updates.items():
                if key == "progress":
                    progress = value or {}
                    previous = _load(current["progress_json"], {})
                    if isinstance(previous, dict) and previous.get("dispatch_owner"):
                        if not isinstance(progress, dict):
                            raise StoreError("Claimed job progress must be an object")
                        progress = dict(progress)
                        # Dispatch metadata belongs to the claim/heartbeat methods.
                        for field in ("dispatch_owner", "dispatch_claimed_utc", "dispatch_heartbeat_utc"):
                            progress.pop(field, None)
                            if field in previous:
                                progress[field] = previous[field]
                    fields["progress_json"] = _json(progress)
                elif key == "result":
                    fields["result_json"] = _json(value) if value is not None else None
                elif key == "error":
                    fields["error_json"] = _json(value) if value is not None else None
                elif key in {"status", "phase", "message"}:
                    fields[key] = str(value)
            if new_status == "running" and not current["started_at"]:
                fields["started_at"] = now
            if new_status in terminal_statuses:
                fields["ended_at"] = current["ended_at"] or now
            _allowed_job_cols: frozenset[str] = frozenset({"updated_at", "progress_json", "result_json", "error_json", "status", "phase", "message", "started_at", "ended_at"})
            if not set(fields).issubset(_allowed_job_cols):
                raise StoreError(f"Disallowed job update column: {sorted(set(fields) - _allowed_job_cols)}")
            assignments = ",".join(f"{name}=?" for name in fields)
            conn.execute(f"UPDATE jobs SET {assignments} WHERE id=?", (*fields.values(), job_id))

            if current["run_id"]:
                run_fields = ["updated_at=?"]
                run_values: list[Any] = [now]
                if "status" in updates:
                    run_fields.append("status=?")
                    run_values.append(new_status)
                if "error" in updates:
                    run_fields.append("error_json=?")
                    run_values.append(_json(updates["error"]) if updates["error"] is not None else None)
                _ALLOWED_RUN_UPDATE_ASSIGNMENTS: frozenset[str] = frozenset({"updated_at=?", "status=?", "error_json=?"})
                if not set(run_fields).issubset(_ALLOWED_RUN_UPDATE_ASSIGNMENTS):
                    raise StoreError("Disallowed run update column")
                run_values.append(current["run_id"])
                conn.execute(f"UPDATE runs SET {','.join(run_fields)} WHERE id=?", run_values)

            event_type = ("status_changed" if new_status != old_status else
                          "progress" if "progress" in updates else "updated")
            event_payload = {key: value for key, value in updates.items() if key != "result"}
            if "result" in updates:
                result = updates.get("result")
                event_payload["result_summary"] = ({
                    "asset_count": result.get("asset_count"),
                    "detection_count": result.get("detection_count"),
                    "persisted_detection_count": result.get("persisted_detection_count"),
                } if isinstance(result, dict) else {"present": result is not None})
            self._append_job_event(
                conn, job_id, event_type, new_status,
                str(updates.get("phase", current["phase"])),
                str(updates.get("message", current["message"])), event_payload, created_at=now,
            )

    def get_latest_job_event_id(self, job_id: str) -> str | None:
        """Return the newest event cursor for a known job."""
        with closing(self.connect()) as conn, conn:
            if conn.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone() is None:
                raise StoreError(f"Unknown job: {job_id}")
            row = conn.execute(
                "SELECT id FROM job_events WHERE job_id=? ORDER BY rowid DESC LIMIT 1",
                (job_id,),
            ).fetchone()
        return str(row["id"]) if row else None

    def get_job_events_after(self, job_id: str, after_event_id: str | None, *,
                             limit: int = 250) -> list[dict[str, Any]]:
        """Return compact events after a same-job cursor in stable chronological order.

        If event retention has pruned the cursor, return the newest bounded window so
        reconnecting clients can recover without losing the latest progress state.
        """
        bounded_limit = max(1, min(int(limit), 1000))
        with closing(self.connect()) as conn:
            if conn.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone() is None:
                raise StoreError(f"Unknown job: {job_id}")
            if after_event_id:
                cursor = conn.execute(
                    "SELECT rowid AS event_order FROM job_events WHERE job_id=? AND id=?",
                    (job_id, str(after_event_id)),
                ).fetchone()
                if cursor is None:
                    rows = conn.execute(
                        "SELECT id,event_type,status,phase,message,payload_json,created_at "
                        "FROM (SELECT id,event_type,status,phase,message,payload_json,created_at,rowid AS event_order "
                        "FROM job_events WHERE job_id=? ORDER BY rowid DESC LIMIT ?) "
                        "ORDER BY event_order",
                        (job_id, bounded_limit),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT id,event_type,status,phase,message,payload_json,created_at "
                        "FROM job_events WHERE job_id=? AND "
                        "rowid>? "
                        "ORDER BY rowid LIMIT ?",
                        (job_id, cursor["event_order"], bounded_limit),
                    ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id,event_type,status,phase,message,payload_json,created_at "
                    "FROM job_events WHERE job_id=? ORDER BY rowid LIMIT ?",
                    (job_id, bounded_limit),
                ).fetchall()
        return [{
            "id": row["id"], "event_type": row["event_type"], "status": row["status"],
            "phase": row["phase"], "message": row["message"],
            "payload": _load(row["payload_json"], {}), "created_at": row["created_at"],
        } for row in rows]

    def get_job_events(self, job_id: str, *, limit: int = 1000) -> list[dict[str, Any]]:
        """Return the bounded chronological lifecycle/progress history for one job."""
        bounded_limit = max(1, min(int(limit), 5000))
        with closing(self.connect()) as conn, conn:
            if conn.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone() is None:
                raise StoreError(f"Unknown job: {job_id}")
            rows = conn.execute(
                "SELECT id,event_type,status,phase,message,payload_json,created_at "
                "FROM job_events WHERE job_id=? ORDER BY rowid DESC LIMIT ?",
                (job_id, bounded_limit),
            ).fetchall()
        events = [{"id": row["id"], "event_type": row["event_type"], "status": row["status"],
                   "phase": row["phase"], "message": row["message"],
                   "payload": _load(row["payload_json"], {}), "created_at": row["created_at"]}
                  for row in rows]
        return list(reversed(events))

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        """Execute get run on ``SQLiteStore``."""
        with closing(self.connect()) as conn, conn:
            row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            return None
        return {"id": row["id"], "project_id": row["project_id"], "mode": row["mode"],
                "model_id": row["model_id"], "status": row["status"],
                "config": _load(row["config_json"], {}), "output_path": row["output_path"],
                "error": _load(row["error_json"]), "created_at": row["created_at"],
                "updated_at": row["updated_at"]}

    def get_model_version(self, model_id: str) -> dict[str, Any] | None:
        """Execute get model version on ``SQLiteStore``."""
        with closing(self.connect()) as conn, conn:
            row = conn.execute("SELECT * FROM model_versions WHERE id=?", (model_id,)).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["metadata"] = _load(item.pop("metadata_json"), {})
        return item

    def get_run_lineage(self, run_id: str) -> dict[str, Any] | None:
        """Return the persistent run, dataset, model, job and export relationships."""
        with closing(self.connect()) as conn, conn:
            run = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
            if run is None:
                return None
            datasets = conn.execute(
                "SELECT rd.*,d.name AS dataset_name,d.path AS dataset_path,d.sha256 AS dataset_sha256 "
                "FROM run_datasets rd JOIN datasets d ON d.id=rd.dataset_id "
                "WHERE rd.run_id=? ORDER BY rd.created_at,rd.dataset_id", (run_id,)
            ).fetchall()
            model = conn.execute("SELECT * FROM model_versions WHERE id=?", (run["model_id"],)).fetchone() if run["model_id"] else None
            jobs = conn.execute(
                "SELECT id,kind,status,phase,message,created_at,updated_at,started_at,ended_at "
                "FROM jobs WHERE run_id=? ORDER BY created_at,id", (run_id,)
            ).fetchall()
            exports = conn.execute(
                "SELECT id,job_id,export_type,path,sha256,metadata_json,created_at "
                "FROM exports WHERE run_id=? ORDER BY created_at,id", (run_id,)
            ).fetchall()
            detection_counts = conn.execute(
                "SELECT COUNT(*) AS total, "
                "SUM(CASE WHEN retired_at IS NULL THEN 1 ELSE 0 END) AS active, "
                "SUM(CASE WHEN retired_at IS NOT NULL THEN 1 ELSE 0 END) AS retired "
                "FROM detections WHERE run_id=?", (run_id,)
            ).fetchone()
            asset_link_counts = conn.execute(
                "SELECT COUNT(*) AS total, "
                "SUM(CASE WHEN retired_at IS NULL THEN 1 ELSE 0 END) AS active, "
                "SUM(CASE WHEN retired_at IS NOT NULL THEN 1 ELSE 0 END) AS retired "
                "FROM run_assets WHERE run_id=?", (run_id,)
            ).fetchone()
        model_payload = None
        if model is not None:
            model_payload = dict(model)
            model_payload["metadata"] = _load(model_payload.pop("metadata_json"), {})
        return {
            "run": {"id": run["id"], "project_id": run["project_id"], "mode": run["mode"],
                    "status": run["status"], "model_id": run["model_id"],
                    "config": _load(run["config_json"], {}), "output_path": run["output_path"],
                    "error": _load(run["error_json"]), "created_at": run["created_at"],
                    "updated_at": run["updated_at"]},
            "datasets": [{**dict(row), "metadata": _load(row["metadata_json"], {})} for row in datasets],
            "model": model_payload,
            "jobs": [dict(row) for row in jobs],
            "detections": {"total": int(detection_counts["total"] or 0),
                           "active": int(detection_counts["active"] or 0),
                           "retired": int(detection_counts["retired"] or 0)},
            "asset_links": {"total": int(asset_link_counts["total"] or 0),
                            "active": int(asset_link_counts["active"] or 0),
                            "retired": int(asset_link_counts["retired"] or 0)},
            "exports": [{**dict(row), "metadata": _load(row["metadata_json"], {})} for row in exports],
        }

    def is_run_export_stale(self, run_id: str, export_created_at: str | None) -> bool:
        """CBF-05: Return True when any review_events mutation on run_id occurred after export_created_at."""
        if not run_id or not export_created_at:
            return True
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT MAX(re.created_at) AS latest_rev "
                "FROM review_events re JOIN detections d ON d.id = re.detection_id "
                "WHERE d.run_id = ?",
                (str(run_id),),
            ).fetchone()
        latest = str(row["latest_rev"] or "") if row is not None else ""
        return bool(latest and latest > str(export_created_at))

    def annotate_exports_staleness(self, exports: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """HR-191-A2: Mark registered run exports with `stale=True` whenever review_events advanced past export created_at."""
        out: list[dict[str, Any]] = []
        for rec in exports:
            if not isinstance(rec, dict):
                continue
            item = dict(rec)
            rid = str(item.get("run_id") or "").strip()
            ts = item.get("created_at")
            item["stale"] = bool(rid and self.is_run_export_stale(rid, str(ts) if ts else None))
            out.append(item)
        return out

    def get_multiplex_job_digest(
        self,
        *,
        limit_active: int = 50,
        project_id: str | None = None,
        allowed_project_ids: Sequence[str] | None = None,
        redact_paths: bool = False,
    ) -> dict[str, Any]:
        """Return lightweight active jobs + latest terminal watermark without reading result_json/request_json (CBF-06 & HR-191-A4 scoped)."""
        import re as _re_sse
        cap = max(1, min(200, int(limit_active)))
        clean_pid = str(project_id or "").strip() or None
        allowed_list = [str(x).strip() for x in allowed_project_ids if str(x).strip()] if allowed_project_ids is not None else None
        with closing(self.connect()) as conn:
            if clean_pid is not None:
                if allowed_list is not None and clean_pid not in allowed_list:
                    return {"active_jobs": [], "active_count": 0, "recent_terminal_sig": ""}
                active_rows = conn.execute(
                    "SELECT id, project_id, kind, status, phase, message, progress_json, updated_at "
                    "FROM jobs WHERE project_id = ? AND status IN ('queued', 'running', 'pausing', 'paused') "
                    "ORDER BY updated_at DESC LIMIT ?",
                    (clean_pid, cap),
                ).fetchall()
                active_count_row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM jobs WHERE project_id = ? AND status IN ('queued', 'running', 'pausing', 'paused')",
                    (clean_pid,),
                ).fetchone()
                term_row = conn.execute(
                    "SELECT id, status, COALESCE(updated_at, created_at) AS ts "
                    "FROM jobs WHERE project_id = ? AND status IN ('completed', 'failed', 'cancelled', 'interrupted') "
                    "ORDER BY COALESCE(updated_at, created_at) DESC LIMIT 1",
                    (clean_pid,),
                ).fetchone()
            elif allowed_list is not None:
                if not allowed_list:
                    return {"active_jobs": [], "active_count": 0, "recent_terminal_sig": ""}
                ph = ",".join("?" for _ in allowed_list)
                active_rows = conn.execute(
                    f"SELECT id, project_id, kind, status, phase, message, progress_json, updated_at "
                    f"FROM jobs WHERE project_id IN ({ph}) AND status IN ('queued', 'running', 'pausing', 'paused') "
                    f"ORDER BY updated_at DESC LIMIT ?",
                    (*allowed_list, cap),
                ).fetchall()
                active_count_row = conn.execute(
                    f"SELECT COUNT(*) AS cnt FROM jobs WHERE project_id IN ({ph}) AND status IN ('queued', 'running', 'pausing', 'paused')",
                    tuple(allowed_list),
                ).fetchone()
                term_row = conn.execute(
                    f"SELECT id, status, COALESCE(updated_at, created_at) AS ts "
                    f"FROM jobs WHERE project_id IN ({ph}) AND status IN ('completed', 'failed', 'cancelled', 'interrupted') "
                    f"ORDER BY COALESCE(updated_at, created_at) DESC LIMIT 1",
                    tuple(allowed_list),
                ).fetchone()
            else:
                active_rows = conn.execute(
                    "SELECT id, project_id, kind, status, phase, message, progress_json, updated_at "
                    "FROM jobs WHERE status IN ('queued', 'running', 'pausing', 'paused') "
                    "ORDER BY updated_at DESC LIMIT ?",
                    (cap,),
                ).fetchall()
                active_count_row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM jobs WHERE status IN ('queued', 'running', 'pausing', 'paused')"
                ).fetchone()
                term_row = conn.execute(
                    "SELECT id, status, COALESCE(updated_at, created_at) AS ts "
                    "FROM jobs WHERE status IN ('completed', 'failed', 'cancelled', 'interrupted') "
                    "ORDER BY COALESCE(updated_at, created_at) DESC LIMIT 1"
                ).fetchone()

        _path_rx = _re_sse.compile(r"(?:[A-Za-z]:\\[^\s\"']+)|(?:/(?:data|srv|home|Users|tmp|var|opt|mnt)/[^\s\"']+)")

        def _scrub(val: Any) -> Any:
            if not redact_paths:
                return val
            if isinstance(val, str):
                return _path_rx.sub("<path>", val)
            if isinstance(val, dict):
                return {k: _scrub(v) for k, v in val.items() if not str(k).endswith("_path")}
            if isinstance(val, list):
                return [_scrub(x) for x in val]
            return val

        active_jobs = [
            {
                "id": row["id"],
                "project_id": row["project_id"],
                "kind": row["kind"],
                "status": row["status"],
                "phase": row["phase"],
                "message": _scrub(row["message"]),
                "progress": _scrub(_load(row["progress_json"], {})),
                "updated_at": row["updated_at"],
            }
            for row in active_rows
        ]
        active_count = int(active_count_row["cnt"]) if active_count_row is not None else len(active_jobs)
        recent_terminal_sig = (
            f"{term_row['id']}:{str(term_row['status'] or '').lower()}:{term_row['ts'] or ''}"
            if term_row is not None
            else ""
        )
        return {
            "active_jobs": active_jobs,
            "active_count": active_count,
            "recent_terminal_sig": recent_terminal_sig,
        }

    def get_job_status(self, job_id: str) -> dict[str, Any] | None:
        """Return lightweight lifecycle data without decoding request/result JSON.

        This is the polling path for browser clients and worker supervisors. Large
        inference result payloads are loaded only by get_job() when a terminal
        result is actually needed.
        """
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT id,run_id,project_id,kind,status,phase,message,progress_json,error_json,"
                "created_at,updated_at,started_at,ended_at FROM jobs WHERE id=?",
                (job_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "job_id": row["id"],
            "run_id": row["run_id"],
            "project_id": row["project_id"],
            "kind": row["kind"],
            "status": row["status"],
            "phase": row["phase"],
            "message": row["message"],
            "progress": _load(row["progress_json"], {}),
            "error": _load(row["error_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "started_at": row["started_at"],
            "ended_at": row["ended_at"],
        }

    def get_job_request(self, job_id: str) -> dict[str, Any] | None:
        """Load stored job metadata and request payload for detached worker hydration."""
        with closing(self.connect()) as conn, conn:
            row = conn.execute(
                "SELECT id,run_id,project_id,kind,status,progress_json,request_json,result_json "
                "FROM jobs WHERE id=?", (job_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "job_id": row["id"], "run_id": row["run_id"],
            "project_id": row["project_id"], "kind": row["kind"],
            "status": row["status"], "progress": _load(row["progress_json"], {}),
            "request": _load(row["request_json"], {}),
            "result": _load(row["result_json"]),
        }

    def get_raw_job_result(self, job_id: str) -> dict[str, Any] | None:
        """Load stored job metadata without sanitizing server-only inference fields.

        Unlike get_job(), this does not hydrate potentially thousands of detection
        rows. Internal export workflows use it to preserve their source evidence.
        """
        with closing(self.connect()) as conn, conn:
            row = conn.execute(
                "SELECT id,run_id,project_id,kind,status,progress_json,result_json "
                "FROM jobs WHERE id=?", (job_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "job_id": row["id"], "run_id": row["run_id"],
            "project_id": row["project_id"], "kind": row["kind"],
            "status": row["status"], "progress": _load(row["progress_json"], {}),
            "result": _load(row["result_json"]),
        }

    def get_job_summary(self, job_id: str) -> dict[str, Any] | None:
        """Return a browser-safe job summary without hydrating detection geometry arrays."""
        with closing(self.connect()) as conn, conn:
            row = conn.execute(
                "SELECT id,run_id,project_id,kind,status,phase,message,progress_json,request_json,result_json,"
                "error_json,created_at,updated_at,started_at,ended_at FROM jobs WHERE id=?",
                (job_id,),
            ).fetchone()
        if row is None:
            return None
        result = _load(row["result_json"])
        if isinstance(result, dict):
            result = dict(result)
            for collection_name in ("assets", "image_detection_assets"):
                collection = result.get(collection_name)
                if isinstance(collection, list):
                    # Keep asset-level metadata/counts, but do not send polygon arrays
                    # or per-detection provenance in the summary response.
                    result[collection_name] = [
                        {key: value for key, value in asset.items() if key != "detections"}
                        for asset in collection if isinstance(asset, dict)
                    ]
            if "image_detection_assets" in result:
                result["image_detection_asset_count"] = len(result.pop("image_detection_assets") or [])
            # This is a server-side source path used only for reviewed ZIP rebuilding.
            result.pop("image_zip_source_root", None)
        return {
            "job_id": row["id"], "run_id": row["run_id"], "project_id": row["project_id"],
            "kind": row["kind"], "status": row["status"], "phase": row["phase"],
            "message": row["message"], "progress": _load(row["progress_json"], {}),
            "request": _load(row["request_json"], {}), "result": result,
            "error": _load(row["error_json"]), "created_at": row["created_at"],
            "updated_at": row["updated_at"], "started_at": row["started_at"],
            "ended_at": row["ended_at"],
        }

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        """Execute get job on ``SQLiteStore``."""
        with closing(self.connect()) as conn, conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            return None
        result = _load(row["result_json"])
        # Detection rows are authoritative. Rehydrate compacted asset detections only
        # for legacy/internal consumers that explicitly load the full job document.
        if isinstance(result, dict) and row["run_id"]:
            with closing(self.connect()) as conn, conn:
                review_rows = conn.execute(
                    "SELECT d.*,a.path AS asset_path FROM detections d "
                    "LEFT JOIN assets a ON a.id=d.asset_id WHERE d.run_id=? AND d.retired_at IS NULL "
                    "ORDER BY d.created_at,d.id", (row["run_id"],)
                ).fetchall()
            review_by_id = {item["id"]: item for item in review_rows}

            def _path_key(value: Any) -> str:
                try:
                    return os.path.normcase(os.path.abspath(os.path.expanduser(str(value or ""))))
                except (OSError, RuntimeError, TypeError, ValueError):
                    return str(value or "")

            def _restore_asset_detections(asset: dict[str, Any], *, allow_rehydrate: bool) -> None:
                existing = asset.get("detections")
                if not isinstance(existing, list):
                    existing = []
                if not existing and allow_rehydrate:
                    asset_key = _path_key(asset.get("asset_path") or asset.get("path"))
                    reconstructed = []
                    try:
                        from .config import load_class_map
                        class_map = load_class_map()
                    except Exception:
                        class_map = None
                    for record in review_rows:
                        if not record["asset_path"] or _path_key(record["asset_path"]) != asset_key:
                            continue
                        measurement = _load(record["measurement_json"], {})
                        measurement = measurement if isinstance(measurement, dict) else {}
                        provenance = measurement.get("provenance") if isinstance(measurement.get("provenance"), dict) else {}
                        geometry = _load(record["geometry_json"], {})
                        geometry = geometry if isinstance(geometry, dict) else {}
                        class_info = class_map.model_by_index.get(int(record["model_index"])) if class_map else None
                        detection = dict(provenance)
                        detection.update({
                            "id": record["id"], "class_index": int(record["model_index"]),
                            "class_id": int(record["class_id"]), "confidence": float(record["confidence"]),
                            "polygon": geometry.get("polygon") or [],
                            "review_status": record["review_status"], "notes": record["notes"] or "",
                            "excluded_at": record["excluded_at"], "excluded": record["excluded_at"] is not None,
                            "detection_source": measurement.get("detection_source"),
                            "source_image": measurement.get("source_image"),
                            "module_id": measurement.get("module_id", provenance.get("module_id")),
                            "module_association": measurement.get("module_association", provenance.get("module_association")),
                            "t_max_c": measurement.get("t_max_c", provenance.get("t_max_c")),
                            "t_min_c": measurement.get("t_min_c", provenance.get("t_min_c")),
                            "t_mean_c": measurement.get("t_mean_c", provenance.get("t_mean_c")),
                            "nearest_raw_images": measurement.get("nearest_raw_images", provenance.get("nearest_raw_images", [])),
                            "raw_image_markers": measurement.get("raw_image_markers", provenance.get("raw_image_markers", [])),
                            "t_hot_statistic_c": measurement.get("t_hot_statistic_c", provenance.get("t_hot_statistic_c")),
                            "t_ref_c": measurement.get("t_ref_c", provenance.get("t_ref_c")),
                            "delta_t_c": measurement.get("delta_t_c", provenance.get("delta_t_c")),
                            "measurement_state": measurement.get("measurement_state", provenance.get("measurement_state")),
                            "measurement_quality": measurement.get("measurement_quality", provenance.get("measurement_quality")),
                            "missed_diagnosis": measurement.get("missed_diagnosis", provenance.get("missed_diagnosis")),
                            "raw_image_check": measurement.get("raw_image_check", provenance.get("raw_image_check")),
                        })
                        if class_info:
                            detection["class_name"] = class_info["name"]
                            detection["class_display_name"] = inference_display_name(class_info)
                        reconstructed.append(detection)
                    existing = reconstructed
                else:
                    for detection in existing:
                        if not isinstance(detection, dict):
                            continue
                        latest = review_by_id.get(str(detection.get("id")))
                        if latest:
                            detection["review_status"] = latest["review_status"]
                            detection["notes"] = latest["notes"]
                            detection["excluded_at"] = latest["excluded_at"]
                            detection["excluded"] = latest["excluded_at"] is not None
                            detection["class_index"] = latest["model_index"]
                            detection["class_id"] = latest["class_id"]
                            geometry = _load(latest["geometry_json"], {})
                            if isinstance(geometry, dict) and geometry.get("polygon"):
                                detection["polygon"] = geometry["polygon"]
                asset["detections"] = existing
                if existing or not result.get("detections_compacted"):
                    asset["detection_count"] = len(existing)
                else:
                    asset["detection_count"] = int(asset.get("detection_count") or 0)

            for asset in result.get("assets") or []:
                if isinstance(asset, dict):
                    _restore_asset_detections(asset, allow_rehydrate=True)
            # Source-frame evidence keeps its own pixel-space polygons, which are
            # not interchangeable with the persisted map-space review geometry.
            for asset in result.get("image_detection_assets") or []:
                if isinstance(asset, dict):
                    _restore_asset_detections(asset, allow_rehydrate=False)
        return {"job_id": row["id"], "run_id": row["run_id"], "project_id": row["project_id"],
                "kind": row["kind"], "status": row["status"], "phase": row["phase"], "message": row["message"],
                "progress": _load(row["progress_json"], {}), "request": _load(row["request_json"], {}),
                "result": result, "error": _load(row["error_json"]),
                "created_at": row["created_at"], "updated_at": row["updated_at"],
                "started_at": row["started_at"], "ended_at": row["ended_at"]}

    @staticmethod
    def _pid_is_running(pid: Any) -> bool:
        """Return True only when an OS process with this PID is still reachable."""
        try:
            value = int(pid)
        except (TypeError, ValueError, OverflowError):
            return False
        if value <= 0:
            return False
        try:
            os.kill(value, 0)
            return True
        except OSError as exc:
            if exc.errno == errno.EPERM:
                return True
            return False

    def recover_interrupted_jobs(
        self,
        *,
        preserve_queued_inference: bool = False,
        timeout_ms: int | None = None,
        stale_dispatch_seconds: float = 180.0,
    ) -> int:
        """Recover abandoned local jobs using read-first inspection so healthy/idle startups never block on a write lock."""
        def _is_interrupted_candidate(row: sqlite3.Row) -> bool:
            if (preserve_queued_inference and row["kind"] == "inference"
                    and row["status"] == "queued"):
                return False
            progress = _load(row["progress_json"], {})
            # Independent workers may live in another PID namespace.
            # Preserve only claims with a recent heartbeat/claim timestamp; recover stale ones.
            if isinstance(progress, dict) and progress.get("dispatch_owner"):
                hb_raw = str(progress.get("dispatch_heartbeat_utc") or progress.get("dispatch_claimed_utc") or "").strip()
                if hb_raw:
                    try:
                        hb_dt = datetime.fromisoformat(hb_raw.replace("Z", "+00:00"))
                        if hb_dt.tzinfo is None:
                            hb_dt = hb_dt.replace(tzinfo=timezone.utc)
                        if (datetime.now(timezone.utc) - hb_dt).total_seconds() < stale_dispatch_seconds:
                            return False
                    except ValueError:
                        logging.getLogger(__name__).debug('Invalid dispatch heartbeat timestamp', exc_info=True)
                return True
            worker_type = str(progress.get("worker_type", "")) if isinstance(progress, dict) else ""
            worker_pid = progress.get("worker_pid") if isinstance(progress, dict) else None
            worker_identity = progress.get("worker_identity") if isinstance(progress, dict) else None
            if worker_type == "vlm_training_process":
                supervisor_identity = progress.get("supervisor_identity")
                if supervisor_identity and process_identity_for_pid(progress.get("supervisor_pid")) == supervisor_identity:
                    return False
                if worker_identity and process_identity_for_pid(worker_pid) == worker_identity:
                    return False
            # Only preserve a worker when the current OS creation identity matches
            # the exact identity recorded at spawn time. Legacy PID-only records are
            # conservatively interrupted instead of risking a false live-job claim.
            if worker_type in {"training_process", "inference_process", "dataset_process"} and isinstance(worker_identity, str) and worker_identity:
                current_identity = process_identity_for_pid(worker_pid)
                if current_identity and current_identity == worker_identity:
                    return False
            return True

        # Phase 1: Pure read-only scan (never blocks on WAL writers or takes BEGIN IMMEDIATE).
        with closing(self.connect()) as read_conn:
            active_rows = read_conn.execute(
                "SELECT id,run_id,kind,status,progress_json FROM jobs WHERE status IN ('queued','running')"
            ).fetchall()
        candidate_ids = [str(r["id"]) for r in active_rows if _is_interrupted_candidate(r)]
        if not candidate_ids:
            return 0

        # Phase 2: Acquire write lock ONLY when abandoned jobs actually exist, and re-verify inside the tx.
        now = _now()
        interrupted: list[sqlite3.Row] = []
        tx_kwargs: dict[str, Any] = {}
        if timeout_ms is not None:
            tx_kwargs = {"timeout_ms": int(timeout_ms), "max_attempts": 1}
        with self.transaction(**tx_kwargs) as conn:
            placeholders = ",".join("?" for _ in candidate_ids)
            rows = conn.execute(
                f"SELECT id,run_id,kind,status,progress_json FROM jobs "
                f"WHERE id IN ({placeholders}) AND status IN ('queued','running')",
                tuple(candidate_ids),
            ).fetchall()
            for row in rows:
                if _is_interrupted_candidate(row):
                    interrupted.append(row)
            for row in interrupted:
                conn.execute(
                    "UPDATE jobs SET status='interrupted',phase='interrupted',"
                    "message='Application restarted and the recorded worker process is no longer the same live process.',updated_at=?,ended_at=? WHERE id=?",
                    (now, now, row["id"]),
                )
                if row["run_id"]:
                    conn.execute("UPDATE runs SET status='interrupted',updated_at=? WHERE id=?",
                                 (now, row["run_id"]))
                self._append_job_event(
                    conn, row["id"], "recovered_interrupted", "interrupted", "interrupted",
                    "Application restarted and the recorded worker process is no longer the same live process.",
                    {"recovered_at": now}, created_at=now,
                )
        return len(interrupted)

    def list_active_worker_jobs(self) -> list[dict[str, Any]]:
        """Return lightweight active child-worker identities for the API reaper."""
        with closing(self.connect()) as conn, conn:
            rows = conn.execute(
                "SELECT id,run_id,kind,status,phase,message,progress_json "
                "FROM jobs WHERE kind IN ('training','inference') "
                "AND status IN ('queued','running') ORDER BY created_at"
            ).fetchall()
        output = []
        for row in rows:
            progress = _load(row["progress_json"], {})
            progress = progress if isinstance(progress, dict) else {}
            output.append({
                "job_id": str(row["id"]), "run_id": row["run_id"],
                "kind": str(row["kind"]), "status": str(row["status"]),
                "phase": str(row["phase"]), "message": str(row["message"]),
                "worker_pid": progress.get("worker_pid"),
                "worker_identity": progress.get("worker_identity"),
                "cancel_file": progress.get("cancel_file"),
                # Keep the persisted cancellation timestamp available to the API
                # reaper without requiring a second status query for every worker.
                "cancel_requested_utc": progress.get("cancel_requested_utc"),
                "dispatch_owner": progress.get("dispatch_owner"),
            })
        return output

    def get_latest_active_job_status(self, kind: str) -> dict[str, Any] | None:
        """Return only the lightweight status of the newest active job in a single SQLite query."""
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT id,run_id,project_id,kind,status,phase,message,progress_json,error_json,"
                "created_at,updated_at,started_at,ended_at FROM jobs "
                "WHERE kind=? AND status IN ('queued','running') "
                "ORDER BY created_at DESC LIMIT 1",
                (str(kind),),
            ).fetchone()
        if row is None:
            return None
        return {
            "job_id": row["id"],
            "run_id": row["run_id"],
            "project_id": row["project_id"],
            "kind": row["kind"],
            "status": row["status"],
            "phase": row["phase"],
            "message": row["message"],
            "progress": _load(row["progress_json"], {}),
            "error": _load(row["error_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "started_at": row["started_at"],
            "ended_at": row["ended_at"],
        }

    def list_recent_job_alerts(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return active plus recently stopped jobs in 1 lightweight SQLite query (no result_json hydration)."""
        cap = max(1, min(100, int(limit or 20)))
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT id,run_id,project_id,kind,status,phase,message,progress_json,error_json,"
                "CASE WHEN LENGTH(request_json) <= 65536 THEN request_json ELSE NULL END AS req_json,"
                "created_at,updated_at,started_at,ended_at FROM jobs "
                "ORDER BY CASE WHEN status IN ('queued','running') THEN 0 ELSE 1 END ASC, "
                "COALESCE(updated_at, ended_at, created_at) DESC LIMIT ?",
                (cap,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            prog = _load(row["progress_json"], {})
            if not isinstance(prog, dict):
                prog = {}
            params = _load(row["req_json"], {}) if row["req_json"] else {}
            if not isinstance(params, dict):
                params = {}
            err = _load(row["error_json"])
            run_name = str(
                prog.get("run_name")
                or params.get("run_name")
                or params.get("name")
                or ""
            ).strip()
            out.append({
                "job_id": str(row["id"]),
                "run_id": row["run_id"],
                "project_id": row["project_id"],
                "kind": str(row["kind"] or ""),
                "status": str(row["status"] or ""),
                "phase": str(row["phase"] or ""),
                "message": str(row["message"] or ""),
                "run_name": run_name,
                "progress": {
                    k: prog[k] for k in ("percent", "epoch", "epochs", "stage", "run_name") if k in prog
                },
                "error": err,
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "started_at": row["started_at"],
                "ended_at": row["ended_at"],
            })
        return out

    def get_jobs_batch_summary(self, job_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
        """Fetch lightweight batch-status fields for many job IDs in 1 query (no detection row rehydration)."""
        clean_ids = list(dict.fromkeys(str(jid).strip() for jid in job_ids if jid and str(jid).strip()))
        if not clean_ids:
            return {}
        out: dict[str, dict[str, Any]] = {}
        missing_count_run_ids: dict[str, str] = {}
        with closing(self.connect()) as conn:
            for start in range(0, len(clean_ids), 250):
                chunk = clean_ids[start:start + 250]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"SELECT id,run_id,status,phase,message,progress_json,error_json,"
                    f"CASE WHEN LENGTH(result_json) <= 524288 THEN result_json ELSE NULL END AS result_json "
                    f"FROM jobs WHERE id IN ({placeholders})",
                    tuple(chunk),
                ).fetchall()
                for row in rows:
                    jid = str(row["id"])
                    res_doc = _load(row["result_json"]) if row["result_json"] else {}
                    if not isinstance(res_doc, dict):
                        res_doc = {}
                    slim_res: dict[str, Any] = {}
                    for k in (
                        "app_version", "detection_count",
                        "batch_geojson_compare_summary", "batch_geojson_compare_error",
                        "image_detection_zip_path", "image_detection_zip_error",
                        "yoloe_pass2_summary", "vlm_review_summary", "macro_recovery",
                        "vlm_recovery_summary", "recovery_verification",
                    ):
                        if k in res_doc:
                            slim_res[k] = res_doc[k]
                    st_low = str(row["status"] or "").lower()
                    if st_low == "completed" and slim_res.get("detection_count") is None and row["run_id"]:
                        missing_count_run_ids[str(row["run_id"])] = jid
                    out[jid] = {
                        "id": jid,
                        "run_id": row["run_id"],
                        "status": row["status"],
                        "phase": row["phase"],
                        "message": row["message"],
                        "progress": _load(row["progress_json"], {}),
                        "error": _load(row["error_json"]),
                        "result": slim_res,
                    }
            if missing_count_run_ids:
                rids = list(missing_count_run_ids.keys())
                counts_by_run: dict[str, int] = {rid: 0 for rid in rids}
                for start in range(0, len(rids), 250):
                    rchunk = rids[start:start + 250]
                    rph = ",".join("?" for _ in rchunk)
                    for crow in conn.execute(
                        f"SELECT run_id, COUNT(*) AS cnt FROM detections "
                        f"WHERE run_id IN ({rph}) AND retired_at IS NULL AND COALESCE(excluded, 0) = 0 "
                        f"GROUP BY run_id",
                        tuple(rchunk),
                    ).fetchall():
                        counts_by_run[str(crow["run_id"])] = int(crow["cnt"] or 0)
                for rid, jid in missing_count_run_ids.items():
                    if jid in out:
                        out[jid]["result"]["detection_count"] = counts_by_run.get(rid, 0)
        return out

    def get_latest_active_job(self, kind: str) -> dict[str, Any] | None:
        """Return the newest queued/running job of the requested worker kind."""
        with closing(self.connect()) as conn, conn:
            row = conn.execute(
                "SELECT id FROM jobs WHERE kind=? AND status IN ('queued','running') ORDER BY created_at DESC LIMIT 1",
                (str(kind),),
            ).fetchone()
        return self.get_job(row["id"]) if row else None

    def register_asset(self, project_id: str, asset: dict[str, Any]) -> str:
        """Execute register asset on ``SQLiteStore``."""
        raw_path = str(asset.get("asset_path") or asset.get("path") or "").strip()
        if not raw_path:
            raise ValueError("Asset path is required")
        try:
            path = str(Path(raw_path).expanduser().resolve())
        except (OSError, RuntimeError):
            path = os.path.abspath(os.path.expanduser(raw_path))
        digest = str(asset.get("sha256") or "").strip() or None
        now = _now()
        metadata = {k: v for k, v in asset.items() if k not in {"asset_path", "path", "sha256", "asset_id", "detections"}}
        with self.transaction() as conn:
            if digest:
                row = conn.execute("SELECT id FROM assets WHERE project_id=? AND sha256=?", (project_id, digest)).fetchone()
            else:
                row = conn.execute("SELECT id FROM assets WHERE project_id=? AND path=? AND sha256 IS NULL", (project_id, path)).fetchone()
            if row:
                asset_id = row["id"]
                conn.execute("UPDATE assets SET path=?,metadata_json=?,kind=? WHERE id=?", (path, _json(metadata), _asset_kind(asset), asset_id))
                return asset_id
            asset_id = str(uuid.uuid4())
            kind = _asset_kind(asset)
            calibration_state = "available" if asset.get("crs") or asset.get("registration_status") == "registered" else "unknown"
            conn.execute("INSERT INTO assets(id,project_id,path,sha256,kind,metadata_json,calibration_state,created_at) VALUES(?,?,?,?,?,?,?,?)",
                         (asset_id, project_id, path, digest, kind, _json(metadata), calibration_state, now))
            return asset_id

    def link_run_asset(self, run_id: str, asset_id: str, role: str, metadata: dict[str, Any] | None = None) -> None:
        """Execute link run asset on ``SQLiteStore``."""
        with self.transaction() as conn:
            run = conn.execute("SELECT project_id FROM runs WHERE id=?", (run_id,)).fetchone()
            asset = conn.execute("SELECT project_id FROM assets WHERE id=?", (asset_id,)).fetchone()
            if run is None or asset is None:
                raise StoreError("Both run and asset must exist before they can be linked")
            if run["project_id"] != asset["project_id"]:
                raise StoreError("A run can only link assets belonging to the same project")
            conn.execute(
                "INSERT INTO run_assets(run_id,asset_id,role,metadata_json,retired_at) VALUES(?,?,?,?,NULL) "
                "ON CONFLICT(run_id,asset_id,role) DO UPDATE SET metadata_json=excluded.metadata_json,retired_at=NULL",
                (run_id, asset_id, str(role), _json(metadata or {})),
            )

    def persist_inference_result(self, job_id: str, result: dict[str, Any], *,
                                 dispatch_owner: str | None = None) -> int:
        """Idempotently persist detections without erasing reviewer decisions or audit events."""
        if not isinstance(result, dict) or not isinstance(result.get("assets"), list):
            raise StoreError("Inference result must contain an assets list")
        if not result["assets"]:
            # This method reconciles a full authoritative snapshot. An empty payload
            # is more likely a failed/truncated worker response than an intentional
            # zero-asset run, and must never retire every saved detection.
            raise StoreError("Inference result snapshot contains no assets; refusing detection reconciliation")
        saved = 0
        now = _now()
        seen_detection_ids: set[str] = set()
        valid_review_states = {"pending", "approved", "rejected", "needs_review", "confirmed", "unclassified", "vlm_auto_reclassified"}
        with self.transaction() as conn:
            job = conn.execute(
                "SELECT id,project_id,run_id,kind,status,progress_json FROM jobs WHERE id=?", (job_id,)
            ).fetchone()
            if job is None or job["kind"] != "inference" or not job["run_id"]:
                raise StoreError(f"Inference job is not linked to a run: {job_id}")
            if job["status"] not in {"queued", "running", "completed"}:
                raise StoreError(f"Cannot persist inference results for a {job['status']} job")
            # Verify the claim before touching assets or detection snapshots.
            if dispatch_owner is not None:
                progress = _load(job["progress_json"], {})
                if (not dispatch_owner or job["status"] != "running"
                        or not isinstance(progress, dict)
                        or progress.get("dispatch_owner") != dispatch_owner):
                    raise StoreError(f"Worker claim is no longer active for job {job_id}")
            run_id, project_id = job["run_id"], job["project_id"]
            # A full inference result is a snapshot of the current detection set. Use a
            # temp table instead of a large NOT IN parameter list (solar sites can exceed
            # SQLite's host-parameter limit by many thousands of detections).
            conn.execute("CREATE TEMP TABLE IF NOT EXISTS current_detection_ids (id TEXT PRIMARY KEY)")
            conn.execute("CREATE TEMP TABLE IF NOT EXISTS current_run_assets (asset_id TEXT NOT NULL, role TEXT NOT NULL, PRIMARY KEY(asset_id,role))")
            conn.execute("CREATE TEMP TABLE IF NOT EXISTS protected_asset_ids (asset_id TEXT PRIMARY KEY)")
            conn.execute("DELETE FROM temp.current_detection_ids")
            conn.execute("DELETE FROM temp.current_run_assets")
            conn.execute("DELETE FROM temp.protected_asset_ids")
            run = conn.execute("SELECT project_id FROM runs WHERE id=?", (run_id,)).fetchone()
            if run is None or run["project_id"] != project_id:
                raise StoreError("Inference job and run project lineage is inconsistent")

            for asset in result["assets"]:
                if not isinstance(asset, dict):
                    raise StoreError("Inference result contains an invalid asset record")
                raw_path = str(asset.get("asset_path") or asset.get("path") or "").strip()
                if not raw_path:
                    raise StoreError("Inference result contains an asset without a path")
                asset_path = str(Path(raw_path).expanduser().resolve())
                digest = str(asset.get("sha256") or "").strip() or None
                if digest:
                    existing = conn.execute(
                        "SELECT id FROM assets WHERE project_id=? AND sha256=?", (project_id, digest)
                    ).fetchone()
                else:
                    existing = conn.execute(
                        "SELECT id FROM assets WHERE project_id=? AND path=? AND sha256 IS NULL",
                        (project_id, asset_path),
                    ).fetchone()
                metadata = {key: value for key, value in asset.items()
                            if key not in {"asset_path", "path", "sha256", "asset_id", "detections"}}
                calibration_state = (
                    "available" if asset.get("crs") or asset.get("registration_status") == "registered"
                    else "unknown"
                )
                if existing:
                    db_asset_id = existing["id"]
                    conn.execute(
                        "UPDATE assets SET path=?,metadata_json=?,calibration_state=?,kind=? WHERE id=?",
                        (asset_path, _json(metadata), calibration_state, _asset_kind(asset), db_asset_id),
                    )
                else:
                    db_asset_id = str(uuid.uuid4())
                    kind = _asset_kind(asset)
                    conn.execute(
                        "INSERT INTO assets(id,project_id,path,sha256,kind,metadata_json,calibration_state,created_at) "
                        "VALUES(?,?,?,?,?,?,?,?)",
                        (db_asset_id, project_id, asset_path, digest, kind, _json(metadata), calibration_state, now),
                    )

                role = "detail" if asset.get("detail_only") else "inference_input"
                run_asset_metadata = {
                    "display_asset_id": asset.get("asset_id"),
                    "coordinate_space": asset.get("coordinate_space"),
                    "source_type": asset.get("source_type"),
                    "registration_status": asset.get("registration_status"),
                    "registration_method": asset.get("registration_method"),
                    "registration_inliers": asset.get("registration_inliers"),
                    "registration_matches": asset.get("registration_matches"),
                    "registration_inlier_ratio": asset.get("registration_inlier_ratio"),
                    "registration_error": asset.get("registration_error"),
                    "registration_message": asset.get("registration_message"),
                    "crs": asset.get("crs"),
                    "crs_wkt": asset.get("crs_wkt"),
                    "transform": asset.get("transform"),
                    "width": asset.get("width"),
                    "height": asset.get("height"),
                }
                conn.execute(
                    "INSERT INTO run_assets(run_id,asset_id,role,metadata_json,retired_at) VALUES(?,?,?,?,NULL) "
                    "ON CONFLICT(run_id,asset_id,role) DO UPDATE SET metadata_json=excluded.metadata_json,retired_at=NULL",
                    (run_id, db_asset_id, role, _json(run_asset_metadata)),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO temp.current_run_assets(asset_id,role) VALUES(?,?)",
                    (db_asset_id, role),
                )
                asset_status = str(asset.get("status") or "").strip().lower()
                asset_failed = bool(asset.get("error")) or asset_status in {
                    "decode_error", "inference_error", "partial_error", "failed", "error", "unreadable"
                }
                if asset_failed:
                    # Failed assets remain linked for diagnostics, but their previous
                    # detections must not be retired merely because this attempt emitted none.
                    conn.execute("INSERT OR IGNORE INTO temp.protected_asset_ids(asset_id) VALUES(?)", (db_asset_id,))

                detections = asset.get("detections") or []
                if not isinstance(detections, list):
                    raise StoreError("Inference asset detections must be a list")
                for detection in detections:
                    if not isinstance(detection, dict):
                        raise StoreError("Inference result contains an invalid detection record")
                    detection_id = str(detection.get("id") or "").strip()
                    if not detection_id or len(detection_id) > 200:
                        raise StoreError("Inference detection identifier is missing or too long")
                    if detection_id in seen_detection_ids:
                        raise StoreError(f"Duplicate detection identifier in inference result: {detection_id}")
                    seen_detection_ids.add(detection_id)
                    conn.execute(
                        "INSERT OR IGNORE INTO temp.current_detection_ids(id) VALUES(?)",
                        (detection_id,),
                    )

                    index = int(detection.get("class_index", -1))
                    class_id = int(detection.get("class_id", -1))
                    confidence = float(detection.get("confidence", -1))
                    if not 0 <= index <= 40 or class_id < 0 or not 0.0 <= confidence <= 1.0:
                        raise StoreError(f"Detection violates the 41-class schema: {detection_id}")

                    polygon = detection.get("polygon") or []
                    # Option 2 may clip a raw-image detection against the orthomosaic
                    # boundary. The resulting valid map footprint can have 3–16 vertices;
                    # reviewer-authored/editable OBBs remain four-corner in the dedicated
                    # _validate_review_obb_polygon() path below.
                    if not isinstance(polygon, list) or not 3 <= len(polygon) <= 16:
                        raise StoreError(f"Detection {detection_id} must contain a polygon with 3–16 vertices")
                    normalized_polygon: list[list[float]] = []
                    for point in polygon:
                        if not isinstance(point, (list, tuple)) or len(point) != 2:
                            raise StoreError(f"Detection {detection_id} contains an invalid polygon coordinate")
                        x_value, y_value = float(point[0]), float(point[1])
                        if not math.isfinite(x_value) or not math.isfinite(y_value):
                            raise StoreError(f"Detection {detection_id} contains non-finite geometry")
                        normalized_polygon.append([x_value, y_value])

                    # Reject collapsed polygons while preserving valid clipped footprints.
                    polygon_area_twice = abs(sum(
                        normalized_polygon[index][0] * normalized_polygon[(index + 1) % len(normalized_polygon)][1]
                        - normalized_polygon[(index + 1) % len(normalized_polygon)][0] * normalized_polygon[index][1]
                        for index in range(len(normalized_polygon))
                    ))
                    if polygon_area_twice <= 1e-6:
                        raise StoreError(f"Detection {detection_id} polygon has zero area")

                    requested_review_status = str(detection.get("review_status") or "needs_review")
                    if requested_review_status not in valid_review_states:
                        raise StoreError(f"Detection {detection_id} has an unsupported review status")
                    if requested_review_status == "vlm_auto_reclassified":
                        requested_review_status = "needs_review"
                    geometry = {
                        "polygon": normalized_polygon,
                        "coordinate_space": asset.get("coordinate_space"),
                        "crs": asset.get("crs"),
                        "crs_wkt": asset.get("crs_wkt"),
                        "transform": asset.get("transform"),
                        "width": asset.get("width"),
                        "height": asset.get("height"),
                    }
                    standard_keys = {
                        "id", "class_index", "class_name", "class_display_name", "class_id",
                        "confidence", "polygon", "review_status", "notes",
                        "source_detection_id", "source_detection_aliases",
                        "logical_defect_id", "stitched_fragment_count", "stitched_source_ids", "stitch_method",
                    }
                    measurement = {
                        "detection_source": detection.get("detection_source"),
                        "source_image": detection.get("source_image"),
                        "source_id": detection.get("source_id"),
                        "source_detection_id": detection.get("source_detection_id"),
                        "source_detection_aliases": list(detection.get("source_detection_aliases") or []),
                        "logical_defect_id": detection.get("logical_defect_id"),
                        "stitched_fragment_count": int(detection.get("stitched_fragment_count") or 1),
                        "stitched_source_ids": list(detection.get("stitched_source_ids") or []),
                        "stitch_method": detection.get("stitch_method"),
                        "source_frame_id": detection.get("source_frame_id"),
                        "source_frame_aliases": list(detection.get("source_frame_aliases") or []),
                        "consensus_frame_count": int(detection.get("consensus_frame_count") or 0),
                        "consensus_promoted": bool(detection.get("consensus_promoted", False)),
                        "t_max_c": detection.get("t_max_c") if detection.get("t_max_c") is not None else ((detection.get("extra_measurement") or {}).get("t_max_c") if isinstance(detection.get("extra_measurement"), dict) else None),
                        "t_min_c": detection.get("t_min_c") if detection.get("t_min_c") is not None else ((detection.get("extra_measurement") or {}).get("t_min_c") if isinstance(detection.get("extra_measurement"), dict) else None),
                        "t_mean_c": detection.get("t_mean_c") if detection.get("t_mean_c") is not None else ((detection.get("extra_measurement") or {}).get("t_mean_c") if isinstance(detection.get("extra_measurement"), dict) else None),
                        "nearest_raw_images": list(detection.get("nearest_raw_images") or []),
                        "raw_image_markers": list(detection.get("raw_image_markers") or []),
                        **{k: detection[k] for k in ("radiometric_traceability", "reconciliation_state", "prior_scan_id", "prior_job_id", "prior_detection_id", "delta_t_change_c", "site_id", "scan_id") if k in detection and detection[k] is not None},
                        "t_hot_statistic_c": detection.get("t_hot_statistic_c") if detection.get("t_hot_statistic_c") is not None else ((detection.get("extra_measurement") or {}).get("t_hot_statistic_c") if isinstance(detection.get("extra_measurement"), dict) else None),
                        "t_ref_c": detection.get("t_ref_c") if detection.get("t_ref_c") is not None else ((detection.get("extra_measurement") or {}).get("t_ref_c") if isinstance(detection.get("extra_measurement"), dict) else None),
                        "delta_t_c": detection.get("delta_t_c") if detection.get("delta_t_c") is not None else ((detection.get("extra_measurement") or {}).get("delta_t_c") if isinstance(detection.get("extra_measurement"), dict) else None),
                        "measurement_state": detection.get("measurement_state") or ((detection.get("extra_measurement") or {}).get("measurement_state") if isinstance(detection.get("extra_measurement"), dict) else None),
                        "measurement_quality": detection.get("measurement_quality") or ((detection.get("extra_measurement") or {}).get("measurement_quality") if isinstance(detection.get("extra_measurement"), dict) else None),
                        "source_type": asset.get("source_type"),
                        "coordinate_space": asset.get("coordinate_space"),
                        "registration_method": asset.get("registration_method"),
                        "registration_status": asset.get("registration_status"),
                        "registration_inliers": asset.get("registration_inliers"),
                        "registration_matches": asset.get("registration_matches"),
                        "registration_inlier_ratio": asset.get("registration_inlier_ratio"),
                        "registration_error": asset.get("registration_error"),
                        "provenance": {
                            key: value for key, value in detection.items() if key not in standard_keys
                        },
                    }
                    cursor = conn.execute(
                        "INSERT INTO detections(id,run_id,asset_id,model_index,class_id,confidence,geometry_json,measurement_json,notes,review_status,created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?) "
                        "ON CONFLICT(id) DO UPDATE SET "
                        "asset_id=excluded.asset_id,model_index=excluded.model_index,class_id=excluded.class_id,"
                        "confidence=excluded.confidence,geometry_json=excluded.geometry_json,"
                        "measurement_json=excluded.measurement_json,"
                        "notes=CASE WHEN TRIM(COALESCE(detections.notes,''))<>'' THEN detections.notes ELSE excluded.notes END,"
                        "review_status=CASE WHEN detections.review_status IN ('pending','approved','rejected','confirmed','unclassified') "
                        "THEN detections.review_status ELSE excluded.review_status END,"
                        "retired_at=NULL "
                        "WHERE detections.run_id=excluded.run_id",
                        (detection_id, run_id, db_asset_id, index, class_id, confidence, _json(geometry),
                         _json(measurement), str(detection.get("notes") or ""), requested_review_status, now),
                    )
                    if cursor.rowcount != 1:
                        raise StoreError(f"Detection identifier belongs to a different run: {detection_id}")
                    saved += 1

            # Soft-retire run-input links missing from the new authoritative snapshot.
            # A link is retained when an asset was part of the attempt, including a
            # failed asset; it is retired only when it disappeared from the result.
            retired_asset_cursor = conn.execute(
                "UPDATE run_assets SET retired_at=? WHERE run_id=? AND retired_at IS NULL "
                "AND NOT EXISTS (SELECT 1 FROM temp.current_run_assets current "
                "WHERE current.asset_id=run_assets.asset_id AND current.role=run_assets.role)",
                (now, run_id),
            )
            retired_asset_link_count = max(int(retired_asset_cursor.rowcount or 0), 0)

            # Soft-retire detections omitted from a successful asset snapshot. Failed
            # assets are protected from reconciliation because an empty result for a
            # decode/inference failure is not evidence that earlier detections vanished.
            retired_cursor = conn.execute(
                "UPDATE detections SET retired_at=? "
                "WHERE run_id=? AND retired_at IS NULL "
                "AND NOT EXISTS (SELECT 1 FROM temp.current_detection_ids current "
                "WHERE current.id=detections.id) "
                "AND NOT EXISTS (SELECT 1 FROM temp.protected_asset_ids protected "
                "WHERE protected.asset_id=detections.asset_id)",
                (now, run_id),
            )
            retired_count = max(int(retired_cursor.rowcount or 0), 0)
            self._append_job_event(
                conn, job_id, "detections_reconciled", str(job["status"]),
                "persistence", "Inference detection snapshot persisted and reconciled.",
                {"saved_detection_count": saved, "retired_detection_count": retired_count,
                 "retired_asset_link_count": retired_asset_link_count,
                 "protected_failed_asset_count": conn.execute("SELECT COUNT(*) FROM temp.protected_asset_ids").fetchone()[0],
                 "current_detection_count": len(seen_detection_ids)},
                created_at=now,
            )
        return saved

    @staticmethod
    def _review_ready(job: Any, batch: bool) -> bool:
        """Only the automatic comparison step may write before terminal success."""
        if batch:
            return job["status"] == "running" and job["phase"] == "geojson_compare"
        return job["status"] == "completed"

    def get_review_asset_context(self, job_id: str, asset_path: str | Path, *, _batch_in_progress: bool = False) -> dict[str, Any]:
        """Verify that a source image belongs to a completed inference job."""
        job = self.get_job(job_id)
        if not job or job.get("kind") != "inference":
            raise StoreError("The supplied job is not an inference job")
        if not self._review_ready(job, _batch_in_progress) or not job.get("run_id"):
            raise StoreError("Missed-issue annotations can only be saved after inference has completed")
        target = Path(asset_path).expanduser().resolve(strict=True)
        with closing(self.connect()) as conn, conn:
            rows = conn.execute(
                "SELECT a.id AS asset_id,a.path,ra.role FROM run_assets ra "
                "JOIN assets a ON a.id=ra.asset_id WHERE ra.run_id=? AND ra.retired_at IS NULL",
                (job["run_id"],),
            ).fetchall()
        match = None
        for row in rows:
            try:
                candidate = Path(row["path"]).expanduser().resolve(strict=True)
            except (OSError, RuntimeError):
                logging.debug("Skipping stale or inaccessible persisted asset path %r during lookup.", row["path"], exc_info=True)
                continue
            if candidate == target:
                match = row
                break
        if match is None:
            raise StoreError("The selected image is not an input asset belonging to this inference run")
        return {
            "job_id": job_id, "run_id": job["run_id"], "project_id": job["project_id"],
            "asset_id": match["asset_id"], "asset_path": str(target), "role": match["role"],
        }


    def update_detection_diagnostics(self, job_id: str, detection_id: str, updates: dict[str, Any]) -> bool:
        """Merge missed-detection diagnosis, raw-frame presence checks, and temperatures into measurement_json."""
        if not updates:
            return False
        with self.transaction() as conn:
            job = conn.execute("SELECT run_id FROM jobs WHERE id=?", (str(job_id),)).fetchone()
            if job is None or not job["run_id"]:
                return False
            row = conn.execute(
                "SELECT id,measurement_json,notes FROM detections WHERE id=? AND run_id=?",
                (str(detection_id), str(job["run_id"])),
            ).fetchone()
            if row is None:
                return False
            meas = _load(row["measurement_json"], {})
            if not isinstance(meas, dict):
                meas = {}
            for k, v in updates.items():
                if v is not None:
                    meas[k] = v
            new_notes = str(row["notes"] or "")
            diag = updates.get("missed_diagnosis")
            if isinstance(diag, dict) and diag.get("reason_label"):
                tag = f"[Why missed: {diag['reason_label']}]"
                if "[Why missed:" not in new_notes:
                    new_notes = (f"{new_notes} {tag}".strip() if new_notes else tag)[:1000]
            conn.execute(
                "UPDATE detections SET measurement_json=?, notes=? WHERE id=?",
                (_json(meas), new_notes, str(detection_id)),
            )
            return True

    def record_reviewed_missed_issue(
        self, *, job_id: str, asset_id: str, dataset_id: str | None, annotation_id: str,
        model_index: int, class_id: int, class_name: str, class_display_name: str,
        polygon: list[list[float]], coordinate_space: str, width: int, height: int,
        sample_image_path: str | Path = "", sample_label_path: str | Path = "", notes: str = "",
        review_status: str = "confirmed",
        extra_measurement: dict[str, Any] | None = None,
        _batch_in_progress: bool = False,
    ) -> dict[str, Any]:
        """Persist one reviewer-created missed issue and expose it in the inference result."""
        if not 0 <= int(model_index) <= 40:
            raise StoreError("Missed-issue class index is outside the canonical 41-class range")
        if len(polygon) != 4 or int(width) < 1 or int(height) < 1:
            raise StoreError("Missed-issue OBB or source-image dimensions are invalid")
        effective_status = (
            str(review_status)
            if str(review_status or "") in {"confirmed", "needs_review", "rejected", "unclassified"}
            else "confirmed"
        )
        diag_info = (extra_measurement or {}).get("missed_diagnosis") if isinstance(extra_measurement, dict) else None
        if isinstance(diag_info, dict) and diag_info.get("reason_label") and "[Why missed:" not in str(notes or ""):
            tag = f"[Why missed: {diag_info['reason_label']}]"
            notes = (f"{str(notes or '').strip()} {tag}".strip())[:1000]
        now = _now()
        sample_image = str(Path(sample_image_path).resolve()) if str(sample_image_path or "").strip() else ""
        sample_label = str(Path(sample_label_path).resolve()) if str(sample_label_path or "").strip() else ""
        eff_dataset_id = str(dataset_id).strip() if dataset_id is not None and str(dataset_id).strip() else None
        record_id = str(uuid.uuid4())
        with self.transaction() as conn:
            job = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if job is None or job["kind"] != "inference" or not self._review_ready(job, _batch_in_progress) or not job["run_id"]:
                raise StoreError("The inference job is not complete or is no longer available")
            run_id, project_id = job["run_id"], job["project_id"]
            linked = conn.execute(
                "SELECT 1 FROM run_assets WHERE run_id=? AND asset_id=? AND retired_at IS NULL", (run_id, asset_id)
            ).fetchone()
            if linked is None:
                raise StoreError("The selected source asset is not linked to this inference run")
            if eff_dataset_id is not None:
                dataset = conn.execute(
                    "SELECT id FROM datasets WHERE id=? AND project_id=?", (eff_dataset_id, project_id)
                ).fetchone()
                if dataset is None:
                    raise StoreError("The reviewed missed-issues dataset is not registered in this project")
                conn.execute(
                    "INSERT INTO run_datasets(run_id,dataset_id,role,metadata_json,created_at) VALUES(?,?,?,?,?) "
                    "ON CONFLICT(run_id,dataset_id,role) DO UPDATE SET metadata_json=excluded.metadata_json",
                    (run_id, eff_dataset_id, "reviewed_missed_issues",
                     _json({"source_job_id": job_id, "training_only": True}), now),
                )

            existing = conn.execute(
                "SELECT * FROM review_annotations WHERE job_id=? AND asset_id=? AND client_annotation_id=?",
                (job_id, asset_id, annotation_id),
            ).fetchone()
            unchanged_existing = False
            if existing:
                record_id = existing["id"]
                old_value = {
                    "model_index": existing["model_index"],
                    "class_id": existing["class_id"],
                    "source_polygon": _load(existing["source_polygon_json"], []),
                    "notes": existing["notes"],
                    "sample_image_path": existing["sample_image_path"],
                    "sample_label_path": existing["sample_label_path"],
                }
                unchanged_existing = (
                    int(existing["model_index"]) == int(model_index)
                    and int(existing["class_id"]) == int(class_id)
                    and old_value["source_polygon"] == polygon
                    and str(existing["coordinate_space"]) == str(coordinate_space)
                    and int(existing["source_width"]) == int(width)
                    and int(existing["source_height"]) == int(height)
                    and str(existing["sample_image_path"]) == sample_image
                    and str(existing["sample_label_path"]) == sample_label
                    and str(existing["notes"]) == str(notes or "")
                    and str(existing["review_status"]) == effective_status
                    and existing["dataset_id"] == eff_dataset_id
                )
                if not unchanged_existing:
                    conn.execute(
                        "UPDATE review_annotations SET dataset_id=?,model_index=?,class_id=?,source_polygon_json=?,"
                        "coordinate_space=?,source_width=?,source_height=?,sample_image_path=?,sample_label_path=?,"
                        "notes=?,review_status=?,updated_at=? WHERE id=?",
                        (eff_dataset_id, int(model_index), int(class_id), _json(polygon), coordinate_space,
                         int(width), int(height), sample_image, sample_label, str(notes or ""), effective_status, now, record_id),
                    )
                    action = "update_missed_issue_training_sample"
            else:
                old_value = None
                conn.execute(
                    "INSERT INTO review_annotations(id,project_id,run_id,job_id,asset_id,dataset_id,client_annotation_id,"
                    "model_index,class_id,source_polygon_json,coordinate_space,source_width,source_height,"
                    "sample_image_path,sample_label_path,notes,review_status,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (record_id, project_id, run_id, job_id, asset_id, eff_dataset_id, annotation_id,
                     int(model_index), int(class_id), _json(polygon), coordinate_space, int(width), int(height),
                     sample_image, sample_label, str(notes or ""), effective_status, now, now),
                )
                action = "add_missed_issue_training_sample"

            # The same manual OBB is also added to the run's persistent detections so it
            # survives reload and can participate in reviewed GeoJSON when georeferenced.
            geometry = {"polygon": polygon, "coordinate_space": coordinate_space,
                        "width": int(width), "height": int(height)}
            prev_det_meas_row = conn.execute(
                "SELECT measurement_json FROM detections WHERE id=? AND run_id=?", (annotation_id, run_id)
            ).fetchone()
            prev_meas = _load(prev_det_meas_row["measurement_json"], {}) if prev_det_meas_row else {}
            measurement = {
                **(prev_meas if isinstance(prev_meas, dict) else {}),
                **(extra_measurement if isinstance(extra_measurement, dict) else {}),
                "detection_source": "reviewer_manual",
                "reviewed_missed_issue": True,
                "edited": bool(existing and not unchanged_existing),
                "sample_image_path": sample_image,
                "sample_label_path": sample_label,
            }
            det = conn.execute("SELECT run_id FROM detections WHERE id=?", (annotation_id,)).fetchone()
            if det and det["run_id"] != run_id:
                raise StoreError("The manual annotation identifier is already used by another inference run")
            conn.execute(
                "INSERT INTO detections(id,run_id,asset_id,model_index,class_id,confidence,geometry_json,"
                "measurement_json,notes,review_status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET asset_id=excluded.asset_id,model_index=excluded.model_index,"
                "class_id=excluded.class_id,confidence=excluded.confidence,geometry_json=excluded.geometry_json,"
                "measurement_json=excluded.measurement_json,notes=excluded.notes,review_status=excluded.review_status,"
                "retired_at=NULL,excluded_at=NULL",
                (annotation_id, run_id, asset_id, int(model_index), int(class_id), 1.0,
                 _json(geometry), _json(measurement), str(notes or ""), effective_status, now),
            )

            # Keep the durable job result in sync with the database detection record.
            result = _load(job["result_json"], {})
            assets = result.get("assets") if isinstance(result, dict) else None
            asset_path_row = conn.execute("SELECT path FROM assets WHERE id=?", (asset_id,)).fetchone()
            if not isinstance(assets, list) or asset_path_row is None:
                raise StoreError("The completed inference result no longer contains its source assets")
            target_path = str(Path(asset_path_row["path"]).expanduser().resolve())
            target_asset = None
            for item in assets:
                raw_item_path = str(item.get("asset_path") or item.get("path") or "").strip()
                if not raw_item_path:
                    continue
                try:
                    if str(Path(raw_item_path).expanduser().resolve()) == target_path:
                        target_asset = item
                        break
                except (OSError, RuntimeError):
                    logging.debug("Skipping inaccessible asset path while resolving a detection edit.", exc_info=True)
                    continue
            if target_asset is None:
                raise StoreError("The selected image is missing from the completed inference result")
            detection_payload = {
                "id": annotation_id, "class_index": int(model_index), "class_id": int(class_id),
                "class_name": str(class_name), "class_display_name": ("Suspected Crack Module" if str(class_name) == "potential_induced_degradation" else str(class_display_name)),
                "confidence": 1.0, "polygon": polygon, "review_status": effective_status,
                "notes": str(notes or ""), "detection_source": "reviewer_manual",
                "source_image": Path(target_path).name, "manual": True, "saved_to_training": True,
                "nearest_raw_images": list(measurement.get("nearest_raw_images") or []),
                "raw_image_markers": list(measurement.get("raw_image_markers") or []),
                "t_max_c": measurement.get("t_max_c"),
                "t_min_c": measurement.get("t_min_c"),
                "t_mean_c": measurement.get("t_mean_c"),
                "delta_t_c": measurement.get("delta_t_c"),
            }
            if result.get("detections_compacted") is True:
                # The detections table already holds the manual box. Never embed
                # a partial list that would suppress model-detection rehydration.
                target_asset.pop("detections", None)
                count = conn.execute(
                    "SELECT COUNT(*) FROM detections WHERE run_id=? AND asset_id=? AND retired_at IS NULL",
                    (run_id, asset_id),
                ).fetchone()[0]
                target_asset["detection_count"] = int(count)
            else:
                detections = target_asset.setdefault("detections", [])
                previous_index = next((i for i, item in enumerate(detections)
                                       if str(item.get("id")) == annotation_id), None)
                if previous_index is None:
                    detections.append(detection_payload)
                else:
                    detections[previous_index] = detection_payload
                target_asset["detection_count"] = len(detections)
            conn.execute("UPDATE jobs SET result_json=?,updated_at=? WHERE id=?",
                         (_json(result), now, job_id))

            new_value = {"model_index": int(model_index), "class_id": int(class_id),
                         "source_polygon": polygon, "sample_image_path": sample_image,
                         "sample_label_path": sample_label, "notes": str(notes or "")}
            if not unchanged_existing:
                conn.execute(
                    "INSERT INTO review_annotation_events(id,annotation_id,action,old_value_json,new_value_json,created_at) "
                    "VALUES(?,?,?,?,?,?)",
                    (str(uuid.uuid4()), record_id, action, _json(old_value) if old_value is not None else None,
                     _json(new_value), now),
                )
        return {"notes": notes, "id": record_id, "detection_id": annotation_id, "job_id": job_id,
                "run_id": run_id, "project_id": project_id, "asset_id": asset_id,
                "dataset_id": dataset_id, "sample_image_path": sample_image,
                "sample_label_path": sample_label, "status": effective_status, "updated_at": now}

    def record_vlm_macro_detections(
        self,
        *,
        job_id: str,
        asset_id: str,
        detections: list[dict[str, Any]],
        notes: str = "",
        source: str = "vlm_macro_scanner",
    ) -> dict[str, Any]:
        """Atomically persist operator-approved scanner detections into SQLite & job result."""
        if source not in {"vlm_macro_scanner", "vlm_micro_scanner"}:
            raise StoreError("Invalid scanner source")
        if not isinstance(detections, list) or not detections:
            return {"job_id": job_id, "inserted_count": 0, "detection_ids": []}
        now = _now()
        inserted_ids: list[str] = []
        with self.transaction() as conn:
            job = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if job is None or job["kind"] != "inference" or job["status"] != "completed" or not job["run_id"]:
                raise StoreError("The inference job is not complete or is no longer available")
            run_id = str(job["run_id"])
            project_id = str(job["project_id"])
            asset_row = None
            if asset_id:
                asset_row = conn.execute(
                    "SELECT a.id, a.path, a.metadata_json FROM assets a "
                    "JOIN run_assets ra ON ra.asset_id = a.id "
                    "WHERE a.id=? AND a.project_id=? AND ra.run_id=? AND ra.retired_at IS NULL",
                    (asset_id, project_id, run_id),
                ).fetchone()
            if asset_row is None:
                if asset_id:
                    raise StoreError("The specified asset is not linked to this inference run")
                asset_row = conn.execute(
                    "SELECT a.id, a.path, a.metadata_json FROM run_assets ra JOIN assets a ON a.id=ra.asset_id "
                    "WHERE ra.run_id=? AND a.project_id=? AND ra.retired_at IS NULL ORDER BY a.created_at ASC LIMIT 1",
                    (run_id, project_id),
                ).fetchone()
            if asset_row is None:
                raise StoreError("No linked source asset found for this inference run")
            eff_asset_id = str(asset_row["id"])
            target_path = str(Path(str(asset_row["path"])).expanduser().resolve(strict=False))
            asset_meta = _load(asset_row["metadata_json"], {})
            if not isinstance(asset_meta, dict):
                asset_meta = {}
            nat_w = int(asset_meta.get("width") or 0)
            nat_h = int(asset_meta.get("height") or 0)

            result = _load(job["result_json"], {})
            assets = result.get("assets") if isinstance(result, dict) else None
            target_asset = None
            if isinstance(assets, list):
                for a_item in assets:
                    if not isinstance(a_item, dict):
                        continue
                    raw_p = str(a_item.get("asset_path") or a_item.get("path") or "").strip()
                    if raw_p and str(Path(raw_p).expanduser().resolve(strict=False)) == target_path:
                        target_asset = a_item
                        break
                if target_asset is None and assets:
                    target_asset = assets[0]
            if target_asset is not None:
                nat_w = nat_w or int(target_asset.get("width") or 0)
                nat_h = nat_h or int(target_asset.get("height") or 0)
            coord_space = str((target_asset or {}).get("coordinate_space") or ("georeferenced" if asset_meta.get("crs") else "image_pixels"))
            is_compacted = bool(isinstance(result, dict) and result.get("detections_compacted") is True)
            det_list_ref = None if (is_compacted or target_asset is None) else target_asset.setdefault("detections", [])
            det_index_by_id = (
                {str(d.get("id")): i for i, d in enumerate(det_list_ref) if isinstance(d, dict) and d.get("id")}
                if det_list_ref is not None else {}
            )

            micro_index = None
            if source == "vlm_micro_scanner":
                from .vlm_micro_scan import active_defect_index
                micro_index = active_defect_index(conn, run_id, eff_asset_id)

            for item in detections:
                model_index = int(item["model_index"])
                class_id = int(item["class_id"])
                class_name = str(item["class_name"])
                class_display_name = str(item.get("class_display_name") or class_name)
                polygon = [[float(p[0]), float(p[1])] for p in (item.get("polygon") or [])]
                if not 0 <= model_index <= 40:
                    raise StoreError(f"Macro detection class index {model_index} is outside the canonical 41-class range")
                if len(polygon) != 4:
                    raise StoreError("Scanner detection polygon must have 4 vertices")
                if micro_index is not None:
                    if nat_w <= 0 or nat_h <= 0 or any(
                        not math.isfinite(x) or not math.isfinite(y) or not (0 <= x <= nat_w and 0 <= y <= nat_h)
                        for x,y in polygon
                    ):
                        raise StoreError("Micro detection polygon lies outside the source asset")
                    if micro_index.overlaps(polygon):
                        continue
                conf_raw = float(item.get("confidence", 0.70))
                if not math.isfinite(conf_raw):
                    raise StoreError("Macro detection confidence must be finite")
                conf = min(1.0, max(0.0, conf_raw))
                det_id = str(item.get("id") or f"vlm-macro-{uuid.uuid4().hex[:12]}")
                rationale = str(item.get("rationale") or notes or "Approved VLM Macro Scanner detection")[:1000]
                vlm_model = str(item.get("vlm_model") or "")
                rev_st = str(item.get("review_status") or "needs_review").strip().lower()
                if micro_index is not None or rev_st not in {"confirmed", "needs_review", "rejected", "unclassified"}:
                    rev_st = "needs_review"

                prev_det = conn.execute("SELECT run_id FROM detections WHERE id=?", (det_id,)).fetchone()
                if micro_index is not None and prev_det is not None:
                    continue
                if prev_det is not None and str(prev_det["run_id"]) != run_id:
                    det_id = f"vlm-macro-{uuid.uuid4().hex[:12]}"

                geometry = {"polygon": polygon, "coordinate_space": coord_space, "width": nat_w, "height": nat_h}
                measurement = {
                    "detection_source": source,
                    "proposal_score": float(item.get("proposal_score", 0.0) or 0.0),
                    "macro_scan_mode": str(item.get("macro_scan_mode") or "fast"),
                    "macro_scan_status": str(item.get("macro_scan_status") or "completed"),
                    "macro_scan_coverage_pct": float(item.get("macro_scan_coverage_pct", 100.0) or 100.0),
                    "macro_scan_elapsed_ms": float(item.get("macro_scan_elapsed_ms", 0.0) or 0.0),
                    "vlm_reviewed": True,
                    "vlm_changed": False,
                    "vlm_action": "micro_detected" if source == "vlm_micro_scanner" else "macro_detected",
                    "vlm_confidence": conf,
                    "vlm_model": vlm_model,
                    "vlm_rationale": rationale,
                    "measurement_state": "unavailable",
                }
                conn.execute(
                    "INSERT INTO detections(id,run_id,asset_id,model_index,class_id,confidence,geometry_json,"
                    "measurement_json,notes,review_status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(id) DO UPDATE SET asset_id=excluded.asset_id,model_index=excluded.model_index,"
                    "class_id=excluded.class_id,confidence=excluded.confidence,geometry_json=excluded.geometry_json,"
                    "measurement_json=excluded.measurement_json,notes=excluded.notes,review_status=excluded.review_status,"
                    "retired_at=NULL,excluded_at=NULL",
                    (det_id, run_id, eff_asset_id, model_index, class_id, conf, _json(geometry), _json(measurement), rationale, rev_st, now),
                )
                conn.execute(
                    "INSERT INTO review_events(id,detection_id,action,old_value_json,new_value_json,created_at) VALUES(?,?,?,?,?,?)",
                    (
                        str(uuid.uuid4()),
                        det_id,
                        "add_vlm_micro_detection" if source == "vlm_micro_scanner" else "add_vlm_macro_detection",
                        None,
                        _json({"model_index": model_index, "class_id": class_id, "class_name": class_name, "polygon": polygon, "confidence": conf, "rationale": rationale}),
                        now,
                    ),
                )
                if det_list_ref is not None:
                    det_payload = {
                        "id": det_id,
                        "class_index": model_index,
                        "class_id": class_id,
                        "class_name": class_name,
                        "class_display_name": class_display_name,
                        "confidence": conf,
                        "polygon": polygon,
                        "review_status": rev_st,
                        "notes": rationale,
                        "detection_source": source,
                        "source_image": Path(target_path).name,
                        "vlm_reviewed": True,
                        "vlm_changed": False,
                        "vlm_action": "micro_detected" if source == "vlm_micro_scanner" else "macro_detected",
                        "vlm_confidence": conf,
                        "vlm_model": vlm_model,
                        "vlm_rationale": rationale,
                    }
                    prev_i = det_index_by_id.get(det_id)
                    if prev_i is None:
                        det_index_by_id[det_id] = len(det_list_ref)
                        det_list_ref.append(det_payload)
                    else:
                        det_list_ref[prev_i] = det_payload
                inserted_ids.append(det_id)
                if micro_index is not None:
                    micro_index.add(polygon)

            active_total = int(
                conn.execute(
                    "SELECT COUNT(*) FROM detections WHERE run_id=? AND retired_at IS NULL AND excluded_at IS NULL",
                    (run_id,),
                ).fetchone()[0]
            )
            if isinstance(result, dict):
                if target_asset is not None:
                    target_asset["detection_count"] = (
                        len(det_list_ref) if det_list_ref is not None else active_total
                    )
                result["detection_count"] = active_total
                result["persisted_detection_count"] = active_total
                conn.execute("UPDATE jobs SET result_json=?, updated_at=? WHERE id=?", (_json(result), now, job_id))
        return {
            "job_id": job_id,
            "run_id": run_id,
            "asset_id": eff_asset_id,
            "inserted_count": len(inserted_ids),
            "detection_ids": inserted_ids,
            "active_detection_count": active_total,
        }


    def record_reviewed_missed_issues_bulk(
        self,
        *,
        job_id: str,
        asset_id: str,
        items: list[dict[str, Any]],
        _batch_in_progress: bool = False,
    ) -> list[dict[str, Any]]:
        """Persist a batch of GeoJSON-imported missed or matched issues in a single SQLite transaction."""
        # HR-63-BATCH-PERF: Collapses hundreds of per-feature SQLite fsync commits & result_json rewrites into 1 commit.
        if not items:
            return []
        now = _now()
        out_records: list[dict[str, Any]] = []
        with self.transaction() as conn:
            job = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if job is None or job["kind"] != "inference" or not self._review_ready(job, _batch_in_progress) or not job["run_id"]:
                raise StoreError("The inference job is not complete or is no longer available")
            run_id, project_id = str(job["run_id"]), str(job["project_id"])
            linked = conn.execute(
                "SELECT 1 FROM run_assets WHERE run_id=? AND asset_id=? AND retired_at IS NULL", (run_id, asset_id)
            ).fetchone()
            if linked is None:
                raise StoreError("The selected source asset is not linked to this inference run")
            asset_path_row = conn.execute("SELECT path FROM assets WHERE id=?", (asset_id,)).fetchone()
            result = _load(job["result_json"], {})
            assets = result.get("assets") if isinstance(result, dict) else None
            if not isinstance(assets, list) or asset_path_row is None:
                raise StoreError("The completed inference result no longer contains its source assets")
            target_path = str(Path(asset_path_row["path"]).expanduser().resolve())
            target_asset = None
            for a_item in assets:
                raw_item_path = str(a_item.get("asset_path") or a_item.get("path") or "").strip()
                if not raw_item_path:
                    continue
                try:
                    if str(Path(raw_item_path).expanduser().resolve()) == target_path:
                        target_asset = a_item
                        break
                except (OSError, RuntimeError):
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/store.py:3800", exc_info=True)
                    continue
            if target_asset is None:
                raise StoreError("The selected image is missing from the completed inference result")

            verified_datasets: set[str] = set()
            is_compacted = bool(result.get("detections_compacted") is True)
            det_list_ref = None if is_compacted else target_asset.setdefault("detections", [])
            det_index_by_id = (
                {str(d.get("id")): idx for idx, d in enumerate(det_list_ref) if isinstance(d, dict) and d.get("id")}
                if det_list_ref is not None else {}
            )

            for entry in items:
                model_index = int(entry["model_index"])
                class_id = int(entry["class_id"])
                class_name = str(entry["class_name"])
                class_display_name = str(entry["class_display_name"])
                polygon = entry["polygon"]
                coordinate_space = str(entry["coordinate_space"])
                width = int(entry["width"])
                height = int(entry["height"])
                annotation_id = str(entry["annotation_id"])
                dataset_id = str(entry["dataset_id"])
                notes = str(entry.get("notes") or "")
                review_status = str(entry.get("review_status") or "confirmed")
                extra_measurement = entry.get("extra_measurement")
                if not 0 <= model_index <= 40:
                    raise StoreError("Missed-issue class index is outside the canonical 41-class range")
                if len(polygon) != 4 or width < 1 or height < 1:
                    raise StoreError("Missed-issue OBB or source-image dimensions are invalid")
                effective_status = (
                    review_status if review_status in {"confirmed", "needs_review", "rejected", "unclassified"} else "confirmed"
                )
                diag_info = (extra_measurement or {}).get("missed_diagnosis") if isinstance(extra_measurement, dict) else None
                if isinstance(diag_info, dict) and diag_info.get("reason_label") and "[Why missed:" not in notes:
                    notes = (f"{notes.strip()} [Why missed: {diag_info['reason_label']}]".strip())[:1000]
                sample_image = str(Path(entry["sample_image_path"]).resolve())
                sample_label = str(Path(entry["sample_label_path"]).resolve())

                if dataset_id not in verified_datasets:
                    ds_row = conn.execute(
                        "SELECT id FROM datasets WHERE id=? AND project_id=?", (dataset_id, project_id)
                    ).fetchone()
                    if ds_row is None:
                        raise StoreError("The reviewed missed-issues dataset is not registered in this project")
                    conn.execute(
                        "INSERT INTO run_datasets(run_id,dataset_id,role,metadata_json,created_at) VALUES(?,?,?,?,?) "
                        "ON CONFLICT(run_id,dataset_id,role) DO UPDATE SET metadata_json=excluded.metadata_json",
                        (run_id, dataset_id, "reviewed_missed_issues",
                         _json({"source_job_id": job_id, "training_only": True}), now),
                    )
                    verified_datasets.add(dataset_id)

                record_id = str(uuid.uuid4())
                existing = conn.execute(
                    "SELECT * FROM review_annotations WHERE job_id=? AND asset_id=? AND client_annotation_id=?",
                    (job_id, asset_id, annotation_id),
                ).fetchone()
                unchanged_existing = False
                if existing:
                    record_id = str(existing["id"])
                    old_value = {
                        "model_index": existing["model_index"],
                        "class_id": existing["class_id"],
                        "source_polygon": _load(existing["source_polygon_json"], []),
                        "notes": existing["notes"],
                        "sample_image_path": existing["sample_image_path"],
                        "sample_label_path": existing["sample_label_path"],
                    }
                    unchanged_existing = (
                        int(existing["model_index"]) == model_index
                        and int(existing["class_id"]) == class_id
                        and old_value["source_polygon"] == polygon
                        and str(existing["coordinate_space"]) == coordinate_space
                        and int(existing["source_width"]) == width
                        and int(existing["source_height"]) == height
                        and str(existing["sample_image_path"]) == sample_image
                        and str(existing["sample_label_path"]) == sample_label
                        and str(existing["notes"]) == notes
                        and str(existing["review_status"]) == effective_status
                        and str(existing["dataset_id"]) == dataset_id
                    )
                    if not unchanged_existing:
                        conn.execute(
                            "UPDATE review_annotations SET dataset_id=?,model_index=?,class_id=?,source_polygon_json=?,"
                            "coordinate_space=?,source_width=?,source_height=?,sample_image_path=?,sample_label_path=?,"
                            "notes=?,review_status=?,updated_at=? WHERE id=?",
                            (dataset_id, model_index, class_id, _json(polygon), coordinate_space,
                             width, height, sample_image, sample_label, notes, effective_status, now, record_id),
                        )
                        action = "update_missed_issue_training_sample"
                else:
                    old_value = None
                    conn.execute(
                        "INSERT INTO review_annotations(id,project_id,run_id,job_id,asset_id,dataset_id,client_annotation_id,"
                        "model_index,class_id,source_polygon_json,coordinate_space,source_width,source_height,"
                        "sample_image_path,sample_label_path,notes,review_status,created_at,updated_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (record_id, project_id, run_id, job_id, asset_id, dataset_id, annotation_id,
                         model_index, class_id, _json(polygon), coordinate_space, width, height,
                         sample_image, sample_label, notes, effective_status, now, now),
                    )
                    action = "add_missed_issue_training_sample"

                geometry = {"polygon": polygon, "coordinate_space": coordinate_space, "width": width, "height": height}
                prev_det_row = conn.execute(
                    "SELECT run_id, measurement_json FROM detections WHERE id=?", (annotation_id,)
                ).fetchone()
                if prev_det_row and str(prev_det_row["run_id"]) != run_id:
                    raise StoreError("The manual annotation identifier is already used by another inference run")
                prev_meas = _load(prev_det_row["measurement_json"], {}) if prev_det_row else {}
                measurement = {
                    **(prev_meas if isinstance(prev_meas, dict) else {}),
                    **(extra_measurement if isinstance(extra_measurement, dict) else {}),
                    "detection_source": "reviewer_manual",
                    "reviewed_missed_issue": True,
                    "edited": bool(existing and not unchanged_existing),
                    "sample_image_path": sample_image,
                    "sample_label_path": sample_label,
                }
                conn.execute(
                    "INSERT INTO detections(id,run_id,asset_id,model_index,class_id,confidence,geometry_json,"
                    "measurement_json,notes,review_status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(id) DO UPDATE SET asset_id=excluded.asset_id,model_index=excluded.model_index,"
                    "class_id=excluded.class_id,confidence=excluded.confidence,geometry_json=excluded.geometry_json,"
                    "measurement_json=excluded.measurement_json,notes=excluded.notes,review_status=excluded.review_status,"
                    "retired_at=NULL,excluded_at=NULL",
                    (annotation_id, run_id, asset_id, model_index, class_id, 1.0,
                     _json(geometry), _json(measurement), notes, effective_status, now),
                )
                if det_list_ref is not None:
                    detection_payload = {
                        "id": annotation_id, "class_index": model_index, "class_id": class_id,
                        "class_name": class_name,
                        "class_display_name": ("Suspected Crack Module" if class_name == "potential_induced_degradation" else class_display_name),
                        "confidence": 1.0, "polygon": polygon, "review_status": effective_status,
                        "notes": notes, "detection_source": "reviewer_manual",
                        "source_image": Path(target_path).name, "manual": True, "saved_to_training": True,
                        "nearest_raw_images": list(measurement.get("nearest_raw_images") or []),
                        "raw_image_markers": list(measurement.get("raw_image_markers") or []),
                        "t_max_c": measurement.get("t_max_c"),
                        "t_min_c": measurement.get("t_min_c"),
                        "t_mean_c": measurement.get("t_mean_c"),
                        "delta_t_c": measurement.get("delta_t_c"),
                    }
                    prev_i = det_index_by_id.get(annotation_id)
                    if prev_i is None:
                        det_index_by_id[annotation_id] = len(det_list_ref)
                        det_list_ref.append(detection_payload)
                    else:
                        det_list_ref[prev_i] = detection_payload
                if not unchanged_existing:
                    new_value = {"model_index": model_index, "class_id": class_id,
                                 "source_polygon": polygon, "sample_image_path": sample_image,
                                 "sample_label_path": sample_label, "notes": notes}
                    conn.execute(
                        "INSERT INTO review_annotation_events(id,annotation_id,action,old_value_json,new_value_json,created_at) "
                        "VALUES(?,?,?,?,?,?)",
                        (str(uuid.uuid4()), record_id, action, _json(old_value) if old_value is not None else None,
                         _json(new_value), now),
                    )
                out_records.append({
                    "notes": notes, "id": record_id, "detection_id": annotation_id, "job_id": job_id,
                    "run_id": run_id, "project_id": project_id, "asset_id": asset_id,
                    "dataset_id": dataset_id, "sample_image_path": sample_image,
                    "sample_label_path": sample_label, "status": effective_status, "updated_at": now,
                })

            if is_compacted:
                target_asset.pop("detections", None)
                count = conn.execute(
                    "SELECT COUNT(*) FROM detections WHERE run_id=? AND asset_id=? AND retired_at IS NULL",
                    (run_id, asset_id),
                ).fetchone()[0]
                target_asset["detection_count"] = int(count)
            elif det_list_ref is not None:
                target_asset["detection_count"] = len(det_list_ref)
            conn.execute("UPDATE jobs SET result_json=?,updated_at=? WHERE id=?", (_json(result), now, job_id))
        return out_records

    def retire_detections_bulk(
        self,
        job_id: str,
        detection_ids: list[str],
        *,
        _batch_in_progress: bool = False,
    ) -> int:
        """Retire multiple detections in one SQLite transaction and update `result_json` once."""
        clean_ids = [str(x).strip() for x in detection_ids if str(x or "").strip()]
        if not clean_ids:
            return 0
        now = _now()
        retired_total = 0
        with self.transaction() as conn:
            job = conn.execute(
                "SELECT id,project_id,run_id,kind,status,phase,result_json FROM jobs WHERE id=?", (job_id,)
            ).fetchone()
            if job is None or job["kind"] != "inference" or not self._review_ready(job, _batch_in_progress) or not job["run_id"]:
                raise StoreError("Detection deletion requires a completed inference job")
            run_id = str(job["run_id"])
            for b_start in range(0, len(clean_ids), 200):
                chunk = clean_ids[b_start:b_start + 200]
                ph = ",".join("?" for _ in chunk)
                conn.execute(
                    f"DELETE FROM review_annotations WHERE job_id=? AND client_annotation_id IN ({ph})",
                    [job_id, *chunk],
                )
                active_rows = conn.execute(
                    f"SELECT id FROM detections WHERE run_id=? AND retired_at IS NULL AND id IN ({ph})",
                    [run_id, *chunk],
                ).fetchall()
                if active_rows:
                    act_ids = [str(r["id"]) for r in active_rows]
                    ph_a = ",".join("?" for _ in act_ids)
                    conn.execute(
                        f"UPDATE detections SET retired_at=?,excluded_at=COALESCE(excluded_at,?) WHERE run_id=? AND id IN ({ph_a})",
                        [now, now, run_id, *act_ids],
                    )
                    conn.executemany(
                        "INSERT INTO review_events(id,detection_id,action,old_value_json,new_value_json,created_at) VALUES(?,?,?,?,?,?)",
                        [(str(uuid.uuid4()), did, "delete_detection", _json({"retired_at": None}), _json({"retired_at": now}), now) for did in act_ids],
                    )
                    retired_total += len(act_ids)

            result = _load(job["result_json"], {})
            if isinstance(result, dict):
                id_set = set(clean_ids)
                changed = False
                for coll_key in ("assets", "image_detection_assets"):
                    coll = result.get(coll_key)
                    if not isinstance(coll, list):
                        continue
                    for asset_item in coll:
                        if not isinstance(asset_item, dict):
                            continue
                        dets_list = asset_item.get("detections")
                        if isinstance(dets_list, list):
                            filtered = [d for d in dets_list if not (isinstance(d, dict) and str(d.get("id")) in id_set)]
                            if len(filtered) != len(dets_list):
                                asset_item["detections"] = filtered
                                asset_item["detection_count"] = len(filtered)
                                changed = True
                if result.get("detections_compacted") is True and isinstance(result.get("assets"), list):
                    for asset_item in result["assets"]:
                        if isinstance(asset_item, dict) and asset_item.get("asset_id"):
                            cnt = conn.execute(
                                "SELECT COUNT(*) FROM detections WHERE run_id=? AND asset_id=? AND retired_at IS NULL",
                                (run_id, str(asset_item["asset_id"])),
                            ).fetchone()[0]
                            asset_item["detection_count"] = int(cnt)
                            changed = True
                if changed:
                    conn.execute("UPDATE jobs SET result_json=?,updated_at=? WHERE id=?", (_json(result), now, job_id))
        return retired_total

    def clear_all_detections(self, job_id: str, *, asset_path: str | None = None) -> dict[str, Any]:
        """Retire all active detections (model & manual) on a completed inference job (or one asset) so a clean GeoJSON can be imported."""
        now = _now()
        with self.transaction() as conn:
            job = conn.execute(
                "SELECT id,project_id,run_id,kind,status,result_json FROM jobs WHERE id=?", (job_id,)
            ).fetchone()
            if job is None or job["kind"] != "inference" or job["status"] != "completed" or not job["run_id"]:
                raise StoreError("Clearing detections requires a completed inference job.")
            run_id = str(job["run_id"])
            project_id = str(job["project_id"])
            target_asset_id: str | None = None
            norm_target: str | None = None
            if asset_path and str(asset_path).strip():
                target_asset_id, norm_target = self._resolve_run_asset_id_for_filter(run_id, str(asset_path))
            if target_asset_id:
                active_rows = conn.execute(
                    "SELECT id FROM detections WHERE run_id=? AND asset_id=? AND retired_at IS NULL",
                    (run_id, target_asset_id),
                ).fetchall()
                conn.execute("DELETE FROM review_annotations WHERE job_id=? AND asset_id=?", (job_id, target_asset_id))
                conn.execute(
                    "UPDATE detections SET retired_at=?,excluded_at=COALESCE(excluded_at,?) "
                    "WHERE run_id=? AND asset_id=? AND retired_at IS NULL",
                    (now, now, run_id, target_asset_id),
                )
            else:
                active_rows = conn.execute(
                    "SELECT id FROM detections WHERE run_id=? AND retired_at IS NULL",
                    (run_id,),
                ).fetchall()
                conn.execute("DELETE FROM review_annotations WHERE job_id=?", (job_id,))
                conn.execute(
                    "UPDATE detections SET retired_at=?,excluded_at=COALESCE(excluded_at,?) "
                    "WHERE run_id=? AND retired_at IS NULL",
                    (now, now, run_id),
                )
            cleared_ids = [str(r["id"]) for r in active_rows]
            result = _load(job["result_json"], {})
            if isinstance(result, dict):
                for coll_key in ("assets", "image_detection_assets"):
                    coll = result.get(coll_key)
                    if not isinstance(coll, list):
                        continue
                    for asset_item in coll:
                        if not isinstance(asset_item, dict):
                            continue
                        if norm_target:
                            ap_raw = str(asset_item.get("asset_path") or asset_item.get("path") or "").strip()
                            try:
                                same = os.path.normcase(str(Path(ap_raw).expanduser().resolve())) == os.path.normcase(norm_target)
                            except Exception:
                                same = os.path.normcase(ap_raw) == os.path.normcase(norm_target)
                            if not same:
                                continue
                        if isinstance(asset_item.get("detections"), list):
                            asset_item["detections"] = []
                        asset_item["detection_count"] = 0
                if not norm_target:
                    result["detection_count"] = 0
                    result["persisted_detection_count"] = 0
                    if isinstance(result.get("summary"), dict):
                        result["summary"]["detection_count"] = 0
                        result["summary"]["class_counts"] = []
                else:
                    rem_total = conn.execute(
                        "SELECT COUNT(*) FROM detections WHERE run_id=? AND retired_at IS NULL", (run_id,)
                    ).fetchone()[0]
                    result["detection_count"] = int(rem_total)
                    result["persisted_detection_count"] = int(rem_total)
                conn.execute("UPDATE jobs SET result_json=?,updated_at=? WHERE id=?", (_json(result), now, job_id))
        return {
            "job_id": job_id,
            "run_id": run_id,
            "project_id": project_id,
            "cleared_count": len(cleared_ids),
            "cleared_ids": cleared_ids[:500],
            "updated_at": now,
        }

    def update_detections_temperatures(
        self,
        job_id: str,
        measurements_by_id: dict[str, dict[str, Any]],
        *,
        reflectance_map_path: str | None = None,
    ) -> dict[str, Any]:
        """Persist calibrated temperatures (strictly from a Thermal Reflectance Map or raw images) onto active detections."""
        now = _now()
        updated_count = 0
        with self.transaction() as conn:
            job = conn.execute(
                "SELECT id,project_id,run_id,kind,status,request_json,result_json FROM jobs WHERE id=?",
                (job_id,),
            ).fetchone()
            if job is None or job["kind"] != "inference" or job["status"] != "completed" or not job["run_id"]:
                raise StoreError("Updating reflectance temperatures requires a completed inference job.")
            run_id = str(job["run_id"])
            non_empty = {str(det_id): patch for det_id, patch in measurements_by_id.items() if patch}
            if non_empty:
                det_ids = list(non_empty.keys())
                existing_rows: dict[str, str | None] = {}
                for chunk_start in range(0, len(det_ids), 200):
                    chunk = det_ids[chunk_start : chunk_start + 200]
                    placeholders = ",".join("?" for _ in chunk)
                    for row in conn.execute(
                        f"SELECT id, measurement_json FROM detections WHERE run_id=? AND retired_at IS NULL AND id IN ({placeholders})",
                        (run_id, *chunk),
                    ).fetchall():
                        existing_rows[str(row["id"])] = row["measurement_json"]
                batch_updates: list[tuple[str, str, str]] = []
                for det_id, meas_patch in non_empty.items():
                    if det_id not in existing_rows:
                        continue
                    cur_m = _load(existing_rows[det_id], {})
                    if not isinstance(cur_m, dict):
                        cur_m = {}
                    cur_m.update(meas_patch)
                    batch_updates.append((_json(cur_m), det_id, run_id))
                if batch_updates:
                    conn.executemany(
                        "UPDATE detections SET measurement_json=? WHERE id=? AND run_id=?",
                        batch_updates,
                    )
                    updated_count = len(batch_updates)
            result = _load(job["result_json"], {})
            req_doc = _load(job["request_json"], {})
            if reflectance_map_path:
                if isinstance(result, dict):
                    result["reflectance_map_path"] = str(reflectance_map_path)
                    for asset_item in result.get("assets") or []:
                        if isinstance(asset_item, dict) and asset_item.get("coordinate_space") == "georeferenced":
                            asset_item["measurement_state"] = "radiometric_calibrated"
                            asset_item["reflectance_map_path"] = str(reflectance_map_path)
                if isinstance(req_doc, dict):
                    req_doc["reflectance_map_path"] = str(reflectance_map_path)
                    conn.execute("UPDATE jobs SET request_json=? WHERE id=?", (_json(req_doc), job_id))
                    run_row = conn.execute("SELECT config_json FROM runs WHERE id=?", (run_id,)).fetchone()
                    if run_row:
                        rcfg = _load(run_row["config_json"], {})
                        if isinstance(rcfg, dict):
                            rcfg["reflectance_map_path"] = str(reflectance_map_path)
                            conn.execute("UPDATE runs SET config_json=? WHERE id=?", (_json(rcfg), run_id))
            if isinstance(result, dict):
                for asset_item in result.get("assets") or []:
                    if isinstance(asset_item, dict) and isinstance(asset_item.get("detections"), list):
                        for d_obj in asset_item["detections"]:
                            if isinstance(d_obj, dict) and str(d_obj.get("id") or "") in measurements_by_id:
                                d_obj.update(measurements_by_id[str(d_obj["id"])])
                conn.execute("UPDATE jobs SET result_json=?,updated_at=? WHERE id=?", (_json(result), now, job_id))
        return {"job_id": job_id, "run_id": run_id, "updated_count": updated_count, "reflectance_map_path": reflectance_map_path}

    def retire_detection(self, job_id: str, detection_id: str, *, _batch_in_progress: bool = False) -> dict[str, Any]:
        """Permanently retire a reviewer-deleted detection (manual or model) from an inference job."""
        now = _now()
        with self.transaction() as conn:
            job = conn.execute(
                "SELECT id,project_id,run_id,kind,status,phase,result_json FROM jobs WHERE id=?", (job_id,)
            ).fetchone()
            if job is None or job["kind"] != "inference" or not self._review_ready(job, _batch_in_progress) or not job["run_id"]:
                raise StoreError("Detection deletion requires a completed inference job")
            run_id = str(job["run_id"])
            project_id = str(job["project_id"])
            conn.execute(
                "DELETE FROM review_annotations WHERE job_id=? AND client_annotation_id=?",
                (job_id, detection_id),
            )
            det_row = conn.execute(
                "SELECT id,asset_id,retired_at FROM detections WHERE id=? AND run_id=?",
                (detection_id, run_id),
            ).fetchone()
            existed = det_row is not None
            if det_row is not None and det_row["retired_at"] is None:
                conn.execute(
                    "UPDATE detections SET retired_at=?,excluded_at=COALESCE(excluded_at,?) WHERE id=? AND run_id=?",
                    (now, now, detection_id, run_id),
                )
                conn.execute(
                    "INSERT INTO review_events(id,detection_id,action,old_value_json,new_value_json,created_at) "
                    "VALUES(?,?,?,?,?,?)",
                    (str(uuid.uuid4()), detection_id, "delete_detection",
                     _json({"retired_at": None}), _json({"retired_at": now}), now),
                )
            result = _load(job["result_json"], {})
            if isinstance(result, dict):
                changed = False
                for coll_key in ("assets", "image_detection_assets"):
                    coll = result.get(coll_key)
                    if not isinstance(coll, list):
                        continue
                    for asset_item in coll:
                        if not isinstance(asset_item, dict):
                            continue
                        dets_list = asset_item.get("detections")
                        if isinstance(dets_list, list):
                            filtered = [d for d in dets_list if not (isinstance(d, dict) and str(d.get("id")) == detection_id)]
                            if len(filtered) != len(dets_list):
                                asset_item["detections"] = filtered
                                asset_item["detection_count"] = len(filtered)
                                changed = True
                if result.get("detections_compacted") is True and det_row is not None:
                    asset_path_row = conn.execute("SELECT path FROM assets WHERE id=?", (det_row["asset_id"],)).fetchone()
                    if asset_path_row is not None and isinstance(result.get("assets"), list):
                        active_cnt = conn.execute(
                            "SELECT COUNT(*) FROM detections WHERE run_id=? AND asset_id=? AND retired_at IS NULL",
                            (run_id, det_row["asset_id"]),
                        ).fetchone()[0]
                        for asset_item in result["assets"]:
                            if isinstance(asset_item, dict) and str(asset_item.get("asset_path") or "") == str(asset_path_row["path"]):
                                asset_item["detection_count"] = int(active_cnt)
                                changed = True
                if changed:
                    conn.execute("UPDATE jobs SET result_json=?,updated_at=? WHERE id=?", (_json(result), now, job_id))
        return {"detection_id": detection_id, "project_id": project_id, "deleted": True, "existed": existed, "updated_at": now}

    @staticmethod
    def _validate_review_obb_polygon(
        polygon: list[list[float]], width: int, height: int
    ) -> list[list[float]]:
        """Validate and normalize a four-corner OBB in original image-pixel coordinates."""
        if not isinstance(polygon, list) or len(polygon) != 4:
            raise StoreError("An edited OBB must contain exactly four corners")
        if width < 1 or height < 1:
            raise StoreError("The source image dimensions are unavailable for geometry validation")

        points: list[list[float]] = []
        for point in polygon:
            if not isinstance(point, (list, tuple)) or len(point) != 2:
                raise StoreError("Every OBB corner must contain an x and y coordinate")
            try:
                x_value, y_value = float(point[0]), float(point[1])
            except (TypeError, ValueError, OverflowError) as exc:
                raise StoreError("OBB coordinates must be numeric") from exc
            if not math.isfinite(x_value) or not math.isfinite(y_value):
                raise StoreError("OBB coordinates must be finite")
            if x_value < 0.0 or y_value < 0.0 or x_value > width or y_value > height:
                raise StoreError("OBB corners must remain inside the original source-image bounds")
            points.append([round(x_value, 6), round(y_value, 6)])

        # A strict convexity check rejects crossed, duplicated and collapsed corners.
        turns: list[float] = []
        for index in range(4):
            a = points[index]
            b = points[(index + 1) % 4]
            c = points[(index + 2) % 4]
            cross = ((b[0] - a[0]) * (c[1] - b[1])
                     - (b[1] - a[1]) * (c[0] - b[0]))
            if abs(cross) <= 1e-6:
                raise StoreError("OBB corners must form a non-degenerate convex quadrilateral")
            turns.append(cross)
        if not (all(value > 0 for value in turns) or all(value < 0 for value in turns)):
            raise StoreError("OBB corners must be ordered around the box without crossing")

        area_twice = abs(sum(
            points[index][0] * points[(index + 1) % 4][1]
            - points[(index + 1) % 4][0] * points[index][1]
            for index in range(4)
        ))
        if area_twice <= 2.0:
            raise StoreError("Edited OBB area must be greater than one source-image pixel")
        return points

    @staticmethod
    def _validate_restored_detection_polygon(
        polygon: Any, width: int, height: int
    ) -> list[list[float]]:
        """Validate a restored 3–16 vertex detection footprint during Undo."""
        if not isinstance(polygon, list) or not 3 <= len(polygon) <= 16:
            raise StoreError("Stored detection polygon must contain 3–16 vertices")
        if width < 1 or height < 1:
            raise StoreError("The source image dimensions are unavailable for geometry validation")
        pts: list[list[float]] = []
        for point in polygon:
            if not isinstance(point, (list, tuple)) or len(point) != 2:
                raise StoreError("Every polygon vertex must contain an x and y coordinate")
            try:
                xv, yv = float(point[0]), float(point[1])
            except (TypeError, ValueError, OverflowError) as exc:
                raise StoreError("Polygon coordinates must be numeric") from exc
            if not math.isfinite(xv) or not math.isfinite(yv):
                raise StoreError("Polygon coordinates must be finite")
            if xv < -1e-3 or yv < -1e-3 or xv > width + 1e-3 or yv > height + 1e-3:
                raise StoreError("Stored polygon vertices exceed source-image bounds")
            pts.append([round(min(float(width), max(0.0, xv)), 6), round(min(float(height), max(0.0, yv)), 6)])
        area_twice = abs(sum(
            pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
            for i in range(len(pts))
        ))
        if area_twice <= 1e-6:
            raise StoreError("Stored polygon has zero area")
        return pts

    def edit_detection_geometry_and_class(
        self,
        *,
        job_id: str,
        detection_id: str,
        asset_path: str | Path,
        class_index: int,
        class_id: int,
        class_name: str,
        class_display_name: str,
        polygon: list[list[float]],
        measurement_updates: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Persist a reviewer class/OBB edit to both the detection row and job result.

        The supplied asset must be an active input of this completed inference job. The
        polygon is always expressed in original source-image pixels, never preview pixels.
        An append-only review event captures the before/after values for auditability.
        """
        try:
            raw_asset_path = Path(asset_path).expanduser()
            if raw_asset_path.is_symlink():
                raise StoreError("The selected source image cannot be a symbolic link")
            target_path = raw_asset_path.resolve(strict=True)
        except StoreError:
            raise
        except (OSError, RuntimeError) as exc:
            raise StoreError(f"The selected source image is unavailable: {exc}") from exc
        if not target_path.is_file():
            raise StoreError("The selected source image is not a regular file")
        if not 0 <= int(class_index) <= 40 or int(class_id) < 0:
            raise StoreError("The selected class is outside the canonical 41-class taxonomy")

        now = _now()
        with self.transaction() as conn:
            job = conn.execute(
                "SELECT id,project_id,run_id,kind,status,result_json FROM jobs WHERE id=?", (job_id,)
            ).fetchone()
            if (job is None or job["kind"] != "inference" or job["status"] != "completed"
                    or not job["run_id"]):
                raise StoreError("Detection edits require a completed inference job")

            row = conn.execute(
                "SELECT d.*,a.path AS asset_path,a.id AS source_asset_id "
                "FROM detections d JOIN assets a ON a.id=d.asset_id "
                "WHERE d.id=? AND d.run_id=?",
                (detection_id, job["run_id"]),
            ).fetchone()
            if row is None:
                raise StoreError(f"Unknown detection for this inference job: {detection_id}")
            if row["retired_at"] is not None:
                raise StoreError("Retired detections are read-only and cannot be edited")
            try:
                stored_path = Path(row["asset_path"]).expanduser().resolve(strict=True)
            except (OSError, RuntimeError) as exc:
                raise StoreError("The detection's registered source image is no longer available") from exc
            if stored_path != target_path:
                raise StoreError("The selected detection does not belong to the selected source image")

            active_link = conn.execute(
                "SELECT 1 FROM run_assets WHERE run_id=? AND asset_id=? AND retired_at IS NULL LIMIT 1",
                (job["run_id"], row["source_asset_id"]),
            ).fetchone()
            if active_link is None:
                raise StoreError("The selected source image is not an active input of this inference run")

            geometry = _load(row["geometry_json"], {})
            if not isinstance(geometry, dict):
                raise StoreError("The stored detection geometry is invalid")
            try:
                source_width = int(geometry.get("width") or 0)
                source_height = int(geometry.get("height") or 0)
            except (TypeError, ValueError, OverflowError) as exc:
                raise StoreError("The stored source-image dimensions are invalid") from exc
            normalized_polygon = self._validate_review_obb_polygon(polygon, source_width, source_height)
            old_polygon = geometry.get("polygon") or []
            old_value = {
                "class_index": int(row["model_index"]),
                "class_id": int(row["class_id"]),
                "polygon": old_polygon,
            }
            new_value = {
                "class_index": int(class_index),
                "class_id": int(class_id),
                "polygon": normalized_polygon,
                "class_name": str(class_name),
                "class_display_name": ("Suspected Crack Module" if str(class_name) == "potential_induced_degradation" else str(class_display_name)),
            }

            # Keep CRS, affine transform, coordinate space and dimensions unchanged.
            geometry["polygon"] = normalized_polygon
            result = _load(job["result_json"], {})
            assets = result.get("assets") if isinstance(result, dict) else None
            if not isinstance(assets, list):
                raise StoreError("The saved inference result is unavailable for synchronized editing")
            target_asset = None
            for candidate in assets:
                if not isinstance(candidate, dict):
                    continue
                candidate_path = str(candidate.get("asset_path") or candidate.get("path") or "").strip()
                if not candidate_path:
                    continue
                try:
                    if Path(candidate_path).expanduser().resolve() == target_path:
                        target_asset = candidate
                        break
                except (OSError, RuntimeError):
                    logging.debug("Skipping inaccessible source-image path while resolving a review record.", exc_info=True)
                    continue
            if target_asset is None:
                raise StoreError("The source image is missing from the saved inference result")
            detection_items = target_asset.get("detections")
            if detection_items is not None and not isinstance(detection_items, list):
                raise StoreError("The saved source-image detection list is invalid")
            target_detection = next((item for item in (detection_items or [])
                                     if isinstance(item, dict) and str(item.get("id")) == detection_id), None)
            # Compacted jobs deliberately omit per-detection arrays. SQLite is the
            # authoritative review store, so an absent embedded item is expected.
            try:
                from .config import load_class_map
                class_info = load_class_map().model_by_index.get(int(row["model_index"]))
            except Exception:
                class_info = None
            old_value["class_name"] = target_detection.get("class_name") if target_detection else (class_info or {}).get("name")
            old_value["class_display_name"] = (
                target_detection.get("class_display_name")
                if target_detection
                else (inference_display_name(class_info) if class_info else None)
            )

            from .radiometry import is_mechanical_zero_class, mechanical_zero_measurement

            measurement = _load(row["measurement_json"], {})
            if not isinstance(measurement, dict):
                measurement = {}
            thermal_keys = (
                "edited", "t_max_c", "t_min_c", "t_mean_c", "t_hot_statistic_c",
                "t_ref_c", "delta_t_c", "measurement_state", "measurement_quality",
                "nearest_raw_images", "raw_image_markers",
            )
            old_value["measurement"] = {k: measurement.get(k) for k in thermal_keys if k in measurement}
            old_value["measurement"].setdefault("edited", bool(measurement.get("edited", False)))

            measurement["edited"] = True
            was_mech = is_mechanical_zero_class(int(row["model_index"])) or measurement.get("measurement_state") == "mechanical_zero"
            now_mech = is_mechanical_zero_class(int(class_index), str(class_name))
            poly_changed = (normalized_polygon != old_polygon)
            if now_mech:
                measurement.update(mechanical_zero_measurement())
                if isinstance(measurement_updates, dict):
                    for rk in ("nearest_raw_images", "raw_image_markers"):
                        if rk in measurement_updates:
                            measurement[rk] = measurement_updates[rk]
            else:
                if was_mech or (poly_changed and not measurement_updates):
                    for tk in ("t_max_c", "t_min_c", "t_mean_c", "t_hot_statistic_c", "t_ref_c", "delta_t_c", "measurement_state", "measurement_quality"):
                        measurement[tk] = None
                if isinstance(measurement_updates, dict):
                    measurement.update(measurement_updates)

            new_thermal_snapshot = {
                "edited": True,
                "t_max_c": measurement.get("t_max_c"),
                "t_min_c": measurement.get("t_min_c"),
                "t_mean_c": measurement.get("t_mean_c"),
                "t_hot_statistic_c": measurement.get("t_hot_statistic_c"),
                "t_ref_c": measurement.get("t_ref_c"),
                "delta_t_c": measurement.get("delta_t_c"),
                "measurement_state": measurement.get("measurement_state"),
                "measurement_quality": measurement.get("measurement_quality"),
                "missed_diagnosis": measurement.get("missed_diagnosis"),
                "raw_image_check": measurement.get("raw_image_check"),
                **{k: measurement[k] for k in ("radiometric_traceability", "reconciliation_state", "prior_scan_id", "prior_job_id", "prior_detection_id", "delta_t_change_c", "site_id", "scan_id") if k in measurement and measurement[k] is not None},
                "nearest_raw_images": list(measurement.get("nearest_raw_images") or []),
                "raw_image_markers": list(measurement.get("raw_image_markers") or []),
            }
            new_value.update(new_thermal_snapshot)

            # SQLite is canonical; update an embedded legacy copy only when present.
            conn.execute(
                "UPDATE detections SET model_index=?,class_id=?,geometry_json=?,measurement_json=? WHERE id=? AND run_id=?",
                (int(class_index), int(class_id), _json(geometry), _json(measurement), detection_id, job["run_id"]),
            )
            if target_detection is not None:
                target_detection.update({
                    "class_index": int(class_index),
                    "class_id": int(class_id),
                    "class_name": str(class_name),
                    "class_display_name": ("Suspected Crack Module" if str(class_name) == "potential_induced_degradation" else str(class_display_name)),
                    "polygon": normalized_polygon,
                    **new_thermal_snapshot,
                })
            # Keep source-frame evidence in sync. A map-space edit changes the class
            # everywhere, but only the matching source image receives that polygon.
            for evidence_asset in result.get("image_detection_assets") or []:
                if not isinstance(evidence_asset, dict):
                    continue
                evidence_path = str(evidence_asset.get("asset_path") or "")
                same_source = False
                try:
                    same_source = bool(evidence_path) and Path(evidence_path).expanduser().resolve() == target_path
                except (OSError, RuntimeError):
                    logging.debug("Could not resolve optional source-evidence path; retaining detection history without that association.", exc_info=True)
                for evidence_detection in evidence_asset.get("detections") or []:
                    if not isinstance(evidence_detection, dict) or str(evidence_detection.get("id")) != detection_id:
                        continue
                    evidence_detection.update({
                        "class_index": int(class_index), "class_id": int(class_id),
                        "class_name": str(class_name), "class_display_name": ("Suspected Crack Module" if str(class_name) == "potential_induced_degradation" else str(class_display_name)),
                        "edited": True,
                    })
                    if same_source:
                        evidence_detection["polygon"] = normalized_polygon
            conn.execute(
                "UPDATE jobs SET result_json=?,updated_at=? WHERE id=?",
                (_json(result), now, job_id),
            )
            conn.execute(
                "INSERT INTO review_events(id,detection_id,action,old_value_json,new_value_json,created_at) "
                "VALUES(?,?,?,?,?,?)",
                (str(uuid.uuid4()), detection_id, "edit_class_and_obb",
                 _json(old_value), _json(new_value), now),
            )

        return {"detection_id": detection_id, **new_value, "updated_at": now,
                "coordinate_space": geometry.get("coordinate_space"),
                "width": source_width, "height": source_height}

    @staticmethod
    def _sync_job_detection_payload(
        conn: sqlite3.Connection, run_id: str, detection_id: str, updates: dict[str, Any],
        *, source_asset_path: str | None = None, polygon: list[list[float]] | None = None,
    ) -> None:
        """Keep a single detection synchronized using the shared bulk traversal."""
        SQLiteStore._sync_job_detection_payloads(conn, run_id, {detection_id: (updates, source_asset_path, polygon)})

    @staticmethod
    def _sync_job_detection_payloads(conn: sqlite3.Connection, run_id: str, changes: dict[str, tuple]) -> None:
        """Apply all changes in one traversal and one write per inference result."""
        if not changes:
            return
        jobs = conn.execute(
            "SELECT id,result_json FROM jobs WHERE run_id=? AND kind='inference'", (run_id,)
        )
        for job in jobs:
            result = _load(job["result_json"], {})
            if not isinstance(result, dict):
                continue
            changed = False
            for collection_name in ("assets", "image_detection_assets"):
                collection = result.get(collection_name)
                if not isinstance(collection, list):
                    continue
                for asset in collection:
                    if not isinstance(asset, dict):
                        continue
                    asset_path = str(asset.get("asset_path") or asset.get("path") or "")
                    for item in asset.get("detections") or []:
                        if not isinstance(item, dict):
                            continue
                        change = changes.get(str(item.get("id") or ""))
                        if change is None:
                            continue
                        updates, source_asset_path, polygon = change
                        item.update(updates)
                        if polygon is not None and source_asset_path and asset_path:
                            try:
                                same_source = Path(asset_path).expanduser().resolve() == Path(source_asset_path).expanduser().resolve()
                            except (OSError, RuntimeError):
                                same_source = os.path.normcase(os.path.abspath(asset_path)) == os.path.normcase(os.path.abspath(source_asset_path))
                            if same_source:
                                item["polygon"] = polygon
                        changed = True
            if changed:
                conn.execute("UPDATE jobs SET result_json=?,updated_at=? WHERE id=?",
                             (_json(result), _now(), job["id"]))

    def batch_reclassify_detections(
        self, job_id: str, changes: list[dict[str, Any]], *, batch_id: str | None = None,
        rationale: str = "Operator-approved VLM pattern reclassification",
    ) -> dict[str, Any]:
        """Atomically reclassify up to 250 detections and append per-detection audit events."""
        if not isinstance(changes, list) or not 1 <= len(changes) <= 250:
            raise StoreError("A batch reclassification must contain 1–250 changes")
        normalized: list[dict[str, Any]] = []
        seen: set[str] = set()
        for change in changes:
            if not isinstance(change, dict):
                raise StoreError("Every batch reclassification entry must be an object")
            detection_id = str(change.get("detection_id") or "").strip()
            if not detection_id or detection_id in seen:
                raise StoreError("Batch reclassification detection IDs must be unique and non-empty")
            seen.add(detection_id)
            try:
                class_index = int(change["class_index"])
                class_id = int(change["class_id"])
                expected_class_index = int(change["expected_class_index"])
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                raise StoreError("Every batch entry needs a target and expected source class from its VLM proposal") from exc
            if not 0 <= class_index <= 40 or not 0 <= expected_class_index <= 40 or class_id < 0:
                raise StoreError("A batch reclassification class is outside the canonical taxonomy")
            name = str(change.get("class_name") or "").strip()
            display = str(change.get("class_display_name") or name).strip()
            if not name or not display:
                raise StoreError("Canonical class names are required for batch reclassification")
            normalized.append({"detection_id": detection_id, "class_index": class_index,
                               "expected_class_index": expected_class_index,
                               "class_id": class_id, "class_name": name,
                               "class_display_name": display})
        operation_id = str(batch_id or uuid.uuid4().hex)
        note = str(rationale or "").strip()[:1000]
        now = _now()
        updated: list[dict[str, Any]] = []
        payload_changes: dict[str, tuple] = {}
        with self.transaction() as conn:
            job = conn.execute(
                "SELECT id,run_id,kind,status FROM jobs WHERE id=?", (str(job_id),)
            ).fetchone()
            if job is None or job["kind"] != "inference" or job["status"] != "completed" or not job["run_id"]:
                raise StoreError("Batch reclassification requires a completed inference job")
            ids = [item["detection_id"] for item in normalized]
            placeholders = ",".join("?" for _ in ids)
            rows = conn.execute(
                f"SELECT d.*,a.path AS asset_path FROM detections d "
                f"LEFT JOIN assets a ON a.id=d.asset_id WHERE d.run_id=? "
                f"AND d.id IN ({placeholders})",
                [job["run_id"], *ids],
            ).fetchall()
            by_id = {str(row["id"]): row for row in rows}
            if len(by_id) != len(ids):
                raise StoreError("One or more detections are no longer available in this inference run")
            for item in normalized:
                row = by_id[item["detection_id"]]
                if row["retired_at"] is not None:
                    raise StoreError(f"Retired detection cannot be reclassified: {item['detection_id']}")
                if int(row["model_index"]) != item["expected_class_index"]:
                    raise StoreError(
                        f"Detection {item['detection_id']} changed class after VLM analysis; rerun pattern review."
                    )
                if row["excluded_at"] is not None:
                    raise StoreError(f"Excluded detection cannot be reclassified: {item['detection_id']}")
                if not row["asset_path"]:
                    raise StoreError(f"Detection has no registered source image: {item['detection_id']}")
            from .radiometry import is_mechanical_zero_class, mechanical_zero_measurement

            for item in normalized:
                row = by_id[item["detection_id"]]
                old_index, old_id = int(row["model_index"]), int(row["class_id"])
                if old_index == item["class_index"] and old_id == item["class_id"]:
                    updated.append({"detection_id": item["detection_id"], "changed": False,
                                    "class_index": old_index, "class_id": old_id})
                    continue
                meas = _load(row["measurement_json"], {})
                if not isinstance(meas, dict):
                    meas = {}
                t_keys = ("edited", "t_max_c", "t_min_c", "t_mean_c", "t_hot_statistic_c", "t_ref_c", "delta_t_c", "measurement_state", "measurement_quality")
                old_meas_snap = {k: meas.get(k) for k in t_keys if k in meas}
                old_meas_snap.setdefault("edited", bool(meas.get("edited", False)))
                meas["edited"] = True
                if is_mechanical_zero_class(item["class_index"], item["class_name"]):
                    meas.update(mechanical_zero_measurement())
                elif is_mechanical_zero_class(old_index) or meas.get("measurement_state") == "mechanical_zero":
                    for tk in ("t_max_c", "t_min_c", "t_mean_c", "t_hot_statistic_c", "t_ref_c", "delta_t_c", "measurement_state", "measurement_quality"):
                        meas[tk] = None
                disp_name = "Suspected Crack Module" if item["class_name"] == "potential_induced_degradation" else item["class_display_name"]
                orig_idx = row["yolo_original_class_index"] if "yolo_original_class_index" in row.keys() and row["yolo_original_class_index"] is not None else meas.get("yolo_original_class_index")
                orig_name = row["yolo_original_class_name"] if "yolo_original_class_name" in row.keys() and row["yolo_original_class_name"] else meas.get("yolo_original_class_name")
                if orig_idx is None:
                    orig_idx = old_index
                if not orig_name:
                    try:
                        from .config import load_class_map
                        orig_name = str(load_class_map().model_class(int(orig_idx))["name"])
                    except Exception:
                        orig_name = f"class_{orig_idx}"
                vlm_summary = f"{orig_name} -> {item['class_name']}"
                meas["yolo_original_class_index"] = int(orig_idx)
                meas["yolo_original_class_name"] = str(orig_name)
                meas["vlm_reviewed"] = True
                meas["vlm_changed"] = True
                meas["vlm_action"] = "reclassified"
                meas["vlm_change_summary"] = vlm_summary
                meas["vlm_rationale"] = note
                old_value = {"class_index": old_index, "class_id": old_id, "measurement": old_meas_snap}
                new_value = {
                    "class_index": item["class_index"], "class_id": item["class_id"],
                    "class_name": item["class_name"], "class_display_name": disp_name,
                    "batch_id": operation_id, "rationale": note,
                    "yolo_original_class_index": int(orig_idx),
                    "yolo_original_class_name": str(orig_name),
                    "vlm_action": "reclassified",
                    "vlm_change_summary": vlm_summary,
                }
                conn.execute(
                    "UPDATE detections SET model_index=?,class_id=?,measurement_json=?,"
                    "yolo_original_class_index=COALESCE(yolo_original_class_index, ?),"
                    "yolo_original_class_name=COALESCE(yolo_original_class_name, ?),"
                    "vlm_reviewed=1,vlm_changed=1,vlm_action=?,vlm_change_summary=?,vlm_rationale=? "
                    "WHERE id=? AND run_id=?",
                    (item["class_index"], item["class_id"], _json(meas),
                     int(orig_idx), str(orig_name), "reclassified", vlm_summary, note,
                     item["detection_id"], job["run_id"]),
                )
                payload_changes[item["detection_id"]] = (
                    {"class_index": item["class_index"], "class_id": item["class_id"],
                     "class_name": item["class_name"], "class_display_name": disp_name,
                     "edited": True, "vlm_batch_id": operation_id,
                     "yolo_original_class_index": int(orig_idx),
                     "yolo_original_class_name": str(orig_name),
                     "vlm_reviewed": True, "vlm_changed": True,
                     "vlm_action": "reclassified", "vlm_change_summary": vlm_summary,
                     "vlm_rationale": note,
                     "t_max_c": meas.get("t_max_c"), "t_min_c": meas.get("t_min_c"),
                     "t_mean_c": meas.get("t_mean_c"), "delta_t_c": meas.get("delta_t_c"),
                     "measurement_state": meas.get("measurement_state"),
                     "measurement_quality": meas.get("measurement_quality")},
                    None, None,
                )
                conn.execute(
                    "INSERT INTO review_events(id,detection_id,action,old_value_json,new_value_json,created_at) "
                    "VALUES(?,?,?,?,?,?)",
                    (str(uuid.uuid4()), item["detection_id"], "batch_reclassify",
                     _json(old_value), _json(new_value), now),
                )
                updated.append({"detection_id": item["detection_id"], "changed": True,
                                "old_class_index": old_index, "class_index": item["class_index"],
                                "class_name": item["class_name"]})
            self._sync_job_detection_payloads(conn, str(job["run_id"]), payload_changes)
        return {"job_id": str(job_id), "batch_id": operation_id,
                "requested_count": len(normalized),
                "changed_count": sum(1 for item in updated if item["changed"]),
                "unchanged_count": sum(1 for item in updated if not item["changed"]),
                "results": updated, "updated_at": now}

    def record_auto_vlm_review_events(self, job_id: str, assets: list[dict[str, Any]]) -> int:
        """Persist 1-click-undoable `review_events` audit entries for Gate-D Auto-VLM reclassifications and FP rejections."""
        from .config import load_class_map

        cmap = load_class_map()
        now = _now()
        inserted = 0
        with self.transaction() as conn:
            for asset in assets or []:
                if not isinstance(asset, dict):
                    continue
                for det in asset.get("detections") or []:
                    if not isinstance(det, dict) or not det.get("vlm_reviewed"):
                        continue
                    det_id = str(det.get("id") or "").strip()
                    if not det_id:
                        continue
                    v_act = str(det.get("vlm_action") or "").strip().casefold()
                    if v_act not in {"reclassified", "rejected_fp"}:
                        continue
                    exists = conn.execute("SELECT id FROM detections WHERE id=?", (det_id,)).fetchone()
                    if exists is None:
                        continue
                    if v_act == "reclassified" and det.get("vlm_changed"):
                        orig_idx = int(det.get("yolo_original_class_index") if det.get("yolo_original_class_index") is not None else det.get("class_index", 0))
                        new_idx = int(det.get("class_index", orig_idx))
                        try:
                            orig_cid = int(cmap.model_class(orig_idx)["class_id"])
                        except Exception:
                            orig_cid = orig_idx
                        try:
                            new_cid = int(cmap.model_class(new_idx)["class_id"])
                        except Exception:
                            new_cid = new_idx
                        old_value = {"class_index": orig_idx, "class_id": orig_cid, "review_status": "needs_review"}
                        new_value = {
                            "class_index": new_idx,
                            "class_id": new_cid,
                            "vlm_action": "reclassified",
                            "vlm_confidence": det.get("vlm_confidence"),
                            "vlm_model": det.get("vlm_model"),
                            "vlm_rationale": det.get("vlm_rationale"),
                            "job_id": str(job_id),
                        }
                        conn.execute(
                            "INSERT INTO review_events(id,detection_id,action,old_value_json,new_value_json,created_at) VALUES(?,?,?,?,?,?)",
                            (str(uuid.uuid4()), det_id, "batch_reclassify", _json(old_value), _json(new_value), now),
                        )
                        inserted += 1
                    elif v_act == "rejected_fp" and det.get("excluded"):
                        old_value = {"excluded_at": None}
                        new_value = {
                            "excluded_at": now,
                            "excluded": True,
                            "vlm_action": "rejected_fp",
                            "vlm_confidence": det.get("vlm_confidence"),
                            "vlm_model": det.get("vlm_model"),
                            "vlm_rationale": det.get("vlm_rationale"),
                            "job_id": str(job_id),
                        }
                        conn.execute(
                            "INSERT INTO review_events(id,detection_id,action,old_value_json,new_value_json,created_at) VALUES(?,?,?,?,?,?)",
                            (str(uuid.uuid4()), det_id, "exclude_detection", _json(old_value), _json(new_value), now),
                        )
                        inserted += 1
        return inserted

    def set_detection_excluded(self, detection_id: str, excluded: bool) -> dict[str, Any]:
        """Soft-exclude a false detection from downstream exports; retain it for review/undo."""
        now = _now()
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT d.*,a.path AS asset_path FROM detections d LEFT JOIN assets a ON a.id=d.asset_id WHERE d.id=?",
                (detection_id,),
            ).fetchone()
            if row is None:
                raise StoreError(f"Unknown detection: {detection_id}")
            if row["retired_at"] is not None:
                raise StoreError("Retired detections are read-only and cannot be excluded")
            current = row["excluded_at"] is not None
            requested = bool(excluded)
            if current == requested:
                return {"detection_id": detection_id, "excluded": current,
                        "excluded_at": row["excluded_at"], "updated_at": now, "changed": False}
            new_excluded_at = now if requested else None
            old_value = {"excluded_at": row["excluded_at"]}
            new_value = {"excluded_at": new_excluded_at, "excluded": requested}
            conn.execute("UPDATE detections SET excluded_at=? WHERE id=?", (new_excluded_at, detection_id))
            self._sync_job_detection_payload(
                conn, str(row["run_id"]), detection_id,
                {"excluded": requested, "excluded_at": new_excluded_at},
                source_asset_path=row["asset_path"],
            )
            conn.execute(
                "INSERT INTO review_events(id,detection_id,action,old_value_json,new_value_json,created_at) "
                "VALUES(?,?,?,?,?,?)",
                (str(uuid.uuid4()), detection_id, "exclude_detection", _json(old_value), _json(new_value), now),
            )
        return {"detection_id": detection_id, "excluded": requested,
                "excluded_at": new_excluded_at, "updated_at": now, "changed": True}

    def undo_last_detection_action(self, detection_id: str) -> dict[str, Any]:
        """Undo the latest non-undone review, exclusion, class or geometry action."""
        now = _now()
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT d.*,a.path AS asset_path FROM detections d LEFT JOIN assets a ON a.id=d.asset_id WHERE d.id=?",
                (detection_id,),
            ).fetchone()
            if row is None:
                raise StoreError(f"Unknown detection: {detection_id}")
            if row["retired_at"] is not None:
                raise StoreError("Retired detections are read-only; their history cannot be undone")
            events = conn.execute(
                "SELECT id,action,old_value_json,new_value_json,created_at FROM review_events "
                "WHERE detection_id=? ORDER BY created_at DESC,id DESC", (detection_id,)
            ).fetchall()
            undone_ids = set()
            for event in events:
                if event["action"] == "undo":
                    payload = _load(event["new_value_json"], {})
                    original_id = payload.get("original_event_id") if isinstance(payload, dict) else None
                    if original_id:
                        undone_ids.add(str(original_id))
            target = next((event for event in events
                           if event["action"] != "undo" and event["id"] not in undone_ids), None)
            if target is None:
                raise StoreError("There is no review action left to undo for this detection")
            old_value = _load(target["old_value_json"], {})
            action = str(target["action"])
            restored: dict[str, Any] = {"action": action}
            polygon_to_sync = None
            _row_has_vlm = bool(row["vlm_changed"] or (row["vlm_action"] and str(row["vlm_action"]) != "unchanged"))
            if action == "review_decision":
                restored_status = str(old_value.get("review_status") or "needs_review")
                restored_notes = str(old_value.get("notes") or "")
                cur_m_rev = _load(row["measurement_json"], {})
                if not isinstance(cur_m_rev, dict):
                    cur_m_rev = {}
                if _row_has_vlm or cur_m_rev.get("vlm_changed") or cur_m_rev.get("vlm_action"):
                    cur_m_rev["vlm_changed"] = False
                    cur_m_rev["vlm_action"] = "reverted_by_human"
                    cur_m_rev["vlm_change_summary"] = "Reverted by human undo"
                    conn.execute(
                        "UPDATE detections SET review_status=?,notes=?,measurement_json=?,vlm_changed=0,vlm_action=?,vlm_change_summary=? WHERE id=?",
                        (restored_status, restored_notes, _json(cur_m_rev), "reverted_by_human", "Reverted by human undo", detection_id),
                    )
                else:
                    conn.execute("UPDATE detections SET review_status=?,notes=?,measurement_json=? WHERE id=?",
                                 (restored_status, restored_notes, _json(cur_m_rev), detection_id))
                restored.update({"review_status": restored_status, "notes": restored_notes, "vlm_action": cur_m_rev.get("vlm_action")})
            elif action == "exclude_detection":
                restored_excluded_at = old_value.get("excluded_at")
                cur_m_ex = _load(row["measurement_json"], {})
                if not isinstance(cur_m_ex, dict):
                    cur_m_ex = {}
                if _row_has_vlm or cur_m_ex.get("vlm_changed") or cur_m_ex.get("vlm_action"):
                    cur_m_ex["vlm_changed"] = False
                    cur_m_ex["vlm_action"] = "reverted_by_human"
                    cur_m_ex["vlm_change_summary"] = "Reverted by human undo"
                    conn.execute(
                        "UPDATE detections SET excluded_at=?,measurement_json=?,vlm_changed=0,vlm_action=?,vlm_change_summary=? WHERE id=?",
                        (restored_excluded_at, _json(cur_m_ex), "reverted_by_human", "Reverted by human undo", detection_id),
                    )
                else:
                    conn.execute("UPDATE detections SET excluded_at=?,measurement_json=? WHERE id=?",
                                 (restored_excluded_at, _json(cur_m_ex), detection_id))
                restored.update({"excluded": restored_excluded_at is not None,
                                 "excluded_at": restored_excluded_at, "vlm_action": cur_m_ex.get("vlm_action")})
            elif action == "batch_reclassify":
                from .config import load_class_map
                class_index = int(old_value["class_index"])
                class_id = int(old_value["class_id"])
                info = load_class_map().model_class(class_index)
                if int(info["class_id"]) != class_id:
                    raise StoreError("Stored class identity is inconsistent")
                cur_meas = _load(row["measurement_json"], {})
                if not isinstance(cur_meas, dict):
                    cur_meas = {}
                if isinstance(old_value.get("measurement"), dict):
                    for mk, mv in old_value["measurement"].items():
                        cur_meas[mk] = mv
                if _row_has_vlm or cur_meas.get("vlm_changed") or cur_meas.get("vlm_action"):
                    cur_meas["vlm_changed"] = False
                    cur_meas["vlm_action"] = "reverted_by_human"
                    cur_meas["vlm_change_summary"] = "Reverted by human undo"
                    conn.execute(
                        "UPDATE detections SET model_index=?,class_id=?,measurement_json=?,vlm_changed=0,vlm_action=?,vlm_change_summary=? WHERE id=?",
                        (class_index, class_id, _json(cur_meas), "reverted_by_human", "Reverted by human undo", detection_id),
                    )
                else:
                    conn.execute("UPDATE detections SET model_index=?,class_id=?,measurement_json=? WHERE id=?",
                                 (class_index, class_id, _json(cur_meas), detection_id))
                restored.update({"class_index": class_index, "class_id": class_id,
                                 "class_name": info["name"], "class_display_name": inference_display_name(info)})
                if isinstance(old_value.get("measurement"), dict):
                    restored.update(old_value["measurement"])
            elif action == "edit_class_and_obb":
                from .config import load_class_map
                class_index = int(old_value.get("class_index", row["model_index"]))
                class_id = int(old_value.get("class_id", row["class_id"]))
                geometry = _load(row["geometry_json"], {})
                if not isinstance(geometry, dict):
                    raise StoreError("Stored OBB geometry is invalid; the edit cannot be undone safely")
                previous_polygon = old_value.get("polygon")
                previous_polygon = self._validate_restored_detection_polygon(
                    previous_polygon, int(geometry.get("width") or 0), int(geometry.get("height") or 0)
                )
                geometry["polygon"] = previous_polygon
                cur_meas = _load(row["measurement_json"], {})
                if not isinstance(cur_meas, dict):
                    cur_meas = {}
                if isinstance(old_value.get("measurement"), dict):
                    for mk, mv in old_value["measurement"].items():
                        cur_meas[mk] = mv
                conn.execute(
                    "UPDATE detections SET model_index=?,class_id=?,geometry_json=?,measurement_json=? WHERE id=?",
                    (class_index, class_id, _json(geometry), _json(cur_meas), detection_id),
                )
                c_info = None
                try:
                    c_info = load_class_map().model_by_index.get(class_index)
                except Exception:
                    c_info = None
                restored_disp = old_value.get("class_display_name")
                if c_info and c_info.get("name") == "potential_induced_degradation":
                    restored_disp = inference_display_name(c_info)
                restored.update({"class_index": class_index, "class_id": class_id,
                                 "class_name": old_value.get("class_name") or (c_info or {}).get("name"),
                                 "class_display_name": restored_disp or (inference_display_name(c_info) if c_info else None),
                                 "polygon": previous_polygon})
                if isinstance(old_value.get("measurement"), dict):
                    restored.update(old_value["measurement"])
                polygon_to_sync = previous_polygon
            else:
                raise StoreError(f"The latest action type is not safely undoable: {action}")

            sync_updates = dict(restored)
            sync_updates.pop("action", None)
            sync_updates.pop("polygon", None)
            self._sync_job_detection_payload(
                conn, str(row["run_id"]), detection_id, sync_updates,
                source_asset_path=row["asset_path"], polygon=polygon_to_sync,
            )
            conn.execute(
                "INSERT INTO review_events(id,detection_id,action,old_value_json,new_value_json,created_at) "
                "VALUES(?,?,?,?,?,?)",
                (str(uuid.uuid4()), detection_id, "undo",
                 _json({"original_event_id": target["id"], "original_action": action}),
                 _json({"original_event_id": target["id"], "restored": restored}), now),
            )
        return {"detection_id": detection_id, "undone_event_id": target["id"],
                "undone_action": action, "restored": restored, "updated_at": now}

    def count_active_detections(self, run_id: str, *, include_excluded: bool = False) -> int:
        """Fast SQL COUNT(*) for active (non-retired) detections on a run."""
        with closing(self.connect()) as conn:
            if include_excluded:
                row = conn.execute(
                    "SELECT COUNT(*) FROM detections WHERE run_id=? AND retired_at IS NULL",
                    (str(run_id),),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) FROM detections WHERE run_id=? AND retired_at IS NULL AND excluded_at IS NULL",
                    (str(run_id),),
                ).fetchone()
        return int(row[0] or 0) if row else 0

    def bulk_review_detections(
        self,
        job_id: str,
        detection_ids: list[str],
        *,
        status: str,
        excluded: bool,
        notes: str = "",
    ) -> dict[str, Any]:
        """Persist bulk review status + exclusion for up to 50,000 detections in ONE SQLite transaction."""
        clean_ids = list(dict.fromkeys(str(x).strip() for x in detection_ids if str(x or "").strip()))
        if not clean_ids:
            return {"updated_ids": [], "updated_count": 0, "skipped_count": 0}
        now = _now()
        new_excl_at = now if excluded else None
        updated_ids: list[str] = []
        with self.transaction() as conn:
            job = conn.execute(
                "SELECT id,run_id,kind,result_json FROM jobs WHERE id=?", (job_id,)
            ).fetchone()
            if job is None or job["kind"] != "inference" or not job["run_id"]:
                raise StoreError(f"Unknown inference job: {job_id}")
            run_id = str(job["run_id"])
            for b_start in range(0, len(clean_ids), 200):
                chunk = clean_ids[b_start:b_start + 200]
                ph = ",".join("?" for _ in chunk)
                active_rows = conn.execute(
                    f"SELECT id,review_status,notes,excluded_at FROM detections "
                    f"WHERE run_id=? AND retired_at IS NULL AND id IN ({ph})",
                    [run_id, *chunk],
                ).fetchall()
                if not active_rows:
                    continue
                act_ids = [str(r["id"]) for r in active_rows]
                ph_a = ",".join("?" for _ in act_ids)
                conn.execute(
                    f"UPDATE detections SET review_status=?,notes=?,excluded_at=? "
                    f"WHERE run_id=? AND id IN ({ph_a})",
                    [status, notes, new_excl_at, run_id, *act_ids],
                )
                conn.executemany(
                    "INSERT INTO review_events(id,detection_id,action,old_value_json,new_value_json,created_at) "
                    "VALUES(?,?,?,?,?,?)",
                    [
                        (
                            str(uuid.uuid4()),
                            str(r["id"]),
                            "bulk_review_decision",
                            _json({"review_status": r["review_status"], "notes": r["notes"], "excluded_at": r["excluded_at"]}),
                            _json({"review_status": status, "notes": notes, "excluded": bool(excluded), "excluded_at": new_excl_at}),
                            now,
                        )
                        for r in active_rows
                    ],
                )
                updated_ids.extend(act_ids)

            if updated_ids:
                result = _load(job["result_json"], {})
                if isinstance(result, dict):
                    upd_set = set(updated_ids)
                    changed_json = False
                    for coll_key in ("assets", "image_detection_assets"):
                        coll = result.get(coll_key)
                        if not isinstance(coll, list):
                            continue
                        for asset_item in coll:
                            if not isinstance(asset_item, dict):
                                continue
                            dets_list = asset_item.get("detections")
                            if isinstance(dets_list, list):
                                for d in dets_list:
                                    if isinstance(d, dict) and str(d.get("id") or "") in upd_set:
                                        d["review_status"] = status
                                        d["notes"] = notes
                                        d["excluded"] = bool(excluded)
                                        d["excluded_at"] = new_excl_at
                                        changed_json = True
                    if changed_json:
                        conn.execute("UPDATE jobs SET result_json=?,updated_at=? WHERE id=?", (_json(result), now, job_id))
        return {
            "updated_ids": updated_ids,
            "updated_count": len(updated_ids),
            "skipped_count": max(0, len(clean_ids) - len(updated_ids)),
        }

    def review_detection(self, detection_id: str, decision: dict[str, Any]) -> dict[str, Any]:
        """Persist the review status and notes, with an immutable audit event."""
        now = _now()
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM detections WHERE id=?", (detection_id,)).fetchone()
            if row is None:
                raise StoreError(f"Unknown detection: {detection_id}")
            if row["retired_at"] is not None:
                raise StoreError("This detection is no longer part of the active inference result; its review history is retained read-only.")
            old_value = {"review_status": row["review_status"], "notes": row["notes"]}
            new_value = {"review_status": decision["status"], "notes": decision.get("notes", "")}
            conn.execute("UPDATE detections SET review_status=?,notes=? WHERE id=?",
                         (decision["status"], decision.get("notes", ""), detection_id))
            self._sync_job_detection_payload(
                conn, str(row["run_id"]), detection_id,
                {"review_status": decision["status"], "notes": decision.get("notes", "")},
                source_asset_path=(conn.execute("SELECT path FROM assets WHERE id=?", (row["asset_id"],)).fetchone() or {"path": None})["path"],
            )
            conn.execute("INSERT INTO review_events(id,detection_id,action,old_value_json,new_value_json,created_at) VALUES(?,?,?,?,?,?)",
                         (str(uuid.uuid4()), detection_id, "review_decision", _json(old_value), _json(new_value), now))
        return {"detection_id": detection_id, "status": decision["status"],
                "notes": decision.get("notes", ""), "updated_at": now}

    def list_completed_inference_job_refs(self, project_id: str) -> list[dict[str, Any]]:
        """Read compact job identities and requests without hydrating historical detections."""
        with closing(self.connect()) as conn:
            rows = conn.execute("SELECT id,run_id,kind,status,project_id,request_json FROM jobs "
                "WHERE project_id=? AND kind='inference' AND status='completed' AND run_id IS NOT NULL ORDER BY created_at,id", (project_id,)).fetchall()
        return [{"id": r["id"], "run_id": r["run_id"], "kind": r["kind"], "status": r["status"],
                 "project_id": r["project_id"], "request": _load(r["request_json"], {})} for r in rows]

    def human_approved_detection_ids(self, run_id: str, ids: list[str]) -> set[str]:
        """Require an explicit current positive review and its associated human review event."""
        if not ids:
            return set()
        with closing(self.connect()) as conn:
            rows = conn.execute("SELECT d.id FROM detections d WHERE d.run_id=? AND d.retired_at IS NULL "
                "AND d.excluded_at IS NULL AND d.review_status IN ('approved','confirmed') AND d.id IN (" +
                ",".join("?" for _ in ids) + ") AND EXISTS (SELECT 1 FROM review_events e WHERE e.detection_id=d.id "
                "AND e.action IN ('review_decision','bulk_review_decision') AND json_valid(e.new_value_json) "
                "AND json_extract(e.new_value_json,'$.review_status') IN ('approved','confirmed'))", (run_id, *ids)).fetchall()
        return {str(r["id"]) for r in rows}

    def list_trusted_site_reference_candidates(self, project_id: str, class_indices: list[int], *, limit: int = 200) -> list[dict[str, Any]]:
        """Read current human-reviewed positives only, never stale snapshot paths."""
        indices = sorted({int(i) for i in class_indices if 0 <= int(i) <= 40})
        if not project_id or not indices:
            return []
        placeholders = ",".join("?" for _ in indices)
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT d.*,a.path AS asset_path,j.id AS source_job_id,j.request_json AS source_request_json "
                "FROM detections d JOIN assets a ON a.id=d.asset_id "
                "JOIN jobs j ON j.run_id=d.run_id AND j.kind='inference' AND j.status='completed' "
                "WHERE j.project_id=? AND d.model_index IN (" + placeholders + ") "
                "AND d.retired_at IS NULL AND d.excluded_at IS NULL "
                "AND d.review_status IN ('approved','confirmed') "
                "AND EXISTS (SELECT 1 FROM review_events e WHERE e.detection_id=d.id "
                "AND e.action IN ('review_decision','bulk_review_decision') "
                "AND json_valid(e.new_value_json) "
                "AND json_extract(e.new_value_json,'$.review_status') IN ('approved','confirmed')) "
                "ORDER BY d.created_at DESC,d.id DESC LIMIT ?",
                (project_id, *indices, max(1, min(1000, int(limit)))),
            ).fetchall()
        output = self._serialize_detection_rows(rows)
        for item, row in zip(output, rows):
            item["source_job_id"] = row["source_job_id"]
            item["source_request"] = _load(row["source_request_json"], {})
        return output

    def get_detection_inference_context(self, detection_id: str) -> dict[str, Any] | None:
        """Find the inference job and source asset that own a persisted detection."""
        with closing(self.connect()) as conn, conn:
            row = conn.execute(
                "SELECT d.run_id,a.path AS asset_path FROM detections d "
                "LEFT JOIN assets a ON a.id=d.asset_id WHERE d.id=?",
                (str(detection_id),),
            ).fetchone()
            if row is None:
                return None
            job = conn.execute(
                "SELECT id, project_id FROM jobs WHERE run_id=? AND kind='inference' "
                "ORDER BY created_at DESC,id DESC LIMIT 1",
                (row["run_id"],),
            ).fetchone()
        if job is None:
            return None
        return {
            "job_id": job["id"],
            "project_id": job["project_id"],
            "run_id": row["run_id"],
            "asset_path": row["asset_path"],
        }

    def update_detection_module_association(
        self, job_id: str, detection_id: str, association: dict[str, Any]
    ) -> dict[str, Any]:
        """Persist a recalculated module association in SQLite and inference payloads."""
        if not isinstance(association, dict):
            raise StoreError("Module association must be a structured object")
        _json(association)
        module_id = association.get("module_id")
        if module_id is not None:
            module_id = str(module_id).strip()
            if not module_id or len(module_id) > 200:
                raise StoreError("Module association contains an invalid module ID")
        with self.transaction() as conn:
            job = conn.execute(
                "SELECT id,run_id,result_json,kind,status FROM jobs WHERE id=?", (job_id,)
            ).fetchone()
            if job is None or job["kind"] != "inference" or job["status"] != "completed" or not job["run_id"]:
                raise StoreError("Module association updates require a completed inference job")
            row = conn.execute(
                "SELECT measurement_json FROM detections WHERE id=? AND run_id=? AND retired_at IS NULL",
                (detection_id, job["run_id"]),
            ).fetchone()
            if row is None:
                raise StoreError(f"Unknown active detection for module association: {detection_id}")

            measurement = _load(row["measurement_json"], {})
            if not isinstance(measurement, dict):
                measurement = {}
            measurement["module_id"] = module_id
            measurement["module_association"] = association
            provenance = measurement.setdefault("provenance", {})
            if not isinstance(provenance, dict):
                provenance = {}
                measurement["provenance"] = provenance
            provenance["module_id"] = module_id
            provenance["module_association"] = association
            conn.execute(
                "UPDATE detections SET measurement_json=? WHERE id=? AND run_id=?",
                (_json(measurement), detection_id, job["run_id"]),
            )

            result = _load(job["result_json"], {})
            if not isinstance(result, dict):
                raise StoreError("The persisted inference result is unavailable for module association update")
            changed = False
            for collection_name in ("assets", "image_detection_assets"):
                collection = result.get(collection_name)
                if not isinstance(collection, list):
                    continue
                for asset in collection:
                    if not isinstance(asset, dict):
                        continue
                    for item in asset.get("detections") or []:
                        if not isinstance(item, dict):
                            continue
                        item_id = str(item.get("id") or "")
                        canonical_id = str(item.get("canonical_review_detection_id") or "")
                        if item_id == detection_id or canonical_id == detection_id:
                            item["module_id"] = module_id
                            item["module_association"] = association
                            changed = True
            if not changed and result.get("detections_compacted") is not True:
                raise StoreError("The detection is absent from the persisted inference result")
            conn.execute(
                "UPDATE jobs SET result_json=?,updated_at=? WHERE id=?",
                (_json(result), _now(), job_id),
            )
        return {"detection_id": detection_id, "module_id": module_id,
                "module_association": association, "updated_at": _now()}

    @staticmethod
    def _serialize_detection_rows(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
        """Decode indexed rows with canonical class names for paginated clients."""
        try:
            from .config import load_class_map
            class_map = load_class_map()
        except Exception:
            class_map = None
        output = []
        for row in rows:
            measurement = _load(row["measurement_json"], {})
            measurement = measurement if isinstance(measurement, dict) else {}
            provenance = measurement.get("provenance") if isinstance(measurement.get("provenance"), dict) else {}
            prov_extra = provenance.get("extra_measurement") if isinstance(provenance.get("extra_measurement"), dict) else {}
            for _tk in ("t_max_c", "t_min_c", "t_mean_c", "t_hot_statistic_c", "t_ref_c", "delta_t_c", "measurement_state", "measurement_quality"):
                if measurement.get(_tk) is None and prov_extra.get(_tk) is not None:
                    measurement[_tk] = prov_extra[_tk]
            model_index = int(row["model_index"])
            class_info = class_map.model_by_index.get(model_index) if class_map else None
            output.append({
                "id": row["id"], "asset_id": row["asset_id"], "asset_path": row["asset_path"],
                "model_index": model_index, "class_index": model_index, "class_id": row["class_id"],
                "class_name": class_info["name"] if class_info else f"class_{model_index}",
                "class_display_name": inference_display_name(class_info) if class_info else f"Class {model_index}",
                # Surface persistent raw lineage for paginated corpus and review consumers.
                **{key: provenance[key] for key in ("raw_yolo_class_index", "raw_yolo_class_name", "module_technology", "vlm_site_reference_ids") if key in provenance},
                "confidence": row["confidence"], "geometry": _load(row["geometry_json"], {}),
                "measurement": measurement, "detection_source": measurement.get("detection_source"),
                "source_image": measurement.get("source_image"),
                "module_id": measurement.get("module_id", provenance.get("module_id")),
                "module_association": measurement.get("module_association", provenance.get("module_association")),
                "source_frame_id": measurement.get("source_frame_id"),
                "source_frame_aliases": measurement.get("source_frame_aliases", []),
                "consensus_frame_count": int(measurement.get("consensus_frame_count", 0) or 0),
                "consensus_promoted": bool(measurement.get("consensus_promoted", False)),
                "t_max_c": measurement.get("t_max_c"),
                "t_min_c": measurement.get("t_min_c"),
                "t_mean_c": measurement.get("t_mean_c"),
                "nearest_raw_images": measurement.get("nearest_raw_images", []),
                "raw_image_markers": measurement.get("raw_image_markers", []),
                "t_hot_statistic_c": measurement.get("t_hot_statistic_c"),
                "t_ref_c": measurement.get("t_ref_c"),
                "delta_t_c": measurement.get("delta_t_c"),
                "measurement_state": measurement.get("measurement_state"),
                "measurement_quality": measurement.get("measurement_quality"),
                "missed_diagnosis": measurement.get("missed_diagnosis"),
                "raw_image_check": measurement.get("raw_image_check"),
                "notes": row["notes"], "review_status": row["review_status"],
                "manual": bool(
                    measurement.get("reviewed_missed_issue")
                    or measurement.get("detection_source") == "reviewer_manual"
                    or str(row["id"]).startswith("man-")
                ),
                "saved_to_training": bool(measurement.get("reviewed_missed_issue")),
                "edited": bool(measurement.get("edited", False)),
                "created_at": row["created_at"], "retired_at": row["retired_at"],
                "excluded_at": row["excluded_at"], "excluded": row["excluded_at"] is not None,
            })
        return output

    def get_run_asset_by_path(self, run_id: str, asset_path: str | Path) -> dict[str, Any] | None:
        """Resolve an asset only when it is linked to the requested run."""
        try:
            normalized = str(Path(asset_path).expanduser().resolve(strict=False))
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise StoreError("Asset path is invalid.") from exc
        with closing(self.connect()) as conn, conn:
            row = conn.execute(
                "SELECT a.id,a.path,a.kind,a.metadata_json FROM run_assets ra "
                "JOIN assets a ON a.id=ra.asset_id WHERE ra.run_id=? AND a.path=? "
                "AND ra.retired_at IS NULL ORDER BY CASE WHEN ra.role='inference_input' THEN 0 ELSE 1 END LIMIT 1",
                (str(run_id), normalized),
            ).fetchone()
        if row is None:
            return None
        return {"asset_id": row["id"], "asset_path": row["path"], "kind": row["kind"],
                "metadata": _load(row["metadata_json"], {})}

    def get_run_asset(self, run_id: str, asset_id: str) -> dict[str, Any] | None:
        """Resolve an asset ID only through its active link to the requested run."""
        with closing(self.connect()) as conn, conn:
            row = conn.execute(
                "SELECT a.id,a.path,a.kind,a.metadata_json FROM run_assets ra "
                "JOIN assets a ON a.id=ra.asset_id WHERE ra.run_id=? AND ra.asset_id=? "
                "AND ra.retired_at IS NULL LIMIT 1",
                (str(run_id), str(asset_id)),
            ).fetchone()
        if row is None:
            return None
        return {"asset_id": row["id"], "asset_path": row["path"], "kind": row["kind"],
                "metadata": _load(row["metadata_json"], {})}

    def active_detection_count(self, run_id: str) -> int:
        """Count active rows without materializing geometry or imposing a page limit."""
        with closing(self.connect()) as conn:
            return int(conn.execute(
                "SELECT COUNT(*) FROM detections WHERE run_id=? AND retired_at IS NULL AND excluded_at IS NULL",
                (run_id,),
            ).fetchone()[0])

    def list_detections(
        self, run_id: str, *, limit: int = 50000, include_retired: bool = False,
        include_excluded: bool = False,
    ) -> list[dict[str, Any]]:
        """List active detections; retired and excluded rows are opt-in for audit views."""
        conditions = ["d.run_id=?"]
        if not include_retired:
            conditions.append("d.retired_at IS NULL")
        if not include_excluded:
            conditions.append("d.excluded_at IS NULL")
        where = " AND ".join(conditions)
        with closing(self.connect()) as conn, conn:
            rows = conn.execute(
                f"SELECT d.*,a.id AS asset_id,a.path AS asset_path FROM detections d "
                f"LEFT JOIN assets a ON a.id=d.asset_id WHERE {where} "
                "ORDER BY d.created_at,d.id LIMIT ?",
                (run_id, int(limit)),
            ).fetchall()
        return self._serialize_detection_rows(rows)

    def list_detections_by_ids(self, run_id: str, detection_ids: list[str]) -> list[dict[str, Any]]:
        """Fetch a bounded explicit selection of detections, including excluded rows."""
        values = list(dict.fromkeys(str(value).strip() for value in detection_ids if str(value).strip()))
        if not values or len(values) > 250 or len(values) != len(detection_ids):
            raise StoreError("Detection selection must contain 1–250 unique non-empty IDs")
        placeholders = ",".join("?" for _ in values)
        with closing(self.connect()) as conn, conn:
            rows = conn.execute(
                f"SELECT d.*,a.id AS asset_id,a.path AS asset_path FROM detections d "
                f"LEFT JOIN assets a ON a.id=d.asset_id WHERE d.run_id=? AND d.retired_at IS NULL "
                f"AND d.id IN ({placeholders}) ORDER BY d.created_at,d.id",
                [str(run_id), *values],
            ).fetchall()
        return self._serialize_detection_rows(rows)

    @staticmethod
    def _decode_detection_cursor(cursor: str) -> tuple[str, str]:
        """Decode an opaque cursor without accepting SQL fragments or oversized values."""
        try:
            encoded = str(cursor).encode("ascii")
            if not encoded or len(encoded) > 4096:
                raise ValueError("cursor length is invalid")
            raw = base64.b64decode(encoded + b"=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
            payload = json.loads(raw.decode("utf-8"))
            created_at = payload.get("created_at") if isinstance(payload, dict) else None
            detection_id = payload.get("id") if isinstance(payload, dict) else None
            if (not isinstance(created_at, str) or not 1 <= len(created_at) <= 64
                    or not isinstance(detection_id, str) or not 1 <= len(detection_id) <= 200):
                raise ValueError("cursor fields are invalid")
            return created_at, detection_id
        except (ValueError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
            raise StoreError("Invalid detection pagination cursor.") from exc

    @staticmethod
    def _encode_detection_cursor(created_at: str, detection_id: str) -> str:
        payload = json.dumps({"created_at": created_at, "id": detection_id}, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")

    def _resolve_run_asset_id_for_filter(self, run_id: str, asset_path: str) -> tuple[str | None, str]:
        """Resolve a run's linked asset_id by resolved or case-folded path so moved/case-varied paths still match."""
        try:
            normalized = str(Path(asset_path).expanduser().resolve())
        except (OSError, RuntimeError, ValueError) as exc:
            raise StoreError("Detection asset path is invalid.") from exc
        norm_key = os.path.normcase(normalized)
        with closing(self.connect()) as conn:
            rows = conn.execute(
                "SELECT a.id, a.path FROM run_assets ra JOIN assets a ON a.id=ra.asset_id "
                "WHERE ra.run_id=? AND ra.retired_at IS NULL",
                (str(run_id),),
            ).fetchall()
        for r in rows:
            rp = str(r["path"] or "")
            if rp == normalized or os.path.normcase(rp) == norm_key:
                return str(r["id"]), normalized
            try:
                if os.path.normcase(str(Path(rp).expanduser().resolve())) == norm_key:
                    return str(r["id"]), normalized
            except (OSError, RuntimeError):
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/store.py:5395", exc_info=True)
                continue
        return None, normalized

    def get_detection_summary(self, run_id: str, *, asset_path: str | None = None) -> dict[str, Any]:
        """Return compact database-side detection counts for review filters and asset navigation."""
        conditions = ["d.run_id=?", "d.retired_at IS NULL"]
        params: list[Any] = [str(run_id)]
        if asset_path:
            matched_aid, normalized_asset_path = self._resolve_run_asset_id_for_filter(str(run_id), asset_path)
            if matched_aid:
                conditions.append("d.asset_id=?")
                params.append(matched_aid)
            else:
                conditions.append("LOWER(a.path)=LOWER(?)")
                params.append(normalized_asset_path)
        where = " AND ".join(conditions)
        with closing(self.connect()) as conn, conn:
            totals = conn.execute(
                "SELECT COUNT(*) AS total_count, "
                "SUM(CASE WHEN d.excluded_at IS NULL THEN 1 ELSE 0 END) AS active_count, "
                "SUM(CASE WHEN d.excluded_at IS NOT NULL THEN 1 ELSE 0 END) AS excluded_count "
                "FROM detections d LEFT JOIN assets a ON a.id=d.asset_id WHERE " + where, params
            ).fetchone()
            status_rows = conn.execute(
                "SELECT d.review_status,COUNT(*) AS count FROM detections d "
                "LEFT JOIN assets a ON a.id=d.asset_id WHERE " + where +
                " AND d.excluded_at IS NULL GROUP BY d.review_status ORDER BY d.review_status", params
            ).fetchall()
            # HR-80-CLASSWISE-STORE: Single-pass per-class confidence stats, histogram buckets, & review counts.
            class_rows = conn.execute(
                "SELECT d.model_index, d.class_id, COUNT(*) AS count, "
                "SUM(CASE WHEN d.review_status='confirmed' THEN 1 ELSE 0 END) AS confirmed_count, "
                "SUM(CASE WHEN d.review_status='needs_review' OR d.review_status IS NULL THEN 1 ELSE 0 END) AS needs_review_count, "
                "SUM(CASE WHEN d.review_status='rejected' THEN 1 ELSE 0 END) AS rejected_count, "
                "MIN(d.confidence) AS min_conf, AVG(d.confidence) AS avg_conf, MAX(d.confidence) AS max_conf, "
                "SUM(CASE WHEN d.confidence < 0.15 THEN 1 ELSE 0 END) AS conf_lt_15, "
                "SUM(CASE WHEN d.confidence >= 0.15 AND d.confidence < 0.25 THEN 1 ELSE 0 END) AS conf_15_25, "
                "SUM(CASE WHEN d.confidence >= 0.25 AND d.confidence < 0.50 THEN 1 ELSE 0 END) AS conf_25_50, "
                "SUM(CASE WHEN d.confidence >= 0.50 THEN 1 ELSE 0 END) AS conf_ge_50 "
                "FROM detections d "
                "LEFT JOIN assets a ON a.id=d.asset_id WHERE " + where +
                " AND d.excluded_at IS NULL GROUP BY d.model_index,d.class_id ORDER BY count DESC, d.model_index ASC", params
            ).fetchall()
            asset_rows = conn.execute(
                "SELECT a.id AS asset_id,a.path AS asset_path,COUNT(*) AS count "
                "FROM detections d LEFT JOIN assets a ON a.id=d.asset_id WHERE " + where +
                " AND d.excluded_at IS NULL GROUP BY a.id,a.path ORDER BY a.path", params
            ).fetchall()
        return {
            "run_id": str(run_id),
            "asset_path": str(Path(asset_path).expanduser().resolve()) if asset_path else None,
            "total_count": int(totals["total_count"] or 0),
            "active_count": int(totals["active_count"] or 0),
            "excluded_count": int(totals["excluded_count"] or 0),
            "status_counts": {str(row["review_status"]): int(row["count"]) for row in status_rows},
            "class_counts": [
                {
                    "model_index": int(row["model_index"]),
                    "class_id": int(row["class_id"]),
                    "count": int(row["count"]),
                    "confirmed_count": int(row["confirmed_count"] or 0),
                    "needs_review_count": int(row["needs_review_count"] or 0),
                    "rejected_count": int(row["rejected_count"] or 0),
                    "min_confidence": round(float(row["min_conf"]), 4) if row["min_conf"] is not None else None,
                    "avg_confidence": round(float(row["avg_conf"]), 4) if row["avg_conf"] is not None else None,
                    "max_confidence": round(float(row["max_conf"]), 4) if row["max_conf"] is not None else None,
                    "confidence_buckets": {
                        "lt_15": int(row["conf_lt_15"] or 0),
                        "15_25": int(row["conf_15_25"] or 0),
                        "25_50": int(row["conf_25_50"] or 0),
                        "ge_50": int(row["conf_ge_50"] or 0),
                    },
                }
                for row in class_rows
            ],
            "asset_counts": [
                {"asset_id": row["asset_id"], "asset_path": row["asset_path"], "count": int(row["count"])}
                for row in asset_rows
            ],
        }

    def get_multi_run_classwise_summary(self, run_ids: Sequence[str]) -> dict[str, Any]:
        """Aggregate per-class counts, confidence stats, and per-run breakdown across multiple inference runs."""
        clean_ids = list(dict.fromkeys(str(rid).strip() for rid in (run_ids or []) if str(rid or "").strip()))
        if not clean_ids:
            return {"class_counts": [], "by_run": {}}
        agg_by_cls: dict[int, dict[str, Any]] = {}
        by_run: dict[str, list[dict[str, Any]]] = {}
        with closing(self.connect()) as conn:
            for start_i in range(0, len(clean_ids), 400):
                chunk = clean_ids[start_i:start_i + 400]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"SELECT d.run_id, d.model_index, d.class_id, COUNT(*) AS count, "
                    f"SUM(CASE WHEN d.review_status='confirmed' THEN 1 ELSE 0 END) AS confirmed_count, "
                    f"SUM(CASE WHEN d.review_status='needs_review' OR d.review_status IS NULL THEN 1 ELSE 0 END) AS needs_review_count, "
                    f"SUM(CASE WHEN d.review_status='rejected' THEN 1 ELSE 0 END) AS rejected_count, "
                    f"MIN(d.confidence) AS min_conf, AVG(d.confidence) AS avg_conf, MAX(d.confidence) AS max_conf, "
                    f"SUM(d.confidence) AS sum_conf, COUNT(d.confidence) AS conf_n, "
                    f"SUM(CASE WHEN d.confidence < 0.15 THEN 1 ELSE 0 END) AS conf_lt_15, "
                    f"SUM(CASE WHEN d.confidence >= 0.15 AND d.confidence < 0.25 THEN 1 ELSE 0 END) AS conf_15_25, "
                    f"SUM(CASE WHEN d.confidence >= 0.25 AND d.confidence < 0.50 THEN 1 ELSE 0 END) AS conf_25_50, "
                    f"SUM(CASE WHEN d.confidence >= 0.50 THEN 1 ELSE 0 END) AS conf_ge_50 "
                    f"FROM detections d "
                    f"WHERE d.run_id IN ({placeholders}) AND d.retired_at IS NULL AND d.excluded_at IS NULL "
                    f"GROUP BY d.run_id, d.model_index, d.class_id",
                    chunk,
                ).fetchall()
                for row in rows:
                    rid = str(row["run_id"])
                    midx = int(row["model_index"])
                    cid = int(row["class_id"])
                    cnt = int(row["count"] or 0)
                    avg_c = round(float(row["avg_conf"]), 4) if row["avg_conf"] is not None else None
                    by_run.setdefault(rid, []).append({
                        "model_index": midx,
                        "class_id": cid,
                        "count": cnt,
                        "confirmed_count": int(row["confirmed_count"] or 0),
                        "needs_review_count": int(row["needs_review_count"] or 0),
                        "rejected_count": int(row["rejected_count"] or 0),
                        "min_confidence": round(float(row["min_conf"]), 4) if row["min_conf"] is not None else None,
                        "avg_confidence": avg_c,
                        "max_confidence": round(float(row["max_conf"]), 4) if row["max_conf"] is not None else None,
                    })
                    cur = agg_by_cls.get(midx)
                    if cur is None:
                        cur = {
                            "model_index": midx,
                            "class_id": cid,
                            "count": 0,
                            "run_count": 0,
                            "confirmed_count": 0,
                            "needs_review_count": 0,
                            "rejected_count": 0,
                            "_min_conf": None,
                            "_max_conf": None,
                            "_sum_conf": 0.0,
                            "_conf_n": 0,
                            "confidence_buckets": {"lt_15": 0, "15_25": 0, "25_50": 0, "ge_50": 0},
                            "runs": [],
                        }
                        agg_by_cls[midx] = cur
                    cur["count"] += cnt
                    cur["run_count"] += 1
                    cur["confirmed_count"] += int(row["confirmed_count"] or 0)
                    cur["needs_review_count"] += int(row["needs_review_count"] or 0)
                    cur["rejected_count"] += int(row["rejected_count"] or 0)
                    if row["min_conf"] is not None:
                        mv = float(row["min_conf"])
                        cur["_min_conf"] = mv if cur["_min_conf"] is None else min(cur["_min_conf"], mv)
                    if row["max_conf"] is not None:
                        xv = float(row["max_conf"])
                        cur["_max_conf"] = xv if cur["_max_conf"] is None else max(cur["_max_conf"], xv)
                    cur["_sum_conf"] += float(row["sum_conf"] or 0.0)
                    cur["_conf_n"] += int(row["conf_n"] or 0)
                    cur["confidence_buckets"]["lt_15"] += int(row["conf_lt_15"] or 0)
                    cur["confidence_buckets"]["15_25"] += int(row["conf_15_25"] or 0)
                    cur["confidence_buckets"]["25_50"] += int(row["conf_25_50"] or 0)
                    cur["confidence_buckets"]["ge_50"] += int(row["conf_ge_50"] or 0)
                    cur["runs"].append({
                        "run_id": rid,
                        "count": cnt,
                        "confirmed_count": int(row["confirmed_count"] or 0),
                        "needs_review_count": int(row["needs_review_count"] or 0),
                        "rejected_count": int(row["rejected_count"] or 0),
                        "avg_confidence": avg_c,
                    })

        out_classes: list[dict[str, Any]] = []
        for cur in agg_by_cls.values():
            conf_n = int(cur.pop("_conf_n") or 0)
            sum_c = float(cur.pop("_sum_conf") or 0.0)
            min_c = cur.pop("_min_conf")
            max_c = cur.pop("_max_conf")
            cur["min_confidence"] = round(float(min_c), 4) if min_c is not None else None
            cur["avg_confidence"] = round(sum_c / conf_n, 4) if conf_n > 0 else None
            cur["max_confidence"] = round(float(max_c), 4) if max_c is not None else None
            cur["runs"].sort(key=lambda r: (-int(r["count"]), str(r["run_id"])))
            out_classes.append(cur)
        out_classes.sort(key=lambda c: (-int(c["count"]), int(c["model_index"])))
        for rid_k in by_run:
            by_run[rid_k].sort(key=lambda c: (-int(c["count"]), int(c["model_index"])))
        return {"class_counts": out_classes, "by_run": by_run}

    def list_detections_page(
        self, run_id: str, *, limit: int = 500, cursor: str | None = None,
        include_retired: bool = False, include_excluded: bool = False,
        asset_path: str | None = None, model_index: int | None = None,
        review_status: str | None = None,
        min_confidence: float | None = None, search: str | None = None,
    ) -> dict[str, Any]:
        """Return a stable, bounded keyset page without loading the entire run into memory."""
        try:
            page_limit = int(limit)
        except (TypeError, ValueError, OverflowError) as exc:
            raise StoreError("Detection page limit must be an integer between 1 and 2000.") from exc
        if not 1 <= page_limit <= 2000:
            raise StoreError("Detection page limit must be between 1 and 2000.")

        base_conditions = ["d.run_id=?"]
        base_params: list[Any] = [str(run_id)]
        if not include_retired:
            base_conditions.append("d.retired_at IS NULL")
        if not include_excluded:
            base_conditions.append("d.excluded_at IS NULL")
        if asset_path:
            matched_aid, normalized_asset_path = self._resolve_run_asset_id_for_filter(str(run_id), asset_path)
            if matched_aid:
                base_conditions.append("d.asset_id=?")
                base_params.append(matched_aid)
            else:
                base_conditions.append("LOWER(a.path)=LOWER(?)")
                base_params.append(normalized_asset_path)
        if model_index is not None:
            try:
                class_index = int(model_index)
            except (TypeError, ValueError, OverflowError) as exc:
                raise StoreError("Detection model index must be between 0 and 40.") from exc
            if not 0 <= class_index <= 40:
                raise StoreError("Detection model index must be between 0 and 40.")
            base_conditions.append("d.model_index=?")
            base_params.append(class_index)
        if review_status:
            valid_review_statuses = {"pending", "approved", "rejected", "needs_review", "confirmed", "unclassified", "vlm_auto_reclassified"}
            if str(review_status) not in valid_review_statuses:
                raise StoreError("Unsupported detection review status filter.")
            if str(review_status) == "vlm_auto_reclassified":
                base_conditions.append("d.vlm_action='reclassified' AND d.vlm_changed=1")
            else:
                base_conditions.append("d.review_status=?")
                base_params.append(str(review_status))
        if min_confidence is not None:
            base_conditions.append("d.confidence>=?")
            base_params.append(float(min_confidence))
        if search and str(search).strip():
            needle = str(search).strip().casefold()
            escaped_needle = needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like_pat = f"%{escaped_needle}%"
            matched_indices: list[int] = []
            try:
                from .config import inference_display_name, load_class_map
                for idx, entry in load_class_map().model_by_index.items():
                    if (
                        needle in str(entry.get("name") or "").casefold()
                        or needle in str(entry.get("display_name") or "").casefold()
                        or needle in inference_display_name(entry).casefold()
                    ):
                        matched_indices.append(int(idx))
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback at line 4230", exc_info=True)
            or_clauses = [
                "LOWER(d.id) LIKE ? ESCAPE '\\'",
                "LOWER(CAST(d.class_id AS TEXT)) LIKE ? ESCAPE '\\'",
                "LOWER(COALESCE(d.notes, '')) LIKE ? ESCAPE '\\'",
                "LOWER(COALESCE(d.measurement_json, '')) LIKE ? ESCAPE '\\'",
            ]
            or_params: list[Any] = [like_pat, like_pat, like_pat, like_pat]
            if matched_indices:
                placeholders = ",".join("?" for _ in matched_indices)
                or_clauses.append(f"d.model_index IN ({placeholders})")
                or_params.extend(matched_indices)
            base_conditions.append("(" + " OR ".join(or_clauses) + ")")
            base_params.extend(or_params)
        base_where = " AND ".join(base_conditions)
        with closing(self.connect()) as conn, conn:
            total_row = conn.execute(
                "SELECT COUNT(*) AS total FROM detections d LEFT JOIN assets a ON a.id=d.asset_id WHERE "
                + base_where, base_params
            ).fetchone()
            conditions = list(base_conditions)
            params = list(base_params)
            if cursor:
                last_created, last_id = self._decode_detection_cursor(cursor)
                conditions.append("(d.created_at>? OR (d.created_at=? AND d.id>?))")
                params.extend((last_created, last_created, last_id))
            rows = conn.execute(
                "SELECT d.*,a.id AS asset_id,a.path AS asset_path FROM detections d "
                "LEFT JOIN assets a ON a.id=d.asset_id WHERE " + " AND ".join(conditions) +
                " ORDER BY d.created_at,d.id LIMIT ?",
                (*params, page_limit + 1),
            ).fetchall()

        has_more = len(rows) > page_limit
        visible_rows = rows[:page_limit]
        items = self._serialize_detection_rows(visible_rows)
        next_cursor = None
        if has_more and visible_rows:
            last = visible_rows[-1]
            next_cursor = self._encode_detection_cursor(str(last["created_at"]), str(last["id"]))
        return {
            "items": items, "total_count": int(total_row["total"] or 0),
            "limit": page_limit, "next_cursor": next_cursor, "has_more": has_more,
            "include_retired": bool(include_retired), "include_excluded": bool(include_excluded),
        }

    def register_export(self, project_id: str, export_type: str, path: str | Path, *,
                        run_id: str | None = None, job_id: str | None = None,
                        sha256: str | None = None, metadata: dict[str, Any] | None = None) -> str:
        """Execute register export on ``SQLiteStore``."""
        export_path = Path(path).expanduser().resolve(strict=True)
        if not export_path.is_file():
            raise StoreError("Export path must point to an existing file")
        actual_digest = self._file_sha256(export_path)
        supplied_digest = str(sha256 or "").strip().lower() or None
        if supplied_digest and actual_digest and supplied_digest != actual_digest:
            raise StoreError("Export checksum does not match the file on disk")
        digest = actual_digest or supplied_digest
        export_id = str(uuid.uuid4())
        with self.transaction() as conn:
            project = conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone()
            if project is None:
                raise StoreError(f"Unknown project: {project_id}")
            if run_id:
                run = conn.execute("SELECT project_id FROM runs WHERE id=?", (run_id,)).fetchone()
                if run is None or run["project_id"] != project_id:
                    raise StoreError("The export run must belong to the selected project")
            if job_id:
                job = conn.execute("SELECT project_id,run_id FROM jobs WHERE id=?", (job_id,)).fetchone()
                if job is None or job["project_id"] != project_id:
                    raise StoreError("The export job must belong to the selected project")
                if run_id and job["run_id"] != run_id:
                    raise StoreError("The export job and run identifiers do not match")
                if run_id is None:
                    run_id = job["run_id"]
            export_metadata = dict(metadata or {})
            export_metadata.setdefault("file_size_bytes", export_path.stat().st_size)
            export_metadata.setdefault("file_name", export_path.name)
            conn.execute(
                "INSERT INTO exports(id,project_id,run_id,job_id,export_type,path,sha256,metadata_json,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (export_id, project_id, run_id, job_id, str(export_type), str(export_path), digest,
                 _json(export_metadata), _now()),
            )
        return export_id

    def delete_export_record(self, export_id: str, *, expected_path: str | Path | None = None) -> bool:
        """Delete one export catalogue row after its managed artifact has been removed.

        ``expected_path`` prevents a stale retention scan from deleting a row whose
        path was changed between listing and deletion.
        """
        identifier = str(export_id or "").strip()
        if not identifier:
            return False
        with self.transaction() as conn:
            row = conn.execute("SELECT path FROM exports WHERE id=?", (identifier,)).fetchone()
            if row is None:
                return False
            if expected_path is not None:
                expected = os.path.normcase(str(Path(expected_path).expanduser().resolve(strict=False)))
                recorded = os.path.normcase(str(Path(row["path"]).expanduser().resolve(strict=False)))
                if expected != recorded:
                    raise StoreError("Export path changed during managed retention; record was preserved")
            conn.execute("DELETE FROM exports WHERE id=?", (identifier,))
        return True

    def backup_to(self, destination: str | Path) -> None:
        """Execute backup to on ``SQLiteStore``."""
        dest = Path(destination)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self.maintenance_lock:
            source = self.connect()
            try:
                target = sqlite3.connect(dest, timeout=30.0)
                try:
                    source.backup(target)
                    target.commit()
                finally:
                    target.close()
            finally:
                source.close()
            check = sqlite3.connect(dest, timeout=30.0)
            try:
                result = check.execute("PRAGMA integrity_check").fetchone()[0]
                if result != "ok":
                    raise StoreError(f"Backup integrity check failed: {result}")
            finally:
                check.close()

    def get_database_storage_stats(self) -> dict[str, Any]:
        """Return live byte sizes and freelist reclaimable space for this SQLite database."""
        def _safe_size(p: Path) -> int:
            try:
                return int(p.stat().st_size) if p.is_file() and not p.is_symlink() else 0
            except OSError:
                return 0

        main_bytes = _safe_size(self.path)
        wal_bytes = _safe_size(Path(str(self.path) + "-wal"))
        shm_bytes = _safe_size(Path(str(self.path) + "-shm"))
        page_size = 0
        page_count = 0
        freelist_count = 0
        try:
            with closing(self.connect()) as conn:
                page_size = int(conn.execute("PRAGMA page_size").fetchone()[0] or 0)
                page_count = int(conn.execute("PRAGMA page_count").fetchone()[0] or 0)
                freelist_count = int(conn.execute("PRAGMA freelist_count").fetchone()[0] or 0)
        except Exception:
            logging.getLogger(__name__).debug("SQLite pragma storage probe skipped", exc_info=True)
        reclaimable_bytes = max(0, freelist_count * page_size)
        return {
            "path": str(self.path),
            "main_bytes": main_bytes,
            "wal_bytes": wal_bytes,
            "shm_bytes": shm_bytes,
            "total_bytes": main_bytes + wal_bytes + shm_bytes,
            "page_size": page_size,
            "page_count": page_count,
            "freelist_count": freelist_count,
            "reclaimable_bytes": reclaimable_bytes,
        }

    def vacuum_and_checkpoint(self) -> dict[str, Any]:
        """Run WAL TRUNCATE checkpoint, PRAGMA optimize, and VACUUM under maintenance_lock."""
        with self.maintenance_lock:
            before = self.get_database_storage_stats()
            conn = sqlite3.connect(self.path, timeout=self.busy_timeout_ms / 1000.0, isolation_level=None)
            try:
                conn.execute(f"PRAGMA busy_timeout={self.busy_timeout_ms}")
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                conn.execute("PRAGMA optimize")
                conn.execute("VACUUM")
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                conn.close()
            after = self.get_database_storage_stats()
        reclaimed = max(0, int(before["total_bytes"]) - int(after["total_bytes"]))
        wal_reclaimed = max(0, int(before["wal_bytes"]) - int(after["wal_bytes"]))
        return {
            "before": before,
            "after": after,
            "reclaimed_bytes": reclaimed,
            "wal_reclaimed_bytes": wal_reclaimed,
        }
