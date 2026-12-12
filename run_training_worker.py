"""Child-process entry point for an isolated YOLO26-OBB training run."""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from thermoai.training_worker_service import TrainingWorkerContext, TrainingWorkerService


def main() -> int:
    parser = argparse.ArgumentParser(description="Run one persisted Solar PV training job")
    parser.add_argument("--context", required=True, help="Application-created JSON worker context")
    args = parser.parse_args()
    context_path = Path(args.context).expanduser().resolve(strict=True)
    context = TrainingWorkerContext.read_file(context_path)
    database_path = Path(context.database_path).expanduser().resolve()
    app_home = Path(context.app_home).expanduser().resolve()
    os.environ["SOLARPV_HOME"] = str(app_home)
    app_home.mkdir(parents=True, exist_ok=True)

    # The training handler itself remains API-composed until it is extracted.
    # Keep that unresolved dependency explicit; request validation and worker
    # lifecycle handling live in framework-independent modules.
    from thermoai.api import create_app

    app = create_app(database_path, recover_jobs=False, worker_mode=True)
    app.state.training_worker_context = context.model_dump()
    app.state.active_training_job_id = context.job_id
    executor = app.state.training_executor
    if not callable(executor):
        raise RuntimeError("The application did not expose the existing training handler to the worker")

    return TrainingWorkerService(
        context=context,
        context_path=context_path,
        store=app.state.store,
        executor=executor,
    ).run()


if __name__ == "__main__":
    raise SystemExit(main())
