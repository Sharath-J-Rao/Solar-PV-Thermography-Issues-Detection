# SolarPV v2.1.10.38 release notes

## Added

- Extended the keyset detection page API with server-side filters for asset path, model index and review status, while preserving the existing pagination cursor contract.
- Added database-side detection summary/facet counts for a run or selected asset: total, active, excluded, review-status, class and asset counts.
- Added a compact inference-job summary endpoint (`GET /api/v1/detect/{job_id}/summary`) that retains result/asset metadata and counts while omitting detection polygons and raw-frame evidence arrays from the response.
- Enriched paginated detection records with asset identity and source metadata to support page-based review clients.
- Added regression tests for filtered pagination, summary facets and the compact job-summary response.

## Compatibility and limitations

- The existing full job endpoint and non-paginated detections API remain available for older clients. The browser Detect & Review UI has not yet been migrated to consume the new summary/page endpoints.
- The summary endpoint currently parses the existing persisted `result_json` before removing large detection/evidence arrays from the HTTP response. True database-side job-result compaction remains open and must preserve raw-image pixel evidence required for reviewed ZIP regeneration.
- No training labels, supervision masks or module-technology assignment rules were changed. Thin-film PID class-ID remapping remains on hold and must apply only to inference if later authorized.
- TensorRT remains optional/deferred; CUDA ONNX Runtime remains a separate optional profile.

## Validation

Focused regression suite: **75 passed, 26 warnings**. Python compileall passed. Warnings are FastAPI `on_event` lifecycle deprecation notices. Full pytest suite remains scheduled for `.40` under the requested five-minor cadence. Windows/GPU and real-site acceptance remain outstanding.
