# Validation report — v2.1.10.38

## Focused regression suite

Command:

```bash
PYTHONPATH=. pytest -q tests/test_worker_control.py tests/test_inference_worker_runtime.py tests/test_module_type_inference.py tests/test_inference.py tests/test_gsd.py tests/test_api_workflows.py tests/test_postprocess_store_api.py tests/test_batch_dataset_creation.py tests/test_full_taxonomy_training.py
```

Result: **75 passed, 26 warnings**. Warnings are FastAPI `on_event` lifecycle deprecation notices emitted by the app fixture.

## Static validation

`python -m compileall -q thermoai tests` passed.

## Test cadence

The complete test suite is intentionally not run for this intermediate release. The next complete pytest checkpoint is **v2.1.10.40**. Focused API/store/UI-adjacent regression modules are run with each implementation batch.

## Not tested here

- End-to-end browser Detect & Review migration to paginated API; not yet implemented.
- True `jobs.result_json` storage compaction; summary endpoint response is compact, persisted result blob is not yet.
- Native Windows process lifecycle/installer acceptance.
- CUDA or DirectML numerical parity on supported GPU hardware.
- Real-site accuracy/performance and very large production databases.
- User Testing Data (not accessed).
