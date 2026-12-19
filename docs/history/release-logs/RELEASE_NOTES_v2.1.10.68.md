# SolarPV v2.1.10.68 — Training worker failure-boundary hardening

## Included

- The training worker now performs executor availability checks and persisted `TrainRequest` validation inside the same guarded execution boundary as the training callback.
- Missing executors and invalid persisted requests are persisted as `failed` jobs with phase `worker_exception` rather than escaping as an unrecorded child-process failure.
- The worker's `finally` cleanup now runs for those early failures, removing only the context, cancellation marker, and pause marker that are safely owned by the worker under the application home.
- Cleanup remains best-effort: an unsafe path or filesystem cleanup failure does not mask the original worker error.

## Validation

- Existing worker-service/control regression selection: 18 passed.
- Python compilation: passed (`thermoai` and `run_training_worker.py`).
- Manual invalid-request test: a request with `batch=0` was recorded as `ValidationError` / `worker_exception`; owned context/cancel/pause files were removed.
- Manual missing-executor test: recorded as `RuntimeError` / `worker_exception`; owned context/cancel/pause files were removed.
- No test-suite files were modified. No broad test suite was run.

## Scope and remaining limitations

This is a worker failure-boundary correction. It does not complete the larger worker/API separation project, prove Windows process lifecycle behavior, or validate RTX 4090 throughput. Actual GPU benchmarks and Windows restart/cancel/pause tests remain required.
