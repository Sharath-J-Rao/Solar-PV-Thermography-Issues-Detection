# Remaining implementation gaps — v2.1.10.62

## Batch 4 implementation status

**Complete in source:** The following AI/automation capabilities are implemented in this release:

- MCP Co-Pilot chat bridged to the persisted SolarPV Co-Pilot API.
- Conversation continuity through the returned conversation UUID.
- Read-only Co-Pilot tool execution plus individually elicited approval for each mutating proposal.
- Settings, training/detection start, cancel/pause/resume and detection review mutations through the shared API action ledger.
- Fail-closed behavior when MCP elicitation is unavailable or declined.
- AI training recommendation tool with aggregate-only provider data and explicit data-transfer consent.
- Separate explicit approval to start a saved AI training recommendation.
- Dataset fingerprint revalidation and transaction-protected single-use recommendation claim.
- Provider base-URL validation and no-redirect credential protection.
- MCP protocol tests are included in the CI dependency matrix.

## Remaining acceptance and product work

1. **MCP external-host acceptance:** connect from supported Windows desktop MCP hosts, verify initialize/capabilities/tool discovery/elicitation, host restart/reconnect, host cancellation and multi-turn conversation continuity. The optional SDK protocol tests are skipped in this offline local runtime; CI installs the SDK and runs them.
2. **Co-Pilot identity/security:** account/session authentication, CSRF/session binding, multi-user hosted authorization, RBAC and tenant isolation. Conversation UUID binding is not authentication.
3. **Live Co-Pilot mutation acceptance:** test real provider tool-call behavior end-to-end for add/reclassify/exclude detection, settings, training/detection start, pause/resume/cancel and audit/event history with representative user data.
4. **AI advisor acceptance:** compare recommendations against expert-defined training protocols and labelled validation results; verify cost/performance trade-offs on supported hardware. The advisor remains conservative and bounded to four parameters.
5. **RTX 4090 training benchmark:** measure steady-state images/sec, step time, DataLoader wait, GPU utilization, VRAM, host RAM, CPU load and validation quality with AMP/deterministic/worker settings on the actual 4090.
6. **Windows/CUDA worker acceptance:** pause/resume/cancel, crash/restart, API restart/reattachment, process-tree cleanup and orphan recovery.
7. **Profiler-guided training optimization:** inspect real image decode, augmentation, cache, pin-memory, prefetch, CPU thread contention and storage throughput before further tuning.
8. **Distributed uploads:** production object-storage leases, multi-node coordination, node failure and large-upload throughput. Current per-session lock coordination targets processes sharing a local filesystem.
9. **Windows filesystem and tenant review:** broader ACL/reparse behavior across import/export/backup and hosted tenant boundaries.
10. **Thermal/vision accuracy:** held-out precision/recall, thermal calibration, normalization, Geo-NMS, multi-view consensus, hard negatives, boundary/tile validation and cross-site generalization on labelled orthomosaics.
11. **Large geospatial acceptance:** multiband/nodata/rotated rasters, outer-edge tolerance, per-tile class validation, directory indexing, large COGs and vector alignment on production-sized orthomosaics.
12. **Production operations:** monitoring, alerting, distributed queues, object storage, backups, restore drills, rollback and disaster recovery.
13. **Windows and hosted deployment acceptance:** clean install/update/uninstall, dependency resolution, CUDA provider parity, real MCP host configuration and sustained-volume operation.
14. **Photogrammetry integration:** PIX4Dmapper/PIX4Dmatic and Agisoft Metashape calibrated camera metadata, intrinsics/pose handling, ray-to-DSM projection and image-to-ground coordinate transformation remain deferred.

## Validation boundary

No RTX 4090, target Windows desktop, labelled production solar-site dataset, real external MCP host, multi-node object storage or 100 GiB test orthomosaic was available. Do not mark these acceptance items complete based on CPU-side tests, mocked provider calls or small synthetic rasters.
