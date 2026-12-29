## [2.13.0.11] - cp0271 - Batch accuracy feedback loop and repository cleanup (2026-12-29)

- Added `thermoai/batch_feedback.py`: the Batch Process now writes per-class precision/recall/F1 across scored sites (`batch_score_report.json`), per-class training repeat boosts (`training_feedback.json`) and per-class isotonic confidence calibration (`confidence_calibration.json`) under `<app_home>/batch_feedback/<project>/`. A site already scored is never counted twice.
- `prepare_virtual_dataset` accepts `class_repeat_extra`: reviewed missed-issue images containing a weak class (recall < 0.75, at least 5 reference issues) are repeated up to 2 extra times. Set `SOLARPV_BATCH_FEEDBACK_BOOST=0` to disable.
- GeoJSON export adds `calibrated_confidence` per feature when a calibration exists; the raw `confidence` is unchanged.
- `score_issue_detections(..., return_outcomes=True)` optionally returns per-prediction outcomes for calibration.
- Removed 15 superseded files (old BUILD_INFO files, stale review, handover and implementation logs); `docs/history` retained.
- Added `tests/test_batch_feedback.py`.

## [2.13.0.10] - cp0270 - Runtime, security and CI regression repair (2026-12-29)

- Fixed reported static lint findings, silent exception handlers, fail-closed tenant ownership and VLM connector checks, credential redaction, and explicit corruption errors.
- Corrected strict VLM class and review-decision parsing, threshold handling, local settings URL, browser array guards and missing layout CSS. Corrected YOLOE recovery metric class lookup (including class zero), path callbacks and spatial cache contracts.
- Updated stale upload, RBAC, cancellation, GC and VLM tests to enforce current production contracts; no weakening of authorization or explicit decision requirements.
- Isolated pip-audit from runtime dependency environments and retained pip check; no vulnerability ignores. Pillow ImageMath advisory remains upstream without a patched release at audit time; regression test prohibits first-party ImageMath imports.
- Removed repeated unsafe or ambiguous dictionary/list guards via typed helpers; mypy reduced from 448 findings to 250 across 44 files (Linux-target 3.12, 138 checked). Remaining findings require review; no disabling type checks.
- Verification: latest focused run 40 passed; separate targeted runs 15 and 8 passed (overlapping coverage); earlier run 34 passed/3 skipped. All 163 production Python modules and three bundled JS scripts passed syntax checks. Local full collection needs defusedxml; Windows raster DLL warnings and symlink limitations observed. Full GitHub CI and real GPU/site acceptance not yet verified.

## [2.13.0.9] - cp0269 - VLM promotion and pattern review (2026-12-29)

- VLM promotion requires a complete, independent held-out site evaluation, an identified local candidate endpoint/model with no provider fallback, and matching SHA-256 hashes of candidate weights and held-out inputs. Supplied predictions and partial samples are diagnostic only; minimum gate threshold cannot be below 50%. This binds reports to local artifacts and server-reported identity, not cryptographic attestation of remote loaded weights.
- Smoke test validates server model identity plus a multimodal JSON response without temporarily activating candidate settings. Old reports must be regenerated.
- Review > VLM Review: type an optional keep/reject visual rule, then select Review keep/reject pattern (16 at a time). Click again for the next page; preview, approve or decline proposed exclusions. Explicit high-confidence decisions only; uncertain and kept detections stay unchanged. Exclusions are reversible output-only preferences, not false-positive training labels. Stale or duplicate proposals fail preflight.
- Normal VLM queue triage now passes typed rules, consumes explicit decisions rather than substring guesses, and avoids guessing when output is incomplete. Existing manual class/review controls remain.
- Clean-sample specificity/false-positive rate is explicitly unavailable when no clean examples exist; positive-only classification accuracy is not proof of false-positive rejection or calibrated precision. Actual reviewed clean datasets and physical runtime acceptance remain required.
- Verification: nine focused tests passed, including supplied/partial evaluation rejection, full mocked runtime evaluation, changed weights, threshold floor, output-only pattern exclusion and stale proposals. Syntax check 162 modules/3 embedded JS scripts. Earlier 18 VLM tests passed with local Windows raster DLL warnings. Live GPU, remote deployment and real held-out accuracy were not measured.

