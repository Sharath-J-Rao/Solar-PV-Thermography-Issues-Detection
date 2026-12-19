# SolarPV implementation roadmap — v2.1.10.61

Audit date: 13 December 2026. Current source baseline: v2.1.10.61 cumulative working tree.

Statuses are source/test observations, not a production certification.

| Priority | Area | Status in v2.1.10.61 | Remaining work |
|---|---|---|---|
| P1 | Persistent packages and MCP installation | Implemented in source | Execute Windows installers on target PC; validate persistence after restart and MCP host restart. |
| P1 | Live training Metrics | Improved; host sync throttled | CUDA tensor-to-CPU snapshots are now throttled to 1.5 seconds plus epoch end; validate UI freshness and speed on target GPU. |
| P1 | Training pause/resume | Implemented cooperatively | Validate on supported GPU/hardware under pause, resume, cancel, crash, and shutdown cases. |
| P1 | CUDA input pipeline | Auto-workers implemented | AutoWorkers selects a conservative worker count for CUDA; compare utilization and epoch throughput on target RTX 4090. |
| P1 | Co-Pilot UI context inheritance | Implemented | Live provider/tool approval tests remain. |
| P1 | Co-Pilot attachment retention | Implemented | Exercise interrupted uploads, concurrent cleanup, and recovery on target deployment. |
| P1 | Co-Pilot conversation continuity | Implemented with bounded retention | Not unlimited semantic memory; multi-user identity/tenant isolation is not implemented. |
| P1 | Detection add/reclassify/exclude | API/tool wiring present | Full UI approval, provider, audit, and end-to-end integration validation remains. |
| P1 | MCP tools and permission flow | Partial | SDK protocol tests skipped in this environment; validate initialize/capabilities/tools/call and host elicitation using supported clients. |
| P1 | Source-code editing by AI | Not implemented | Keep as a separately reviewed development workflow; do not allow direct autonomous application edits. |
| P1 | API modularization | Partial | Schemas/settings routes are extracted; large orchestration surface and dependency composition remain. |
| P1 | Independent worker services | Partial | Worker host seam exists; entry paths still initialize through API composition. Health, crash recovery, deadlines, and restart-safe cancellation remain. |
| P2 | Raster pools/multiband/concurrency | Partial | Complete process/thread safety, memory, pooling, multiband, and large-raster audit. |
| P2 | Hosted upload reliability | Partial | Chunk validation and stale-session cleanup exist; resumable transfer semantics, interrupted recovery, quotas, and concurrency acceptance remain. |
| P2 | Geospatial outer-edge/tile correctness | Partial | Unit fixes exist; rotated/aligned reference-raster and known-site dataset acceptance remain. |
| P2 | Filesystem/path jail | Partial | Root/symlink guards exist; complete Windows reparse-point, hosted boundary, and multi-tenant isolation audit remains. |
| P2 | Directory indexing/dataset management | Partial | Incremental scan metadata exists; scale, change tracking, cancellation, and operator workflow coverage remain. |
| P2 | Geo-NMS/camera pose | Partial | Pose-gated suppression exists; broad overlapping footprint and camera-pose evaluation remains. |
| P2 | Multi-view consensus | Partial | Distinct-frame consensus exists; representative precision/recall evaluation remains. |
| P2 | Hard-negative mining | Partial | Reviewer-approved negative export exists; controlled retraining and leakage-safe measured improvement remain. |
| P2 | Thermal normalization | Partial | Shared contrast profile exists; sensor/radiometric normalization across conditions remains. |
| P2 | Accuracy/GSD benchmarks | Partial | GSD warnings/tracking exist; benchmark dataset, metrics, and acceptance criteria remain. |
| P2 | Detection review/map/reporting | Partial | Core review UI/API and map overlays exist; synchronized filters, full exports, history comparison, and downloadable reports remain. |
| P2 | Database-backed job/result durability | Partial | SQLite persistence and schema migrations exist; distributed multi-service dispatch and restart-safe active job recovery remain. |
| P3 | Queue/broker and multi-service deployment | Pending | Durable production broker, independent service topology, and operational deployment. |
| P3 | Cloud object storage | Pending | S3/GCS storage, multipart upload, retention and recovery. |
| P3 | OIDC/RBAC/multi-tenancy | Pending | User identity, roles, tenant data boundaries, and audited authorization. |
| P3 | Hosted monitoring/operations | Partial | Basic health/logging/backup exist; tracing, alerting, DR, rollback, and deployment matrix remain. |
| P1 acceptance | Windows/Linux/CUDA/GPU/large-site | Not certified | Run clean-install, restart, supported hardware, live MCP host, representative-site accuracy and performance acceptance. |

## Release validation notes

- Focused existing training/settings/worker regression tests and Python syntax checks are the only test scope for v2.1.10.61.
- The test suites were not changed; no broad suite was run.
- No production claims are made for the target RTX 4090, Windows DataLoader spawn, target installers, MCP external-host handshake, or large-site performance.
