# Validation report — v2.1.10.37

## Focused regression suite

Command:

```bash
PYTHONPATH=. pytest -q tests/test_worker_control.py tests/test_inference_worker_runtime.py tests/test_module_type_inference.py tests/test_inference.py tests/test_gsd.py tests/test_api_workflows.py tests/test_postprocess_store_api.py tests/test_batch_dataset_creation.py tests/test_full_taxonomy_training.py
```

Result: **72 passed, 20 warnings**. Warnings are FastAPI `on_event` deprecation notices from the test application lifecycle; no test failures occurred.

## Static validation

`python -m compileall -q thermoai tests` passed.

## Test cadence

The complete test suite is intentionally not run for this intermediate release. The next full-suite checkpoint is **v2.1.10.40**, consistent with the requested five-minor cadence. Focused regression modules are run for every implementation batch.

## Not tested here

- Native Windows process lifecycle/installer acceptance.
- CUDA or DirectML numerical parity on supported GPU hardware.
- Real-site accuracy/performance and very large production databases.
- End-to-end browser performance with the new pagination API; the UI still needs to consume pages instead of the full job result.
- User Testing Data (not accessed).
