# Implementation log — v2.1.10.62

## Hosted resumable GeoTIFF uploads

### Gap addressed

A client that lost its connection after sending some chunks had no supported way to discover which chunks reached persistent staging. It had to retry all chunks or rely on trial-and-error duplicate PUTs. Persisted session manifests were also only minimally checked before their values drove chunk path construction and processing.

### Implemented

- Added a paginated status endpoint at `GET /api/v1/uploads/chunked/{upload_id}/status`.
- The endpoint scans the session's chunk entries without following links/reparse points and counts only regular files whose lengths exactly match the manifest's expected chunk size.
- The response includes global received/invalid counts, bytes received, progress percentage, and page-local received/missing/invalid indexes with `next_offset`.
- The endpoint bounds status pages to 5,000 indexes.
- `get_manifest` now validates filename, file size, chunk size, chunk count, SHA-256 declaration, and COG option before these persisted fields are trusted.
- Hosted documentation now explains how clients retain `upload_id`, query status after reconnect, and continue uploading missing chunks.

### Validation

- `python -m py_compile thermoai/routes/chunked_uploads.py`: passed.
- `PYTHONPATH=. python -m pytest -q tests/test_audit_pdf_followup.py -k 'chunked_geotiff_upload'`: 3 passed.
- Manual TestClient resume exercise: 3 chunks; paginated status correctly identified first received chunk and missing remainder; after sending remaining chunks, progress reported 100%.
- No files under `tests/` were changed.
