"""Headless, reusable child-process host for persisted inference jobs."""
from __future__ import annotations

import argparse
import signal
import threading
import uuid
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


def execute_one_job(runtime: Any, job_id: str, dispatch_owner: str | None = None) -> int:
    """Execute one persisted job and leave the runtime/model cache available for reuse."""
    if not _JOB_ID_RE.fullmatch(str(job_id)):
        logging.error("Ignoring invalid inference job id received by worker: %r", job_id)
        return 2

    cancel_path: Path | None = None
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
        executor = getattr(runtime.state, "execute_persisted_inference_job", None)
        if not callable(executor):
            raise RuntimeError("The headless runtime did not expose the inference execution handler.")
        logging.info("Starting persisted inference job %s (pid=%s)", job_id, os.getpid())
        executor(job_id, dispatch_owner=dispatch_owner) if dispatch_owner else executor(job_id)
        latest = store.get_job_status(job_id)
        if latest and latest.get("status") in {"queued", "running"}:
            # A successful Python return without a terminal DB state is not a
            # successful job; persist a visible failure instead of leaving it stuck.
            cancelling = latest.get("phase") == "cancelling"
            store.update_job(
                job_id,
                status="cancelled" if cancelling else "failed",
                phase="cancelled" if cancelling else "worker_incomplete",
                message=("Inference worker stopped after a cancellation request." if cancelling else
                         "Inference execution returned without recording a terminal job state."),
                error=None if cancelling else {"type": "WorkerIncomplete", "pid": os.getpid()},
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
        if cancel_path is not None:
            _cleanup_cancel_path(cancel_path)


def _shutdown_runtime(runtime: Any) -> None:
    """Release model/provider resources when the persistent process is exiting."""
    state = getattr(runtime, "state", None)
    cache = getattr(state, "inference_adapter_cache", None)
    if cache is not None and callable(getattr(cache, "close", None)):
        try:
            cache.close()
        except Exception:
            logging.warning("Inference adapter cache failed during shutdown", exc_info=True)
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
                        logging.warning("Inference adapter %s failed during shutdown", method_name, exc_info=True)
                    break
        cache.clear()
    try:
        import gc
        gc.collect()
    except Exception:
        logging.debug("Garbage collection failed during inference worker shutdown", exc_info=True)
    # CUDA is optional. Import only at shutdown so CPU/DirectML installations do
    # not gain a hard PyTorch dependency from this cleanup path.
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        logging.debug("CUDA cache cleanup is unavailable", exc_info=True)


def serve(runtime: Any, input_stream=None) -> int:
    """Process newline-delimited job ids serially using one long-lived runtime."""
    stream = input_stream if input_stream is not None else sys.stdin
    logging.info("Persistent headless inference worker ready (pid=%s)", os.getpid())
    try:
        for line in stream:
            command = line.strip()
            if not command:
                continue
            if command == "__stop__":
                break
            parts = command.split(None, 1)
            job_id, owner = parts[0], (parts[1] if len(parts) == 2 else None)
            execute_one_job(runtime, job_id, dispatch_owner=owner)
        logging.info("Persistent inference worker received EOF/stop; shutting down (pid=%s)", os.getpid())
        return 0
    except Exception:
        logging.exception("Persistent inference worker command stream failed")
        return 1
    finally:
        _shutdown_runtime(runtime)


def poll_persisted_jobs(runtime: Any, *, poll_seconds: float = 1.0,
                        stop_event: threading.Event | None = None) -> int:
    """Run claimed inference jobs independently of the ASGI/desktop process.

    The deployment must share one *local* SQLite/application-data volume with
    the API. This is not a multi-host remote-queue implementation.
    """
    if not 0.2 <= poll_seconds <= 60.0:
        raise ValueError("Inference worker polling interval must be between 0.2 and 60 seconds.")
    stop = stop_event if stop_event is not None else threading.Event()
    store = runtime.state.store
    owner = uuid.uuid4().hex
    logging.info("Independent inference worker ready (pid=%s)", os.getpid())
    try:
        while not stop.is_set():
            try:
                job_id = store.claim_queued_worker_job("inference", owner)
            except Exception:
                logging.exception("Could not poll persisted inference queue")
                stop.wait(poll_seconds)
                continue
            if job_id is None:
                stop.wait(poll_seconds)
                continue
            # Failures are persisted by execute_one_job; no automatic replay.
            execute_one_job(runtime, job_id, dispatch_owner=owner)
        return 0
    finally:
        _shutdown_runtime(runtime)


def main() -> int:
    parser = argparse.ArgumentParser(description="Headless Solar PV inference worker")
    parser.add_argument("--database", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--job-id", help="Execute one persisted job and exit (compatibility mode)")
    mode.add_argument("--serve", action="store_true", help="Read job ids and optional owner tokens from stdin")
    mode.add_argument("--poll-queue", action="store_true", help="Claim persisted jobs as an independent service")
    parser.add_argument("--poll-seconds", type=float, default=1.0, help="Queue polling interval, 0.2–60 seconds")
    parser.add_argument("--dispatch-owner", help="Exact persisted dispatch owner for a claimed single job")
    args = parser.parse_args()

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
