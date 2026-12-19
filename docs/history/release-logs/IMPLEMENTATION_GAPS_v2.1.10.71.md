# Implementation gaps — v2.1.10.71

## Closed or materially improved

- **Inference domain execution boundary:** inference job orchestration now lives in a framework-independent runner; the persistent child composes its own store/settings/cache/service and no longer imports API route composition or ASGI frameworks.
- **API Request annotation regression:** backup restore, integrations status and streamed Co-Pilot attachments now receive real FastAPI Request objects despite postponed annotations and lazy imports.
- **Single-host accelerator reservation race:** training/inference job creation is serialized against ONNX export; export rechecks persistent active jobs while holding the reservation locks; failed pre-job training starts no longer leak the process lock.
- **Same-host upload mutation race:** per-session file locking serializes upload mutations across processes sharing the same filesystem; stale requests revalidate session state after lock acquisition.
- **Release metadata/documentation drift:** package, generated-dataset and Windows launcher/installer markers agree; hosted upload quotas/resume behavior are documented again.

## Remaining major workstreams

1. **RTX 4090 training acceptance:** measure samples/sec, step time, data-loader wait, GPU utilization, VRAM and validation quality with AMP on/off and worker counts on the actual target GPU. Current source-level optimizations are not a substitute for that benchmark.
2. **Training process acceptance:** verify pause/resume/cancel, crash/restart, API restart/reattachment, log rotation, process-tree termination and Windows process-group behavior on target Windows/CUDA.
3. **Co-Pilot identity and authorization:** conversation binding is only a per-thread guard, not authentication. Secure account/session identity, cookie/token lifecycle, CSRF protection, multi-user hosted authorization, RBAC and tenant isolation remain open.
4. **Co-Pilot mutation acceptance:** validate live-provider behavior, explicit UI confirmation, event history and add/reclassify/exclude workflows end to end.
5. **MCP interoperability and operations:** official SDK initialize/capabilities/tools/call, elicitation, host disconnect/reconnect, desktop-client interoperability, Windows ACL/reparse behavior, credential rotation and audit retention remain to verify.
6. **Distributed upload/storage:** current locks cover same-host processes sharing a local filesystem. Multi-node/object-storage leases, upload lifecycle recovery under node failure, retention operations and throughput under concurrent large uploads remain open.
7. **Filesystem and tenant boundary audit:** broader Windows reparse-point and hosted tenant-boundary coverage across all import/export/backup paths remains partial.
8. **Thermal/vision accuracy:** representative site-level precision/recall, calibration reliability, thermal normalization, hard-negative evaluation, false-positive review, module/string aggregation and generalization to unseen sites require labelled held-out orthomosaics.
9. **Geospatial and large-raster acceptance:** real-site edge/tile correctness, multiband/nodata/rotated-raster cases, high-density Geo-NMS, directory scale and export alignment need production-sized datasets.
10. **Production operations:** distributed job/result persistence, broker/queue, cloud object storage, OIDC/RBAC, tracing, alerting, disaster recovery, backups and rollback are incomplete.
11. **Windows and hosted release acceptance:** execute installer/update/uninstall, restore, CUDA provider parity, restart and sustained-volume tests on supported target hosts.

## Validation boundary

This environment has no access to the user's RTX 4090, Windows machine, real-site labelled data, or external MCP host. Do not mark those acceptance items complete based on CPU tests.
