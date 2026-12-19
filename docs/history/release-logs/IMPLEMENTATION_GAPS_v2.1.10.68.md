# Implementation gaps — v2.1.10.68

## Closed or improved in this release

- **Training worker early-failure cleanup:** injected handler availability and persisted `TrainRequest` validation now occur inside the guarded worker execution boundary.
- **Durable error state:** missing executor and invalid persisted request are recorded as `failed` / `worker_exception`.
- **Owned artifact cleanup:** the worker's application-home-confined cleanup runs for these early failures as well as executor failures.

## Still pending or partially validated

- **RTX 4090 performance acceptance:** source-level hot-path corrections are present, but a measured target-GPU benchmark remains mandatory. This environment cannot certify speedup.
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

No test-suite files were modified. This increment used the existing worker-service/control regression selection and two focused manual worker failure-path checks. The broad suite was not run.
