# Implementation gaps — v2.1.10.55

## Closed in v2.1.10.55
- Starting detection (and training) from Co-Pilot chat now inherits full Detect/Train UI selections (`weights_path`, `module_type`, `mode`, `asset_path`, `raw_folder_path`, `calibration_path`, `calibration_crs`, `module_footprints_path`, `conf`, `iou`, `module_dimensions`, `dataset_parent`) with persisted `ui_state` fallback and explicit `inherited_fields` disclosure on approval cards.
- Both `cache/ai_attachments` and `cache/ai_detection_inputs` now have bounded retention/cleanup policies, immediate release on action decline (`POST /api/v1/train/ai/actions/decline`), immediate rollback on launch failure, and reference-aware managed retention in `thermoai/retention.py`.

## Remaining gaps (unchanged from v2.1.10.54)
- Worker pause/resume controls and autonomous source-code patching remain intentionally unsupported.
- Live external provider calls, browser E2E runs, Windows/CUDA hardware qualification, and distributed multi-service/cloud-storage roadmap items still require target-environment acceptance.
