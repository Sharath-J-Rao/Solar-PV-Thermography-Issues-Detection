# Implementation gaps — v2.1.10.67

## Closed or improved in this release

- **Cross-conversation approval reuse:** persistent approval records are bound to the UUID of the Co-Pilot conversation that proposed them; execute and decline require that same ID.
- **Mismatched approval safety:** a request from another conversation cannot consume/decline the valid token.
- **Legacy approval migration:** pre-binding tokens are invalidated instead of being implicitly assigned to a new conversation.
- The UI captures the source conversation ID with each action card and submits it during approval/decline.

## Still pending or partially validated

- **RTX 4090 performance acceptance:** source-level hot-path corrections are present, but a measured target-GPU benchmark remains mandatory.
- **Training process lifecycle:** target-GPU pause/resume/cancel/crash/shutdown, parent API restart, worker reattachment, worker log rotation and Windows process-group behavior remain to validate.
- **Worker/API separation:** inference runtime still constructs API composition for execution handlers; training executor remains injected from API composition. Extract domain handlers and lifecycle supervision without importing route composition into children.
- **Co-Pilot identity and authorization:** conversation binding is only a per-thread guard, not authentication. User/session identity, secure session tokens/cookies, CSRF protections, multi-user hosted authorization, tenant isolation, RBAC and multi-host token exchange remain pending.
- **Co-Pilot detection mutations:** live-provider behavior, UI confirmation acceptance, detection event history verification and full end-to-end detection review remain unverified.
- **MCP protocol:** official SDK initialize/capabilities/tools/call, elicitation, host disconnect/reconnect and supported desktop-client interoperability remain unverified.
- **MCP production security:** Windows ACL/reparse-point behavior, remote HTTPS deployment, credential rotation, host identity and operational audit retention require target-environment validation.
- **API modularization and independent worker services:** separate lifecycle composition, health checks, crash recovery and restart-safe cancellation remain incomplete.
- **Hosted uploads:** multi-process contention, Windows path boundaries, object storage and multi-node semantics remain open.
- **Filesystem/path jail:** broader Windows reparse-point and multi-tenant boundary audit remains partial beyond worker-specific protections.
- **Raster concurrency/multiband, geospatial edge/tile correctness, directory-index scale, Geo-NMS/camera-pose, multi-view consensus, hard-negative retraining, thermal normalization, representative accuracy, review/map/report completion:** remain partial pending scale and real-dataset acceptance.
- **Production operations:** durable broker, distributed job/result persistence, cloud object storage, OIDC/RBAC/multi-tenancy, tracing, alerting, disaster recovery and rollback remain incomplete.
- Windows installation/restart, CUDA/GPU, large-site and real-dataset accuracy acceptance remain target-environment work.

## Test-suite restriction

No test-suite files were modified. This increment used existing Co-Pilot/chat regression tests, manual approval-binding and migration checks, and Python compilation.
