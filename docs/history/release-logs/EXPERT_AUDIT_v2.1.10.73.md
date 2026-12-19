# Multidiscipline source audit — v2.1.10.73

## Scope and method

This is an AI-assisted multidisciplinary review, not a human engineering team review or certification. Separate review lenses were applied for large-raster/geospatial ingestion, backend/concurrency, filesystem security, resource management, QA/reliability, Windows deployment and architecture. The current upload lifecycle was traced from request admission through chunk staging, resume status, assembly, raster open/validation, COG conversion and final publication. Static compilation and focused workflow tests were used to validate the changes.

A literal human sign-off on every line of the roughly 27k-line Python codebase has not occurred. No external reviewers were engaged. The findings below are reproducible code-path findings, not claims that all possible defects have been eliminated.

## Finding 1 — high: insufficient disk reservation before large-file assembly

The previous admission check required one declared upload size plus a small safety margin. During completion, the staged chunks remain present while a full assembled GeoTIFF is written. This allowed a request to pass admission and later fail for lack of disk space.

**Resolution:** admission now reserves staged bytes plus assembly capacity for the sum of existing active reservations and the new request, plus a safety margin. Completion repeats a free-space check immediately before assembly. A 507 response leaves the chunk session intact and resumable.

## Finding 2 — high: optional COG conversion could run out of disk after assembly

COG conversion writes a temporary converted raster while the staged chunks and assembled source are still retained. Compressed input size is not a reliable estimate of converted output size, especially for highly compressed sources.

**Resolution:** the service estimates output capacity from raster width, height and per-band dtype sizes, applies a 1.5× allowance for overview and structural overhead, and checks free space before publishing the assembled source and starting conversion. If space is insufficient, the temporary assembly is removed and staged chunks remain available for retry.

## Finding 3 — medium: chunk payloads were buffered in memory per request

The previous async handler accumulated each complete chunk in a `bytearray` (up to 16 MiB per request) before writing it. Multiple simultaneous requests could multiply resident memory and increase garbage-collection pressure.

**Resolution:** request bodies now stream into OS-managed disk-backed temporary files. SHA-256 is updated incrementally. Writes are dispatched through Starlette's worker pool, and active streams are bounded per API process by `SOLARPV_UPLOAD_MAX_CONCURRENT_CHUNKS` (default 4, range 1–16). The default temporary directory is used rather than opening a path inside a mutable upload session before its cross-process lock is acquired.

## Finding 4 — medium: interrupted deterministic chunk temporary could block retry

The previous fixed `.part.tmp` path could remain after a process interruption and cause a later exclusive create to fail.

**Resolution:** a unique temporary file is created for each publication attempt, fsynced, and atomically renamed into the canonical chunk filename. Cleanup of the per-request spool is automatic when the request exits.

## Test coverage added

`tests/test_chunked_upload_resource_safety.py` covers admission arithmetic, COG output estimation, assembly headroom, incremental stream hashing and size rejection, retry after an old deterministic temporary, completion-time free-space failure with session retention, COG-space failure with session retention, and concurrency-limit bounds. Existing test suites were not edited.

## Remaining risks / acceptance needed

- Test coverage used small GeoTIFF fixtures and controlled free-space reports, not a 100 GiB production upload.
- Actual COG output size depends on raster contents, GDAL version, compression, masks and overview generation. The free-space estimate is conservative but cannot guarantee success on every volume/driver.
- The concurrency bound is per API process. Multi-node/object-store quotas and locks still require storage-native coordination.
- Windows reparse-point, file-share and deletion behavior requires target Windows acceptance.
- RTX 4090 throughput, labelled site precision/recall, official MCP host interoperability and production disaster recovery remain unverified.
