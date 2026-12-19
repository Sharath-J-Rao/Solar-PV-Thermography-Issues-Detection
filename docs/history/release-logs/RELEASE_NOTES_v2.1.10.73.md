# SolarPV v2.1.10.73

## Major increment: hosted large-GeoTIFF intake resource safety

This release hardens the chunked upload workflow for large thermography orthomosaics. It addresses a disk-capacity under-reservation that could accept an upload but fail during assembly, avoids buffering each complete chunk in RAM, and places a bound on concurrent in-flight chunk streams per API process.

### Implemented

- Upload admission now accounts for declared staging reservations plus concurrent assembly capacity and a safety margin. COG-enabled requests include an additional initial reserve.
- Completion rechecks free space immediately before assembling a staged upload. The session is retained and resumable if capacity is insufficient.
- COG conversion estimates its output from raster dimensions and per-band dtype sizes, including overview overhead, and rechecks free space before conversion. An insufficient-space response retains the source chunks for retry.
- Incoming request bodies are streamed into secure OS-managed disk-backed temporary files and hashed incrementally; they are no longer accumulated into a full-size Python `bytearray`.
- Active chunk streams are bounded per API process with `SOLARPV_UPLOAD_MAX_CONCURRENT_CHUNKS` (1–16, default 4) and a bounded wait before a retryable 429 response.
- Chunk publication uses unique temporary names and atomic replacement, so abandoned temporary files from older interrupted attempts do not block retries.
- Existing checksum verification, session locks, manifest validation, idempotent duplicate-chunk behavior and cross-process local-filesystem coordination are preserved.
- Deployment preflight now verifies the direct training worker runtime, worker service and chunked-upload route files, and checks the MCP installer version marker.

### Validation

- Focused upload, hosted-mode, backup/security and storage regression selection: **29 passed**.
- New regression coverage includes staged-plus-assembly admission, COG expansion estimates, incremental disk-spool hashing, oversized/short bodies, interrupted-temp retry, completion-time free-space checks and resumability after a 507 response.
- Python compilation and ZIP integrity checks are performed for the release artifact.

### Acceptance still required

No production-scale 100 GiB orthomosaic, target Windows host, multi-node object store, RTX 4090 or labelled real-site dataset is available in this runtime. The new disk-space estimates are conservative admission checks, not a substitute for observing actual volume usage under the customer's storage driver and COG profile. Multi-node distributed locks remain out of scope.
