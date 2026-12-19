# Validation report — v2.1.10.61.1.15

## Tests

- Focused audit/regression selection: **143 passed**.
- Deployment preflight unit test: **1 passed**.
- Two Rasterio `NotGeoreferencedWarning` messages from a synthetic fixture; no failures.
- Added regression for float32 overflow after GeoTIFF scale/offset. Existing tests were not changed.

## Static checks

- Python AST parse: **153 files**, zero syntax errors.
- `compileall`: passed for `thermoai` and `tests`.
- Active version markers: **10/10** set to `2.1.10.61.1.15`.
- Docker Compose YAML parse: passed.
- ZIP integrity: passed.

## Environment limits

- Ruff is not installed, so lint is not claimed as passed.
- Pinned Ultralytics 8.4.231 is not installed in this interpreter.
- PyTorch is CPU-only; no RTX 4090 benchmark.
- Shared-interpreter deployment preflight reports missing ONNX Runtime and unrelated global moviepy/Pillow incompatibility.
- No labeled operational solar-defect dataset for precision/recall acceptance.
