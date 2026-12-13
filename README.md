# Solar PV Thermography Detection App v2.1.10.69.1

**Incremental training-dataset boundary-clipping fix on top of v2.1.10.69.**

This build retains valid issue-labelled Make Dataset tiles at orthomosaic corners without creating half-object labels at internal tile seams. Complete issue polygons are retained whenever they fit inside the raster and the tile; clipping is limited to true orthomosaic-edge truncation. Out-of-bounds rotated OBBs use an in-bounds axis-aligned fallback rather than causing the whole tile to be discarded.

**Main implementation release.** This release completes the Batch 4 AI and automation scope: MCP Co-Pilot workflows, host-mediated approvals, external MCP protocol tooling, and AI-assisted training recommendation/start controls.

## Included implementation and audit work

- Training live-metrics synchronization and CUDA DataLoader worker-selection efficiency improvements.
- New-install training defaults avoid forcing deterministic CUDA kernels; existing saved settings are preserved and surfaced in logs/metadata.
- RAM-aware prefetch limits for the custom OBB trainer, supporting square and rectangular image sizes with native Windows/POSIX RAM probes and Linux cgroup limits; psutil is optional.
- Framework-independent training and inference worker runtimes, with confined worker context/database/cleanup paths.
- Persistent, single-use Co-Pilot approvals bound to the originating browser conversation; this is not user authentication/RBAC.
- MCP transport hardening and backup/restore/API request-injection repairs.
- Coordinated training/inference/ONNX accelerator reservations.
- Hosted large-GeoTIFF chunk resumability, disk admission/rechecks, cross-process local-filesystem locks, disk-backed spooling and bounded concurrent streams.
- Worker process-tree termination requires verified creation identity and rechecks identity before force escalation.
- Hosted security middleware inspects only JSON request bodies for path fields; binary chunk and image uploads remain streamed rather than prebuffered in RAM.
- Browser write Origin checks compare scheme, host and effective port; malformed origins are rejected and forwarded headers are trusted only from configured proxy IP/CIDR entries.
- Optional COG conversion rejects symlink/reparse source or destination paths before GDAL I/O and validates integer block sizes.
- Rasterio color interpretation enums are read through `.name`; palette-indexed rasters load their colour lookup table correctly, use nearest-neighbor for categorical indices and reject invalid/incomplete palette entries.
- GeoTIFF per-band scale/offset metadata is applied to display/inference samples; non-finite overflow values are removed from validity masks while raw-DN calibration state is preserved.
- Raster display-profile cache keys include modification/change time, size, device and inode so same-size replacements do not reuse stale contrast/palette metadata.
- FastAPI shutdown uses lifespan management and bounded worker-reaper joining.

## Install

1. Extract the ZIP.
2. Run `Launch_Solar_PV_Thermography_Detection_App.bat`.
3. Run `Install_Training_Components.bat` for training components.
4. Run `Install_MCP_Components.bat` only when MCP integration is required.

## Release records

See `IMPLEMENTATION_LOG_v2.1.10.62.md`, `EXPERT_AUDIT_v2.1.10.62.md`, `VALIDATION_v2.1.10.62.md`, `IMPLEMENTATION_GAPS_v2.1.10.62.md`, `ROADMAP_IMPLEMENTATION_STATUS_v2.1.10.62.md`, `docs/MCP_COPILOT.md`, `docs/AI_TRAINING_ADVISOR.md` and `TRAINING_PERFORMANCE_DIAGNOSTICS.md`. Earlier milestone documents are retained as history.

## Acceptance still open

RTX 4090 benchmark, target Windows installer/process acceptance, real-site precision/recall, external MCP host interoperability, production-scale GeoTIFF uploads and multi-node object storage have not been accepted in this environment.
