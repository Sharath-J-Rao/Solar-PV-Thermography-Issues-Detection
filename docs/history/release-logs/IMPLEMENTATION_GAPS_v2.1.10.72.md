# Implementation gaps — v2.1.10.72

## Closed or materially improved

- **Training execution boundary:** training child composes its runner without creating `create_app()` or importing API/ASGI route code.
- **Training worker DB trust boundary:** context validation and runtime reject out-of-root database paths and linked/reparse-point components before SQLite use.
- **CUDA worker oversubscription:** AutoWorkers uses process-visible CPU quota/affinity with platform bounds rather than a host-wide CPU count.
- **Worker process startup cost:** local composition benchmark shows less Python import/init overhead; this is not a GPU training speed claim.

## Remaining major workstreams

1. **RTX 4090 training acceptance:** measure images/sec, step time, DataLoader wait, GPU utilization, VRAM, host RAM, CPU load and validation quality with AMP on/off and worker counts on the actual target machine.
2. **Training process acceptance:** verify pause/resume/cancel, crash/restart, API restart/reattachment, process-tree termination, Windows spawn semantics and orphan-worker recovery on target Windows/CUDA.
3. **Training pipeline optimization:** inspect real dataset decode/augmentation/cache behavior under profiler; tune batch, worker count, prefetch and storage only from measurements; preserve precision/recall.
4. **Co-Pilot identity and authorization:** conversation binding remains only a per-thread guard, not authentication. Account/session identity, CSRF, multi-user hosted authorization, RBAC and tenant isolation remain open.
5. **Co-Pilot mutation acceptance:** live provider, explicit UI confirmation, event history and add/reclassify/exclude workflows need end-to-end acceptance.
6. **MCP interoperability:** official SDK initialize/capabilities/tools/call, elicitation, host reconnect and desktop-client interoperability remain unverified.
7. **Distributed upload/storage:** same-host local-filesystem locking is implemented; multi-node/object-storage leases, node-failure recovery and concurrent large-upload throughput remain open.
8. **Filesystem and hosted tenant audit:** broader Windows ACL/reparse behavior and tenant boundaries across import/export/backup paths remain partial.
9. **Thermal/vision accuracy:** representative held-out precision/recall, calibration reliability, thermal normalization, hard-negative evaluation, false-positive review and unseen-site generalization require labelled orthomosaics.
10. **Geospatial and large-raster acceptance:** real-site multiband/nodata/rotated-raster handling, edge/tile correctness, high-density Geo-NMS, large directory scale and vector alignment require production-sized data.
11. **Production operations:** distributed queues, object storage, OIDC/RBAC, tracing, alerting, disaster recovery, backups and rollback remain incomplete.
12. **Windows and hosted deployment acceptance:** run installer/update/uninstall, restore, CUDA provider parity, process recovery and sustained-volume checks on supported hosts.

## Validation boundary

No RTX 4090, target Windows desktop, labelled production solar-site dataset or external MCP host was available. Do not mark these acceptance items complete based on CPU-side tests.
