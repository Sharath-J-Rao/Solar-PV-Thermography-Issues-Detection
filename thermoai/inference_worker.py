"""Isolated child-process entry point for persisted inference jobs."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Solar PV inference worker")
    parser.add_argument("--database", required=True)
    parser.add_argument("--job-id", required=True)
    args = parser.parse_args()
    from .api import create_app
    app = create_app(args.database, recover_jobs=False)
    from .filesystem import is_link_or_reparse_point, reject_linked_path_components
    worker_directory = Path(app.state.home_dir) / "cache" / "inference_workers"
    if is_link_or_reparse_point(worker_directory.parent) or is_link_or_reparse_point(worker_directory):
        raise RuntimeError("Inference worker cancellation directory cannot be a link or reparse point.")
    worker_directory.mkdir(parents=True, exist_ok=True)
    reject_linked_path_components(app.state.home_dir, worker_directory, label="Inference worker cancellation directory")
    cancel_path = worker_directory / f"{args.job_id}.cancel"
    if is_link_or_reparse_point(cancel_path):
        raise RuntimeError("Inference worker cancellation signal cannot be a link or reparse point.")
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
            from .inference import InferenceCancelled
            item = app.state.store.get_job(args.job_id)
            if item and item.get("status") in {"queued", "running", "cancelling"}:
                cancel_requested = cancel_path.is_file()
                cancelled = cancel_requested and isinstance(exc, (KeyboardInterrupt, InferenceCancelled))
                app.state.store.update_job(
                    args.job_id,
                    status="cancelled" if cancelled else "failed",
                    phase="cancelled" if cancelled else "worker_crash",
                    message=("Inference worker stopped after a cancellation request." if cancelled
                             else "Inference worker terminated unexpectedly."),
                    error={"type": "cancelled" if cancelled else type(exc).__name__,
                           "message": str(exc), "pid": os.getpid()},
                )
        except Exception:
            traceback.print_exc()
        return 1
    finally:
        # A completed/cancelled worker must not leave a stale cancellation signal
        # that could affect a later retry using the same persisted job id.
        try:
            cancel_path.unlink(missing_ok=True)
        except OSError:
            import logging
            logging.warning("Could not remove inference cancellation marker %s", cancel_path, exc_info=True)


if __name__ == "__main__":
    raise SystemExit(main())
