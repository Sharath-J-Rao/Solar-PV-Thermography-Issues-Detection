# Implementation gaps — v2.1.10.54

This log distinguishes work present in the archive from behavior that still needs implementation or verification. “Included” is not a claim of production validation.

## AI Co-Pilot gaps
- Pause/resume controls are not exposed as supported tools; the current worker runtime does not implement safe pause/resume. Job cancellation is available through the existing cancellation path, but still needs runtime verification.
- The model cannot autonomously edit or apply source-code changes. Code modification requires a separate reviewed development workflow and is not implemented.
- Detection add/reclassify/exclude actions and settings/training/detection actions are wired to existing API paths and require explicit UI approval, but have not been integration-tested. Adding a detection currently uses the reviewed-missed-issues path and also records training feedback.
- Starting detection from chat now inherits the operator's current Detect-page selections (weights, module type, mode, orthomosaic/raw paths, calibration, footprints, confidence). The browser sends a bounded snapshot with each chat turn; the server allowlists it, fills omitted `start_detection` arguments, and overrides a model-supplied value that differs from the UI selection unless the user's own message names it. Inherited fields are listed on the approval card. Calibration/footprints are never paired with files attached in chat. Missing weights/module type/inputs produce a clear error before approval. Full paths are not sent to the AI provider (file names only). Not integration-tested.
- Attachment retention is implemented (`thermoai/ai_attachments.py`): expired items are removed at startup and before each upload, oldest-first eviction applies above a storage cap, half-written pairs are cleaned up, items touched in the last 10 minutes and attachments referenced by pending approvals are protected, and removing a chip in the UI deletes the server copy (`DELETE /api/v1/train/ai/attachments/{id}`). Retention hours (default 24) and cap (default 4096 MiB) are in Settings > AI Co-Pilot. Copies made for an approved detection under `cache/ai_detection_inputs` are intentionally NOT swept, because review views may still reference them; a retention policy for those is still open. Upload authorization and interrupted/concurrent upload behavior still need testing.
- Provider setup already has a settings UI: Settings > AI Co-Pilot (provider, model, encrypted API key stored separately from `user_settings.json`; environment variables still take precedence). The earlier "no settings UI" note was stale. Provider-chain and Claude tool/image translations have not been exercised against live providers.
- The default 3 RPM is a local pacing policy, not a quota guarantee. Provider limits vary by account, model, token usage, and time window; alternate providers only help when separately configured and available.
- The chat history limit is finite; long-running conversational memory/persistence is not implemented.

## Roadmap areas not delivered by this package
- Full API modularization and independent API/inference/training service processes; worker lifecycle features such as health checks, crash recovery, timeouts, and restart-safe cancellation.
- Production queue/broker, multi-service deployment, database-backed job/result persistence, cloud object storage, multi-tenant OIDC/RBAC, and hosted operational monitoring.
- Remaining raster pool/multiband/concurrency audit; resumable hosted upload/recovery and quotas; geospatial outer-edge/tile correctness audit; comprehensive filesystem/path jail verification.
- Directory indexing and dataset management.
- Geo-NMS, camera-pose-aware suppression, multi-view consensus, hard-negative mining, thermal normalization, and reference-dataset accuracy validation.
- Detection review/map/reporting completion and end-to-end Windows/Linux/CUDA/GPU/large-site acceptance.
- MCP Co-Pilot operational tool coverage remains partial; this release adds chat/action scaffolding and retains process-presence status, not a verified MCP protocol handshake or full permission-aware MCP workflow.

## Required before production claims
Run the project regression suite, inspect all action authorization/tenant/path boundaries, exercise upload interruptions and concurrent cases, verify API and workers launch independently, and complete real-dataset and supported-hardware end-to-end validation. No such test suite or runtime validation was performed for this archive.
