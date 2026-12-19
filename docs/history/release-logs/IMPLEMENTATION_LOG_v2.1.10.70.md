# Implementation log — v2.1.10.70

## Change

Extracted inference model-adapter lifecycle management into `thermoai/inference_adapter_cache.py` and integrated the API execution path and persistent inference-worker shutdown path with that cache.

The cache serializes model construction/replacement, reuses the currently loaded adapter for an identical model/runtime key, releases the previous adapter before replacement, clears its state on load failure, and provides an explicit `close()` lifecycle operation. Release failures are logged without masking the primary inference outcome.

## Rationale

Model/provider lifetime should be owned by an explicit runtime component rather than a mutable dictionary assembled inside API state. This is a separable step toward removing execution responsibilities from API composition and allows a persistent inference process to release GPU/provider resources deterministically on shutdown.

## Validation

- Existing focused tests: `tests/test_inference_worker_runtime.py`, `tests/test_inference_service_boundary.py`, `tests/test_api_modularization.py` — 23 passed.
- Python compilation: `thermoai`, `run_api.py`, and `run_training_worker.py` passed.
- Manual lifecycle check: cache hit reuse, key replacement and old-adapter close, failed-factory cache clearing, and explicit shutdown close passed.

## Remaining boundary

This does **not** complete inference-handler extraction. `thermoai.api` still composes the detection execution closure and constructs the inference adapter factory. Training executor composition also remains in API startup. Those are still open workstreams.

No test-suite files were edited.
