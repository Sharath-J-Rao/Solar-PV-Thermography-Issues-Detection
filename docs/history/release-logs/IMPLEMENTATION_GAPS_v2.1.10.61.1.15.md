# Remaining implementation gaps — v2.1.10.61.1.15

## Closed in this progress build

- Non-finite values resulting from GeoTIFF scale/offset overflow are now removed from inference validity masks.
- Per-band GeoTIFF scale/offset applied to display/inference without claiming Celsius calibration.
- Rectangular training image sizes and RAM-aware prefetch remain covered.
- Palette index validity and cache invalidation protections remain included.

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
