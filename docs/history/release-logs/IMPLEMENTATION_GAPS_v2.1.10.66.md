# Implementation gaps — v2.1.10.66

## Closed or improved in this release

- **Worker cleanup containment:** every worker artifact is checked to remain beneath the application home before cleanup.
- **Special-file safety:** only regular non-linked files are removed; reparse points, symlinks, directories, FIFOs and other special files are retained.
- **Cleanup exception isolation:** one cleanup failure no longer skips later cleanup or masks the worker execution/terminal outcome.
- v2.1.10.65 worker-context validation and earlier MCP, approval, hosted upload and training-throughput changes are retained.

## Still pending or partially validated

- **RTX 4090 performance acceptance:** source-level hot-path corrections are present, but a measured target-GPU benchmark remains mandatory.
- **Training process lifecycle:** target-GPU pause/resume/cancel/crash/shutdown, parent API restart, worker reattachment, worker log rotation and Windows process-group behavior remain to validate.
- **Worker/API separation:** inference runtime still constructs API composition for execution handlers; training executor remains injected from API composition. Extract domain handlers and lifecycle supervision without importing route composition into children.
- **Co-Pilot detection mutations:** live-provider behavior, user identity/session binding, UI confirmation flows and full end-to-end detection acceptance remain unverified.
- **Approval authorization:** local shared-directory ledger is not distributed authorization; multi-tenant identity, RBAC, multi-host token exchange and remote key management remain pending.
- **MCP protocol:** official SDK initialize/capabilities/tools/call, elicitation, host disconnect/reconnect and supported desktop-client interoperability remain unverified.
- **MCP production security:** Windows ACL/reparse-point behavior, remote HTTPS deployment, credential rotation, host identity and operational audit retention require target-environment validation.
- **API modularization and independent worker services:** separate lifecycle composition, health checks, crash recovery and restart-safe cancellation remain incomplete.
- **Hosted uploads:** multi-process contention, Windows path boundaries, object storage and multi-node semantics remain open.
- **Filesystem/path jail:** broader Windows reparse-point and multi-tenant boundary audit remains partial beyond worker-specific protections.
- **Raster concurrency/multiband, geospatial edge/tile correctness, directory-index scale, Geo-NMS/camera-pose, multi-view consensus, hard-negative retraining, thermal normalization, representative accuracy, review/map/report completion:** remain partial pending scale and real-dataset acceptance.
- **Production operations:** durable broker, distributed job/result persistence, cloud object storage, OIDC/RBAC/multi-tenancy, tracing, alerting, disaster recovery and rollback remain incomplete.
- Windows installation/restart, CUDA/GPU, large-site and real-dataset accuracy acceptance remain target-environment work.

## Test-suite restriction

No test-suite files were modified. This increment used only existing worker/service/control regression tests, manual cleanup-boundary checks and Python compilation.
