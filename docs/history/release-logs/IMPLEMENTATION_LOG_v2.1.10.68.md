# Implementation log — v2.1.10.68

## Change

Moved training worker handler availability validation and `TrainRequest.model_validate(...)` into the worker's guarded `try/except/finally` execution block.

## Rationale

Previously, a missing injected executor or invalid persisted training request could raise before the worker entered its error-persistence and file-cleanup boundary. That left the parent supervisor to infer failure from process exit and could leave per-job context/cancel/pause files behind.

## Result

Both conditions now write a durable `failed` / `worker_exception` job update and execute the existing application-home-confined, non-linked-file cleanup routine. Original execution errors are preserved if cleanup encounters an unsafe path or OS error.

## Changed source files

- `thermoai/training_worker_service.py`
- Version metadata and launcher version strings updated to `2.1.10.68`.

No test-suite files were edited.
