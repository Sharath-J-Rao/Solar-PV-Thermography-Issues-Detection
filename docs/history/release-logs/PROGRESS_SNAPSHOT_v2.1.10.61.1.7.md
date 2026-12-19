# Progress snapshot — v2.1.10.61.1.7

**Track:** audit/progress (`.61.1.x`). Main implementation numbering resumes at **v2.1.10.62**.

## New in this checkpoint

- FastAPI lifespan now signals and joins the retained-worker reaper for up to four seconds, preventing the daemon reaper from routinely outliving application shutdown and racing store teardown.
- Added regression assertions for reaper thread exit during both successful and error-path shutdown.

## Carried-forward progress

Palette-indexed raster detection and rendering correction; nearest resampling for palette indices; FastAPI lifespan cleanup; worker process identity verification; framework-independent worker runtimes; CUDA loader/telemetry improvements; accelerator reservations; durable conversation-bound Co-Pilot approvals; MCP and API hardening; secure resumable hosted uploads with bounded disk streaming and cross-process same-host coordination; strict Origin/proxy trust; COG linked-path protection; backup/restore repair.

## Validation

- Focused worker/API shutdown selection: **43 passed**.
- Wider focused regression selection: **106 passed** (2 raster-fixture warnings).
- Compileall and AST checks: passed.
- Ten active version markers: passed.
- Docker Compose YAML: passed.
- ZIP integrity: passed.
- Deployment preflight in the shared interpreter still reports the unrelated `moviepy`/Pillow conflict and missing ONNX Runtime; target clean-install acceptance remains open.

See `EXPERT_AUDIT_v2.1.10.61.1.7.md`, `VALIDATION_v2.1.10.61.1.7.md` and `IMPLEMENTATION_GAPS_v2.1.10.73.md`.
