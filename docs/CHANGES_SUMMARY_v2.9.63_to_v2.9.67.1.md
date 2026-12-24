# SolarPV — Complete Summary of Changes (`v2.9.63` → `v2.9.67.1`)

## Versioning Convention (`v2.9.67.1`, `v2.9.67.2`, `v2.9.67.3`, …)
- Adopted PEP 440 4-segment incremental point versioning starting at **`v2.9.67.1`** (`SolarPV_v2_9_67_1.zip`), synchronized across `pyproject.toml`, `thermoai/__init__.py`, `thermoai/ui.py`, `thermoai/web/index.html`, `thermoai/dataset_builder.py`, all Windows `.bat` launchers/installers, `STATUS.md`, `BUILD_INFO_v2.9.67.1.json`, and regression tests.

## 1. One-Time Production Training & Supervision Engine Hardening
- **Two-Head Masked BCE & Live Tensor Guard (`thermoai/folder_supervision.py`, `thermoai/supervision.py`):**
  - Verified sample-level folder masks (`known_classes`, `confirmed_absent_classes`, `negative_bce_weight`) reach both YOLO26-OBB heads (`cv3` one-to-many and `one2one_cv3` one-to-one) with `0.0` direct classification gradient on unknown classes and bit-identical loss under `±50` unknown-logit perturbations.
  - Added pre-augmentation (`FolderMaskYOLODataset.get_labels`) and pre-loss (`FolderMaskedOBBLoss.loss`) live tensor checks rejecting out-of-range, non-integral, unknown, or strictly-absent positive targets before GPU assignment.
  - Validated `group_absent_masks` uniqueness and subset containment (`absent ⊆ known`) in `supervision_manifest.json`.
- **Inactive Classifier-Row Freeze & Epoch-Boundary Accumulation Reset (`thermoai/folder_supervision.py`):**
  - Added `_step_epoch` tracking in `FolderMaskOBBTrainer.preprocess_batch()` so trailing un-stepped microbatches (`len(train_loader) % accumulate != 0`) are cleared at the start of a new epoch rather than leaking stale active-class bits.
  - Made inactive weight, bias, optimizer-state (`AdamW` / `SGD+momentum`), and `EMA` row snapshots cross-device safe with `try/finally` step cleanup (`0.0` drift on all inactive rows).
- **Strict-Absence Augmentation Isolation & Replay Fidelity (`thermoai/training.py`, `thermoai/training_job_runner.py`):**
  - Included sorted `absent_classes` and `negative_weight` in `folder_supervision_group_id()` so Mosaic, MixUp, CutMix, and CopyPaste never mix folders that share `known_classes` but differ on strict negative declarations.
  - Preserved `known_absent_classes` and `remapped_absent_classes` across replay bank `.meta.json` sidecars (`update_replay_bank`, `collect_replay_bank_yamls`) and `mix_yamls`.
  - Restored explicit `0`-epoch warmup overrides on resume (`_effective_ignore_warmup`).
- **Fail-Closed Train/Val Duplicate Leakage Blocker & Preflight Gate (`thermoai/training.py`, `thermoai/training_preflight.py`, `thermoai/api.py`):**
  - Added a byte-exact SHA-256 duplicate content check between `train_images` and `val_images` in `prepare_virtual_dataset()`, sibling 20%-overlap orthomosaic tile warnings under `image` split, and expanded `active_hashes` pre-scanning across `train`, `val`, and `validation_dataset_dir` before sampling replay pools.
  - Added `POST /api/v1/train/preflight`, the **Preflight Gate** button in **Train → Setup & Run**, and automatic `preflight_receipt.json` emission in `runs/obb/<run_name>/` before epoch 1 starts.
- **Single-Site Make-Data-to-Train Handoff (`thermoai/api.py`, `thermoai/training_job_runner.py`):**
  - Routed single-site `POST /api/v1/dataset/jobs/{job_id}/train` and standalone unmasked `data.yaml` requests through `prepare_virtual_dataset()` so `supervision_manifest.json` and disjoint train/val splits are always generated.

## 2. Taxonomy Consolidation, Sequential Training, Metrics & Review Parity
- **328-Combination Class Remapping & `other` Non-Coercion (`thermoai/module_types.py`, `thermoai/dataset_builder.py`):**
  - Reconciled `resolve_technology_class_consolidation("other")` to `(None, frozenset())` so unknown/`other` sites are not coerced into Poly `hotspot`, while preserving Poly (`→ hotspot`, index `1`, incl. `suspected_soiling`) and Thin-Film (`→ cell_failure`, index `21`, incl. 4 positional cell-hot classes, keeping `potential_induced_degradation` and `coldspot` separate) across all 328 combinations.
