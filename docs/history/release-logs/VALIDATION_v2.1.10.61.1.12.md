# Validation report — v2.1.10.61.1.12

## Tests

- Focused audit/regression selection: **139 passed**.
- Deployment preflight unit test: **1 passed**.
- 2 Rasterio `NotGeoreferencedWarning` messages are from a synthetic bounded-window fixture; no test failures.
- Added regression coverage that rewrites a raster while preserving byte size and mtime; cache profile is recomputed. No existing tests were modified.

## Static checks

- Python AST parse: **153 files**, zero syntax errors.
- `compileall`: passed for `thermoai` and `tests`.
- Active version markers: **10/10** set to `2.1.10.61.1.12`.
- Docker Compose YAML parse: passed.
- ZIP integrity: passed (`ZipFile.testzip()` returned no corrupt member).

## Environment limits

- `ruff` is not installed; lint is not claimed as passed.
- Pinned Ultralytics 8.4.231 is not installed in the audit interpreter.
- PyTorch is CPU-only; no RTX 4090 benchmark was possible.
- Deployment preflight in the shared interpreter reports missing ONNX Runtime / CPU provider and an unrelated global `moviepy 2.2.1` versus Pillow 12.3.0 conflict. The project's inference extra declares ONNX Runtime; a clean Windows/hosted install acceptance remains open.
- No labeled operational solar-defect dataset was available for precision/recall measurement.
