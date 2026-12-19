# Engineering audit — v2.1.10.29

## Scope and baseline

Based on `SolarPV_v2.1.10.28.zip` and the user's 11-page **SolarPV v2.1.10.28 Full Webapp & Inference Production Audit.pdf**. This report records source changes made in `.29`; it does not claim runtime, hardware, Windows or site acceptance.

## Webapp audit remediation status

| Finding from `.28` audit | `.29` source status | Notes |
|---|---|---|
| 3+ overlapping tile/frame deduplication `KeyError` | **Fixed in source** | Parallel metadata arrays; no object-identity lookup after replacement. |
| O(N²) OBB/tile deduplication | **Fixed in source** | Cached polygons and STRtree candidate lookup. |
| O(N×M) ortho/raw map fusion | **Fixed in source** | STRtree candidate lookup and cached geometries. |
| Image ZIP `run_id` NameError | **Fixed in source** | Persistent run ID is loaded and validated before registration. |
| Virtual dataset cache cleanup wrong store method | **Fixed in source** | Uses `list_project_records(project_id, "jobs")`; cleanup fails closed if reference inspection fails. |
| ONNX vertex clamping creates invalid polygons | **Fixed in source** | Per-vertex clamp removed; original bounds are preserved for common edge rejection. |
| Invalid tile polygons abort the orthomosaic | **Fixed in source** | Invalid/zero-area detections are warned and skipped. |
| Worker cancellation misclassified | **Fixed in source** | `InferenceCancelled` is recognized; parent removes cancellation markers after process exit. |
| Partial tile failures hidden as normal review | **Fixed in source** | `partial_error`, processed/failed tile counts and error detail. |
| Edge-touching OBB export off-by-one | **Fixed in source** | `width`/`height` accepted in stored geometry and clamped only for drawing. |
| PyTorch RGBA channel conversion / hardcoded `rect=True` | **Fixed in source** | RGB channels only are reordered; configured rect setting is passed through. |
| ONNX dynamic batch unbounded / `max_det` validation | **Fixed in source** | Bounded dynamic batch and export metadata checks. |
| Per-batch ONNX session metadata calls | **Fixed in source** | Input/output contract cached on session load. |
| Repeated ONNX output decode of padded rows | **Fixed in source** | Candidate rows are filtered with NumPy before row decoding. |
| Non-meter projected CRS area failure | **Fixed in source** | Uses CRS axis unit conversion factors to square metres. |
| Repeated CRS/Transformer construction | **Fixed in source** | LRU-cached CRS and transformer instances in geo and photo-registration modules. |
| Diagnostic-only COLMAP incremental mapping in hot path | **Fixed in source** | Requires explicit `THERMOAI_ENABLE_COLMAP_SFM_DIAGNOSTICS=1`. |
| Unbounded LightGlue GPU cache | **Fixed in source** | Evicted on registrar close, with best-effort CPU transfer and CUDA cache release. |
| Training request holds HTTP connection for full run | **Fixed in source** | HTTP 202 + persistent job ID and browser polling. |
| Full result parsing on every job poll | **Fixed in source** | Lightweight SQLite status endpoint; full result fetched at terminal state. |
| Retained worker can die after API restart without supervisor | **Fixed in source** | Background liveness reaper checks saved process identity. |
| Parent `detection_jobs` cache leak | **Fixed in source** | Removed stale in-memory cache; SQLite is authoritative. |
| Synchronous reviewed-image ZIP rebuild HTTP handler | **Fixed in source** | Background task, task ID and lightweight status polling. |
| Tile I/O/preprocessing starves inference | **Fixed in source** | Single producer and one-batch bounded queue. |
| Full-asset startup display-range read | **Fixed in source** | Bounded 4×4 spatial sampling. |
| Unnecessary full image load / RGBA conversion | **Fixed in source** | Window-based read, direct RGB and alpha-only validity for transparent sources. |
| Raw prefetch cancellation waits during executor shutdown | **Fixed in source** | Explicit non-waiting shutdown on cancellation; adaptive batch size applied before next scheduling. |
| Non-memory retry loop ignores cancellation/fatal provider failure | **Fixed in source** | Cancellation checks and abort thresholds. |
| Scan & Prepare mutates source dataset | **Fixed in source** | Source images, labels and train/val lists are not modified by training scan. |
| Silent production-path exception handling | **Partially resolved in source** | Key raster, progress, worker, settings, export and cleanup paths now log. Remaining parse/invalid-input skip branches are deliberate and are not all converted to warnings. |
| Full FastAPI bootstrap in each inference child worker | **Open** | Requires a separate headless-runtime refactor because the current execution path is closure-bound inside `create_app`. |
| Dynamic 41-class / 3-channel multimodal contract | **Deferred intentionally** | Current trained YOLO26-OBB contract remains 41 classes and RGB input; multi-modal support is not silently approximated. |
| Ultralytics exact pinned version check | **Retained intentionally** | Current training/export baseline is pinned to `8.4.231`; compatibility relaxation requires a separate dependency/model qualification. |

## Source validation boundary

- Python application modules parsed with `compile(..., "exec")`.
- Embedded browser JavaScript checked with `node --check`.
- No test suite was executed and no test file was edited.
- The existing `tests/` directory is byte-for-byte unchanged from `.28`.
- Testing Data was not opened, scanned, modified or tested.
- No runtime inference, CUDA/DirectML hardware parity, Windows installation or site-accuracy acceptance is claimed.

## Next sequence

1. Complete the separate **Regression Analysis Report** remediation pass.
2. Only after that audit is packaged, return to photogrammetry calibration/projection (#15).
