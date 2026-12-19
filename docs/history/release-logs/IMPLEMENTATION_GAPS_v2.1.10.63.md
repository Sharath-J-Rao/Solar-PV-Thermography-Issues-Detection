# Implementation gaps — v2.1.10.63

## Closed or improved in this release

- **Co-Pilot approval token process durability:** Pending action tokens are now backed by an application-local SQLite ledger, surviving API restarts and process routing changes when workers share the same app directory.
- **At-most-once approval execution:** Token consumption is transactional; tokens are stored as SHA-256 digests and can be consumed once only.
- **Attachment retention linkage:** Pending action attachment IDs are now visible to retention cleanup across API processes until consumed, declined, or expired.
- **Bounded lifetime and capacity:** The default approval lifetime is 10 minutes and the pending-action table is capped at 100 live entries.

## Still pending or partially validated

- **RTX 4090 performance acceptance:** Source-level hot-path corrections are present, but a measured target-GPU benchmark remains mandatory.
- **Co-Pilot detection mutations:** Reclassify/exclude/add tool wiring and event history exist; live-provider behavior, user identity/session binding, UI confirmation flows, and full end-to-end detection acceptance remain unverified.
- The approval ledger is a shared-filesystem coordination aid, not distributed authorization. Multi-tenant identity, RBAC, multi-host token exchange and remote key management remain pending.
- MCP initialize/capabilities/tools/call and permission-aware host workflows need testing with installed SDKs and supported clients.
- Full API modularization and independent API/inference/training lifecycles remain incomplete; health checks, crash recovery, deadlines, and restart-safe cancellation remain.
- Production queue/broker, distributed job/result persistence, cloud object storage, OIDC/RBAC/multi-tenant isolation, and hosted monitoring remain incomplete.
- Upload multi-process contention, Windows reparse-point behavior, and large-transfer acceptance remain open after status/resume visibility was added in v2.1.10.62.
- Raster concurrency/multiband qualification, geospatial edge/tile acceptance, directory-index scale testing, Geo-NMS/camera-pose validation, multi-view consensus, hard-negative retraining evaluation, thermal/radiometric normalization, representative accuracy benchmarks, and review/map/report completion remain partial.
- Windows installation/restart, external MCP host, CUDA/GPU, large-site, and real-dataset accuracy acceptance remain target-environment work.

## Test-suite restriction

No test-suite files were modified. This increment used focused existing Co-Pilot/chat regression tests, a manual persistent-ledger test, a manual app-restart approval test, and Python syntax checks; the broad suite was not run.
