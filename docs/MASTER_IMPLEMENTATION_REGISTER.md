
## Cycle 30 — v2.9.63 Global Settings Default Inheritance Across Workspaces
- **CFG-63-01 (`thermoai/web/index.html`, `thermoai/api.py`)**: Added reactive `SERVER_SETTINGS_CACHE` + `useServerSettings()`, pre-filled blank folder inputs and seeded `Browse…` dialogs across Annotate, Make Dataset, Label Inspector, Train, ONNX Export, and Detect from `PATHS.*`, synced `GENERAL.TileProfile`/`TileOverlapPct` and `DETECTION.Conf`/`NMS_IOU` defaults, and added `PATHS.WeightsFolder` model discovery to `GET /api/v1/models` (zero VLM changes). Status: Implemented and verified.
