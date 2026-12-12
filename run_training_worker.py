"""Child-process entry point for an isolated YOLO26-OBB training run."""
from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Run one persisted Solar PV training job")
    parser.add_argument("--context", required=True, help="Application-created JSON worker context")
    args = parser.parse_args()
    context_path = Path(args.context).expanduser().resolve(strict=True)
    context = json.loads(context_path.read_text(encoding="utf-8"))
    database_path = Path(context["database_path"]).expanduser().resolve()
    app_home = Path(context["app_home"]).expanduser().resolve()
    os.environ["SOLARPV_HOME"] = str(app_home)
    app_home.mkdir(parents=True, exist_ok=True)

    # Reuse the application-owned training execution closure without constructing
    # FastAPI or registering HTTP routes in this isolated GPU child process.
    from thermoai.api import TrainRequest, create_app

    app = create_app(database_path, recover_jobs=False, worker_mode=True)
    app.state.training_worker_context = context
    app.state.active_training_job_id = str(context["job_id"])
    executor = app.state.training_executor
    if not callable(executor):
        raise RuntimeError("The application did not expose the existing training handler to the worker")

    try:
        executor(TrainRequest(**context["request"]))
    except BaseException as exc:
        try:
            app.state.store.update_job(
                str(context["job_id"]), status="failed", phase="worker_exception",
                message="The isolated training process failed.",
                error={"type": type(exc).__name__, "message": str(exc), "traceback": traceback.format_exc()[-12000:]},
            )
        except Exception:
            traceback.print_exc()
        print(f"TRAINING WORKER FAILED: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return 1
    finally:
        # The worker also cleans up its own context/signal files so a service restart
        # cannot leave stale files behind when the original API request has vanished.
        cancel_value = context.get("cancel_file")
        if cancel_value:
            Path(cancel_value).unlink(missing_ok=True)
        context_path.unlink(missing_ok=True)

    job = app.state.store.get_job(str(context["job_id"]))
    if not job or job.get("status") not in {"completed", "cancelled"}:
        print("Training handler returned without a terminal persistent job record.", file=sys.stderr, flush=True)
        return 2
    print(f"Training worker finished with status: {job['status']}.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
