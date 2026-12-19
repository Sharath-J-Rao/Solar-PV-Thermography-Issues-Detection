# Validation report — v2.1.10.61.1.10

## Focused regression suite

- **137 passed**
- 2 Rasterio `NotGeoreferencedWarning` messages from synthetic fixtures; no test failures.
- No existing test assertions or test suites were modified. Three new regression tests were added to `tests/test_training_worker_selection.py`.

## Static and runtime checks

- Python AST parse: **153 files passed**, 0 syntax parse errors.
- `compileall`: passed for `thermoai` and `tests`.
- PyTorch DataLoader smoke check: with one worker and an iterator not yet created, changing `prefetch_factor` from 4 to 2 resulted in the multiprocessing iterator reporting factor 2.
- Native memory probe returned a valid non-negative value in this Linux container and used cgroup-aware accounting.
- Active version markers: **10/10** set to `2.1.10.61.1.10`.
- Docker Compose YAML parse: passed.
- ZIP integrity: passed (`ZipFile.testzip()` returned no corrupt member).

## Tool/environment limits

- `ruff` is not installed in this audit environment; lint was not reported as passed.
- Pinned Ultralytics 8.4.231 is not installed in this interpreter, so the complete custom trainer import/integration was not executed here.
- PyTorch available in this environment is CPU-only; no RTX 4090 benchmark was possible.
- ONNX Runtime is not installed in this audit interpreter.
- An unrelated `moviepy`/Pillow compatibility warning exists in the shared environment; `moviepy` is not a declared SolarPV dependency.

This release's prefetch change is source- and unit-validated but requires real dataset and RTX 4090 performance validation before claiming a throughput gain.

## Deployment preflight in the shared audit interpreter

The preflight command was executed and returned `failed` for three environment checks: (1) the globally installed, unrelated `moviepy 2.2.1` requires Pillow below 12 while this shared interpreter has Pillow 12.3.0; (2) ONNX Runtime is not installed in this audit interpreter; and (3) the ONNX CPU provider therefore cannot be verified. The app's `inference` optional extra declares ONNX Runtime and the Windows launcher installs that extra, but a clean install acceptance must still be performed independently. These failures are not hidden or counted as passing deployment acceptance.
