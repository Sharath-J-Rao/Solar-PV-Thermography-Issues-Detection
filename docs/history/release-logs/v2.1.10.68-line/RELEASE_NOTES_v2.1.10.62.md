# SolarPV v2.1.10.62 — Resumable hosted GeoTIFF status

## Included

- Added `GET /api/v1/uploads/chunked/{upload_id}/status` to inspect persisted chunk state after a client disconnect.
- Added bounded pagination (`offset`, `limit`; maximum 5,000) to keep status responses controlled for large uploads.
- Status distinguishes received, missing, and invalid chunks and reports total persisted bytes and progress. Only regular, non-linked files of the exact expected length count as received.
- Added strict validation of persisted upload manifest fields before paths, chunk counts, or byte sizes are used by endpoints.
- Documented client-side resume behavior and current filesystem-backed quota configuration.

## Validation

- Existing chunked GeoTIFF upload regression cases: 3 passed.
- Manual TestClient resume flow: start, persist first chunk, query paginated status, send remaining chunks, verify 100% progress.
- Python syntax compilation passed.
- No test-suite files were created or modified; no broad suite was run.

## Limitations

- Status reports persisted chunk presence and exact length, not a fresh cryptographic read of every chunk. The final assembled upload SHA-256 remains the authoritative integrity check.
- Filesystem staging is local to a shared filesystem; multi-node object-store semantics, broker-driven uploads, and operational recovery remain future work.
