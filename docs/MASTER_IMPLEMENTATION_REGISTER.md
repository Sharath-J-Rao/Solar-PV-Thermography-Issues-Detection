
## Cycle 30 — v2.9.63 Global Settings Default Inheritance Across Workspaces
- **CFG-63-01 (`thermoai/web/index.html`, `thermoai/api.py`)**: Added reactive `SERVER_SETTINGS_CACHE` + `useServerSettings()`, pre-filled blank folder inputs and seeded `Browse…` dialogs across Annotate, Make Dataset, Label Inspector, Train, ONNX Export, and Detect from `PATHS.*`, synced `GENERAL.TileProfile`/`TileOverlapPct` and `DETECTION.Conf`/`NMS_IOU` defaults, and added `PATHS.WeightsFolder` model discovery to `GET /api/v1/models` (zero VLM changes). Status: Implemented and verified.

## 2026-12-19 — v2.9.63 audit follow-up on release/v2.9.63-webapp-audit

[Component changes, test evidence, outstanding failures and Carbon instructions](SolarPV_Webapp_Audit_and_Carbon_Handover.md)

- Fixed metrics and stage rollups, Label Inspector, OpenAPI, replay inputs, state serialization, raster coverage, batch error reporting, worker heartbeat and strict-negative mask grouping. Warmup patch a20b956.
- Full Linux suite before warmup change: 710 passed, 54 failed, 6 Windows skips. Subsequent focused run: 74 passed. No additional failing IDs compared with initial 95. No GitHub Actions run confirmed.
- Hold production approval. Reconcile each UI assertion, confirm unknown technology remapping, verify inference-only access and run Windows CUDA, live VLM and end-to-end delivery acceptance.
