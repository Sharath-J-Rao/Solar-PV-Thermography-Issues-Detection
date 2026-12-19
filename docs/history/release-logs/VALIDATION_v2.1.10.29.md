# Validation report — v2.1.10.29

## Performed (source-only)

- Parsed every `thermoai/*.py` application module using Python's built-in `compile(source, filename, "exec")`.
- Extracted the embedded `<script>` block from `thermoai/ui.py` and checked it with `node --check`.
- Compared the `.29` `tests/` directory with the recovered `.28` baseline; no differences were found.
- Reviewed version markers for package metadata, application UI, dataset metadata generator, Windows launcher and installers.

## Not performed, by instruction

- No pytest/unittest or application test suite was run.
- No test files were edited.
- Testing Data was not accessed or modified.
- No application runtime, model inference, training, GPU provider parity or CUDA/DirectML test was run.
- No Windows clean-machine installer/launcher run was performed.

## External / architectural gates still open

- Headless inference-worker runtime extraction (remove the full FastAPI bootstrap from each inference child).
- Real CPU/CUDA/DirectML provider execution and numerical parity on supported hardware.
- Windows clean-machine install, OneDrive/reparse-point compatibility and process lifecycle acceptance.
- Hosted CodeQL/Bandit/pip-audit results and independent production security acceptance.
- Real-site operational acceptance.

## Result

The source and embedded UI syntax checks pass. This report does not claim that the application was run or that the automated test suite passed.
