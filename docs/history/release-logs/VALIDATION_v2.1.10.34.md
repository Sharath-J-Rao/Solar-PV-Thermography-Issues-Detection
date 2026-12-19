# Validation report — SolarPV v2.1.10.34

## Focused regression tests

Executed from the project root with the project on `PYTHONPATH`:

```bash
PYTHONPATH="$PWD" python -m pytest -q \
  tests/test_stage_telemetry.py \
  tests/test_storage_guard.py \
  tests/test_export.py \
  tests/test_deployment_preflight.py \
  tests/test_job_event_stream.py \
  tests/test_run_api_startup.py \
  tests/test_module_type_inference.py \
  tests/test_batch_dataset_creation.py \
  tests/test_supervision_manifest.py \
  tests/test_inference_worker_runtime.py \
  tests/test_advanced_localization.py
```

Observed result:

```text
66 passed, 10 warnings
```

The 10 warnings are FastAPI `on_event` deprecation warnings in tests that construct the application. They are not test failures.

## Requested full-suite cadence

The user requested test modules be updated alongside implementation, with the **complete test suite executed once every five minor versions**. Focused tests are run during each intermediate build. Therefore the full suite is scheduled for **v2.1.10.35**. The 66-test focused run above is not a full-suite result.

## Other checks

- Python compilation: see final packaging validation in the accompanying audit.
- Node syntax validation of the embedded UI script: see final packaging validation in the accompanying audit.
- Archive integrity: see final packaging validation in the accompanying audit.
- Test-collection-wide/full-suite result: intentionally not run at .34.

## Not performed

- No CUDA or DirectML inference session was executed; no NVIDIA GPU was available for this validation.
- No Windows installer or clean-machine/OneDrive startup execution.
- No real-site inspection or production accuracy/throughput benchmark.
- No TensorRT execution/provider parity validation.
- No PIX4D/Metashape survey qualification.
- User Testing Data was not opened or modified.
