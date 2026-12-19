# Implementation gaps — v2.1.10.70

## Closed or improved in this release

- **Inference adapter lifecycle component:** added a thread-safe cache with key-based reuse/replacement, explicit cleanup, failed-load invalidation, and persistent-worker shutdown integration.

## Still pending or partially validated

- **Inference handler extraction:** `thermoai.api` still composes the detection execution closure and adapter factory; move domain execution and composition into independent services.
- **RTX 4090 performance acceptance:** source-level hot-path corrections are present, but a measured target-GPU benchmark remains mandatory.
- **Training process lifecycle:** target-GPU pause/resume/cancel/crash/shutdown, parent API restart, worker reattachment, worker log rotation and Windows process-group behavior remain to validate.
- **Worker/API separation:** training executor and inference execution closures remain injected/composed by API startup; full independent lifecycle composition remains incomplete.
- **Co-Pilot identity and authorization:** conversation binding is only a per-thread guard, not authentication. User/session identity, secure session tokens/cookies, CSRF protections, multi-user hosted authorization, tenant isolation, RBAC and multi-host token exchange remain pending.
- **Co-Pilot detection mutations:** live-provider behavior, UI confirmation acceptance, detection event history verification and full end-to-end detection review remain unverified.
- **MCP protocol:** official SDK initialize/capabilities/tools/call, elicitation, host disconnect/reconnect and supported desktop-client interoperability remain unverified.
- **MCP production security:** Windows ACL/reparse-point behavior, remote HTTPS deployment, credential rotation, host identity and operational audit retention require target-environment validation.
- **Hosted uploads:** multi-process contention, Windows path boundaries, object storage and multi-node semantics remain open.
- **Filesystem/path jail:** broader Windows reparse-point and multi-tenant boundary audit remains partial beyond worker-specific protections.
- **Raster/geospatial/accuracy:** raster concurrency/multiband, edge/tile correctness, directory-index scale, Geo-NMS/camera-pose, multi-view consensus, hard-negative retraining, thermal normalization, representative accuracy, review/map/report completion remain partial pending scale and real-dataset acceptance.
- **Production operations:** durable broker, distributed job/result persistence, cloud object storage, OIDC/RBAC/multi-tenancy, tracing, alerting, disaster recovery and rollback remain incomplete.
- **Target-environment acceptance:** Windows installation/restart, CUDA/GPU, large-site and real-dataset accuracy acceptance remain open.

## Test-suite restriction

No test-suite files were modified. The release used selected existing inference worker, service-boundary, and API modularization regressions plus manual lifecycle checks and Python compilation. The broad suite was not run.
