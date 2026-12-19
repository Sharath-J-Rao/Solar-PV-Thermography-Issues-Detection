## V2.9.63 — Live Global Settings Inheritance Across Annotate, Make Dataset, Train & Detect

- **Reactive Settings Store & Blank-Input Pre-Filling (`thermoai/web/index.html`, `thermoai/api.py`):** Wired `PATHS` (`TrainingInputFolder`, `TestingDataFolder`, `DetectInputFolder`, `ExportDatasetFolder`, `WeightsFolder`), `GENERAL` (`TileProfile`, `TileOverlapPct`), `DETECTION` (`Conf`, `NMS_IOU`), and `UI` (`Theme`, `AccentColor`) through `useServerSettings()` and `inferDefaultBrowseFolder()` so blank workspace fields and `Browse…` dialogs across **Annotate**, **Make Dataset**, **Train**, and **Detect** automatically inherit saved Settings defaults, and `GET /api/v1/models` discovers `.pt`/`.onnx` files inside `PATHS.WeightsFolder`.


## 2026-12-19 — v2.9.63 audit follow-up on release/v2.9.63-webapp-audit

[Component changes, test evidence, outstanding failures and Carbon instructions](docs/SolarPV_Webapp_Audit_and_Carbon_Handover.md)

- Fixed metrics and stage rollups, Label Inspector, OpenAPI, replay inputs, state serialization, raster coverage, batch error reporting, worker heartbeat and strict-negative mask grouping. Warmup patch a20b956.
- Full Linux suite before warmup change: 710 passed, 54 failed, 6 Windows skips. Subsequent focused run: 74 passed. No additional failing IDs compared with initial 95. No GitHub Actions run confirmed.
- Hold production approval. Reconcile each UI assertion, confirm unknown technology remapping, verify inference-only access and run Windows CUDA, live VLM and end-to-end delivery acceptance.