## [2.13.0.8] - cp0268 - Audit, final-map accuracy and operator guidance (2026-12-29)

- Fixed release-blocking duplicate mergeReviewedCorpus in bundled JS and missing state in the adjacent VLM component; all embedded scripts now parse.
- Corrected optional previous-scan chronology/status/job identity, class validation, same-class spatial matching, all-assets matching before retention, repeated-call ID safety. Unregistered raw frames cannot prove physical identity. Review Import includes explicit prior-scan compare/recheck and annotate-only actions.
- GeoJSON QC uses spatial STRtree indices instead of quadratic feature-pair scans; generic token/cookie redaction and blocking QC flags corrected.
- Batch accuracy aggregates pre-review polygon TP/FP/FN and class precision/recall/F1 across unique completed scored runs; observed confidence reliability bins report support and are diagnostic, not calibrated probabilities.
- Review > Exports > Final GeoJSON accuracy check compares actual exported polygons with independently hand-marked GeoJSON in EPSG:6933 using the existing one-to-one same-class IoU 0.50 matcher. Both inputs support declared CRS, require valid canonical issue classes and prediction confidence, and exclude layout/rejected features. Both Batch and final reports downloadable; instructions explain complete annotations, unseen sites, no leakage and distinction from pre-review scoring.
- Restored 30-minute successful detection upload expiry from requested earlier implementation, including owned raw ZIP inputs. Background minute checks preserve local originals, outputs, active/retryable jobs, in-progress uploads, shared/registered files and newer images; raw ZIP extraction caches not explicitly covered.
- Added separate no-Torch CI fast-test job, all-module syntax/Node check script and active-source version bump utility; full training/runtime CI remains separate and unchanged.

Verification: source Python 3.10 AST across all manifest Python files, production syntax and three bundled JS scripts passed. 23 targeted worker/retention/UI tests and 9 export tests passed; later field/upload/JS run 27 passed, one missing-defusedxml environment failure; rerun of field scorer excluding missing package 7 passed. Synthetic multi-asset temporal, idempotence, 999-feature indexed QC/redaction, actual final GeoJSON TP/FP/FN, aggregate/reliability and 30-minute raw archive/ortho cleanup passed. Windows raster dependency DLL and pyreadline cleanup warnings observed. No frozen tests altered; no full live CUDA/QGIS/host acceptance.

Outstanding: true independently validated per-class probability calibrator and confidence application, opt-in class-weight adaptation with leakage-safe training data, quantitative VLM-versus-human outcome audit, full operator preset workflow, explicit native GIS export (WGS84 is supported, reproject in GIS), frontend source splitting/API-based suite migration, full line-by-line verification, Cloudflare/Caddy live acceptance, and automatic inference-start temporal option wiring (manual Review action available). User deferred QGIS/website/future phases; preserve that scope. Prior-scan unmatched issues require evidence/human review; no automatic assertion of resolved status without current evidence.

