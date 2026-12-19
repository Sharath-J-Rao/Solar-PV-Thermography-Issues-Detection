# Implementation gaps — v2.1.10.65

## Closed or improved in this release

- **Training worker context trust boundary:** context is opened as a verified regular non-linked file with a 1 MiB cap.
- **Cleanup path redirection:** context, cancellation and pause paths are bound to the exact application-home/job-specific training-worker filenames before execution; modified JSON cannot redirect cleanup to unrelated files.
- **Path component protection:** linked/reparse components under the application home are rejected for the worker context location.
- The child entrypoint preserves the original command-line context path until it has been inspected rather than resolving it first.

## Still pending or partially validated

- **RTX 4090 performance acceptance:** source-level hot-path corrections are present, but a measured target-GPU benchmark remains mandatory.
- **Training process lifecycle:** target-GPU pause/resume/cancel/crash/shutdown, parent API restart, worker reattachment, worker log rotation, and Windows process-group behavior remain to validate.
- **Worker/API separation:** inference runtime still constructs API composition for its execution handlers; training executor remains injected from API composition. Extract domain handlers and lifecycle supervision without importing route composition into children.
- **Co-Pilot detection mutations:** live-provider behavior, user identity/session binding, UI confirmation flows and full end-to-end detection acceptance remain unverified.
- **Approval authorization:** local shared-directory ledger is not distributed authorization; multi-tenant identity, RBAC, multi-host token exchange and remote key management remain pending.
- **MCP protocol:** official SDK initialize/capabilities/tools/call, elicitation, host disconnect/reconnect and supported desktop-client interoperability remain unverified.
- **MCP production security:** Windows ACL/reparse-point behavior, remote HTTPS deployment, credential rotation, host identity and operational audit retention require target-environment validation.
- **API modularization and independent worker services:** separate lifecycle composition, health checks, crash recovery and restart-safe cancellation remain incomplete.
- **Hosted uploads:** multi-process contention, Windows path boundaries, object storage and multi-node semantics remain open.
- **Filesystem/path jail:** Windows reparse-point and multi-tenant boundary audit remains partial beyond the context-specific protection in this release.
- **Raster concurrency/multiband, geospatial edge/tile correctness, directory-index scale, Geo-NMS/camera-pose, multi-view consensus, hard-negative retraining, thermal normalization, representative accuracy, review/map/report completion:** remain partial pending scale and real-dataset acceptance.
- **Production operations:** durable broker, distributed job/result persistence, cloud object storage, OIDC/RBAC/multi-tenancy, tracing, alerting, disaster recovery and rollback remain incomplete.
- Windows installation/restart, CUDA/GPU, large-site and real-dataset accuracy acceptance remain target-environment work.

## Test-suite restriction

No test-suite files were modified. This increment used only existing worker/service/control regression tests, manual context-path checks and Python compilation.
