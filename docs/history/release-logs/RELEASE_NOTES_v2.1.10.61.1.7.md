# Release notes — v2.1.10.61.1.7

**Release type:** audit/progress checkpoint. Main implementation numbering remains v2.1.10.62+.

## New in this checkpoint — worker-reaper shutdown lifecycle

- FastAPI lifespan signals the retained-worker reaper stop event.
- Application shutdown performs a bounded four-second join on the reaper thread before proceeding to persistent inference-worker cleanup.
- If a reaper iteration remains blocked, a warning is logged rather than allowing shutdown to wait forever.
- Added regressions verifying the reaper thread has exited after normal application shutdown and when persistent inference-channel cleanup raises.

## Carried forward from .61.1.6
- Correct Rasterio enum-name handling for palette-indexed GeoTIFFs.
- Palette LUT is applied to display; categorical indices use nearest-neighbor tile resampling.
- FastAPI shutdown uses lifespan and makes persistent inference-channel cleanup best-effort.
- Hosted upload bounded streaming/headroom/cross-process coordination, strict Origin and proxy trust, COG linked-path hardening, worker process identity checks and earlier worker/API security improvements.

## Validation
- Focused worker/API subset: 43 passed.
- Wider audit regression selection: 106 passed, 2 synthetic-raster georeferencing warnings.
- Python compileall and AST checks, 10 active version markers, Compose YAML and ZIP integrity: see validation report.
- The shared audit interpreter deployment preflight has the previously documented environment failures (`moviepy`/Pillow dependency mismatch and missing `onnxruntime`); a clean target Windows install remains unverified.
