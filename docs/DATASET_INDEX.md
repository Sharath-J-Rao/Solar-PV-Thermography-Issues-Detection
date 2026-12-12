# Incremental dataset index

The dataset index is a metadata cache for locating and reviewing files. It does not copy files, raster pixels, or labels. It is separate from Make Dataset: recursive dataset construction remains available, while this index records file metadata and raster headers for repeated directory inspection.

## API

- `POST /api/v1/dataset-index/scan` with `{"root":"D:/SolarPV/Training Data/Datasets"}` starts a recursive scan and returns a scan ID and counts.
- `GET /api/v1/dataset-index/status?root=...` returns the latest scan state; the ID can be polled at `/api/v1/dataset-index/scans/{scan_id}`.
- `GET /api/v1/dataset-index/files?root=...&offset=0&limit=100` returns indexed files. `limit` is at most 200; `include_missing=true` includes paths absent from the latest complete scan.

The scan cap is 50,000 filesystem entries per request. A scan above the cap fails without publishing a partial index. Permission or metadata errors produce a `partial` scan; files not visited by a partial scan are not incorrectly marked missing. Changed raster files are opened for header metadata only; pixel data is never read.

## Path restrictions

The root must be an explicit absolute directory. Desktop mode rejects symbolic links and Windows reparse points in the root path and does not follow linked entries during traversal. Hosted mode additionally requires the resolved root to stay inside `SOLARPV_DATA_ROOT` and retains normal bearer-token and host checks.
