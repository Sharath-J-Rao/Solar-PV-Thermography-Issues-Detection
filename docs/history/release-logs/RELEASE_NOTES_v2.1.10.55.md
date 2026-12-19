# SolarPV v2.1.10.55 — Co-Pilot UI selection inheritance & attachment cleanup policy

## Included
- **Chat detection & training UI selection inheritance:**
  - `collectAIUiContext()` snapshots `active_tab`, `weights_path`, `module_type`, `mode`, `asset_path`, `raw_folder_path`, `calibration_path`, `calibration_crs`, `module_footprints_path`, `conf`, `iou`, `dataset_parent`, and enabled module dimension profiles (`use_module_dimensions`, `multiple_module_dimensions`, `module_dimensions`).
  - Server-side `build_effective_copilot_ui_context()` falls back to persisted `ui_state` and `DETECTION` settings (`Conf`, `NMS_IOU`) when a live browser snapshot is omitted.
  - `apply_detection_context()` and `apply_training_context()` fill omitted arguments, override model-invented values unless explicitly named in the operator's message, and expose `inherited_fields` cleanly on the UI approval card without leaking full filesystem paths to external AI providers.
- **Complete attachment & staged detection input cleanup policy:**
  - `cache/ai_attachments` is swept at startup, on uploads, during chat turns (throttled), and when staged actions are declined (`POST /api/v1/train/ai/actions/decline` immediately releases pending-action protection).
  - Rejected/failed `start_detection` launches immediately clean up temporary `cache/ai_detection_inputs/<id>` staging folders.
  - Managed retention (`cleanup_managed_artifacts`) prunes expired, unreferenced `cache/ai_detection_inputs/<id>` folders (`Settings > AI Co-Pilot > DetectionInputRetentionDays`, default 14 days) while preserving folders referenced by active jobs or saved inference runs/assets and failing closed on database read errors.
