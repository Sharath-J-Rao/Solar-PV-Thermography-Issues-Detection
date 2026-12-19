# Engineering audit — v2.1.10.31

## First PDF — Full Webapp & Inference Production Audit

| Finding | .31 source status |
|---|---|
| Overlap deduplication crash and silent cross-frame dedup fallback | Source corrected in `.29`; three-overlap regression case added in `.31` |
| Image ZIP `run_id` and virtual-merge cache cleanup | Corrected in `.29` |
| ONNX per-vertex clamp / PyTorch RGBA + rect parity | Corrected in `.29` |
| Partial tile failure status and counts | Corrected in `.29` |
| Non-metre projected CRS area calculations and CRS transformer caches | Corrected in `.29` |
| ONNX dynamic batch bound | Present in source; fixed end-to-end `max_det` now reconciled with output shape in `.31` |
| STRtree/cached polygon dedup and intersection/union IoU | Present in source |
| Bounded tile prefetch / raw batch cancellation | Present in source |
| ONNX input/output metadata caching and vectorized end-to-end decode | Present in source |
| Diagnostic COLMAP SfM gated behind explicit environment flag | Present in source |
| LightGlue cache cleanup | Present and invoked at registration-job cleanup |
| Async training start / lightweight status polling / worker reaper / async reviewed ZIP | Present in `.29` source |
| Source dataset scan mutation | Removed in `.29` source |
| NoData tile skipping | Added in `.31` with separate skipped tile count; all-NoData assets are not labeled clean |
| Full FastAPI app bootstrap in inference worker | **Still open** — headless runtime extraction not completed |
| Dynamic 41-class and 3-channel multimodal contract | Class-count logic is map-driven; current OBB adapter remains deliberately 3-channel. True multimodal inputs are **future work** |
| Silent exception blocks | Critical inference/registration/export paths now log; intentional best-effort cleanup/optional metadata fallbacks remain. A complete elimination of all benign pass/continue handlers is not claimed |

## Regression PDF — source/test maintenance

- The four listed test references/assertions were updated in `.31`.
- A three-overlapping-tile regression case was added.
- The `.30` source fixes for clipped Option 2 polygon persistence, review dirty-state, explicit reviewed ZIP refresh, module CSV columns and OneDrive-specific reparse-tag handling are retained.

## Acceptance boundary

No pytest/unittest tests were executed. The test modules were edited but not run. Testing Data was not accessed. No live inference, training, GPU, Windows/OneDrive, photogrammetry or real-site acceptance was performed.
