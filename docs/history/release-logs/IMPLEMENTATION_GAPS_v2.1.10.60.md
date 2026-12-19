# Implementation gaps — v2.1.10.60

## Closed or improved in this release

- **Persistent packages/MCP:** Installed packages use the permanent application `venv`; pip cache/download artifacts use `<application-folder>\cache\pip`. A dedicated MCP installer targets the same private Python environment.
- **Training metrics:** Metrics tab can recover polling independently. The trainer now writes atomic per-batch telemetry, including progress, loss fields, and learning rate, while epoch history remains sourced from `results.csv`.
- **Training controls:** Pause/resume is implemented cooperatively at safe batch boundaries and surfaced through approval-gated API, Co-Pilot, and MCP actions. It is not an OS-level process suspension.
- **Co-Pilot context/attachments:** Current Detect/Train selections are sanitized and inherited by the approved action path; attachment retention and cleanup are implemented in the current source.
- **Co-Pilot conversation:** Text turns persist in SQLite and restore by browser-local conversation ID, with a 100-message cap and 90-day expiry. This is bounded transcript persistence, not unlimited semantic memory.
- **Schema:** Migration 12 adds chat history storage and indexes.

## Still pending or only partially validated

- Autonomous application source-code editing is not implemented. Code changes remain a separate reviewed development workflow.
- Detection add/reclassify/exclude and other state-changing Co-Pilot actions require broader live-provider, UI approval, and end-to-end integration testing. Their API/tool wiring is not a production validation claim.
- MCP protocol handshake and full permission-aware external-host workflow require testing with installed MCP SDKs and supported real clients. Process detection alone is not a protocol handshake.
- Provider quotas vary by provider/account/model; the local request pacing setting is not a quota guarantee. Provider failover and image/tool translation need live-provider tests.
- Full API modularization and independent API/inference/training service processes remain incomplete. Worker lifecycle still needs health checks, crash recovery, timeouts, restart-safe cancellation, and independent startup validation.
- Production queue/broker, multi-service deployment, distributed job/result persistence, cloud object storage, OIDC/RBAC/multi-tenant isolation, and hosted monitoring remain incomplete.
- Raster concurrency/multiband qualification, resumable upload/recovery/quotas, geospatial edge/tile acceptance, directory-index scale testing, Geo-NMS/camera-pose validation, multi-view consensus, hard-negative retraining evaluation, thermal/radiometric normalization, and representative accuracy benchmarks remain partial or pending.
- Detection review/map/reporting completion and end-to-end Windows/Linux/CUDA/GPU/large-site acceptance remain pending.

## Required before production claims

Run the full regression suite with a clean process exit; install and handshake MCP using a supported external host; execute Windows installation and restart scenarios; validate GPU training and pause/resume on supported hardware; exercise upload interruption/concurrency and filesystem boundaries; and complete real-dataset accuracy/performance acceptance. This release does not claim those external validations were performed.
