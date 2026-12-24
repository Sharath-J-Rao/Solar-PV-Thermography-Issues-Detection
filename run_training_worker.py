"""Child-process entry point for an isolated YOLO26-OBB training run."""
from __future__ import annotations
import logging

from contextlib import closing

import argparse
import json
import os
import signal
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from thermoai.training_worker_service import TrainingWorkerContext, TrainingWorkerService


def _write_training_worker_heartbeat(app_home: Path, *, state: str, active_job_id: str | None = None) -> None:
    from datetime import datetime, timezone
    import time as _time
    hb_dir = app_home / "cache" / "training_workers"
    hb_dir.mkdir(parents=True, exist_ok=True)
    hb_file = hb_dir / "training_worker_heartbeat.json"
    tmp_hb = hb_dir / f".training_worker_heartbeat.{os.getpid()}.tmp"
    payload = {
        "pid": os.getpid(),
        "mode": "poll_queue",
        "state": state,
        "active_job_id": active_job_id,
        "monotonic": _time.monotonic(),
        "updated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    try:
        tmp_hb.write_text(json.dumps(payload), encoding="utf-8")
        for _hb_try in range(4):
            try:
                os.replace(tmp_hb, hb_file)
                break
            except PermissionError:
                if _hb_try >= 3:
                    raise
                time.sleep(0.04 * (_hb_try + 1))
    except OSError:
        tmp_hb.unlink(missing_ok=True)


def _check_training_worker_health(database_path: str) -> dict[str, Any]:
    from thermoai.store import SQLiteStore

    db = Path(database_path).expanduser().resolve()
    store = SQLiteStore(db)
    with closing(store.connect()) as conn:
        conn.execute("SELECT 1").fetchone()
    report: dict[str, Any] = {"status": "ok", "database": str(db)}
    home_env = os.environ.get("SOLARPV_HOME", "").strip()
    cand_home = Path(home_env).expanduser().resolve() if home_env else db.parent
    hb_file = cand_home / "cache" / "training_workers" / "training_worker_heartbeat.json"
    if hb_file.is_file():
        try:
            report["heartbeat"] = json.loads(hb_file.read_text(encoding="utf-8"))
        except Exception:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 56")
    return report


def _poll_training_queue(database_path: str, app_home_path: str, poll_seconds: float, stop_event: threading.Event) -> int:
    from datetime import datetime, timezone
    from thermoai.diagnostics import configure_app_logging
    from thermoai.filesystem import (
        is_link_or_reparse_point,
        is_regular_nonsymlink_file,
        reject_linked_path_components,
    )
    from thermoai.settings import SettingsStore
    from thermoai.store import SQLiteStore
    from thermoai.training_job_runner import execute_training_job
    from thermoai.training_models import TrainRequest
    from thermoai.training_worker_services import TrainingWorkerServices

    app_home = Path(app_home_path).expanduser().absolute()
    if is_link_or_reparse_point(app_home):
        raise ValueError("Application home cannot be a symbolic link or reparse point.")
    previous_solarpv_home = os.environ.get("SOLARPV_HOME")
    os.environ["SOLARPV_HOME"] = str(app_home)
    try:
        configure_app_logging(app_home)
        db_path = Path(database_path).expanduser().absolute()
        reject_linked_path_components(app_home, db_path, label="Training worker database")
        store = SQLiteStore(db_path)
        settings = SettingsStore(app_home / "user_settings.json")
        owner = f"training-worker:{uuid.uuid4().hex}"
        interval = max(0.2, min(60.0, float(poll_seconds)))

        _write_training_worker_heartbeat(app_home, state="idle")
        while not stop_event.is_set():
            _write_training_worker_heartbeat(app_home, state="idle")
            job_id = store.claim_queued_worker_job("training", owner)
            if not job_id:
                stop_event.wait(interval)
                continue
            raw_job = store.get_job_request(job_id) or {}
            req_payload = raw_job.get("request") or {}
            hb_stop = threading.Event()
            timeout_timer: threading.Timer | None = None
            timeout_triggered = threading.Event()
            cancel_path: Path | None = None
            pause_path: Path | None = None

            def _heartbeat() -> None:
                while not hb_stop.wait(10.0):
                    try:
                        _write_training_worker_heartbeat(app_home, state="running", active_job_id=job_id)
                        store.heartbeat_worker_claim(job_id, owner)
                    except Exception:
                        import logging as _hb_log
                        _hb_log.getLogger(__name__).warning("Transient training worker heartbeat error; retrying.", exc_info=True)
                        continue

            hb_thread = threading.Thread(target=_heartbeat, name=f"train-hb-{job_id[:8]}", daemon=True)
            hb_thread.start()
            try:
                train_req = TrainRequest.model_validate(req_payload)
                worker_dir = app_home / "cache" / "training_workers"
                if is_link_or_reparse_point(app_home / "cache") or is_link_or_reparse_point(worker_dir):
                    raise RuntimeError("Training worker cache directory cannot be a link or reparse point.")
                worker_dir.mkdir(parents=True, exist_ok=True)
                reject_linked_path_components(app_home, worker_dir, label="Training worker directory")
                cancel_path = reject_linked_path_components(app_home, worker_dir / f"{job_id}.cancel", label="Training cancel marker")
                pause_path = reject_linked_path_components(app_home, worker_dir / f"{job_id}.pause", label="Training pause marker")

                raw_timeout = os.environ.get("SOLARPV_TRAINING_JOB_TIMEOUT_SECONDS", "").strip()
                try:
                    timeout_seconds = float(raw_timeout) if raw_timeout else 0.0
                except ValueError:
                    timeout_seconds = 0.0
                if timeout_seconds > 0:
                    def _on_timeout() -> None:
                        timeout_triggered.set()
                        try:
                            if cancel_path is not None and not is_link_or_reparse_point(cancel_path) and not cancel_path.exists():
                                flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                                         | getattr(os, "O_NOFOLLOW", 0))
                                fd = os.open(str(cancel_path), flags, 0o600)
                                try:
                                    with os.fdopen(fd, "w", encoding="utf-8") as stream:
                                        fd = -1
                                        stream.write(datetime.now(timezone.utc).isoformat(timespec="seconds"))
                                finally:
                                    if fd >= 0:
                                        os.close(fd)
                        except OSError:
                            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 146")
                    timeout_timer = threading.Timer(timeout_seconds, _on_timeout)
                    timeout_timer.daemon = True
                    timeout_timer.start()

                ctx = TrainingWorkerContext(
                    job_id=job_id,
                    run_id=str(raw_job.get("run_id") or ""),
                    project_id=str(raw_job.get("project_id") or ""),
                    app_home=str(app_home),
                    database_path=str(db_path),
                    cancel_file=str(cancel_path),
                    pause_file=str(pause_path),
                    dispatch_owner=owner,
                    request=req_payload,
                )
                services = TrainingWorkerServices(context=ctx, app_home=app_home, store=store, settings=settings)
                execute_training_job(train_req, services=services, http_exception_cls=RuntimeError)
                latest = store.get_job_status(job_id)
                if latest and latest.get("status") in {"queued", "running"}:
                    cancelling = str(latest.get("phase") or "").casefold() == "cancelling" or timeout_triggered.is_set()
                    store.update_job(
                        job_id,
                        dispatch_owner=owner,
                        status="cancelled" if cancelling else "failed",
                        phase="timeout" if timeout_triggered.is_set() else ("cancelled" if cancelling else "worker_incomplete"),
                        message=(
                            f"Training job exceeded the {timeout_seconds:g}s timeout and was cancelled safely."
                            if timeout_triggered.is_set()
                            else ("Training worker stopped after a cancellation request." if cancelling else "Training handler returned without recording a terminal job state.")
                        ),
                        error=(
                            {"type": "JobTimeout", "timeout_seconds": timeout_seconds}
                            if timeout_triggered.is_set()
                            else (None if cancelling else {"type": "WorkerIncomplete"})
                        ),
                    )
            except (KeyboardInterrupt, SystemExit):
                stop_event.set()
                raise
            except BaseException as exc:
                from thermoai.training_control import TrainingCancelled
                if isinstance(exc, TrainingCancelled):
                    store.update_job(
                        job_id,
                        dispatch_owner=owner,
                        status="cancelled",
                        phase="cancelled",
                        message="Training worker stopped cleanly after cancellation.",
                        error=None,
                    )
                    continue
                store.update_job(
                    job_id,
                    dispatch_owner=owner,
                    status="failed",
                    phase="failed",
                    message=f"Queued training job failed: {exc}",
                    error={"type": type(exc).__name__, "message": str(exc)},
                )
            finally:
                if timeout_timer is not None:
                    timeout_timer.cancel()
                for marker in (cancel_path, pause_path):
                    if marker is not None:
                        try:
                            if is_regular_nonsymlink_file(marker):
                                marker.unlink(missing_ok=True)
                        except OSError:
                            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 204")
                hb_stop.set()
                hb_thread.join(timeout=2.0)
        return 0
    finally:
        if previous_solarpv_home is None:
            os.environ.pop("SOLARPV_HOME", None)
        else:
            os.environ["SOLARPV_HOME"] = previous_solarpv_home

