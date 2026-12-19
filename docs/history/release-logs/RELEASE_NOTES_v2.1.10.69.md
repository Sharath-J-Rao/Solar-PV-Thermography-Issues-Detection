# SolarPV v2.1.10.69 — Headless inference dependency isolation

## Included

- FastAPI and Starlette imports are now lazy inside the normal desktop/hosted API factory path.
- The headless inference worker path no longer imports FastAPI or Starlette just to compose execution handlers.
- The headless host supplies lightweight placeholders for route declarations that are intentionally discarded; it does not construct HTTP response objects or execute middleware/routes.
- Normal desktop/hosted app construction continues to import and use the real FastAPI/Starlette implementations.
- `worker_runtime.py` continues to use the current API composition seam for injected execution closures; extracting the actual inference pipeline/domain handlers out of `api.py` remains pending.

## Validation

- Existing inference worker/runtime, inference service, API modularization, and settings persistence selection: 35 passed.
- Python compilation: passed (`python -m compileall -q thermoai`).
- Manual import-isolation check with a guarded Python import hook: headless runtime initialized and SQLite opened while imports of `fastapi` and `starlette` were explicitly blocked; neither framework was loaded.
- Normal FastAPI settings/UI-state persistence regressions passed, confirming regular app construction still uses the framework.
- No test-suite files were modified. No broad suite was run.

## Scope and remaining limitations

This removes the ASGI framework from the headless worker's import/runtime dependency, but does not yet split the inference pipeline's nested execution closures out of `api.py`, nor make all service modules independently composable. Windows lifecycle, real model/device and large-raster acceptance remain separate work.
