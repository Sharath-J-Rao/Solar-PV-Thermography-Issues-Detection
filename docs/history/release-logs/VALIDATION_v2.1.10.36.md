# Validation report — v2.1.10.36

## Focused test suite

Command:

```bash
PYTHONPATH=. pytest -q tests/test_worker_control.py tests/test_inference_worker_runtime.py tests/test_batch_dataset_creation.py tests/test_module_type_inference.py tests/test_inference.py
```

Result: **43 passed, 4 warnings**. Warnings are FastAPI `on_event` deprecation notices in test app startup/shutdown paths.

## Static validation

Python syntax compilation is performed with `python -m compileall -q thermoai tests` before packaging. ZIP CRC integrity and included reference PDF are checked after archive creation.

## Deliberate suite cadence

The complete test suite is not run for this intermediate minor release. The next full-suite checkpoint is **v2.1.10.40**, consistent with the requested five-minor cadence. Focused regression tests are run for every implementation batch.

## Not tested here

- Native Windows process spawning, handle cleanup, cancellation and shutdown.
- CUDA/DirectML provider behavior on real GPU hardware or CPU/CUDA numerical parity.
- Real solar-site imagery, performance and accuracy.
- User Testing Data (not accessed).