## [2.13.0.7] — 2026-12-29 (`cp0267`) — Phase 2 GeoJSON Quality Engine, source-ZIP radiometric traceability & multi-scan reconciliation
- **`thermoai/geojson_quality.py`, `thermoai/export.py`:** added the dedicated Phase 2 **GeoJSON Quality Engine** shared across standard review export, automated `<site>_reviewed.geojson`, Batch Process, `ExportService`, and QGIS `/api/v1/plugin/jobs/{job_id}/geojson` (ring closure/self-intersection/area/WGS84 validation, canonical 41-class taxonomy check, class-aware duplicate suppression with `suppressed_duplicate_ids`, non-merging cross-class overlap flagging `cross_class_spatial_overlap`, signed-URL & credential redaction, per-feature `qc_status`/`qc_priority`/`qc_flags`, and honest `metadata.quality_engine.inspection_status`).
- **`thermoai/inference_paths.py`, `thermoai/radiometry.py`, `thermoai/obb.py`, `thermoai/inference.py`, `thermoai/inference_job_runner.py`, `thermoai/store.py`:** added per-member Images-ZIP archive lineage (`source_archive_name`, `source_archive_member`, `source_member_crc32`), sensor/calibration provenance (`inspect_radiometric_source_provenance`), multi-view `sampled_raw_frames` aggregation, and explicit uncalibrated reasons (`non_radiometric_colorized_or_rgb_jpeg`, `dji_rjpeg_sdk_unavailable`, etc.) without fabricating Celsius.
- **`thermoai/multiscan_reconciliation.py`, `thermoai/schemas.py`, `thermoai/routes/detection_actions.py`, `thermoai/vlm_trainer.py`:** implemented optional multi-scan previous-vector reconciliation across all 3 inference modes (`orthomosaic_only`, `orthomosaic_with_raw_fallback`, `standalone_thermal_batch`) and all 3 policy modes (`conservative_retain`, `annotate_only`, `verified_only_retain`) strictly gated to multi-scan sites, plus separate known-site temporal VLM evaluation (`evaluate_known_site_temporal_memory`).

