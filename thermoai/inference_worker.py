"""Headless, reusable child-process host for persisted inference jobs."""
from __future__ import annotations

from contextlib import closing

import argparse
import json
import signal
import threading
import time
import uuid
from datetime import datetime, timezone
import logging
import os
import re
import sys
import traceback
from pathlib import Path
from typing import Any

_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


def _get_cancel_path(runtime: Any, job_id: str) -> Path:
    """Resolve and prepare the per-job cancellation marker under the app home."""
    from .filesystem import is_link_or_reparse_point, reject_linked_path_components

    home = Path(runtime.state.home_dir)
    cache_root = home / "cache"
    worker_directory = cache_root / "inference_workers"
    if is_link_or_reparse_point(cache_root) or is_link_or_reparse_point(worker_directory):
        raise RuntimeError("Inference worker cancellation directory cannot be a link or reparse point.")
    worker_directory.mkdir(parents=True, exist_ok=True)
    reject_linked_path_components(home, worker_directory, label="Inference worker cancellation directory")
    cancel_path = worker_directory / f"{job_id}.cancel"
    if is_link_or_reparse_point(cancel_path):
        raise RuntimeError("Inference worker cancellation signal cannot be a link or reparse point.")
    return cancel_path


def _cleanup_cancel_path(cancel_path: Path) -> None:
    """Remove only a regular non-linked cancellation marker; never follow a link."""
    from .filesystem import is_regular_nonsymlink_file

    try:
        if is_regular_nonsymlink_file(cancel_path):
            cancel_path.unlink(missing_ok=True)
    except OSError:
        logging.warning("Could not remove inference cancellation marker %s", cancel_path, exc_info=True)


