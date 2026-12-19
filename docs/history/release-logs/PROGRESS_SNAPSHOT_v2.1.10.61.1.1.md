# Progress snapshot — v2.1.10.61.1.1

**Release track:** audit/remediation progress build. This is not the next main implementation release. The main implementation sequence resumes at **v2.1.10.62** as requested.

## Consolidated work included

This snapshot packages the current audited source tree and the cumulative work recorded in implementation milestones v2.1.10.61 through v2.1.10.73. It preserves those historical records rather than rewriting their release history.

### Runtime and training

- Removed high-frequency live-metrics synchronization and disk flushing from the training hot path.
- Added bounded CUDA DataLoader worker auto-selection based on available CPU affinity/quota, with explicit manual override.
- Separated training and inference worker composition from FastAPI application startup.
- Added worker-context/database path confinement, job-owned cancellation/pause files, safe cleanup and terminal failure recording.
- Added adapter-cache lifecycle ownership to the inference worker.
- Added accelerator reservation coordination across training, inference and ONNX export.

### API, Co-Pilot and MCP

- Corrected FastAPI `Request` injection annotations that caused backup restore and streamed routes to fail with HTTP 422.
- Persisted single-use Co-Pilot approvals with token hashing, expiry and conversation binding. This is not full account authentication, CSRF protection, tenant isolation or RBAC.
- Hardened MCP transport against redirects, proxy leakage and unsafe audit-log paths; official host/SDK interoperability remains unverified here.

### Hosted large-raster ingestion

- Added paginated chunk-resume status and strict manifest/chunk validation.
- Added same-host cross-process per-session and quota coordination for shared local filesystems.
- Accounted for staged chunks plus assembly space and rechecked capacity before assembly and optional COG conversion.
- Streamed chunk bodies to secure disk-backed spools with incremental SHA-256, bounded in-flight streams, unique temporary files and atomic publication.

## Validation carried into this snapshot

- The v2.1.10.73 focused selections reported **163 passed** across separate non-overlapping regression groups.
- The v2.1.10.71 audit run reported **106 passed, 2 skipped**; the skipped MCP checks require the optional MCP SDK.
- All 139 Python source files parsed/compiled in the earlier audit pass.
- Current package marker consistency and ZIP CRC integrity are checked during this snapshot build.

These historical results are documented per milestone; they are not represented as one single test command.

## Not yet accepted

1. RTX 4090 steady-state training throughput, AMP parity and real validation precision/recall.
2. Target Windows installer/update/uninstall, spawn, pause/resume/cancel, process-tree and restart-recovery acceptance.
3. Real-site held-out thermal precision/recall and unseen-site generalization.
4. External MCP SDK/host interoperability.
5. 100 GiB upload soak testing on customer storage and multi-node/object-store coordination.
6. Production identity, authorization, tenant isolation, monitoring, alerting and disaster recovery.

## Versioning convention

Audit/progress snapshots use `v2.1.10.61.1.x`. When the project transitions from audit remediation to the next main implementation, the major implementation numbering resumes at `v2.1.10.62`, then `.63`, `.64`, and so on.
