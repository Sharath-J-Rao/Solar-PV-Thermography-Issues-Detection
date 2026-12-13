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
