# Implementation log — v2.1.10.39

## 1. Detect & Review server-side pagination

- UI bootstraps from `GET /api/v1/detect/{job_id}/summary` instead of transferring the full job result.
- Asset review loads bounded keyset pages using `GET /api/v1/runs/{run_id}/detections/page`.
- Class/status/excluded filters use server predicates; facets come from the per-run/per-asset summary endpoint.
- Added page cursor history for previous/next navigation and keyboard step across pages.
- The current page is saved before moving filters, assets or pages; the editor undo state is reset only after the new page has loaded.
- Review, exclude and undo refresh the current server page so filtered lists and counts stay authoritative.
- Review CSV/JSON and GeoJSON exports fetch every page in bounded chunks at explicit export time; the browser no longer depends on `asset.detections` being embedded in job JSON.

## 2. Compact completed inference results

- Added `compact_inference_result()` to isolate and test compaction.
- The API persists detections to SQLite before compacting duplicate map-space `assets[*].detections` arrays from `jobs.result_json`.
- Asset-level detection counts and result storage schema markers remain in the compact result.
- Raw-frame evidence moves to `cache/inference_evidence/{project_id}/{job_id}.json.gz` through an atomic temporary-file + replace workflow.
- If raw evidence sidecar writing fails, inline evidence is retained and the failure is recorded in result metadata; no evidence is silently discarded.
- `GET /api/v1/detect/{job_id}` restores source-frame evidence for old clients; `/summary` remains compact.
- `SQLiteStore.get_job()` rehydrates map detections from indexed detection rows for internal/legacy consumers.

## 3. Native-pixel XYZ tiled raster viewer

- Added run-linked `/tiles/info` metadata route and bounded 256px `/tiles/{asset_id}/{z}/{x}/{y}.png` route.
- Tiles are read from native raster windows; the pyramid uses native pixel coordinate spans and does not reproject or rewrite source geometry.
- Viewer supports panning, zooming and loading the next server detection page as OBB overlays.
- Dragging an existing DB-backed OBB submits the original source-pixel polygon to the existing reviewed-edit API. Manual unsaved boxes are not submitted as persisted detections.
- Native tile rendering returns a clear 503 dependency message when optional raster/image dependencies are unavailable.
- Viewer supports moving overlays; the primary Detect & Review canvas remains responsible for resize/class editing.

## Tests added/updated

- Native tile endpoint returns readable RGBA PNG tiles for run-linked GeoTIFFs and rejects unlinked assets/out-of-range tile coordinates.
- Evidence sidecar round-trip, cross-job reference rejection, atomic compaction, safe inline fallback, and full-job compatibility restoration.
- Compacted job rehydrates indexed map detection geometry from SQLite.
- UI tests assert server-page use, all-page export behavior, modal DOM order, tiled viewer controls and editable OBB path.

## Validation

- Focused suite: 40 passed, 34 warnings.
- Python compilation: passed.
- Rendered browser script `node --check`: passed.
- Full pytest checkpoint: `.40`.