def _write_cancel_marker(cancel_path: Path) -> None:
    """Atomically create a regular, non-linked cancellation marker."""
    from .filesystem import is_link_or_reparse_point

    if is_link_or_reparse_point(cancel_path):
        raise RuntimeError("Inference worker cancellation signal cannot be a link or reparse point.")
    if cancel_path.exists():
        return
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
    descriptor = os.open(str(cancel_path), flags, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            descriptor = -1
            stream.write(datetime.now(timezone.utc).isoformat(timespec="seconds"))
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _job_timeout_seconds() -> float:
    raw = os.environ.get("SOLARPV_INFERENCE_JOB_TIMEOUT_SECONDS", "").strip()
    if not raw:
        return 0.0
    try:
        value = float(raw)
        return value if value > 0 else 0.0
    except ValueError:
        return 0.0


def _heartbeat_path(app_home: Path) -> Path:
    from .filesystem import is_link_or_reparse_point, reject_linked_path_components

    cache_root = app_home / "cache"
    worker_directory = cache_root / "inference_workers"
    if is_link_or_reparse_point(cache_root) or is_link_or_reparse_point(worker_directory):
        raise RuntimeError("Inference worker heartbeat directory cannot be a link or reparse point.")
    worker_directory.mkdir(parents=True, exist_ok=True)
    reject_linked_path_components(app_home, worker_directory, label="Inference worker heartbeat directory")
    heartbeat = worker_directory / "worker_heartbeat.json"
    if is_link_or_reparse_point(heartbeat):
        raise RuntimeError("Inference worker heartbeat file cannot be a link or reparse point.")
    return heartbeat


def _write_heartbeat(runtime: Any, *, mode: str, state: str, active_job_id: str | None = None) -> None:
    from .store import process_identity_for_pid

    home_dir = getattr(getattr(runtime, "state", None), "home_dir", None)
    if not home_dir:
        return
    try:
        target = _heartbeat_path(Path(home_dir))
        payload = {
            "pid": os.getpid(),
            "process_identity": process_identity_for_pid(os.getpid()),
            "mode": mode,
            "state": state,
            "active_job_id": active_job_id,
            "monotonic": time.monotonic(),
            "updated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        from .core.filesystem import atomic_write_json
        atomic_write_json(
            target,
            payload,
            indent=None,
            ensure_ascii=False,
            separators=(",", ":"),
            trailing_newline=False,
            mode=0o644,
            fsync=False,
        )
    except Exception:
        logging.debug("Could not write inference worker heartbeat", exc_info=True)


def _clear_heartbeat(runtime: Any) -> None:
    from .filesystem import is_regular_nonsymlink_file

    home_dir = getattr(getattr(runtime, "state", None), "home_dir", None)
    if not home_dir:
        return
    try:
        target = Path(home_dir) / "cache" / "inference_workers" / "worker_heartbeat.json"
        if is_regular_nonsymlink_file(target):
            target.unlink(missing_ok=True)
    except OSError:
        logging.debug("Could not remove inference worker heartbeat", exc_info=True)


def check_worker_health(database_path: str | Path, *, max_age_seconds: float = 120.0) -> dict[str, Any]:
    """Verify database connectivity and, when present, an active worker heartbeat."""
    from .filesystem import open_regular_file_verified
    from .store import SQLiteStore, process_identity_for_pid
    from .worker_runtime import _resolve_worker_paths

    app_home, resolved_db = _resolve_worker_paths(database_path)
    store = SQLiteStore(resolved_db)
    with closing(store.connect()) as conn:
        conn.execute("SELECT 1").fetchone()
    heartbeat_file = app_home / "cache" / "inference_workers" / "worker_heartbeat.json"
    if not heartbeat_file.exists():
        return {"status": "healthy", "database": "ok", "heartbeat": "not_present"}
    with open_regular_file_verified(heartbeat_file) as stream:
        record = json.loads(stream.read(8192).decode("utf-8"))
    pid = int(record.get("pid") or 0)
    expected_identity = str(record.get("process_identity") or "")
    actual_identity = process_identity_for_pid(pid) if pid > 0 else None
    if pid <= 0 or (expected_identity and actual_identity != expected_identity):
        raise RuntimeError("Inference worker heartbeat process is no longer running.")
    updated_raw = str(record.get("updated_utc") or "")
    if updated_raw:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(updated_raw)).total_seconds()
        if age > max(10.0, float(max_age_seconds)):
            raise RuntimeError(f"Inference worker heartbeat is stale ({age:.1f}s old).")
    return {"status": "healthy", "database": "ok", "heartbeat": record}


def execute_one_job(runtime: Any, job_id: str, dispatch_owner: str | None = None) -> int:
    """Execute one persisted job and leave the runtime/model cache available for reuse."""
    if not _JOB_ID_RE.fullmatch(str(job_id)):
        logging.error("Ignoring invalid inference job id received by worker: %r", job_id)
        return 2

    cancel_path: Path | None = None
    timeout_timer: threading.Timer | None = None
    timeout_triggered = threading.Event()
    store = runtime.state.store
    try:
        item = store.get_job(job_id)
        persisted_owner = str(((item or {}).get("progress") or {}).get("dispatch_owner") or "")
        if not item or item.get("kind") != "inference":
            logging.error("Inference job %s does not exist or has the wrong kind", job_id)
            return 2
        if str(dispatch_owner or "") != persisted_owner:
            logging.error("Dispatch owner does not match job %s", job_id)
            return 2
        cancel_path = _get_cancel_path(runtime, job_id)
        timeout_seconds = _job_timeout_seconds()
        if timeout_seconds > 0:
            def _on_timeout() -> None:
                timeout_triggered.set()
                try:
                    _write_cancel_marker(cancel_path)
                except Exception:
                    logging.warning("Could not write timeout cancel marker for job %s", job_id, exc_info=True)
            timeout_timer = threading.Timer(timeout_seconds, _on_timeout)
            timeout_timer.daemon = True
            timeout_timer.start()
        executor = getattr(runtime.state, "execute_persisted_inference_job", None)
        if not callable(executor):
            raise RuntimeError("The headless runtime did not expose the inference execution handler.")
        logging.info("Starting persisted inference job %s (pid=%s)", job_id, os.getpid())
        executor(job_id, dispatch_owner=dispatch_owner) if dispatch_owner else executor(job_id)
        latest = store.get_job_status(job_id)
        if latest and latest.get("status") in {"queued", "running"}:
            # A successful Python return without a terminal DB state is not a
            # successful job; persist a visible failure instead of leaving it stuck.
            cancelling = latest.get("phase") == "cancelling" or timeout_triggered.is_set()
            store.update_job(
                job_id,
                status="cancelled" if cancelling else "failed",
                phase=("timeout" if timeout_triggered.is_set() else "cancelled" if cancelling else "worker_incomplete"),
                message=(f"Inference job exceeded the {timeout_seconds:g}s timeout and was cancelled safely."
                         if timeout_triggered.is_set() else
                         "Inference worker stopped after a cancellation request." if cancelling else
                         "Inference execution returned without recording a terminal job state."),
                error=({"type": "JobTimeout", "timeout_seconds": timeout_seconds, "pid": os.getpid()}
                       if timeout_triggered.is_set() else
                       None if cancelling else {"type": "WorkerIncomplete", "pid": os.getpid()}),
                **({"dispatch_owner": dispatch_owner} if dispatch_owner else {}),
            )
            latest = store.get_job_status(job_id)
        status = str((latest or {}).get("status", "unknown"))
        logging.info("Finished persisted inference job %s with status=%s", job_id, status)
        return 0 if status in {"completed", "cancelled"} else 1
    except BaseException as exc:
        # Cooperative cancellation is normally persisted by the pipeline runner.
        # Other exceptions are persisted here while keeping the warm process alive
        # for later jobs; a corrupt runtime itself will still fail on subsequent jobs.
        logging.error("Inference worker job %s failed: %s: %s", job_id, type(exc).__name__, exc)
        traceback.print_exc()
        try:
            from .inference import InferenceCancelled

            item = store.get_job(job_id)
            if (item and item.get("status") in {"queued", "running", "cancelling"}
                    and str((item.get("progress") or {}).get("dispatch_owner") or "") == str(dispatch_owner or "")):
                # A replaced cancellation marker must never be followed: require a
                # regular, non-linked file just as cancellation cleanup does.
                from .filesystem import is_regular_nonsymlink_file
                cancel_requested = bool(cancel_path and is_regular_nonsymlink_file(cancel_path))
                cancelled = cancel_requested and isinstance(exc, (KeyboardInterrupt, InferenceCancelled))
                store.update_job(
                    job_id,
                    status="cancelled" if cancelled else "failed",
                    phase="cancelled" if cancelled else "worker_crash",
                    message=("Inference worker stopped after a cancellation request." if cancelled else
                             "Inference worker terminated this job unexpectedly."),
                    error={"type": "cancelled" if cancelled else type(exc).__name__,
                           "message": str(exc), "pid": os.getpid()},
                    **({"dispatch_owner": dispatch_owner} if dispatch_owner else {}),
                )
        except Exception:
            logging.exception("Could not persist inference worker failure for job %s", job_id)
        return 1
    finally:
        if timeout_timer is not None:
            timeout_timer.cancel()
        if cancel_path is not None:
            _cleanup_cancel_path(cancel_path)


class BatchSitePrefetcher:
    """REV33-PERF-01D: Bounded 1-slot background CPU prefetcher overlapping Site N+1 GeoTIFF inspect with Site N GPU pass."""

    def __init__(self, *, inspect_fn: Any = None, max_slots: int = 1) -> None:
        self._inspect_fn = inspect_fn
        self._max_slots = max(1, min(2, int(max_slots)))
        self._lock = threading.Lock()
        self._entries: dict[str, Any] = {}
        self._inflight: dict[str, threading.Event] = {}
        self._cancel = threading.Event()
        self._threads: list[threading.Thread] = []

    @staticmethod
    def _norm(path: str | Path) -> str:
        return os.path.normcase(str(Path(path).expanduser()))

    def schedule(self, asset_path: str | Path | None) -> bool:
        """Start a non-blocking background CPU inspect for the next queued site (bounded to 1 slot)."""
        if not asset_path or self._cancel.is_set():
            return False
        key = self._norm(asset_path)
        with self._lock:
            if key in self._entries or key in self._inflight:
                return False
            if len(self._entries) + len(self._inflight) >= self._max_slots:
                # Evict oldest unused prefetch entry to stay strictly bounded in RAM.
                if self._entries:
                    oldest_key = next(iter(self._entries))
                    self._entries.pop(oldest_key, None)
                else:
                    return False
            done_ev = threading.Event()
            self._inflight[key] = done_ev

        def _worker() -> None:
            result_info = None
            try:
                if not self._cancel.is_set():
                    fn = self._inspect_fn
                    if fn is None:
                        from .ingest import inspect_asset
                        def _default_inspect(p: Any) -> Any:
                            return inspect_asset(p, calculate_hash=False)
                        fn = _default_inspect
                    result_info = fn(asset_path)
            except Exception:
                logging.getLogger(__name__).debug("Background batch site prefetch skipped for %s", asset_path, exc_info=True)
            finally:
                with self._lock:
                    self._inflight.pop(key, None)
                    if result_info is not None and not self._cancel.is_set():
                        self._entries[key] = result_info
                done_ev.set()

        th = threading.Thread(target=_worker, daemon=True, name="heliorise-site-prefetch")
        with self._lock:
            self._threads = [t for t in self._threads if t.is_alive()]
            self._threads.append(th)
        th.start()
        return True

    def pop(self, asset_path: str | Path | None, *, wait_timeout: float = 0.75) -> Any | None:
        """Consume prefetched AssetInfo if ready (waiting briefly if currently finishing)."""
        if not asset_path:
            return None
        key = self._norm(asset_path)
        with self._lock:
            if key in self._entries:
                return self._entries.pop(key, None)
            ev = self._inflight.get(key)
        if ev is not None and wait_timeout > 0.0:
            ev.wait(timeout=wait_timeout)
            with self._lock:
                return self._entries.pop(key, None)
        return None

    def close(self) -> None:
        """Execute close on ``BatchSitePrefetcher``."""
        self._cancel.set()
        with self._lock:
            threads = list(self._threads)
            self._entries.clear()
        for t in threads:
            t.join(timeout=1.5)


_GLOBAL_SITE_PREFETCHER = BatchSitePrefetcher(max_slots=1)


def pop_prefetched_asset_info(asset_path: str | Path | None) -> Any | None:
    """Return and consume prefetched orthomosaic AssetInfo for asset_path if available."""
    return _GLOBAL_SITE_PREFETCHER.pop(asset_path)


def _peek_next_queued_inference_asset_path(store: Any) -> str | None:
    """Lightweight read-only peek at the next queued inference job's asset_path for CPU prefetch overlap."""
    try:
        from contextlib import closing
        with closing(store.connect()) as conn:
            row = conn.execute(
                "SELECT request_json FROM jobs WHERE kind='inference' AND status='queued' "
                "ORDER BY created_at ASC LIMIT 1"
            ).fetchone()
        if row is None or not row["request_json"]:
            return None
        req = json.loads(row["request_json"])
        if isinstance(req, dict):
            ap = str(req.get("asset_path") or "").strip()
            return ap or None
    except Exception:
        logging.getLogger(__name__).debug("Next queued inference prefetch peek skipped", exc_info=True)
    return None


def _idle_unload_seconds() -> float:
    """Return idle seconds after which cached detector weights are released from VRAM (0 disables)."""
    raw = os.environ.get("SOLARPV_INFERENCE_IDLE_UNLOAD_SECONDS", "").strip()
    if not raw:
        return 180.0
    try:
        value = float(raw)
    except ValueError:
        logging.warning("Invalid SOLARPV_INFERENCE_IDLE_UNLOAD_SECONDS=%r; using default 180s", raw)
        return 180.0
    if not (value == value) or value <= 0:
        return 0.0
    return min(value, 86400.0)


def _cache_has_loaded_adapter(runtime: Any) -> bool:
    state = getattr(runtime, "state", None)
    cache = getattr(state, "inference_adapter_cache", None)
    if cache is None:
        return False
    snap = getattr(cache, "snapshot", None)
    if callable(snap):
        try:
            info = snap()
            return bool(isinstance(info, dict) and info.get("loaded"))
        except Exception:
            logging.debug("Could not inspect inference adapter cache snapshot", exc_info=True)
            return True
    if isinstance(cache, dict):
        return bool(cache.get("adapter") is not None)
    return True


def _release_cached_models(runtime: Any, *, force_cleanup: bool = False) -> bool:
    """Release cached detector adapters and reclaim GPU VRAM without stopping the worker process."""
    was_loaded = _cache_has_loaded_adapter(runtime)
    if not was_loaded and not force_cleanup:
        return False
    state = getattr(runtime, "state", None)
    cache = getattr(state, "inference_adapter_cache", None)
    if cache is not None and callable(getattr(cache, "close", None)):
        try:
            cache.close()
        except Exception:
            logging.warning("Inference adapter cache failed during release", exc_info=True)
    elif isinstance(cache, dict):
        # Backward-compatible shutdown for mocked/older runtime hosts.
        adapter = cache.get("adapter")
        if adapter is not None:
            for method_name in ("close", "unload", "shutdown"):
                method = getattr(adapter, method_name, None)
                if callable(method):
                    try:
                        method()
                    except Exception:
                        logging.warning("Inference adapter %s failed during release", method_name, exc_info=True)
                    break
        cache.clear()
    try:
        import gc
        gc.collect()
    except Exception:
        logging.debug("Garbage collection failed during inference worker release", exc_info=True)
    # CUDA is optional. Import lazily so CPU/DirectML installations do not gain a hard PyTorch dependency.
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        logging.debug("CUDA cache cleanup is unavailable", exc_info=True)
    return was_loaded


def _shutdown_runtime(runtime: Any) -> None:
    """Release model/provider resources and stop background prefetch threads when exiting."""
    try:
        _GLOBAL_SITE_PREFETCHER.close()
    except Exception:
        logging.getLogger(__name__).debug("Site prefetcher shutdown skipped", exc_info=True)
    _release_cached_models(runtime, force_cleanup=True)


def serve(runtime: Any, input_stream=None) -> int:
    """Process newline-delimited job ids serially using one long-lived runtime with hosted-safe idle VRAM release."""
    stream = input_stream if input_stream is not None else sys.stdin
    idle_seconds = _idle_unload_seconds()
    job_lock = threading.Lock()
    job_active = False
    idle_timer: threading.Timer | None = None

    def _cancel_idle_timer() -> None:
        nonlocal idle_timer
        if idle_timer is not None:
            idle_timer.cancel()
            idle_timer = None

    def _arm_idle_timer() -> None:
        nonlocal idle_timer
        _cancel_idle_timer()
        if idle_seconds <= 0:
            return

        def _on_idle_timeout() -> None:
            with job_lock:
                if job_active:
                    return
                if _release_cached_models(runtime, force_cleanup=False):
                    logging.info(
                        "Idle local inference worker released cached model VRAM after %.0fs (worker stays ready).",
                        idle_seconds,
                    )

        timer = threading.Timer(idle_seconds, _on_idle_timeout)
        timer.daemon = True
        timer.name = "inference-idle-vram-release"
        idle_timer = timer
        timer.start()

    logging.info("Persistent headless inference worker ready (pid=%s, idle_unload=%gs)", os.getpid(), idle_seconds)
    try:
        for line in stream:
            command = line.strip()
            if not command:
                continue
            if command == "__stop__":
                break
            if command == "__unload__":
                with job_lock:
                    _cancel_idle_timer()
                    if _release_cached_models(runtime, force_cleanup=False):
                        logging.info("Persistent inference worker unloaded cached model VRAM on command.")
                continue
            parts = command.split(None, 1)
            job_id, owner = parts[0], (parts[1] if len(parts) == 2 else None)
            with job_lock:
                _cancel_idle_timer()
                job_active = True
            try:
                execute_one_job(runtime, job_id, dispatch_owner=owner)
            finally:
                with job_lock:
                    job_active = False
                    _arm_idle_timer()
        logging.info("Persistent inference worker received EOF/stop; shutting down (pid=%s)", os.getpid())
        return 0
    except Exception:
        logging.exception("Persistent inference worker command stream failed")
        return 1
    finally:
        with job_lock:
            _cancel_idle_timer()
        _shutdown_runtime(runtime)


def poll_persisted_jobs(runtime: Any, *, poll_seconds: float = 1.0,
                        stop_event: threading.Event | None = None) -> int:
    """Run claimed inference jobs independently of the ASGI/desktop process.

    Keeps the container process and healthcheck heartbeat alive across idle windows,
    releasing cached GPU VRAM automatically after SOLARPV_INFERENCE_IDLE_UNLOAD_SECONDS
    and reloading the model on demand when the next queued job arrives.
    """
    if not 0.2 <= poll_seconds <= 60.0:
        raise ValueError("Inference worker polling interval must be between 0.2 and 60 seconds.")
    stop = stop_event if stop_event is not None else threading.Event()
    store = runtime.state.store
    owner = uuid.uuid4().hex
    idle_seconds = _idle_unload_seconds()
    last_activity = time.monotonic()
    logging.info("Independent inference worker ready (pid=%s, idle_unload=%gs)", os.getpid(), idle_seconds)
    try:
        while not stop.is_set():
            _write_heartbeat(runtime, mode="poll_queue", state="idle")
            try:
                job_id = store.claim_queued_worker_job("inference", owner)
            except Exception:
                logging.exception("Could not poll persisted inference queue")
                stop.wait(poll_seconds)
                continue
            if job_id is None:
                if idle_seconds > 0 and (time.monotonic() - last_activity) >= idle_seconds:
                    if _release_cached_models(runtime, force_cleanup=False):
                        logging.info(
                            "Idle hosted inference worker released cached model VRAM after %.0fs (staying online & healthy).",
                            idle_seconds,
                        )
                stop.wait(poll_seconds)
                continue
            # Failures are persisted by execute_one_job; no automatic replay.
            _write_heartbeat(runtime, mode="poll_queue", state="running", active_job_id=job_id)
            finished = threading.Event()
            def refresh_heartbeat(current_job: str = job_id, done: threading.Event = finished) -> None:
                while not done.wait(30.0):
                    _write_heartbeat(runtime, mode="poll_queue", state="running", active_job_id=current_job)
            ticker = threading.Thread(target=refresh_heartbeat, daemon=True, name="inference-heartbeat")
            ticker.start()
            # REV33-PERF-01D: Overlap next queued site's CPU GeoTIFF inspection while Site N holds the GPU lock.
            _next_ap = _peek_next_queued_inference_asset_path(store)
            if _next_ap:
                _GLOBAL_SITE_PREFETCHER.schedule(_next_ap)
            try:
                execute_one_job(runtime, job_id, dispatch_owner=owner)
            finally:
                finished.set()
                ticker.join(timeout=5.0)
                last_activity = time.monotonic()
        return 0
    finally:
        _clear_heartbeat(runtime)
        _shutdown_runtime(runtime)


def main() -> int:
    """Execute main."""
    parser = argparse.ArgumentParser(description="Headless Solar PV inference worker")
    parser.add_argument("--database", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--job-id", help="Execute one persisted job and exit (compatibility mode)")
    mode.add_argument("--serve", action="store_true", help="Read job ids and optional owner tokens from stdin")
    mode.add_argument("--poll-queue", action="store_true", help="Claim persisted jobs as an independent service")
    mode.add_argument("--healthcheck", action="store_true", help="Verify database and active worker heartbeat health")
    parser.add_argument("--poll-seconds", type=float, default=1.0, help="Queue polling interval, 0.2–60 seconds")
    parser.add_argument("--dispatch-owner", help="Exact persisted dispatch owner for a claimed single job")
    args = parser.parse_args()

    if args.healthcheck:
        try:
            report = check_worker_health(args.database)
            heartbeat = report.get("heartbeat")
            if not isinstance(heartbeat, dict) or not heartbeat.get("updated_utc") or heartbeat.get("mode") != "poll_queue":
                raise RuntimeError("No active polling worker heartbeat")
            print(json.dumps(report))
            return 0
        except Exception as exc:
            print(f"Inference worker healthcheck failed: {exc}", file=sys.stderr)
            return 1

    from .worker_runtime import create_inference_runtime

    runtime = create_inference_runtime(args.database)
    if args.serve:
        return serve(runtime)
    if args.poll_queue:
        stop = threading.Event()
        # SIGTERM requests exit *after* the current job. Configure container
        # stop_grace_period longer than the expected inference run.
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGTERM, lambda _signum, _frame: stop.set())
            signal.signal(signal.SIGINT, lambda _signum, _frame: stop.set())
        return poll_persisted_jobs(runtime, poll_seconds=args.poll_seconds, stop_event=stop)
    try:
        return execute_one_job(runtime, args.job_id, dispatch_owner=args.dispatch_owner)
    finally:
        _shutdown_runtime(runtime)


if __name__ == "__main__":
    raise SystemExit(main())
