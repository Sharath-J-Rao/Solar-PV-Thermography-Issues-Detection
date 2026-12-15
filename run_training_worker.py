"""Child-process entry point for an isolated YOLO26-OBB training run."""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import uuid
from pathlib import Path

from thermoai.training_worker_service import TrainingWorkerContext, TrainingWorkerService


def _check_training_worker_health(database_path: str) -> dict[str, str]:
    from thermoai.store import SQLiteStore

    db = Path(database_path).expanduser().resolve()
    store = SQLiteStore(db)
    with store.connect() as conn:
        conn.execute("SELECT 1").fetchone()
    return {"status": "ok", "database": str(db)}


def _poll_training_queue(database_path: str, app_home_path: str, poll_seconds: float, stop_event: threading.Event) -> int:
    from thermoai.diagnostics import configure_app_logging
    from thermoai.filesystem import is_link_or_reparse_point, reject_linked_path_components
    from thermoai.settings import SettingsStore
    from thermoai.store import SQLiteStore
    from thermoai.training_job_runner import execute_training_job
    from thermoai.training_models import TrainRequest
    from thermoai.training_worker_services import TrainingWorkerServices

    app_home = Path(app_home_path).expanduser().absolute()
    if is_link_or_reparse_point(app_home):
        raise ValueError("Application home cannot be a symbolic link or reparse point.")
    os.environ["SOLARPV_HOME"] = str(app_home)
    configure_app_logging(app_home)
    db_path = Path(database_path).expanduser().absolute()
    reject_linked_path_components(app_home, db_path, label="Training worker database")
    store = SQLiteStore(db_path)
    settings = SettingsStore(app_home / "user_settings.json")
    owner = f"training-worker:{uuid.uuid4().hex}"
    interval = max(0.2, min(60.0, float(poll_seconds)))

    while not stop_event.is_set():
        job_id = store.claim_queued_worker_job("training", owner)
        if not job_id:
            stop_event.wait(interval)
            continue
        raw_job = store.get_job_request(job_id) or {}
        req_payload = raw_job.get("request") or {}
        hb_stop = threading.Event()

        def _heartbeat() -> None:
            while not hb_stop.wait(10.0):
                try:
                    store.heartbeat_worker_claim(job_id, owner)
                except Exception:
                    break

        hb_thread = threading.Thread(target=_heartbeat, name=f"train-hb-{job_id[:8]}", daemon=True)
        hb_thread.start()
        try:
            train_req = TrainRequest.model_validate(req_payload)
            worker_dir = app_home / "cache" / "training_workers"
            worker_dir.mkdir(parents=True, exist_ok=True)
            ctx = TrainingWorkerContext(
                job_id=job_id,
                run_id=str(raw_job.get("run_id") or ""),
                project_id=str(raw_job.get("project_id") or ""),
                app_home=str(app_home),
                database_path=str(db_path),
                cancel_file=str(worker_dir / f"{job_id}.cancel"),
                pause_file=str(worker_dir / f"{job_id}.pause"),
                dispatch_owner=owner,
                request=req_payload,
            )
            services = TrainingWorkerServices(context=ctx, app_home=app_home, store=store, settings=settings)
            execute_training_job(train_req, services=services, http_exception_cls=RuntimeError)
        except Exception as exc:
            store.update_job(
                job_id,
                dispatch_owner=owner,
                status="failed",
                phase="failed",
                message=f"Queued training job failed: {exc}",
                error={"type": type(exc).__name__, "message": str(exc)},
            )
        finally:
            hb_stop.set()
            hb_thread.join(timeout=2.0)
    return 0


def main() -> int:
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
    return TrainingWorkerService(
        context=context,
        context_path=context_path,
        store=runtime.store,
        executor=runtime.executor,
    ).run()


if __name__ == "__main__":
    raise SystemExit(main())
