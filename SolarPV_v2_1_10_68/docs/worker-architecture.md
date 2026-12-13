# Worker architecture status

## Training worker extraction increment

The training request schema now lives in `thermoai/training_models.py`. The
validated JSON context and process-level failure persistence, cleanup, and
terminal-state checks live in `thermoai/training_worker_service.py`. These
modules can be imported and exercised without importing `thermoai.api`.

`run_training_worker.py` imports those API-independent pieces at module load,
then currently calls `thermoai.api.create_app()` inside `main()` to obtain the
existing training executor and SQLite store. The actual training handler remains
a large closure inside `create_app` and relies on nested dataset normalization,
settings, training state, persistence, artifact cleanup, and telemetry helpers.
Moving only the entrypoint call behind another factory would conceal the same
dependency, so this increment does not do that.

The training worker acceptance criterion remains open until the executor and its
dependencies become a standalone service and the worker can execute it without
importing or initializing the API module. The current regression test verifies
the narrower guarantee that importing `run_training_worker` itself does not
import `thermoai.api`; it does not claim that executing `main()` is API-free.

## Inference worker extraction status

`thermoai/worker_host.py` now owns the framework-free state/decorator host. The
inference execution handler still comes from API composition through
`thermoai.worker_runtime.create_inference_runtime()`. Its extraction remains open
for the same reason: the pipeline function closes over substantial API-owned
state and helpers.
