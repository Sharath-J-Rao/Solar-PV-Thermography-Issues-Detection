# Validation report — v2.1.10.61.1.7

## Tests
- Focused worker/API shutdown selection: **43 passed**.
- Wider audit regression selection: **106 passed, 2 warnings**.
- Warnings are Rasterio `NotGeoreferencedWarning` from a synthetic test fixture used to test bounded reads.

## Static and packaging checks
- `python -m compileall -q thermoai run_api.py run_training_worker.py deployment_preflight.py`: passed.
- AST parse of all project Python files: see recorded file count in build summary.
- Ten active package/launcher version markers identify `2.1.10.61.1.7`.
- Docker Compose YAML parsed successfully.
- Deprecated FastAPI `on_event` hook scan returned no matches.
- ZIP `ZipFile.testzip()` returned `None` (no corrupt archive member).

## Known environment-only limitation
The prior deployment preflight result remains applicable to this shared audit interpreter: `pip check` reports an unrelated globally installed `moviepy 2.2.1` versus Pillow 12.3.0 constraint conflict, and this interpreter does not have `onnxruntime` installed. The Windows launcher installs and verifies the project `[raster,image,inference]` extra before deployment preflight. These findings are not counted as passed; clean Windows installation and ONNX provider acceptance remain open.

## Not validated here
RTX 4090 speed/AMP parity, Windows CUDA process behavior, production thermal precision/recall, official MCP host interoperability, very large production orthomosaic handling, multi-node object storage and production disaster recovery.
