# Release notes — v2.1.10.61.1.6

**Release type:** audit/progress checkpoint. Main implementation numbering remains reserved for v2.1.10.62 and later.

## New in this checkpoint

### Raster display correctness
- Detect Rasterio `ColorInterp` values using the enum's `.name` rather than relying on `str(enum)`, which can produce a numeric representation on supported Rasterio versions.
- Correctly load color lookup tables for palette-indexed rasters in ingestion and display-profile construction.
- Use nearest-neighbor resampling for categorical palette indices in native XYZ tile generation; continuous raster bands retain bilinear display resampling.
- Add ingestion, display-profile and native tile API regressions, including a two-colour palette fixture.

### API lifecycle correctness
- Replace the deprecated FastAPI `@app.on_event("shutdown")` hook with an application lifespan context.
- Signal the worker-reaper stop event during shutdown and request graceful stop of the persistent inference channel.
- Ensure inference process references are cleared even if child shutdown raises; cleanup exceptions are logged and do not mask application shutdown.
- Add normal-shutdown and cleanup-failure regressions.

## Carried forward from .61.1.5
- Strict HTTP Origin scheme/host/effective-port validation and malformed-origin rejection.
- Explicit trusted reverse-proxy IP/CIDR configuration.
- COG symlink/reparse-point path checks and strict integer block-size validation.
- Hosted chunk streaming, disk headroom checks, upload concurrency limits and same-host cross-process coordination.
- Worker PID-creation identity checks before forceful process-tree escalation.
- Framework-independent worker execution, approval persistence and MCP/API security improvements from earlier progress snapshots.

## Validation boundary
- Focused regression selection: 106 passed.
- Python compilation and AST parsing: 152 Python files passed.
- Ten active package/launcher version markers and Docker Compose YAML: passed.
- ZIP CRC/integrity: see validation report.
- Deployment preflight in this shared environment is blocked by an unrelated installed `moviepy`/Pillow dependency conflict and the absence of `onnxruntime` in this environment. The Windows launcher installs and verifies `[raster,image,inference]` before startup. Target Windows/ONNX acceptance remains open.
- Two Rasterio test-fixture warnings report synthetic rasters without georeferencing; they are fixture warnings, not failed assertions.
- No RTX 4090 or production solar-site data was available; GPU throughput and defect precision/recall are not certified by this checkpoint.