- **Clean Stage-1 Class Filtering & Metrics Rollup (`thermoai/training.py`, `thermoai/training_job_runner.py`, `thermoai/web/index.html`):**
  - Fixed `read_run_metrics()` `metadata` initialization order (`UnboundLocalError` fix) and rolled up remapped classes across Standard runs and every Sequential stage (`stages_payload`), rebuilding `summary_active`, `summary_selected`, and `summary_all` strictly over active (`instances > 0`) classes.
  - Filtered the 14 Stage-1 remapped source classes from Sequential Focus-Class chips, Standard/Sequential Metrics tables, and Review class selectors by default (defaulting Review's active tool class to `Hotspot` with an optional `+ RGB classes` toggle in the Inspector).

## 3. Universal Binary `.zip` Emission Across Every Workflow
- **Orthomosaic-Only & Batch Folder Runs (`thermoai/export.py`, `thermoai/inference_job_runner.py`, `thermoai/batch_detect_compare.py`, `thermoai/routes/detection_exports.py`):** Added `create_orthomosaic_detection_zip()` (overview PNGs, up to 64 padded issue crops, WGS84 GeoJSON, KML, diagnostic CSV, and SHA-256 manifest) plus refresh/download support via `/api/v1/detect/{job_id}/export-image-zip`.
- **Training Runs (`thermoai/training_preflight.py`, `thermoai/training_job_runner.py`, `thermoai/routes/training_metrics.py`):** Added `create_training_run_bundle_zip()`, `GET /api/v1/train/export-zip`, and the **Download Run ZIP** button in Metrics.
- **Make Dataset & ONNX Export Runs (`thermoai/dataset_package.py`, `thermoai/dataset_jobs.py`, `thermoai/routes/dataset_build.py`, `thermoai/routes/onnx_export.py`):** Fixed ONNX registry `release.variant` recording and added atomic binary `.zip` packaging + download routes (`/api/v1/dataset/export-zip`, `/api/v1/model/export-onnx-zip`) and UI download buttons.

## 4. Hosting, Workers, Retention, Security & Frontend Reliability
- **Standalone Inference-Only Hosting (`thermoai/api.py`, `docker-compose.inference-only.yml`):** Added `SOLARPV_INFERENCE_ONLY=1` middleware and Co-Pilot tool lock disabling training and dataset-authoring endpoints on dedicated inference hosts.
- **CodeQL & Hosted Path-Jail Hardening (`thermoai/inference_paths.py`, `thermoai/negative_samples.py`, `thermoai/routes/dataset_build.py`, `thermoai/api.py`):** Rejected rooted/UNC ZIP archive entries (`#143`), added symlink/boundary checks to `render_negative_raster_tile()` (`#140`), regex + `resolve_within_root` containment on `training_worker_<job_id>.log` (`#138/#141`), and enforced `SOLARPV_DATA_ROOT` confinement on `/api/v1/dataset/grayscale-mirror` and `/api/v1/dataset/export-zip`.
- **Workers, Batch Failure Isolation & Retention (`thermoai/inference_worker.py`, `run_training_worker.py`, `thermoai/batch_detect_compare.py`, `thermoai/inference_job_runner.py`, `thermoai/retention.py`):** Added 30 s polling inference worker heartbeat refresh, atomic `training_worker_heartbeat.json` probes, failed-site isolation (preventing detector errors from generating false missed-issue feedback or auto-emails), valid flat-tile preservation, and active-job `seq_*`/`replay_*`/`mix_*` cache protection during retention sweeps.
- **Frontend & CI Fixes (`thermoai/web/index.html`, `thermoai/labelinspector.py`, `.github/workflows/ci.yml`):** Implemented `subscribeJobLifecycle()` (SSE + polling fallback), `@solarpv-json:` `ui-state` encoding, `0–50%`/`0–30%` replay bounds preserving explicit `0%`, self-intersecting bowtie OBB rejection in `parseYoloObb()`, diagnostic Review CSV columns, field guidance rendering, `Ctrl+Tab` workspace cycling, `Ctrl+V` VLM image paste, UUID atomic label writes, and Node 22 setup in `ci.yml` (retaining valid `@v4`/`@v5` tags in `security.yml`).
