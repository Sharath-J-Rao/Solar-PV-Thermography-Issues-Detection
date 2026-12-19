# Implementation log — v2.1.10.37

## 1. Large-site detection pagination

- Added `SQLiteStore.list_detections_page()` with a bounded page size (1–2,000), deterministic keyset cursor `(created_at, id)`, total-count metadata, and optional inclusion of retired/excluded rows.
- Added schema migration 9 and composite index `idx_detections_run_created` on `(run_id, created_at, id)`.
- Added `GET /api/v1/runs/{run_id}/detections/page`; the prior full-list endpoint is retained for compatibility.
- Added tests for three consecutive pages, stable ordering, total counts, invalid cursor rejection and migration/index creation.
- Scope limitation: browser review navigation is not yet switched to this endpoint; completed-job response payloads may still be large until the UI/result-JSON decoupling increment.

## 2. Native GSD provenance and training/inference scale warning

- Added `thermoai/gsd.py` for raster GSD estimates in metres per pixel. Projected coordinates use CRS axis unit conversion factors; geographic coordinates use geodesic distances at the raster centre.
- `Make Dataset` writes native `solar_pv_gsd` metadata into generated `data.yaml`; the measured GSD is also retained in the export manifest.
- Training reads valid source GSD metadata and aggregates the median/min/max/source count into `dataset_manifest.json`, run metadata and model-version metadata.
- Inference measures the selected orthomosaic metadata and compares the GSD to the selected model's training median. `SOLARPV_GSD_SCALE_WARNING_FACTOR` defaults to `2.0` and is bounded to a safe range.
- If either measurement is absent, invalid or unsupported, the comparison is reported as unavailable and does not warn. The source raster, pixels, OBB geometry and physical measurements are not rescaled.
- The UI surfaces a warning toast only when the comparison status is `warning`.
- Fixed `.pt` inference registration framework naming to match the training registration identity so model registration can retain training GSD metadata.

## 3. Regression tests and validation

- Added test coverage for pagination API/store behavior and schema migration.
- Added projected/geographic GSD, missing/invalid metadata and threshold comparison tests.
- Added end-to-end virtual-dataset GSD aggregation coverage and model-registration metadata-preservation coverage.
- Updated existing Make Dataset assertions for native GSD metadata.
- Focused cross-area suite: 72 passed, 20 warnings.
- `python -m compileall -q thermoai tests` passed.
- Full-suite checkpoint remains `.40` per the requested five-minor cadence.
