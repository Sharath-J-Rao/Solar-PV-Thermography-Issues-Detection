# Validation report — v2.1.10.13

## User-directed test restriction

**The automated test suite was not run. No test files were added, edited or removed.**

## Static checks

- Package version metadata: `2.1.10.13` in `pyproject.toml` and `thermoai.__version__`.
- Launcher/installer version markers: `2.1.10.13`.
- Source-level syntax validation: recorded during package preparation; this is not an execution test.
- ZIP archive integrity: checked after creation.

## Not verified in this increment

- Database migration against a representative user database and record-by-record acceptance.
- Full GUI/API persistence and restart acceptance on a Windows clean machine.
- Actual YOLO26-OBB training/inference, CUDA execution, and `.pt`/ONNX numeric parity.
- Native LightGlue/ALIKED/PyCOLMAP installation and real-flight localization.
- DJI/FLIR/Sentera radiometric decoding and temperature accuracy.
- Site-level detection precision/recall and geospatial accuracy.

Do not interpret the absence of test execution as a passing test result.
