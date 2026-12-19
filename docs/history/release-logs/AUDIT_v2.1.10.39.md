# Engineering audit — v2.1.10.39

## Addressed in this increment

1. Detect & Review consumes bounded server-side pages rather than a full embedded detection array.
2. Class/status/excluded filters and totals are driven by database queries; review/exclude/undo refresh the current server page.
3. Explicit CSV/JSON/GeoJSON exports read all relevant pages in bounded chunks and include current local manual boxes only where supported.
4. Completed job result JSON is compacted after SQLite persistence; map geometry remains authoritative in indexed detections.
5. Raw-frame pixel evidence is atomically compressed to a project/job sidecar. Failed writes retain inline data, preventing silent evidence loss.
6. Full legacy job retrieval restores sidecar evidence, while summary retrieval remains compact.
7. Native-pixel tile metadata and PNG endpoints restrict access to assets linked to the selected run and bound requested tile coordinates/windows.
8. Native-resolution viewer streams raster tiles and draws the currently loaded detection page; persisted OBBs can be moved in source-pixel coordinates.
9. Added regression coverage for pagination UI, full export helpers, sidecar persistence/fallback, job rehydration, tile PNG output and tile access restrictions.

## Known limitations / residual risks

- Browser UI behavior has JavaScript syntax validation and source-level regression assertions, but no full browser automation/e2e run was available. The viewer was validated against synthetic small GeoTIFFs; 40,000px-class sites and production COG performance are not benchmarked.
- The tiled viewer shows OBBs for the currently loaded detection page. Operators can load the next page; the main review canvas remains the full edit interface for class and resize changes. The native viewer supports translation of persisted OBBs.
- Viewer routes require optional `raster` and `image` dependencies and report HTTP 503 when those extras are absent.
- Raw-frame evidence sidecars are stored under the application cache tree. A dedicated backup/restore and retention policy for these sidecars remains open and must be completed before treating them as long-term archival storage.
- Full service extraction remains unfinished: the current headless worker host still shares code from the API module; this increment did not claim a fully independent service package.
- Windows worker lifecycle, NVIDIA/DirectML provider parity, Windows installers, large-site browser load, GSD suitability and real-site accuracy remain unverified here.
- Pose-weighted Geo-NMS and distinct-frame consensus are not implemented; they remain gated on reliable pose/provenance metadata.

TensorRT remains optional/deferred. PIX4Dmapper/PIX4Dmatic/Metashape calibrated ray–DSM projection remains separately tracked for a later stage. RGB/reflectance/DSM model architecture, MCP Co-Pilot and AI-controlled training are not implemented in this increment. Thin-film hotspot-like inference-only remapping to class ID 7 (PID) remains on hold.

## Validation evidence

- Focused test modules: 40 passed, 34 warnings.
- `python -m compileall -q thermoai tests`: passed.
- Rendered UI script `node --check`: passed.
- Full suite not run; next scheduled checkpoint is `.40`.
