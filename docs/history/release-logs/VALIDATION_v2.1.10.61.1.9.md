# Validation report — v2.1.10.61.1.9

## Focused regression selection

Command scope included training-worker selection and deterministic-setting behavior, settings persistence, API lifespan/workflows, hosted-origin/proxy validation, streamed chunk uploads, upload resource safety, process-tree identity, training and inference worker isolation, COG security, raster ingestion, thermal contrast, palette display/native tiles and radiometry.

Result: **131 passed**, 2 warnings, 9.41 seconds. The two warnings are Rasterio `NotGeoreferencedWarning` messages from a synthetic bounded-window fixture that intentionally creates a raster without georeferencing metadata.

New regression coverage validates:

- New settings default `Deterministic=False`.
- Previously persisted `Deterministic=True` is preserved.
- Explicit deterministic true/false values are forwarded to Ultralytics training overrides.
- CUDA device recognition for numeric, `cuda:N` and multi-device forms.
- CUDA GPU metadata resolves the explicitly selected device index.
- Resume `args.yaml` deterministic state is read, while symlinked args files are ignored.

## Static and packaging checks

- `python -m compileall -q thermoai tests`: passed.
- AST parse: 152 Python files passed.
- Active version markers: 10/10 report `2.1.10.61.1.9`.
- Docker Compose YAML parse: passed.
- ZIP CRC/integrity check: passed (recorded after packaging).

## Environment and acceptance limits

The audit runtime has no CUDA device and no RTX 4090. It cannot measure epoch throughput, AMP speed, GPU utilization, VRAM pressure or precision/recall impact. The audit interpreter also has the previously recorded optional ONNX Runtime and unrelated `moviepy`/Pillow environment dependency issues; clean Windows installer validation remains open.

Actual target-host acceptance must compare equivalent runs with AMP on, AutoWorkers on and deterministic mode toggled, and must validate model quality on labelled solar-thermography holdout data.
