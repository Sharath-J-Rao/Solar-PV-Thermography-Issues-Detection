# Implementation gaps — v2.1.10.69

## Closed or improved in this release

- **Headless ASGI dependency:** FastAPI and Starlette are no longer imported in the headless inference-worker path.
- **Normal API compatibility:** desktop/hosted app creation continues to use real FastAPI/Starlette; focused settings/UI persistence regressions pass.

## Still pending or partially validated

- **Inference handler extraction:** `thermoai.api` still composes the nested detection execution closure; the domain pipeline and adapter composition have not been fully moved into independent services.
- **RTX 4090 performance acceptance:** source-level hot-path corrections are present, but a measured target-GPU benchmark remains mandatory.
- **Training process lifecycle:** target-GPU pause/resume/cancel/crash/shutdown, parent API restart, worker reattachment, worker log rotation and Windows process-group behavior remain to validate.
- **Worker/API separation:** training executor and inference execution closures remain injected by API composition; full independent lifecycle composition remains incomplete.
- **Co-Pilot identity and authorization:** conversation binding is only a per-thread guard, not authentication. User/session identity, secure session tokens/cookies, CSRF protections, multi-user hosted authorization, tenant isolation, RBAC and multi-host token exchange remain pending.
- **Co-Pilot detection mutations:** live-provider behavior, UI confirmation acceptance, detection event history verification and full end-to-end detection review remain unverified.
- **MCP protocol:** official SDK initialize/capabilities/tools/call, elicitation, host disconnect/reconnect and supported desktop-client interoperability remain unverified.
- **MCP production security:** Windows ACL/reparse-point behavior, remote HTTPS deployment, credential rotation, host identity and operational audit retention require target-environment validation.
- **Hosted uploads:** multi-process contention, Windows path boundaries, object storage and multi-node semantics remain open.
- **Filesystem/path jail:** broader Windows reparse-point and multi-tenant boundary audit remains partial beyond worker-specific protections.
- **Raster concurrency/multiband, geospatial edge/tile correctness, directory-index scale, Geo-NMS/camera-pose, multi-view consensus, hard-negative retraining, thermal normalization, representative accuracy, review/map/report completion:** remain partial pending scale and real-dataset acceptance.
- **Production operations:** durable broker, distributed job/result persistence, cloud object storage, OIDC/RBAC/multi-tenancy, tracing, alerting, disaster recovery and rollback remain incomplete.
- Windows installation/restart, CUDA/GPU, large-site and real-dataset accuracy acceptance remain target-environment work.

## Test-suite restriction

No test-suite files were modified. This increment used existing inference/runtime/API settings regressions, a manual import guard, and Python compilation. The broad suite was not run.