def _configure_early_cuda_allocator() -> None:
    """Set PyTorch CUDA allocator fragmentation guard before torch is ever imported in the training worker."""
    if not os.environ.get("PYTORCH_ALLOC_CONF") and not os.environ.get("PYTORCH_CUDA_ALLOC_CONF"):
        default_conf = "max_split_size_mb:128" if os.name == "nt" else "expandable_segments:True"
        os.environ["PYTORCH_ALLOC_CONF"] = default_conf
        os.environ["PYTORCH_CUDA_ALLOC_CONF"] = default_conf


def main() -> int:
    # HR-108: Force headless Agg backend before torch/matplotlib imports so final_eval plots never hang on Windows.
    os.environ.setdefault("MPLBACKEND", "Agg")
    _configure_early_cuda_allocator()
    parser = argparse.ArgumentParser(description="Run one persisted Solar PV training job or poll the queue")
    parser.add_argument("--context", help="Application-created JSON worker context")
    parser.add_argument("--database", default="app.sqlite3", help="SQLite database path for queue polling/healthcheck")
    parser.add_argument("--app-home", default=".", help="Application home directory for queue polling")
    parser.add_argument("--poll-queue", action="store_true", help="Poll and execute queued training jobs")
    parser.add_argument("--poll-seconds", type=float, default=1.0, help="Queue polling interval (0.2-60s)")
    parser.add_argument("--healthcheck", action="store_true", help="Verify training worker SQLite connectivity")
    args = parser.parse_args()
    if args.healthcheck:
        try:
            print(json.dumps(_check_training_worker_health(args.database)))
            return 0
        except Exception as exc:
            print(f"Training worker healthcheck failed: {exc}", file=sys.stderr)
            return 1
    if args.poll_queue:
        stop = threading.Event()
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGTERM, lambda _s, _f: stop.set())
            signal.signal(signal.SIGINT, lambda _s, _f: stop.set())
        return _poll_training_queue(args.database, args.app_home, args.poll_seconds, stop)
    if not args.context:
        parser.error("--context is required unless --poll-queue or --healthcheck is specified")
    context_path = Path(args.context).expanduser().absolute()
    context = TrainingWorkerContext.read_file(context_path)
    # Keep the un-resolved lexical path until the runtime can reject symlinks and
    # Windows reparse points. Resolving here would erase evidence of a redirected
    # application directory before the security boundary checks run.
    app_home = Path(context.app_home).expanduser().absolute()
    os.environ["SOLARPV_HOME"] = str(app_home)

    from thermoai.training_worker_runtime import create_training_runtime

    runtime = create_training_runtime(context)
    rc = TrainingWorkerService(
        context=context,
        context_path=context_path,
        store=runtime.store,
        executor=runtime.executor,
    ).run()
    # Prevent Python multiprocessing atexit join() hangs if an orphaned DataLoader worker child survived.
    try:
        import multiprocessing as _mp
        for _child in list(_mp.active_children()):
            try:
                _child.terminate()
                _child.join(timeout=0.1)
                if _child.is_alive():
                    _child.kill()
            except Exception:
                logging.getLogger(__name__).debug("Orphan child cleanup skipped on worker exit", exc_info=True)
    except Exception:
        logging.getLogger(__name__).debug("multiprocessing.active_children check skipped", exc_info=True)
    # HR-108-FINAL-EVAL-DATALOADER-DEADLOCK-AND-WORKER-EXIT:
    # On Windows with PyTorch+CUDA, C++ atexit destructors (CUDA/cuDNN/OpenMP) and
    # multiprocessing.util._exit_function() can deadlock Py_Finalize() indefinitely even when
    # zero non-daemon Python threads remain. All SQLite state, checkpoints, and logs are already
    # durably committed; flush streams and terminate cleanly via os._exit(rc).
    if os.environ.get("SOLARPV_WORKER_CLEAN_EXIT", "0").strip() != "1":
        try:
            sys.stdout.flush()
            sys.stderr.flush()
            logging.shutdown()
        except Exception:
            logging.getLogger(__name__).debug("Shutdown flush before os._exit skipped", exc_info=True)
        os._exit(int(rc))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
