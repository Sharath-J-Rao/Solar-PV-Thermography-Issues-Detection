# Implementation gaps — v2.1.10.73

## Closed or materially improved

- **Training worker isolation:** training child composes its runner without creating `create_app()` or importing API/ASGI route code.
- **Training worker DB trust boundary:** database path constrained to application home; linked/reparse path components rejected and rechecked before SQLite use.
- **CUDA worker selection:** AutoWorkers respects process-visible CPU quotas/affinity and is bounded for Windows; manual override remains.
- **Hosted upload disk admission:** staged reservations plus concurrent assembly capacity are accounted for before session creation.
- **Hosted upload resumability under low disk:** completion-time assembly and COG capacity checks return a retryable 507 while preserving staged chunks.
- **Hosted upload memory pressure:** chunk payloads stream to secure disk-backed spools with incremental hashing; active streams are bounded per process.
- **Interrupted chunk retry:** unique temporary files avoid deterministic stale-temp collisions.
- **Local same-host upload coordination:** per-session locks and quota locks coordinate processes sharing one local filesystem; multi-node object storage remains unsupported.

## Remaining major workstreams

1. **RTX 4090 training acceptance:** measure images/sec, step time, DataLoader wait, GPU utilization, VRAM, host RAM, CPU load and validation quality with AMP on/off and worker counts on the actual target machine.
2. **Training process acceptance:** verify pause/resume/cancel, crash/restart, API restart/reattachment, process-tree termination, Windows spawn semantics and orphan-worker recovery on target Windows/CUDA.
3. **Training pipeline optimization:** inspect real dataset decode/augmentation/cache behavior under profiler; tune batch, worker count, prefetch and storage only from measurements; preserve precision/recall.
4. **Co-Pilot identity and authorization:** conversation binding remains only a per-thread guard, not authentication. Account/session identity, CSRF, multi-user hosted authorization, RBAC and tenant isolation remain open.
5. **Co-Pilot mutation acceptance:** live provider, explicit UI confirmation, event history and add/reclassify/exclude workflows need end-to-end acceptance.
6. **MCP interoperability:** official SDK initialize/capabilities/tools/call, elicitation, host reconnect and desktop-client interoperability remain unverified.
7. **Distributed upload/storage:** object-storage leases, multi-node coordination, node-failure recovery and large-upload throughput on production filesystems remain open.
8. **Filesystem and hosted tenant audit:** broader Windows ACL/reparse behavior and tenant boundaries across import/export/backup paths remain partial.
9. **Thermal/vision accuracy:** representative held-out precision/recall, calibration reliability, thermal normalization, hard-negative evaluation, false-positive review and unseen-site generalization require labelled orthomosaics.
10. **Geospatial and large-raster acceptance:** real-site multiband/nodata/rotated-raster handling, edge/tile correctness, high-density Geo-NMS, large directory scale and vector alignment require production-sized data.
11. **Production operations:** distributed queues, object storage, OIDC/RBAC, tracing, alerting, disaster recovery, backups and rollback remain incomplete.
12. **Windows and hosted deployment acceptance:** run installer/update/uninstall, restore, CUDA provider parity, process recovery and sustained-volume checks on supported hosts.

## Validation boundary

No RTX 4090, target Windows desktop, labelled production solar-site dataset, external MCP host, 100 GiB test orthomosaic or multi-node object storage was available. Do not mark these acceptance items complete based on CPU-side tests or small synthetic rasters.
