# Implementation gaps — v2.1.10.62

## Closed or improved in this release

- **Hosted upload resume visibility:** Added paginated chunk-status recovery for interrupted chunked GeoTIFF uploads.
- **Persisted manifest validation:** Session metadata used by upload endpoints is validated before using the filename, declared size, chunk geometry, checksum, or conversion flag.
- **Chunk file reporting:** Only regular non-linked chunk files with the exact expected length are counted as received; malformed entries are reported separately.
- **Existing quota protections retained:** Active-session and staging-byte limits, cross-process reservation lock, disk headroom check, and TTL cleanup remain in place.

## Still pending or partially validated

- **RTX 4090 performance acceptance:** Source-level bottlenecks have been corrected, but a real benchmark on target hardware remains mandatory.
- Upload integrity at final assembly is protected by whole-file SHA-256; status scans do not rehash all chunk contents. Object storage and multi-node distributed upload coordination remain pending.
- Upload interruption/concurrency, Windows reparse-point behavior, and large (multi-GB) staging acceptance need target-deployment tests.
- Autonomous application source-code editing remains intentionally unsupported; changes use a reviewed development workflow.
- Detection add/reclassify/exclude and other state-changing Co-Pilot actions need broader live-provider, UI-approval, audit, and end-to-end tests.
- MCP initialize/capabilities/tools/call and permission-aware host workflows need testing with installed SDKs and supported real clients.
- Full API modularization and independent API/inference/training lifecycles remain incomplete; health checks, crash recovery, deadlines, and restart-safe cancellation remain.
- Production queue/broker, distributed job/result persistence, cloud object storage, OIDC/RBAC/multi-tenant isolation, and hosted monitoring remain incomplete.
- Raster concurrency/multiband qualification, geospatial edge/tile acceptance, directory-index scale testing, Geo-NMS/camera-pose validation, multi-view consensus, hard-negative retraining evaluation, thermal/radiometric normalization, representative accuracy benchmarks, and review/map/report completion remain partial.
- Windows installation/restart, external MCP host, CUDA/GPU, large-site, and real-dataset accuracy acceptance remain target-environment work.

## Test-suite restriction

No test-suite files were modified. Only three existing upload regression cases, one manual TestClient resume exercise, and a Python syntax check were used for this increment; the broad test suite was not run.
