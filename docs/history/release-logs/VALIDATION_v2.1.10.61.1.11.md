# Validation report — v2.1.10.61.1.11

## Regression tests

- **138 passed** in the focused suite covering training worker selection, settings persistence, API lifespan, hosted upload streaming/resource safety, process identity, worker runtime isolation, COG security, ingest, thermal contrast, raster parity, native palette tiles, API workflows and palette radiometry.
- 2 `NotGeoreferencedWarning` messages originate from the bounded-window synthetic raster fixture; no test failures.
- Deployment preflight tests: **1 passed**.
- One new regression was added for negative, out-of-range, fractional and non-finite palette indices. Earlier prefetch/cgroup regression additions remain included. No existing assertions were modified.

## Static and runtime checks

- Python AST parse: **153 files**, zero syntax errors.
- `compileall`: passed for `thermoai` and `tests`.
- Active version markers: **10/10** set to `2.1.10.61.1.11`.
- Docker Compose YAML parse: passed.
- ZIP integrity: verified before release.

## Environment limits

- `ruff` is not installed, so lint is not claimed as passed.
- The pinned Ultralytics 8.4.231 training package is not installed in the audit interpreter; the full custom trainer path has not been executed here.
- PyTorch is CPU-only; no RTX 4090 benchmark is available.
- Deployment preflight in this shared environment continues to report the unrelated global `moviepy 2.2.1` versus Pillow 12.3.0 conflict and missing ONNX Runtime / CPU provider. The project declares ONNX Runtime in its inference extra; clean Windows/hosted installation acceptance remains open.
- No labeled operational solar-defect dataset was available to measure precision/recall.
