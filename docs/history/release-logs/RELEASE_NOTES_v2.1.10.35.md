# SolarPV v2.1.10.35 — release notes

## Implemented

1. **Managed artifact retention:** On API startup, sweep only expired direct-child `virtual_merge_*` folders that are not referenced by queued/running/cancelling/interrupted jobs. Sweep superseded reviewed image-detection ZIPs only when the artifact is older than the configured retention period and not referenced by the latest job result or an active reviewed-ZIP task. Original image-detection ZIPs are not eligible. Any database-reference scan failure is fail-closed.
2. **Training dataset disk-space preflight:** Before creating the virtual merge cache, estimate staged curated-negative image bytes plus label/metadata overhead and require the configured safety reserve. Fail with `TrainingDataError` before output-directory creation when space is insufficient.
3. **Persistent inference worker shutdown:** On EOF, explicit stop or command-stream failure, best-effort close/unload the current adapter, clear the adapter cache, run garbage collection and empty the CUDA cache only when available. The worker still executes jobs serially and is reused between jobs.
4. **Version alignment and documentation:** Updated active launchers/installers, package metadata, generated dataset provenance comment and README to `.35`. Added an audit, implementation log, validation report and handoff note.

## Validation

- Complete pytest suite: **176 passed, 3 skipped, 68 warnings**.
- The three skips are YOLO26 adapter tests requiring the optional `ultralytics` package.
- Python compilation: passed.
- Archive integrity and SHA-256: verified after packaging.

## Not claimed

- CUDA or DirectML execution/parity on physical GPU hardware.
- Windows installer/clean-machine/OneDrive acceptance.
- Full independent inference-service extraction from `api.py`.
- TensorRT, photogrammetric ray/DSM mapping, RGB/reflectance/DSM model changes, AI/MCP integration, or real-site qualification.
