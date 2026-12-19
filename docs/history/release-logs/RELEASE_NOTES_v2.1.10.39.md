# SolarPV v2.1.10.39 release notes

## Main changes

- Detect & Review UI migrated from local in-memory pagination to the run-scoped server keyset page endpoint.
- Asset, class, status and excluded filters use database-backed query results and facets.
- Review navigation supports page boundaries; review save, exclude and undo refresh the authoritative page/facets.
- CSV/JSON/GeoJSON exports retrieve complete detection sets via bounded pages only when explicitly requested.
- Completed inference result JSON is compacted after successful detection persistence. Indexed SQLite detection rows are authoritative for map-space geometry.
- Raw-frame pixel evidence is written to a deterministic gzip sidecar via atomic replacement. A failed sidecar write leaves the inline evidence intact.
- Legacy full-job API loads raw-frame evidence from the sidecar on demand; compact summary API stays geometry-free.
- Added native-pixel XYZ tile metadata and PNG endpoints with run-linked asset checks and bounded tile windows.
- Added a native-resolution review dialog with pan/zoom, current-page OBB overlays and source-pixel OBB translation editing.

## Dependencies and compatibility

- TensorRT is not added. It remains optional/deferred.
- Native tile viewing requires optional `raster` and `image` dependencies. Other workflows remain available without opening this viewer.
- Existing full job API and unpaged detection APIs remain for compatibility.
- The main Detect & Review canvas remains the editor for OBB resize and class changes; tiled viewer supports OBB movement.

## Validation

- Focused regression modules: 40 passed, 34 warnings.
- Python compileall: passed.
- Rendered UI JavaScript `node --check`: passed.
- Full pytest suite not run in `.39`; next scheduled full-suite checkpoint is `.40`.
- Not verified on native Windows, NVIDIA/DirectML hardware, huge production orthomosaics or real-site survey data.
