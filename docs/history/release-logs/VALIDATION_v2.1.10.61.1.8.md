# Validation report — v2.1.10.61.1.8

## Focused regression selection

Result: **113 passed, 2 warnings**. Included training worker selection, API lifespan, worker runtime isolation, upload streaming/resource checks, hosted Origin/proxy checks, COG security, raster ingest/display, palette native tiles, thermal contrast, API workflows and palette radiometry.

The two warnings are Rasterio `NotGeoreferencedWarning` messages from the synthetic bounded-window ingest test fixture.

## Package/static checks

- `python -m compileall -q thermoai run_api.py run_training_worker.py deployment_preflight.py`: must pass (final result recorded below).
- Full project Python AST parse: 152 source files.
- Ten active package/launcher version markers: `2.1.10.61.1.8`.
- Docker Compose YAML: parsed with PyYAML.
- Deprecated FastAPI `on_event` hook scan: no matches.
- ZIP integrity: `ZipFile.testzip()` must return `None`.

## Environment/target acceptance still open

The shared audit runtime's deployment preflight previously failed only on its unrelated globally installed `moviepy`/Pillow conflict and missing `onnxruntime`. The application launcher installs and verifies the `[raster,image,inference]` extra before preflight. A clean Windows installation and ONNX provider verification are still required. No RTX 4090 or target Windows CUDA environment was available; this release does not claim real GPU throughput acceptance.
