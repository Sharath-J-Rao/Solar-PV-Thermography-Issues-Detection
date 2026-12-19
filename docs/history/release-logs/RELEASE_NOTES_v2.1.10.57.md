# SolarPV v2.1.10.57 — Full Audit Remediation & Live Training Monitor Sync

## Included
- **A-1 & E-1 — Live training monitor attachment & render deduplication (`thermoai/web/index.html`):**
  - Extracted `monitorTrainingJob(jobId, opts)` from `startTraining()` so training runs started via Co-Pilot approval (`start_training`), AI Training Advisor (`startAIRecommendedTraining`), or already active when opening the Train tab (`loadTrainingRuns`) automatically update `#trainLog`, `#trainBar`, `#trainState`, `#trainElapsed`, `#btnCancelTraining`, and the metrics charts/table via `/api/v1/train/live-metrics` and job event streams.
  - Added `metricsSignature()` / `lastMetricsSig` to skip redundant chart and table re-renders when live metrics state has not changed.
- **A-2 & A-3 — Detection edit validation & worker lock release (`thermoai/api.py`):**
  - Validated 4-point finite `[x, y]` polygons and non-symlink regular source image paths before executing Co-Pilot `reclassify_detection` and `add_detection` actions.
  - Ensured `training_run_lock` is released cleanly in `supervise_training_worker()`.
- **A-4, A-6 & E-2 — Schema typing, worker stop status & retention scan hygiene (`thermoai/ai_copilot.py`, `thermoai/worker_control.py`, `thermoai/retention.py`):**
  - Typed `change_setting` `value` with `anyOf` (`string`, `number`, `integer`, `boolean`).
  - Added `PersistentWorkerChannel.stop_with_status()` returning structured shutdown metadata while keeping `stop()` boolean-compatible.
  - Guarded evidence root scans with `is_link_or_reparse_point` and `is_real_directory`.
