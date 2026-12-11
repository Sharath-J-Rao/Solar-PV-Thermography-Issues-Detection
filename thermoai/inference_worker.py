"""Isolated child-process entry point for persisted inference jobs."""
from __future__ import annotations

import argparse
import os
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="Solar PV inference worker")
    parser.add_argument("--database", required=True)
    parser.add_argument("--job-id", required=True)
    args = parser.parse_args()
    from .api import create_app
    app = create_app(args.database, recover_jobs=False)
    try:
        app.state.execute_persisted_inference_job(args.job_id)
        return 0
    except BaseException as exc:
        # Cooperative cancellation is normally persisted by the pipeline runner.
        # Any other BaseException is logged to the per-job worker log and leaves a
        # running DB row for the API supervisor/restart recovery to classify.
        import traceback
        traceback.print_exc()
        try:
            item = app.state.store.get_job(args.job_id)
            if item and item.get("status") in {"queued", "running"}:
                app.state.store.update_job(args.job_id, status="failed", phase="worker_crash",
                    message="Inference worker terminated unexpectedly.",
                    error={"type": type(exc).__name__, "message": str(exc), "pid": os.getpid()})
        except Exception:
            traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
