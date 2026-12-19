# SolarPV implementation roadmap — v2.1.10.62

Audit date: 13 December 2026. Source baseline: v2.1.10.62. Status reflects source changes and focused checks, not production certification.

| Priority | Area | Status in v2.1.10.62 | Remaining work |
|---|---|---|---|
| P1 | Training telemetry and CUDA input defaults | Implemented at source level | RTX 4090 measured acceptance remains mandatory. |
| P1 | Training pause/resume | Cooperative implementation present | Validate on supported GPU under pause/resume/cancel/crash/shutdown. |
| P1 | Co-Pilot UI context, attachments, history | Core implementation present | Live provider/tool approval, interrupted upload, cleanup and recovery tests. |
| P1 | Detection add/reclassify/exclude | API/tool wiring present | Full UI approval, audit and integration validation. |
| P1 | MCP tools and permissions | Partial | External client handshake and permission-aware elicitation. |
| P1 | API modularization and worker services | Partial | Separate lifecycle composition, health checks, crash recovery and restart-safe cancellation. |
| P2 | Hosted GeoTIFF uploads | Quotas, staging safeguards and paginated resume status implemented | Multi-process contention tests, full interrupted-transfer recovery, object storage and multi-node semantics. |
| P2 | Filesystem/path jail | Partial | Windows reparse-point and multi-tenant boundary audit. |
| P2 | Raster concurrency/multiband | Partial | Process/thread safety, memory and large-raster acceptance. |
| P2 | Geospatial edge/tile correctness | Partial | Rotated/aligned reference raster and known-site acceptance. |
| P2 | Directory indexing, Geo-NMS, multi-view, hard negatives | Partial | Scale tests and representative precision/recall evaluation. |
| P2 | Thermal normalization, GSD and accuracy | Partial | Dataset, metrics, sensor normalization and acceptance thresholds. |
| P2 | Detection review/map/reporting | Partial | Synchronized filters, history comparison and downloadable reports. |
| P3 | Durable broker, object storage, OIDC/RBAC/multi-tenancy | Pending | Production service topology and audited tenancy. |
| P3 | Hosted monitoring/operations | Partial | Tracing, alerting, disaster recovery and rollback. |
| P1 acceptance | Windows/Linux/CUDA/GPU/large-site | Not certified | Run target-machine install/restart, RTX 4090 benchmark, live MCP and representative-site accuracy acceptance. |

## Test policy followed

No test files were changed. Only focused existing upload regression cases, a manual resume flow and Python syntax checks were run.