## [2.13.0.6] — 2026-12-29 (`cp0266`) — Remote Host Workstation drive/folder browser & asset upload notifications
- **`thermoai/routes/workspace.py`, `thermoai/auth.py`, `thermoai/web/index.html`:** fixed `ReferenceError: get is not defined` in `browseProjectPath()` (`await api(...)`), eliminated the single-root `DataParentFolder` blocker, and added a multi-root **Host Workstation Filesystem** selector + direct path jump bar so remote browsers connected via Local Tunnel can browse all Host PC local drives (`C:\`, `D:\`, etc.), configured `Settings -> PATHS` folders, `Uploaded Files`, and `Application Home` for Training, VLM Training, Make Dataset, Model Weights, and Detection (while keeping `deploy_mode == 'hosted'` strictly jailed to `SOLARPV_DATA_ROOT` and granting `operator` role browse access).
- **`thermoai/web/index.html`, `thermoai/routes/chunked_uploads.py`:** added clear UI guidance distinguishing **Browse Host PC (`📁`)** from **Upload from this PC (`↑ Upload`)**, live `Hashing %` / `Uploading %` / `Verifying…` progress feedback, asset-specific start & completion toast notifications + persistent `✓ <Asset> uploaded` badges (`Orthomosaic`, `Raw Thermal Images ZIP`, `Raw Thermal Images Folder`, `Thermal Reflectance Map`, `Camera POS / Calibration`, `Model Weights`, `Master GeoJSON`, `Training Dataset Folder`), and `.yaml`/`.yml` support in folder & `.zip` dataset uploads.

## [2.13.0.5] — 2026-12-29 (`cp0265`) — Option 2 manual-tagging parity (GPS-nearest raw-frame ranking & independent H⁻¹ marker projection)
- **`thermoai/obb.py`, `thermoai/plugins/raw_frame_registration.py`, `thermoai/inference.py`, `thermoai/missed_diagnostics.py`, `thermoai/export.py`:** added canonical `polygon_geometric_centroid()` (origin-shifted shoelace geometric centroid) and `serialize_camera_pose_metadata()` (attaching validated `camera_x`/`camera_y`/`camera_crs`, WGS84 `camera_lon`/`camera_lat`, and `gps_position_source` onto Option 2 registration rows); upgraded `project_ortho_box_to_nearest_raw_frames()` to project the defect anchor independently through `H^-1` into original raw-image pixels (`marker_px`), reject out-of-bounds anchor projections, rank geometrically valid registered frames by metric/geodesic GPS distance (`gps_nearest_with_registration_validation`) with deterministic `registration_fallback` when GPS/CRS is absent or partial, preserve `top_k=4`, `HR-79` support-hull fallback, full-frame `crop_to_strip=False` rendering, and calibrated raw-frame radiometry.

## [2.13.0.4] — 2026-12-29 (`cp0264`) — Remote Local/Cloudflare Tunnel upload enablement & streaming SHA-256
- **`thermoai/api.py`, `thermoai/routes/system_integrations.py`:** fixed remote `POST`/`PUT` upload `403 Cross-origin requests are not permitted` behind Cloudflare / local reverse proxies by honoring `X-Forwarded-Proto` and `Cf-Visitor` HTTPS scheme across loopback, IPv4-mapped loopback (`::ffff:127.0.0.1`), and Hosted Docker proxy peers, plus live `docker_tunnel_hosts` registration without container restart.
- **`thermoai/web/index.html`:** replaced whole-file `await file.arrayBuffer()` in `computeFileSha256()` with an 8 MiB streaming SHA-256 implementation so multi-GB orthomosaics and `.zip` archives upload cleanly from remote client PCs without browser RAM crashes; filtered hidden OS metadata files (`.DS_Store`, dotfiles) during directory uploads; added `ChunkedUploadButton` (`Upload` / `Upload Folder`) next to `Browse` across Detect (Reflectance Map, Raw Thermal Folder/ZIP, Calibration/POS, Batch Folder) and Make Dataset (Orthomosaic, Issue GeoJSON, Batch Source Folder, Master GeoJSON).

## [2.13.0.3] — 2026-12-29 (`cp0263`) — Phase 1 VLM evaluation gate, registered deployment, rollback & codebase deduplication
- **Codebase deduplication (`thermoai/config.py`, `thermoai/training.py`, `thermoai/mcp_vlm_eval.py`, `thermoai/copilot_sequence_supervisor.py`, `thermoai/vlm_review.py`, `thermoai/training_live_metrics.py`, `thermoai/filesystem.py`, `thermoai/worker_runtime.py`, `thermoai/training_worker_runtime.py`, `thermoai/api.py`):** consolidated dataset YAML parsing into `config.parse_dataset_yaml_text`, delegated `mcp_vlm_eval` site splitting to `vlm_corpus_collector.build_site_level_vlm_splits`, unified `_opt_float` into `config.optional_finite_float` (`0` structural AST duplicate functions >=6 lines across all 160 production `.py` files), routed `training_live_metrics._atomic_write_json` through `core.filesystem.atomic_write_bytes`, unified worker DB path jailing into `filesystem.resolve_jailed_worker_database_paths`, and replaced inline file SHA-256 chunking in `api.py` with `core.hashing.sha256_file`.
- **Phase 1 VLM evaluation, promotion, smoke test & rollback (`thermoai/vlm_trainer.py`, `thermoai/routes/vlm_training.py`, `thermoai/web/index.html`):** added `evaluate_heldout_workspace()` (reusing `mcp_vlm_eval.evaluate_model_predictions` with technology/unseen-site breakdowns, honest positive-only specificity reporting, and `acceptance_gate`), `promote_trained_model()` (enforcing weight integrity + evaluation gate + real image-based `ai_provider.chat` smoke test before activating in `SettingsStore['VLM']`, keeping prompt-only Ollama wrappers strictly separate from fine-tuned weights and keeping YOLO weights untouched), and `rollback_previous_model()` (`LOAD PREVIOUS MODEL`).

## [2.13.0.2] — 2026-12-29 (`cp0262`) — Unified cumulative VLM corpus consolidation & hosted local-storage fix
- **`thermoai/vlm_trainer.py`, `thermoai/hybrid_pipeline.py`, `thermoai/mcp_vlm_eval.py`, `thermoai/schemas.py`, `thermoai/routes/vlm_training.py`, `thermoai/web/index.html`:** unified local multi-site YOLO OBB dataset conversion and cursor-paged human-approved positive detections into one deduplicated corpus (`merge_reviewed_corpus=True` default) with single-pass `site_id` train/held-out-eval splitting, pre-consolidation `raw_yolo_class_index` preservation on unedited positive reviews, authoritative `data.yaml`/`export_manifest.json` technology resolution (with stdlib YAML fallback), `[0, 1000]` `bbox_2d` grounding, unlimited readiness pagination (`AUD-02`), and `consolidated_corpus_report.json`.
- **`thermoai/auth.py`:** `tenant_allows_storage_uri()` keeps remote `s3://`/`gs://`, `tenants/<id>/`, `projects/<id>/`, and foreign-project-linked assets fail-closed while allowing jailed tenant-neutral `SOLARPV_DATA_ROOT` local objects for authenticated non-default JWT principals.
- **`docs/CANONICAL_DOCS_INDEX.md` & release metadata:** synchronized all 17 versioned manifests, launchers, `BUILD_INFO_v2.13.0.2.json`, `PROJECT_STATE.json`, and `FILE_MANIFEST.json` to `2.13.0.2` (`cp0262`).

## [2.13.0.1] — 2026-12-29 (`cp0261`) — Audit fixes
- **`thermoai/web/index.html`:** replaced undefined `text-muted-foreground` class with the defined `--text-muted` token.
- **`pyproject.toml`:** `image` extra now pins Pillow by Python version (`<3.11` → 12.x, `>=3.11` → 13.x) as the startup contract requires.
- **`thermoai/api.py`, `thermoai/auto_vlm_review.py`, `thermoai/plugins/raw_frame_registration.py`:** removed three redefined-while-unused local imports (`FIELDS`, `math`, `closing`).
- **Tests:** MCP allowlist test now includes `solarpv_project_maintenance`; accelerator-reservation stub covers the `vlm_training` job kind.
- **Version/doc sync:** bumped to `2.13.0.1`; added version headings to CHANGELOG/PROJECT_AUDIT/STATUS/TEST_RESULTS.

# Checkpoint 260 - HelioRise v2.13.0.0 (2026-12-29)

Three local corrections: local training input UI scope/payload; dataset manifest class-name mapping preserves source indices/names and avoids mislabelling; repeated dated scans group under one site, separate scan IDs and disjoint site-level validation. Preserved the newer GitHub README changes from 39a02938cbd8c63beac7660468f4071e096e5a27.

Verification: 3 targeted UI/MCP tests passed; Python and JS syntax verified; synthetic 6 images, 2 sites, 3 inspections, remapped hotspot class and disjoint train/eval site grouping passed. cp0259 prior targeted suite 59 passed. Live GPU training/deployment/rollback and remote hosted acceptance NOT performed. Tests frozen.

Scope: user confirms multi-site local training and consolidation only; Phases 2 QGIS, 3 website, 4 future extensions deferred; optional previous-scan issue-vector reconciliation stays last. Actual model evaluation and promotion/rollback still pending. Local YOLO dataset and reviewed detections currently use separate training source choices (not one merged corpus); further cumulative consolidation remains open.

# Checkpoint 259 - HelioRise v2.13.0.0 (2026-12-29)

Nine local implementation units (21 across cp0258-0259):
- Windows SQLite pooled-handle restore cleanup
- Authoritative local prior-scan site-memory retrieval and provenance
- Durable FIFO VLM/shared GPU dispatch and cancellation
- Positive-only reviewed source with cursor-paged full lineage/deduplication
- Site-held-out evaluation and checkpoint retention
- Streaming unlimited local YOLO-to-VLM conversion
- Local multi-site dataset UI/route/workspace integration
- Artifact integrity gate and candidate-only manifest
- Explicit interrupted LLaMA-Factory checkpoint resume

59 targeted tests passed; Python 3.10 AST and inline Node JavaScript checks passed. Independent synthetic site reference/withdrawal, FIFO, and local two-site SFT workspace probes passed. Frozen tests unchanged. Full suite blocked locally by missing defusedxml; actual GPU training, resume, evaluation and deployment acceptance not performed. Parent CI and Security workflows were cancelled, not passed.

Next: Phase 1 real model evaluation, registered deployment, rollback, restart and target-host acceptance; residual CI/audit. Phase 2 QGIS explicitly deferred by user on 2026-12-29; Phase 3 website and Phase 4 future extensions deferred. Optional previous-scan issue-vector reconciliation (all three modes; only multi-scan) to be implemented last, conservatively retaining unverified issues. HR98 remains deferred. MCP source rewrite not a priority.

# Current checkpoint - HelioRise v2.12.0.0 / cp0258 (2026-12-29)

12 completed local implementation/fix units: raw YOLO provenance; positive corpus trust/correction withdrawal; per-asset corpus attribution; shared durable VLM accelerator admission; LoRA parameter fidelity; restrictive symlink diagnostics; Pillow constraint; Callable import; pending queue heading; disk preflight ordering; NoData validity; durable job-event ordering and terminal handshake. Trusted site-memory snapshot foundation also verified; actual retrieval, full GPU queue dispatch, live backend validation and Phase 2 remain open.

Latest batch: 45 passed (job event, inference worker runtime, worker control). Local site-memory revision/withdrawal and equal-timestamp SQLite event ordering independent probes passed. Prior targeted batches: 35, 47 (2 skipped), 8 and 10 tests passed (overlapping suites). Full local collection blocked by absent defusedxml; rasterio DLL warning observed. Baseline GitHub Security failed and CI reported Ubuntu 15 / Windows 23 failures; residual issues and fresh CI remain open. No GPU training initiated; tests/ unchanged.

Earlier checkpoint records follow.

# HelioRise 2.11.1.1 · Checkpoint cp0257

Current checkpoint: `HelioRise_v2.11.1.1_cp0257.zip` (parent `HelioRise_v2.11.0.0_cp0256.zip`, SHA-256 `95970188f2af5d70697431f475b2334ad1174134d7675dd295b9843a35916797`).

Version Incremented (`v2.11.0.0` -> `v2.11.1.1`) & Completed `CP255-P1-U2` (Multi-Site Discovery, Site/Scan UUID Resolver & Positive-Only Incremental VLM Collector):
- **Version Sync (`v2.11.1.1`):** Updated all `17` authoritative manifests, launchers, installers, HTTP User-Agent, `BUILD_INFO_v2.11.1.1.json`, and tracking records; `run_preflight()` passes `version_consistency`.
- **`thermoai/vlm_corpus_collector.py` (`AUD-01`, `AUD-02`, `AUD-03`, `AUD-04`, `AUD-25`, `AUD-29`):** Implemented deterministic local `site_id`/`scan_id` resolution, zero-renaming multi-site dataset discovery, idempotent strictly `positive_only=True` corpus capture (operationally excluding rejections + reserving inactive `negatives_staging.jsonl`), unlimited cursor-paged SQLite ingestion (`collect_from_store_paginated`), and zero-leakage site-level train/val splits (`build_site_level_vlm_splits`).
- **Plug-and-Play Integration (`thermoai/connectors/registry.py`, `thermoai/inference_job_runner.py`):** Registered `site_vlm_collector` (`TrainingAdvisorConnector`, lazy-loaded, toggleable) and wired fault-isolated non-blocking capture after inference persistence (`0` CC growth on `run_detection_job`).
- **Verification & Next:** `3/3` permitted sandbox checks PASS (`tests/` untouched per Section 19). Next: reply `continue` for `cp0258` (`CP255-P1-U3`: pre-consolidation raw class capture, automatic local site memory & shared GPU reservation for VLM training), or confirm `DECISION-03`.
