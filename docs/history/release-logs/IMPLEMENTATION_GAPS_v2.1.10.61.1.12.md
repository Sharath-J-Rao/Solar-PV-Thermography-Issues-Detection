# Remaining implementation gaps — v2.1.10.61.1.12

## Closed in this progress build

- Raster display-profile cache invalidates on file change-time and filesystem identity, even when size/mtime remain unchanged.
- Invalid palette indices are excluded rather than clipped; incomplete embedded palettes fail explicitly.
- Training prefetch uses RAM-aware, cgroup/native OS memory probes without requiring psutil.

## Major workstreams still open

1. RTX 4090 benchmark: deterministic/AMP comparisons, steady-state images/sec, epoch duration, GPU utilization, VRAM, CPU/RAM and validation quality.
2. Training worker acceptance on supported Windows/CUDA: pause/resume/cancel/crash/API restart/orphan recovery.
3. Profiler-guided dataset decode, augmentation, caching, pin-memory and worker/prefetch tuning on representative real data.
4. Co-Pilot account authentication, CSRF, RBAC and hosted tenant isolation.
5. Full Co-Pilot mutation workflow acceptance with live provider and auditable state transitions.
6. Official MCP SDK and external host interoperability.
7. Distributed upload storage/leases and multi-node failure handling.
8. Remaining Windows ACL/reparse-point and import/export/backup filesystem review.
9. Labeled thermal/vision precision/recall and cross-site generalization.
10. Production-size GeoTIFF/COG and geospatial edge/tile correctness.
11. Production monitoring, alerting, backup/restore drills and disaster recovery.
12. Clean Windows installer/update/uninstall and hosted deployment acceptance.

Do not infer hardware, real-dataset, external-host or production-scale acceptance from CPU-only/synthetic validation.
