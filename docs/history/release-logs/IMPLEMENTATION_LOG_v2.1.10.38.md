# Implementation log — v2.1.10.38

## 1. Filtered keyset detection pagination

- Extended `SQLiteStore.list_detections_page` with optional `asset_path`, `model_index` and `review_status` predicates.
- Validation rejects unsupported class indexes and review states; values remain bound SQL parameters.
- Count and page queries share the same filter set, and page cursors remain ordered by `(created_at, id)`.
- Serialized rows now include asset identity/path and detection source metadata.
- Existing unpaged and unfiltered endpoints remain backward compatible.

## 2. Compact review bootstrap endpoint

- Added `SQLiteStore.get_job_summary` and `GET /api/v1/detect/{job_id}/summary`.
- The response keeps run/job status, class/result metadata, asset-level counts and export descriptors, but strips per-detection polygons and omits raw-frame evidence collections.
- Existing `GET /api/v1/detect/{job_id}` continues to provide the full legacy payload.

## 3. Database-side detection facets

- Added `SQLiteStore.get_detection_summary` and `GET /api/v1/runs/{run_id}/detections/summary`.
- Returns total/active/excluded totals and grouped counts by review status, class and asset, optionally scoped to an asset path.
- No detection geometry is returned by this endpoint.

## Tests

- Added tests for combined asset/class/review filtering, page counts and asset metadata.
- Added tests proving compact job summaries omit detection polygon arrays and raw evidence arrays.
- Added tests for grouped summary counts and excluded-vs-active semantics.
- Focused validation: 75 passed, 26 warnings.
