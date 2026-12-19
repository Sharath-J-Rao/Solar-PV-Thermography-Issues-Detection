# SolarPV v2.1.10.34 — production workflow and observability increment

## Included

- Carries forward the v2.1.10.33 implementation work: a headless inference host that does not construct FastAPI or register routes, a persistent serial inference worker that retains its process-local detector adapter cache, bounded parallel raw-frame registration, and an optional CUDA ONNX Runtime installer/profile. TensorRT remains separate and is not installed or required.
- Adds a job-events Server-Sent Events endpoint with an initial snapshot, resumable event IDs, bounded replay, heartbeat comments, disconnect handling and terminal-state closure.
- Updates the browser UI to prefer EventSource for inference/training progress and automatically fall back to the existing polling workflow when SSE is unsupported or stops delivering updates.
- Makes startup port-resilient: reuse a verified healthy SolarPV instance on port 8765, otherwise bind a free loopback port without a bind race and open the selected URL after health checks.
- Adds persistent inference phase-duration telemetry to progress and completed result records, using a monotonic clock and accumulating repeated phase segments.
- Adds a storage guard before image-detection ZIP generation. It estimates temporary/output size and checks free space plus a configurable reserve (`SOLARPV_EXPORT_DISK_RESERVE_MB`, default 128 MiB).
- Adds a non-blocking deployment-preflight disk-space warning (`SOLARPV_MIN_FREE_DISK_MB`, default 512 MiB).
- Extends deployment preflight to verify that the optional CUDA installer is present and version-aligned.
- Adds and updates regression tests for SSE replay/streaming, startup port selection, stage timing, low-disk behavior, deployment checks and prior module-type/dataset/worker/registration functionality.
- Includes the user-supplied `reference/defects-and-remediations.pdf` plus a handoff note for future implementation work.

## Test cadence

Focused regression tests were run for the changed subsystems. The **complete pytest suite is intentionally scheduled for v2.1.10.35**, following the requested full-suite cadence once every five minor versions. Do not interpret this release's focused-test result as a full-suite pass.

## Explicitly not included / not claimed

- TensorRT execution provider, TensorRT engine cache or TensorRT installation.
- GPU provider parity, Windows installer execution, clean-machine/OneDrive acceptance, real-site accuracy or throughput qualification.
- A complete independent inference service module: the headless host bypasses FastAPI construction, but the execution closures still live in `thermoai/api.py` and are initialized through `create_app(..., worker_mode=True)`.
- Calibrated PIX4D/Metashape ray/DSM projection, RGB/reflectance/DSM model input, MCP co-pilot, AI-controlled training/inference or external platform connectors.
