# Validation report — v2.1.10.61.1.13

## Regression tests

- Focused audit/regression selection: **141 passed**.
- Deployment preflight unit test: **1 passed**.
- 2 Rasterio `NotGeoreferencedWarning` messages from synthetic fixture creation; no test failures.
- Added two prefetch integration-helper regressions for rectangular `imgsz` and zero-worker loader behavior. No existing test assertions were changed.

## Static checks

- Python AST parse: **153 files**, zero syntax errors.
- `compileall`: passed for `thermoai` and `tests`.
- Active version markers: **10/10** set to `2.1.10.61.1.13`.
- Docker Compose YAML parse: passed.
- ZIP integrity: passed.

## Environment limits

- Ruff is not installed; lint is not claimed.
- Pinned Ultralytics 8.4.231 is not installed in the audit interpreter; the trainer subclass could not be imported end-to-end here.
- PyTorch is CPU-only; no RTX 4090 benchmark.
- Shared-interpreter deployment preflight continues to report missing ONNX Runtime and an unrelated global moviepy/Pillow conflict.
- No labeled production solar-defect data for precision/recall acceptance.
