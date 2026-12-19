# Validation report — SolarPV v2.1.10.35

## Full test suite (requested `.35` checkpoint)

Command:

```bash
PYTHONPATH="$PWD" pytest -q
```

Observed result:

```text
176 passed, 3 skipped, 68 warnings in 16.24s
```

The three skipped cases are in the YOLO26 adapter test module and require the optional `ultralytics` package (`No module named 'ultralytics'`). They were not treated as executed tests.

## Additional focused regression run

```text
37 passed, 8 warnings in 5.63s
```

This run covered managed retention, inference-worker runtime, full-taxonomy virtual dataset preparation, storage guard and API workflow validation.

## Static checks

- Python compilation (`python -m compileall -q thermoai tests`): passed before final metadata update; no source syntax changes were made after that compilation other than release metadata/documentation.
- ZIP CRC and SHA-256: verified after packaging.

## Warnings

- 66 warnings are FastAPI `on_event` lifecycle deprecation warnings triggered by app construction in tests.
- Two Rasterio `NotGeoreferencedWarning` warnings come from a bounded-window unit fixture that intentionally writes a raster without georeferencing.
- No test failures occurred.

## Not performed

- Windows 10/11 clean-machine install, OneDrive folder execution or installer batch execution.
- CUDA/DirectML inference, physical GPU provider parity, TensorRT.
- Real-site accuracy/throughput benchmarking, drone fleet qualification or production orthomosaic acceptance.
- Access or processing of user Testing Data.
