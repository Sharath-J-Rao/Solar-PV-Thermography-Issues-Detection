# Validation report — v2.1.10.26

## Local automated regression suite

Command:

```text
python -m pytest -q --disable-warnings
```

Result:

```text
123 passed, 3 skipped, 2 warnings
```

The three skips were YOLO26/Ultralytics-dependent tests because `ultralytics` is not installed in this packaging environment. The directory-symlink security regression test ran in the final environment and passed.

The focused checks for the new implementations passed, including ONNX provider selection/fallback and raw-tensor parity via mocked runtimes, worker identity recovery, calibration input validation, deployment preflight logic, settings/API integration and backup/restore/support-bundle security boundaries.

## Additional checks

- Python source compilation: passed.
- Embedded UI JavaScript syntax: covered by the regression suite; separate browser navigation was not run in this packaging pass.
- Python package metadata/TOML parse: passed.
- Release version marker consistency: source preflight check added and unit-tested.
- Python `compileall`: passed for application modules and entry-point scripts.
- ZIP archive integrity and SHA-256: verified in the packaged release.

## Environment limitations observed

The build environment does not have `onnxruntime`, `ultralytics`, CUDA or DirectML installed. The deployment preflight was executed and correctly reported missing ONNX Runtime as a required runtime dependency in this environment. It also reported a Pillow/moviepy version conflict in the shared build environment (`moviepy` requires Pillow <12 while Pillow 12.3.0 is installed). The Windows launcher creates a private environment and performs `pip check` after installing the declared runtime extras; that clean private environment must be verified on Windows.

## Not run / not claimed

- Real ONNX model execution or numerical parity on CPU, CUDA or DirectML hardware.
- Actual Windows clean-machine install, restart recovery, process-group and cancellation acceptance.
- Live CodeQL, Bandit or pip-audit results; the workflows are configured for GitHub execution.
- Real DJI/FLIR/Sentera files, survey camera calibration data or site-level localization accuracy.
- Real-site detection accuracy/performance.

## Result

The full source regression suite passed, and the requested partial items 12, 14, 15, 17 and 18 have corresponding implementation changes in the v2.1.10.26 package. Hardware, Windows and hosted scanner execution remains explicitly unverified.
