# Validation report — v2.1.10.32

## Automated tests

Executed from the project root:

```powershell
$env:PYTHONPATH = (Get-Location).Path
python -m pytest -q
```

Observed result in the available Python 3.13 environment:

```text
125 passed, 3 skipped, 58 warnings in 14.09s
```

The three skipped tests are in `tests/test_yolo26_obb.py` and are skipped because `ultralytics` is not installed. Warnings include FastAPI `on_event` deprecation warnings and Rasterio's warning for a synthetic unreferenced test raster.

## Source checks

- Python compilation of application and test modules: run separately before packaging.
- ZIP CRC verification: run against the final release archive.
- Current package version marker: `2.1.10.32`.

## Not performed

- No Testing Data was accessed or modified.
- No application inference, model training, CUDA, DirectML or TensorRT execution.
- No Windows/OneDrive installation or clean-machine acceptance.
- No calibrated photogrammetry or real-site performance/accuracy qualification.

## Limitations

The test results confirm the source-level tests in this environment only. The optional YOLO adapter tests remain unexecuted until the `training` extra (including `ultralytics`) is installed. GPU/provider parity and production acceptance remain external requirements.
