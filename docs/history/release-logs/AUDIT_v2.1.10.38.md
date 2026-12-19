# Engineering audit — v2.1.10.38

## Addressed in this increment

1. Detection keyset pagination now supports optional source asset path, model index and review-status filters. Total counts are computed against the same predicates as the page query.
2. Page records include asset ID/path and detection source metadata for clients that need to scope review by input asset.
3. Added an inference-job summary route that returns asset metadata/counts without detection polygon arrays or raw-frame evidence collections.
4. Added database-side class/status/asset summary counts so a review client can construct accurate filters and counters without downloading detection geometry.
5. Added regression tests for filtering, summary contents and grouped counts.

## Still open / limitations

- Detect & Review UI has not yet switched to the new summary/page/facet endpoints. It still reads the legacy full result and locally paginates; complete UI migration is the next task.
- Persistent `jobs.result_json` still contains the full inference asset detections and raw-frame evidence. The new summary route omits those from its HTTP response but currently parses the stored JSON first. True storage compaction is not complete because raw-image pixel polygons are required for reviewed ZIP regeneration and must be moved to a durable evidence representation before compaction.
- Native-resolution XYZ orthomosaic viewer with editable vector OBB overlays remains open.
- Inference service execution is still nested under `create_app`; full service extraction remains open.
- Windows process acceptance, CUDA/DirectML provider parity, and real-site performance/accuracy remain unverified.
- Pose-weighted geo-NMS and multi-view consensus remain gated on reliable frame-pose/provenance metadata.
- Hard-negative mining, shared thermal normalization, modular API/UI/store decomposition and Ruff/mypy CI gates remain open.

TensorRT, calibrated PIX4D/Metashape ray/DSM projection, RGB/reflectance/DSM model architecture and external platform connector remain deferred. TensorRT remains optional. MCP Co-Pilot and AI-controlled training are now tracked as separate roadmap priorities, but are not implemented.
