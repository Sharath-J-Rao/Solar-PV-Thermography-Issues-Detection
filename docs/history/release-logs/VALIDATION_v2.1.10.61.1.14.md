# Validation report — v2.1.10.61.1.14

## Tests

- Focused audit/regression selection: **142 passed**.
- Deployment preflight unit test: **1 passed**.
- Two Rasterio `NotGeoreferencedWarning` messages from the bounded-window synthetic fixture; no test failures.
- Added regression confirms per-band scale/offset is applied to display/inference samples while asset calibration remains raw DN. No existing assertions were changed.

## Static checks

- Python AST parse: **153 files**, zero syntax errors.
- `compileall`: passed for `thermoai` and `tests`.
- Active version markers: **10/10** set to `2.1.10.61.1.14`.
- Docker Compose YAML parse: passed.
- ZIP integrity: passed.

## Environment limits

- Ruff is not installed; lint is not claimed.
- Pinned Ultralytics 8.4.231 is not installed in this interpreter; full training-class integration was not exercised.
- PyTorch is CPU-only; no RTX 4090 benchmark.
- Shared-interpreter deployment preflight reports missing ONNX Runtime and an unrelated global moviepy/Pillow conflict.
- No labeled operational solar-defect data for precision/recall validation.
