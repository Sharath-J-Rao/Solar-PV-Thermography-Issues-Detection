# SolarPV implementation roadmap — v2.1.10.67

Audit date: 13 December 2026. Source baseline: v2.1.10.67. Status reflects source changes and focused checks, not production certification.

| Priority | Area | Status in v2.1.10.67 | Remaining work |
|---|---|---|---|
| P1 | Training telemetry and CUDA input defaults | Implemented at source level | RTX 4090 measured acceptance remains mandatory. |
| P1 | Training worker context and cleanup | Bounded verified context; per-job path binding; app-home-confined regular-file cleanup | Windows reparse-point and full target worker lifecycle acceptance. |
| P1 | Training pause/resume | Cooperative implementation present | Validate on supported GPU under pause/resume/cancel/crash/shutdown. |
| P1 | Co-Pilot approval lifecycle | Persistent, digest-only, bounded, transactional single-use and conversation-bound | Actual user/session identity, secure cookies/tokens, CSRF, tenant isolation, RBAC and hosted auth. |
| P1 | Detection add/reclassify/exclude | Tool/API wiring and detection event history present | Full approved workflow, target data/provider integration, and UI audit verification. |
| P1 | MCP transport and local audit safety | Redirects/proxies restricted, request/response bounds and special-file guards implemented | Official SDK handshake, elicitation and external-client interoperability; Windows/remote-host acceptance. |
| P1 | API modularization and worker services | Partial | Extract execution handlers; separate lifecycle composition, health checks, crash recovery and restart-safe cancellation. |
| P2 | Hosted GeoTIFF uploads | Quotas, staging safeguards and paginated resume status implemented | Multi-process contention tests, Windows boundary tests, object storage and multi-node semantics. |
| P2 | Filesystem/path jail | Partial | Broader Windows reparse-point and multi-tenant boundary audit. |
| P2 | Raster concurrency/multiband | Partial | Process/thread safety, memory and large-raster acceptance. |
| P2 | Geospatial edge/tile correctness | Partial | Rotated/aligned reference raster and known-site acceptance. |
| P2 | Directory indexing, Geo-NMS, multi-view, hard negatives | Partial | Scale tests and representative precision/recall evaluation. |
| P2 | Thermal normalization, GSD and accuracy | Partial | Dataset, metrics, sensor normalization and acceptance thresholds. |
| P2 | Detection review/map/reporting | Partial | Synchronized filters, history comparison and downloadable reports. |
| P3 | Durable broker, object storage, OIDC/RBAC/multi-tenancy | Pending | Production service topology and audited tenancy. |
| P3 | Hosted monitoring/operations | Partial | Tracing, alerting, disaster recovery and rollback. |
| P1 acceptance | Windows/Linux/CUDA/GPU/large-site | Not certified | Run target-machine install/restart, RTX 4090 benchmark, live MCP and representative-site accuracy acceptance. |

## Test policy followed

No test files were changed. Only existing Co-Pilot/chat regression tests, manual ledger binding/migration checks, and Python compilation were run.
