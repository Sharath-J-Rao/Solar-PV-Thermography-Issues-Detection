# Validation — v2.1.10.71

## Focused regression selection

Command:

```bash
PYTHONPATH=. python -m pytest -q \
  tests/test_accelerator_reservation.py \
  tests/test_api_request_injection.py \
  tests/test_backup_restore.py \
  tests/test_deployment_preflight.py \
  tests/test_inference.py \
  tests/test_inference_runtime_isolation.py \
  tests/test_inference_service_boundary.py \
  tests/test_inference_worker_runtime.py \
  tests/test_api_modularization.py \
  tests/test_training_control.py \
  tests/test_training_live_metrics.py \
  tests/test_training_worker_service.py \
  tests/test_raster_cache.py \
  tests/test_obb_tiling_geo.py \
  tests/test_pose_weighted_geonms.py \
  tests/test_calibration_validation_hardening.py \
  tests/test_production_security_acceptance.py \
  tests/test_ai_copilot_inheritance_and_cleanup.py \
  tests/test_mcp_server.py \
  tests/test_audit_pdf_followup.py \
  --disable-warnings --maxfail=20
```

Result: **106 passed, 2 skipped**, 26 warnings, 10.17 seconds.

The two skips are MCP SDK tests because `mcp` is not installed in this audit runtime. These are not counted as passing.

## Static checks

- `python -m compileall -q thermoai tests run_api.py run_training_worker.py deployment_preflight.py install_torch.py onnx_provider_parity.py`: passed.
- AST parse of every in-scope Python file: **139 parsed, 0 parse errors**.
- Duplicate literal dictionary-key scan: **0 findings**.
- Deployment preflight version consistency: passed.
- Spawned-process session-lock regression: passed.
- Targeted restore/request-injection/accelerator/upload tests: **13 passed**.

## Environment warning

`python -m pip check` reports an environment-level conflict: installed `moviepy 2.2.1` requires `Pillow<12`, while this audit environment has Pillow 12.3.0. `moviepy` is not a SolarPV dependency in `pyproject.toml`; the SolarPV image extra declares `Pillow>=10`. This warning should be checked against the target private environment if it also installs unrelated `moviepy` packages.

## Not run / not verified

- Full broad test suite, by project instruction to run focused/light/regression tests only.
- RTX 4090 performance or AMP numerical comparison (no GPU available here).
- Windows installer, process-group, reparse-point and CUDA execution on the target PC.
- MCP SDK handshake with an external desktop host.
- Real-site thermal precision/recall and geospatial accuracy against labelled ground truth.
- Multi-node/object-storage upload semantics.

Regression test changes are limited to three focused files: two new API/accelerator regression files and one added cross-process upload-lock regression in the existing upload audit test module.
