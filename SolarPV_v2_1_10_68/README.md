# Solar PV Thermography Detection App v2.1.10.68

**Stabilized source release.** The Windows setup flow installs base application requirements automatically.

## Install and start training

1. Extract this ZIP.
2. Run `Launch_Solar_PV_Thermography_Detection_App.bat`; it creates/reuses the private environment at `<application-folder>\venv`, installs base requirements, and runs deployment preflight. Pip downloads/build wheels are cached in `<application-folder>\cache\pip`, both under the permanent application folder.
3. To train, run `Install_Training_Components.bat`. It selects CUDA PyTorch for a supported NVIDIA driver or CPU PyTorch otherwise, then installs ONNX and pinned Ultralytics into the same environment.
4. To enable MCP, run `Install_MCP_Components.bat`; it installs the MCP SDK into that same persistent private environment. Restart the external MCP host after copying its configuration from the AI Co-Pilot tab.
5. Restart the app and follow [TRAINING_QUICKSTART.md](TRAINING_QUICKSTART.md).

## AI Co-Pilot, training controls, and MCP

The AI Co-Pilot can inspect jobs/settings/detections and propose supported actions for explicit operator approval. Training can be paused/resumed cooperatively at a safe batch boundary; cancellation remains available. Chat transcripts are stored in SQLite by browser-local conversation ID with bounded retention. Uploaded image bytes are not persisted as chat transcript content.

MCP tools run through a separate stdio process managed by an external MCP host. The MCP SDK is installed into the same private venv as the app. See [docs/AI_TRAINING_ADVISOR.md](docs/AI_TRAINING_ADVISOR.md) and [docs/MCP_COPILOT.md](docs/MCP_COPILOT.md).

## Training Metrics

The Metrics tab reconnects to active jobs independently of the page-level monitor. Current batch progress, loss values, and learning rate are read from a throttled atomic live snapshot (at most every 1.5 seconds plus epoch end); epoch history continues to be read from `results.csv`.

## Co-Pilot approvals

Short-lived Co-Pilot action approvals are stored in an application-local SQLite ledger. Tokens are stored as SHA-256 digests, expire after 10 minutes, and are consumed atomically once, so a pending approval can be confirmed by another API process or after an application restart. Declined and expired approvals release their attachment-retention protection. Detection reclassify/exclude/add operations continue to write their existing review/audit events.

## Hosted GeoTIFF uploads

Hosted deployments support resumable chunked GeoTIFF uploads. Query `GET /api/v1/uploads/chunked/{upload_id}/status?offset=0&limit=1000` after a disconnect to identify received, missing, and malformed chunks; continue with the next page using `next_offset`. Status pages are capped at 5,000 chunk indexes.

## Release status

This release adds a technology-stratified Poly/Thin-film source-folder holdout and automatic grayscale dataset mirrors during Make Dataset. Grayscale and palette-indexed source images are explicitly recognized during Train → Scan & prepare; the YOLO loader keeps its standard three-channel input, and batch-size defaults/presets are 8 and thermal-safe HSV defaults avoid hue/saturation shifts. Earlier worker isolation, MCP transport protections, and hosted upload safeguards are retained. RTX 4090 hardware validation, external MCP handshake, Windows worker execution, and production acceptance remain open. See [STATUS.md](STATUS.md), [TRAINING_PERFORMANCE_DIAGNOSTICS.md](TRAINING_PERFORMANCE_DIAGNOSTICS.md), [RELEASE_NOTES_v2.1.10.68.md](RELEASE_NOTES_v2.1.10.68.md), [IMPLEMENTATION_GAPS_v2.1.10.68.md](IMPLEMENTATION_GAPS_v2.1.10.68.md), [ROADMAP_IMPLEMENTATION_STATUS_v2.1.10.68.md](ROADMAP_IMPLEMENTATION_STATUS_v2.1.10.68.md), and [VALIDATION_v2.1.10.68.md](VALIDATION_v2.1.10.68.md).


The v2.1.10.68 patch adds Table Disorientation to the Make Dataset class-aware tile-seam clipping policy. Tracker Malfunction, String Hot, String Short Circuit and Table Disorientation are now clipped to internal tile boundaries and labelled in each affected tile, rather than causing those tiles to be omitted. PNG output is unchanged. Source-raster-edge truncation and unsafe partial fragments of other issue classes continue to block affected tiles. See `RELEASE_NOTES_v2.1.10.68.md` and `VALIDATION_v2.1.10.68.md`.

### Logical defect handling across tiles

Make Dataset stores a shared `parent_defect_id` for all fragments originating from one source GeoJSON feature in `export_manifest.json`. Orthomosaic inference applies a class-aware geometric stitching pass after tile duplicate suppression for String Hot, String Short Circuit, Tracker Malfunction and Table Disorientation. Exported features include a logical defect ID, fragment count and tile provenance. This is conservative post-processing; standard YOLO-OBB does not learn cross-image identity from a shared manifest ID. See `RELEASE_NOTES_v2.1.10.68.md` and `TRAINING_QUICKSTART.md`.
