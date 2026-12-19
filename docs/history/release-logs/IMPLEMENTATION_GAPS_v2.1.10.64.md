# Implementation gaps — v2.1.10.64

## Closed or improved in this release

- **MCP bearer-token redirect exposure:** the API client no longer follows HTTP redirects, preventing credential forwarding to an alternate origin.
- **Ambient proxy routing:** the default MCP HTTP opener no longer reads environment proxy settings.
- **Request abuse bounds:** MCP request JSON is limited to 1 MiB, JSON non-finite numbers are rejected, response JSON remains limited to 2 MiB, and only GET/POST/DELETE are accepted.
- **Audit special-file blocking:** the JSONL audit writer rejects non-regular files (including FIFO targets), uses safe open flags where supported, and verifies the open descriptor matches the expected path.
- Active launcher and optional installer labels are aligned to v2.1.10.64.

## Still pending or partially validated

- **RTX 4090 performance acceptance:** source-level hot-path corrections are present, but a measured target-GPU benchmark remains mandatory.
- **Training pause/resume:** validate on supported GPU under pause/resume/cancel/crash/shutdown.
- **Co-Pilot detection mutations:** wiring and event history exist; live-provider behavior, user identity/session binding, UI confirmation flows, and full end-to-end detection acceptance remain unverified.
- **Approval authorization:** the local shared-directory ledger is not a distributed authorization service. Multi-tenant identity, RBAC, multi-host token exchange and remote key management remain pending.
- **MCP protocol:** official SDK initialize/capabilities/tools/call, elicitation, host disconnect/reconnect, and supported desktop-client interoperability remain unverified because the optional SDK/client is unavailable in this runtime.
- **MCP production security:** Windows ACL/reparse-point behavior, remote HTTPS trust/certificate deployment, credential rotation, host identity, multi-host authorization, and operational audit retention need target-environment validation.
- **API modularization and worker services:** separate lifecycle composition, health checks, crash recovery and restart-safe cancellation remain incomplete.
- **Hosted uploads:** multi-process contention, Windows path-boundary behavior, object storage and multi-node semantics remain open.
- **Filesystem/path jail:** Windows reparse-point and multi-tenant boundary audit remains partial.
- **Raster concurrency/multiband, geospatial edge/tile correctness, directory-index scale, Geo-NMS/camera-pose, multi-view consensus, hard-negative retraining, thermal normalization, representative accuracy, review/map/report completion:** remain partial pending scale and real-dataset acceptance.
- **Production operations:** durable broker, distributed job/result persistence, cloud object storage, OIDC/RBAC/multi-tenancy, tracing, alerting, disaster recovery and rollback remain incomplete.
- Windows installation/restart, CUDA/GPU, large-site, and real-dataset accuracy acceptance remain target-environment work.

## Test-suite restriction

No test-suite files were modified. This increment used only the existing focused MCP regression suite, manual protocol-transport and filesystem checks, and Python compilation; the broad suite was not run.
