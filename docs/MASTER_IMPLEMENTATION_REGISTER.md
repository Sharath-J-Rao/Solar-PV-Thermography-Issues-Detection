# Checkpoint 280 - HelioRise v2.13.0.20 (2026-12-29)

- **`CP0280-NO2-DEFAULT-SELECTION`:** Set UI `#detInferMode` default to `orthomosaic_with_raw_fallback` (`2. Raw primary + orthomosaic gap-fill`).
- **`CP0280-SENSEHAWK-PAIRED-QGIS-CONTRACT`:** Added `PluginDetectRequest` SenseHawk paired resource validation, inline calibration sidecar persistence, idempotency, and GeoJSON provenance.
- **`CP0280-B1-20-T-EPOCH-RECONCILIATION`:** Added `_reconcile_completed_training_metadata()` recording requested/CSV/trainer epochs, stop reason, and checkpoint SHA-256 hashes.
- **`CP0280-VLM-EXTENSIBLE-SCHEMA-AND-MACRO-STAGE`:** Added `sample_type='positive'`, `provenance_tier`, `module_technology_display`, `class_by_technology`, and `_run_optional_vlm_macro_stage()`.
- **`DECISION-SECRET-STORE`:** User confirmed (`current config is ok`) keeping encrypted-on-disk Fernet `SecretStore` for provider API keys.

# Checkpoint 279 - HelioRise v2.13.0.19 (2026-12-29)

- **`CP0279-FULL-AUDIT-REMEDIATION`:** Resolved two-level `HR-98` fast/deep + latency budget + partial status, cross-tenant `/actions/execute` guards, `ConnectorRegistry` instance/protocol/healthcheck conformance, `HeadlessAPIRouter` fallback, JSON-in-YAML fallback, and `test_v2_9_67_38` `DECISION-03` assertion.

# Checkpoint 278 - HelioRise v2.13.0.18 (2026-12-29)

- **`HR-98-VLM-MACRO-SCANNER` / `HR-130-VLM-MACRO-SCANNER`:** Implemented `thermoai/vlm_macro_scan.py`, `ai_provider.chat(json_mode=True)`, `store.record_vlm_macro_detections()`, `VLMMacroScanRequest`, `POST /api/v1/vlm/scan-macro`, `vlm_macro_scanner` connector, and UI **Scan Macro** + `preview_data_url` approval cards.

# Checkpoint 277 - HelioRise v2.13.0.17 (2026-12-29)

- **`DECISION-03-AUD01-POSITIVE-ONLY-VS-FROZEN-TEST`:** Closed — `VLMTrainingManager.prepare_workspace()` defaults to `positive_only=True`.
- **`REM-01A-THIN-BAT-WRAPPERS`:** Closed — single-source `Install_Component.ps1` (`try/finally` mutex release) + 7 thin `Install_*_Components.bat` wrappers.
- **`REV33-CANVAS-01-60FPS-AND-SPLIT-BUNDLE`:** Closed — 60fps `requestAnimationFrame` pan throttling + GPU `willChange: transform`.
- **`CP0277-PRODUCTION-HARDENING`:** Added `Permissions-Policy`, hosted HTTPS HSTS, `score-exported-geojson` reviewer RBAC, `Dockerfile` `cu128` parity, and `PEND-09` Clean Sweeps 1 & 2.

# Checkpoint 276 - HelioRise v2.13.0.16 (2026-12-29)

- **`CP0276-FULL-AUDIT-10-BUG-FIXES`:** Resolved all 10 production bugs caught during full-ZIP audit.
- **`CP0276-TEST-SUITE-MODERNIZATION`:** Removed obsolete `test_webapp_audit_2963.py`, hardened 3 brittle tests, and added 5 comprehensive new test suites.

# Checkpoint 275 - HelioRise v2.13.0.15 (2026-12-29)

- **`CP0275-AUD16-MISSING-MODULE-GAPS`:** Added gated `discover_missing_module_gaps()` and `POST /api/v1/detect/{job_id}/discover-missing-modules`.
- **`CP0275-AUD21-IDEMPOTENT-JOB-AND-BATCH-RESUME`:** Added `POST /api/v1/detect/{job_id}/resume`, `POST /api/v1/detect/batch-folder-job/{batch_id}/resume`, and UI **Resume Interrupted** control.
- **`CP0275-AUD27-DEPLOYMENT-PROFILE-MATRIX`:** Added `get_deployment_profile_matrix()`, `GET /api/v1/system/deployment-profiles`, `docker-compose.local-host.yml`, and `docker-compose.cloud-host.yml`.

# Checkpoint 274 - HelioRise v2.13.0.14 (2026-12-29)

- **`CP0274-QGIS-SERVER-CONTRACT`:** Added `/api/v1/plugin/jobs/{job_id}/quality-report`, `/review-batch`, and enriched `/manifest` & `/jobs/{job_id}`.
- **`CP0274-BATCH-FEEDBACK-UI-API`:** Added `GET /api/v1/detect/batch-feedback`, `POST /reset`, and live Batch Folder feedback/calibration panel.
- **`CP0274-MULTISCAN-RECONCILE-UI`:** Wired optional multi-scan reconciliation switch, policy selector, and prior GeoJSON input into Detect Run Setup.
- **`CP0274-PORTAL-SINK-AND-GPU-TRAINING-OVERLAY`:** Added `company_website_sink` (`ExportSinkConnector`) and `docker-compose.gpu-training-worker.yml` (`AUD-22`).

# Checkpoint 273 - HelioRise v2.13.0.13 (2026-12-29)

- **`CP0273-CP0272-AUDIT-REMEDIATION`:** Restored CI cyclomatic-complexity & doc-sync gates, fixed `batch_feedback` 0.0-ECE/NaN/atomic-write/lock/dedup defects, wired worker Batch Folder Queue feedback persistence, and eliminated GeoJSON calibration metadata bloat with QGIS parity.

## [2.13.0.12] - cp0272 - Windows and static regression repairs (2026-12-29)

- Preserved CP0271 batch feedback, calibration and training boost. Restored all manifest-listed source files from the GitHub revision and verified hashes before edits.
- Canonicalize replay supervision path keys and reject conflicting aliases; correct Windows VLM secret-store fixtures to use the actual folder/name API; close the PyCOLMAP fake SQLite connection before temporary directory cleanup. Remove the remaining reported unused variable.
- Request patched setuptools >=84.1.0 in dependency-audit profile installation; the resolver and pip check must still pass. Pillow CVE-2026-137940 has no patched version at this checkpoint; security gate remains enabled.
- Local verification: 10 focused tests passed (replay, VLM modes and CP0271 batch feedback). PyCOLMAP test collection blocked locally by missing defusedxml; Windows CI must verify the fixture fix. Full mypy and CI remain unverified.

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

# Checkpoint 267 - HelioRise v2.13.0.7 (2026-12-29)

- **`CP0267-GEOJSON-QUALITY-ENGINE` (`AUD-19`):** Implemented `thermoai/geojson_quality.py` and wired into `build_inference_geojson` & `ExportService.export_geojson`.
- **`CP0267-SOURCE-ZIP-RADIOMETRIC-TRACEABILITY`:** Implemented Images-ZIP member CRC32/relpath lineage + sensor/decoder provenance & honest uncalibrated reporting.
- **`CP0267-OPTIONAL-MULTISCAN-RECONCILIATION-AND-TEMPORAL-EVAL`:** Implemented `thermoai/multiscan_reconciliation.py` across all 3 inference modes & all 3 policy modes + `evaluate_known_site_temporal_memory`.

# Checkpoint 266 - HelioRise v2.13.0.6 (2026-12-29)

- **`CP0266-REMOTE-HOST-BROWSER-AND-UPLOAD-UX`:** Fixed `browseProjectPath` `api()` call, added multi-root/local-drive Host Workstation browsing for remote Training & Detection, and added live progress % + asset-specific upload labels, toasts, and confirmation badges.

# Checkpoint 265 - HelioRise v2.13.0.5 (2026-12-29)

- **`CP0265-OPTION2-GPS-NEAREST-AND-MARKER-PARITY`:** Implemented `polygon_geometric_centroid`, `serialize_camera_pose_metadata`, metric/WGS84 geodesic GPS-nearest eligible raw-frame ranking, independent `H^-1` anchor projection, out-of-bounds rejection, and backward-compatible `raw_image_markers` metadata.

# Checkpoint 264 - HelioRise v2.13.0.4 (2026-12-29)

- **`CP0264-REMOTE-TUNNEL-UPLOADS`:** Fixed remote tunnel/proxy HTTPS `Origin` upload check, live Docker tunnel host allowlist, streaming 8 MiB client SHA-256, and full UI `Upload`/`Upload Folder` buttons across Detect & Make Dataset.

# Checkpoint 263 - HelioRise v2.13.0.3 (2026-12-29)

- **`CP0263-CODEBASE-DEDUPLICATION`:** Unified YAML parser, site-level splitter, `optional_finite_float`, atomic metrics writer, worker DB path jailer, and `sha256_file` usage (`0` structural AST duplicates >=6 lines).
- **`CP0263-VLM-EVAL-PROMOTE-ROLLBACK`:** Implemented `evaluate_heldout_workspace`, `promote_trained_model` with multimodal image smoke test & prompt-only rejection, and `rollback_previous_model` in `VLMTrainingManager` + routes + VLM Studio UI.

# Checkpoint 262 - HelioRise v2.13.0.2 (2026-12-29)

- **`CP0262-UNIFIED-VLM-CORPUS`:** Unified multi-site local YOLO + reviewed positive VLM consolidation, raw-class SFT preservation & `consolidated_corpus_report.json`.
- **`CP0262-HOSTED-LOCAL-STORAGE-TENANT`:** Fixed hosted local-root `tenant_allows_storage_uri` false 403 while keeping remote/cross-tenant paths fail-closed.
- **`CP0262-AUD02-READINESS-PAGINATION` & `CP0262-CI-DOC-SYNC`:** Unlimited cursor-paged readiness scan and `docs/CANONICAL_DOCS_INDEX.md` CI gate alignment.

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

# Cycle 258 - HelioRise v2.12.0.0 / cp0258 (2026-12-29)

12 completed local implementation/fix units: raw YOLO provenance; positive corpus trust/correction withdrawal; per-asset corpus attribution; shared durable VLM accelerator admission; LoRA parameter fidelity; restrictive symlink diagnostics; Pillow constraint; Callable import; pending queue heading; disk preflight ordering; NoData validity; durable job-event ordering and terminal handshake. Trusted site-memory snapshot foundation also verified; actual retrieval, full GPU queue dispatch, live backend validation and Phase 2 remain open.

Latest batch: 45 passed (job event, inference worker runtime, worker control). Local site-memory revision/withdrawal and equal-timestamp SQLite event ordering independent probes passed. Prior targeted batches: 35, 47 (2 skipped), 8 and 10 tests passed (overlapping suites). Full local collection blocked by absent defusedxml; rasterio DLL warning observed. Baseline GitHub Security failed and CI reported Ubuntu 15 / Windows 23 failures; residual issues and fresh CI remain open. No GPU training initiated; tests/ unchanged.

Earlier checkpoint records follow.

## Cycle 257 (`v2.11.1.1` / `cp0257`) — Version Bump `v2.11.1.1` & `CP255-P1-U2` Multi-Site Positive-Only VLM Collector
- `VERSION-BUMP-V2.11.1.1` | 17 versioned manifests, launchers, installers & docs | Incremented application version from `v2.11.0.0` to `v2.11.1.1` cleanly | Implemented and verified (Preflight)
- `CP255-P1-U2-MULTISITE-DISCOVERY-AND-POSITIVE-ONLY-VLM-COLLECTOR` | `thermoai/vlm_corpus_collector.py`, `thermoai/connectors/registry.py`, `thermoai/inference_job_runner.py`, `.github/workflows/ci.yml` | Implemented deterministic site/scan UUID resolver, multi-site discovery, idempotent positive-only Batch-to-VLM collector, unlimited cursor-paged SQLite ingestion, site-level splits & Plug-and-Play `site_vlm_collector` registration | Implemented and verified (sandbox runtime + static contracts)

## Cycle 256 (`v2.11.0.0` / `cp0256`) — CP255 Phase 0 Revalidation, Plug-and-Play Map & VLM Fixes (`AUD-06`, `AUD-07`, `AUD-12`)
- `CP255-P0-REVALIDATION-REGISTER` | `docs/CP255_REVALIDATION_REGISTER.md` | Revalidated all 29 historical CP0252 `AUD-01..29` items against live `cp0255` source | Completed and verified
- `CP255-P0-PLUG-AND-PLAY-MAP` | `docs/PLUG_AND_PLAY_CONNECTOR_MAP.md` | Mapped all 8 registered `module_id`s in `thermoai/connectors/registry.py` (`KEEP/FIX/EXTEND/ADD/DEFER`) | Completed and verified
- `CP255-AUD-06-VLM-HIERARCHY-WHITELIST` | `thermoai/auto_vlm_review.py` | Added parent-to-child VLM reclassification whitelist & `raw_yolo_class_*`/`module_technology` stamps | Implemented and verified (sandbox runtime)
- `CP255-AUD-07-STRICT-VLM-TECH-CONTEXT` | `thermoai/auto_vlm_review.py` | Added `normalize_vlm_technology_context()` (`thin_film`/`crystalline_silicon`/`mixed`/`unknown`, zero guessing) | Implemented and verified (sandbox runtime)
- `CP255-AUD-12-OLLAMA-MODELFILE-TAXONOMY` | `thermoai/vlm_trainer.py` | Replaced conflicting YOLO consolidation instruction in `Modelfile.ollama` with detailed 41-class taxonomy guidance | Implemented and verified (sandbox check)

## Cycle 255 (`v2.11.0.0` / `cp0255`) — Port `BUG-255-01` Canvas Fix & YOLOE-26 6-Priority Recovery Hardening
- `BUG-255-01-REVIEW-CANVAS-VIEWPORT-HD-OVERLAY` | `thermoai/web/index.html` | Ported crisp 1:1 DPR viewport-space Review `<canvas>` overlay outside CSS `scale(zoom)` into `v2.11.0.0` | Implemented and verified (sandbox math/DOM/contracts)
- `YOLOE-REC-01..06` | `thermoai/yoloe_pass2.py`, `thermoai/settings.py`, `thermoai/inference_job_runner.py`, `thermoai/missed_geojson_import.py` | Implemented all 6 YOLOE-26 Pass-2 priorities (spatially dispersed ΔT-aware exemplars, configurable prompts/class=5 + 25-slot canvas, strict candidate OBB validation, global confidence-sorted cross-tile dedup, synced post-YOLOE detection counters, and `evaluate_yoloe_recovery_metrics()` Recovery Recall + FP rate) | Implemented and verified (sandbox runtime + static contracts)

## Cycle 254 (`v2.11.0.0` / `cp0254`) — Minor Version Bump `v2.11.0.0` & User-Confirmed `DECISION-01` / `DECISION-02`
- `DECISION-01-CLOSED-MCP-8MB` | `thermoai/mcp_server.py`, `tests/test_mcp_server.py` | Retained `8 MiB` MCP cap & updated authorized test expectation to `8 MiB + 1` | Implemented and verified (sandbox runtime; WS14 pytest pending)
- `DECISION-02-CLOSED-SSE-UI-TEST-AND-RAW-DOCSTRING` | `tests/test_vlm_review_ui.py`, `tests/test_v2_9_68_9_cp0108_training_hang_cancel_and_scheduler_layout.py` | Updated Node 20+ UI lifecycle test for SSE-first + polling fallback & fixed `\:` docstring `SyntaxWarning` | Implemented and verified (sandbox static; WS14 Node 20+ pending)
- `VERSION-BUMP-V2.11.0.0` | 17 versioned files + `BUILD_INFO_v2.11.0.0.json` + `thermoai/core/http_client.py` | Incremented minor version `v2.10.0.0` -> `v2.11.0.0` and verified Preflight + UI bootstrap | Implemented and verified (sandbox runtime)

## Cycle 253 (`v2.10.0.0` / `cp0253`) — Senior Diff Review (`v2.9.68.10` vs `cp0252`) & 3 High-Severity Fixes
- `BUG-253-01-STANDALONE-SQLITESTORE-CRASH` | `thermoai/standalone_runner.py` | Fixed invalid run mode `"inference"` & 0-asset persistence guard when backed by real `SQLiteStore` | Implemented and verified (sandbox runtime)
- `BUG-253-02-SQLITE-DEAD-THREAD-POOL-LEAK` | `thermoai/store.py` | Added thread-local `weakref.finalize` eviction + dead-thread reaping in `SQLiteStore.connect()` (0 leaked FDs/caches) | Implemented and verified (sandbox runtime)
- `BUG-253-03-AUTO-VLM-NAN-AND-BAD-CLASS-CRASH` | `thermoai/auto_vlm_review.py` | Blocked `NaN`/non-finite confidence gate bypass and guarded invalid/out-of-taxonomy `target_class_index` | Implemented and verified (sandbox runtime)
- `SENIOR-DIFF-REVIEW-V296810-VS-CP0252` | `SENIOR_DIFF_REVIEW.md` | Full line-cited diff review comparing `HelioRise_v2.9.68.10-Working.zip` vs `cp0252` (correctness, efficiency, relocation vs simplification, regressions) | Completed and bundled

## Cycle 252 (`v2.10.0.0` / `cp0252`) — `AUDIT-FOLLOWUP-04` Wave 4: `radiometry.py` & `vlm_service.py` Decomposition
- `REM-01C-RADIOMETRY-STAGE-EXTRACT-W4` | `thermoai/radiometry.py`, `.github/workflows/ci.yml` | Extracted 2 top-level stage helpers from `measure_reflectance_map_temperatures` (`377->272` LOC, CC `163->115`) & ratcheted CI ceiling | Implemented and verified (sandbox runtime + static contracts)
- `REM-01C-VLM-CHAT-STAGE-EXTRACT-W4` | `thermoai/vlm_service.py`, `.github/workflows/ci.yml` | Extracted 2 top-level stage helpers from `handle_standalone_vlm_chat` (`434->293` LOC, CC `152->94`) & ratcheted CI ceiling | Implemented and verified (sandbox runtime + static contracts)

## Cycle 251 (`v2.10.0.0` / `cp0251`) — Post-Wave-3 Independent Clean Verification Sweep #2 (`PEND-09` CLOSED `2/2`)
- `PEND-09-POST-WAVE3-CLEAN-SWEEP-2-CP0251-CLOSED` | Whole codebase (sandbox scope) | Second consecutive zero-change post-Wave-3 clean verification sweep (`8/8` permitted sandbox checks PASS, `0` new actionable defects; `tests/` untouched per Section 19) | Verified (`2/2` CLOSED; WS14 full pytest/CUDA/linters pending)

## Cycle 250 (`v2.10.0.0` / `cp0250`) — Post-Wave-3 Independent Clean Verification Sweep #1 (`PEND-09` `1/2`)
- `PEND-09-POST-WAVE3-CLEAN-SWEEP-1-CP0250-PASSED` | Whole codebase (sandbox scope) | Zero-change post-Wave-3 clean verification sweep #1 (`8/8` permitted sandbox checks PASS, `0` new actionable defects; `tests/` untouched per Section 19) | Verified (`1/2`, WS14 full pytest/CUDA/linters pending)

## Cycle 249 (`v2.10.0.0` / `cp0249`) — `AUDIT-FOLLOWUP-04` Wave 3: `import_missed_issues_from_geojson` Decomposition
- `REM-01C-MISSED-GEOJSON-STAGE-EXTRACT-W3` | `thermoai/missed_geojson_import.py`, `.github/workflows/ci.yml` | Extracted 4 top-level stage helpers from `import_missed_issues_from_geojson` (`1154->648` LOC, CC `439->221`) & ratcheted CI ceiling | Implemented and verified (sandbox runtime + static contracts)

## Cycle 248 (`v2.10.0.0` / `cp0248`) — Post-Wave-2 Independent Clean Verification Sweep #2 (`PEND-09` CLOSED `2/2`)
- `PEND-09-POST-WAVE2-CLEAN-SWEEP-2-CP0248-CLOSED` | Whole codebase (sandbox scope) | Second consecutive zero-change post-Wave-2 clean verification sweep (`8/8` permitted sandbox checks PASS, `0` new actionable defects; `tests/` untouched per Section 19) | Verified (`2/2` CLOSED; WS14 full pytest/CUDA/linters pending)

## Cycle 247 (`v2.10.0.0` / `cp0247`) — Post-Wave-2 Independent Clean Verification Sweep #1 (`PEND-09` `1/2`)
- `PEND-09-POST-WAVE2-CLEAN-SWEEP-1-CP0247-PASSED` | Whole codebase (sandbox scope) | Zero-change post-Wave-2 clean verification sweep #1 (`8/8` permitted sandbox checks PASS, `0` new actionable defects; `tests/` untouched per Section 19) | Verified (`1/2`, WS14 full pytest/CUDA/linters pending)

## Cycle 246 (`v2.10.0.0` / `cp0246`) — `AUDIT-FOLLOWUP-04` Wave 2: `prepare_virtual_dataset` & `run_detection_job` Decomposition
- `REM-01C-PREPARE-DATASET-STAGE-EXTRACT-W2` | `thermoai/training.py`, `.github/workflows/ci.yml` | Extracted 6 top-level stage helpers from `prepare_virtual_dataset` (`1467->1250` LOC, CC `504->407`) & ratcheted CI ceiling | Implemented and verified (sandbox runtime + static contracts)
- `REM-01C-INFERENCE-RUNNER-STAGE-EXTRACT-W2` | `thermoai/inference_job_runner.py`, `.github/workflows/ci.yml` | Extracted 3 top-level stage helpers from `run_detection_job` (`1253->1172` LOC, CC `358->328`) & ratcheted CI ceiling | Implemented and verified (sandbox runtime + static contracts)

## Cycle 245 (`v2.10.0.0` / `cp0245`) — `AUDIT-FOLLOWUP-04` Wave 1: Training Runner Decomposition & CI Complexity Gate
- `REM-01C-TRAIN-RUNNER-STAGE-EXTRACT-W1` | `thermoai/training_job_runner.py` | Extracted 6 top-level stage helpers from `execute_training_job` (`2112->1805` LOC, CC `663->556`) preserving 100% behavior & frozen test contracts | Implemented and verified (sandbox runtime + static contracts)
- `CI-COMPLEXITY-GATE-01` | `.github/workflows/ci.yml` | Wired automated AST McCabe cyclomatic complexity ceiling gate across all 7 tracked Audit §4.2/§8 hotspots | Implemented and verified (sandbox check)

## Cycle 244 (`v2.10.0.0` / `cp0244`) — Post-`cp0242` Independent Re-Audit Sweep #2 (`PEND-09` CLOSED `2/2`)
- `PEND-09-POST-CP0242-REAUDIT-SWEEP-2-CP0244-CLOSED` | Whole codebase (sandbox scope) | Second consecutive zero-change independent re-audit sweep (`8/8` permitted sandbox checks PASS, `0` new actionable defects; `tests/` untouched per Section 19) | Verified (`2/2` CLOSED; WS14 full pytest/CUDA/linters pending)

## Cycle 243 (`v2.10.0.0` / `cp0243`) — Post-`cp0242` Independent Re-Audit Sweep #1 (`PEND-09` `1/2`)
- `PEND-09-POST-CP0242-REAUDIT-SWEEP-1-CP0243-PASSED` | Whole codebase (sandbox scope) | Zero-change independent re-audit sweep #1 (`8/8` permitted sandbox checks PASS, `0` new actionable defects; `tests/` untouched per Section 19) | Verified (`1/2`, WS14 full pytest/CUDA/linters pending)

## Cycle 242 (`v2.10.0.0` / `cp0242`) — Cancellation Propagation & Silent-Except Observability (`BUG-242-01`..`02`)
- `BUG-242-01-CANCELLATION-PROPAGATION-SEVEN-SITES` | `thermoai/{inference,radiometry,inference_job_runner,yoloe_pass2}.py` | Re-raised `InferenceCancelled` (and added post-phase cancellation checks) across all 7 broad `except Exception:` blocks | Implemented and verified (sandbox runtime + AST quicktest)
- `BUG-242-02-SILENT-EXCEPT-OBSERVABILITY` | 8 pipeline modules | Added structured `logging.getLogger(__name__).debug(..., exc_info=True)` to 8 silent `except Exception: return` handlers | Implemented and verified (sandbox check)

## Cycle 241 (`v2.10.0.0` / `cp0241`) — Targeted Audit Fixes & Frontend XSS Audit (`BUG-241-01`..`04`)
- `BUG-241-01-MISSED-DIAGNOSTICS-ADAPTER-LOAD` | `thermoai/missed_diagnostics.py` | Replaced nonexistent `adapter.load()`/`load_Inference_model()` with `adapter.build_model(wp, strict_variant=False)` + `finally: adapter.close()` + warning log | Implemented and verified (sandbox quicktest)
- `BUG-241-02-IPV6-LOOPBACK-PROVIDER-URL` | `thermoai/ai_provider.py` | Checked `ip_obj.is_loopback` before `ip_obj.is_reserved` so `http://[::1]:8080/v1` works while keeping SSRF blocks intact | Implemented and verified (sandbox quicktest)
- `BUG-241-03-MISSING-TYPE-IMPORTS-AND-README-SYNC` | `thermoai/retention.py`, `thermoai/routes/detection_exports.py`, `README.md` | Added `TYPE_CHECKING` `SQLiteStore` import, added `Request` FastAPI import, and synced `README.md` to `v2.10.0.0` | Implemented and verified (sandbox check)
- `BUG-241-04-FRONTEND-XSS-AUDIT-AND-WINDOW-OPEN` | `thermoai/web/index.html` | Completed `AUDIT-FOLLOWUP-03` XSS scan (`0` first-party `dangerouslySetInnerHTML`/`innerHTML`/`eval`/`document.write`/`javascript:` sinks) and hardened `window.open()` with `noopener,noreferrer` | Implemented and verified (sandbox scan)

## Cycle 240 (`v2.10.0.0` / `cp0240`) — Deep Security Reviews (`AUDIT-FOLLOWUP-01` & `02` — `BUG-240-01`..`03`)
- `BUG-240-01-MCP-PARENT-FOLDER-JAIL-HARDENING` | `thermoai/mcp_data_access.py` | Closed plural/schema path-key bypasses, `PUT /api/v1/settings` early-return & credential gaps, UNC/device/null/drive-relative attacks, and blocked host-mutation endpoints | Implemented and verified (sandbox security quicktest)
- `BUG-240-02-SYSTEM-INTEGRATIONS-PORT-AND-ENV-INJECTION` | `thermoai/routes/system_integrations.py` | Validated `1..65535` tunnel port before `cloudflared` subprocess and blocked CR/LF/NUL `.env` injection in `save_cloud_storage_env()` | Implemented and verified (sandbox check)
- `BUG-240-03-VLM-ACTION-BOUNDARY-HARDENING` | `thermoai/vlm_service.py` | Added strict int/polygon validation, 2,000-item batch caps, pre-consume job/changes checks, and technology-exclusion validation in `execute_vlm_approved_action()` | Implemented and verified (sandbox quicktest)

## Cycle 239 (`v2.10.0.0` / `cp0239`) — Independent Audit Remediation (`BUG-239-01`..`04`)
- `BUG-239-01-FEEDBACK-DEDUP-SIGNATURE-CRASH` | `thermoai/training_job_runner.py` | Fixed `deduplicate_reviewed_feedback_keep_latest()` 2-arg `TypeError` crash on `include_reviewed=True`; now deduplicates `review_root` and `tp_root` separately | Implemented and verified (sandbox quicktest + interprocedural AST scan)
- `BUG-239-02-YOLOE-DOWNLOAD-TIMEOUT-KWARG-CRASH` | `thermoai/yoloe_pass2.py` | Fixed `download_https_binary_atomic(..., timeout=180.0)` unknown-kwarg `TypeError` -> `timeout_seconds=180.0` | Implemented and verified (sandbox quicktest + interprocedural AST scan)
- `BUG-239-03-CANONICAL-TOCTOU-SAFE-SHA256-FILE` | `thermoai/filesystem.py`, `thermoai/core/hashing.py`, `thermoai/backup.py` | Consolidated 3 `sha256_file` implementations into 1 TOCTOU/symlink-safe `open_regular_file_verified()` function in `filesystem.py` with re-export aliases in `core/hashing.py` & `backup.py` (zero cycles) | Implemented and verified (AST uniqueness + symlink quicktest + clean-extraction import smoke)
- `BUG-239-04-FAIL-CLOSED-RBAC-DEFAULT-ADMIN` | `thermoai/auth.py` | Inverted `required_role_for_request()` default fallback from `"operator"` to fail-closed `"admin"` with explicit operator allowlist | Implemented and verified (sandbox RBAC quicktest)

## Cycle 238 (`v2.10.0.0` / `cp0238`) — Post-`cp0236` Independent Clean Verification Sweep #2 (`PEND-09` CLOSED `2/2`)
- `PEND-09-POST-CP0236-CLEAN-SWEEP-2-CP0238-CLOSED` | Whole codebase (`433` py, `154/154` `100%` CI ruff, `589` static contracts, `318` routes, `139` UI, `117` MCP, Waves 1–3 & core runtime, infra/scripts) | Second consecutive zero-change independent clean audit sweep (`7/7` probes PASS, `0` actionable defects; `tests/` untouched per Section 19) | Verified (`2/2` CLOSED)

## Cycle 237 (`v2.10.0.0` / `cp0237`) — Post-`cp0236` Independent Clean Verification Sweep #1 (`PEND-09` `1/2`)
- `PEND-09-POST-CP0236-CLEAN-SWEEP-1-CP0237-PASSED` | Whole codebase (`433` py, `154/154` `100%` CI ruff, `589` static contracts, `318` routes, `139` UI, `117` MCP, Waves 1–3 & core runtime, infra/scripts) | Zero-change independent clean audit sweep #1 (`7/7` probes PASS, `0` actionable defects; `tests/` untouched per Section 19) | Verified (`1/2`)

## Cycle 236 (`v2.10.0.0` / `cp0236`) — `CI-RUFF-PARITY` 100% Whole-Package (`154/154` `thermoai/*.py` Modules)
- `BUG-236-01-FINAL-10-MODULES-RUFF-HYGIENE` | `thermoai/{annotation,api,dataset_builder,export,folder_supervision,inference,labelinspector,radiometry,training_preflight}.py`, `thermoai/routes/detection_actions.py` | Resolved all remaining `E401`/`E402`/`E701`/`E702`/`E731`/`E741`/`F841` defects and exposed `unchanged_skipped` in Save-All summary | Implemented and verified
- `CI-RUFF-PARITY-100PCT-WHOLE-PACKAGE-THERMOAI` | `.github/workflows/ci.yml` | Upgraded line 143 to cover whole-package `thermoai` + all `154/154` (`100.0%`) verified clean modules under `--select E4,E7,E9,F` while preserving frozen `cp0106` assertions | Implemented and verified

## Cycle 235 (`v2.10.0.0` / `cp0235`) — Post-`cp0233` Independent Clean Verification Sweep #2 (`PEND-09` CLOSED `2/2`)
- `PEND-09-POST-CP0233-CLEAN-SWEEP-2-CP0235-CLOSED` | Whole codebase (`433` py, `144/144` CI ruff, `589` static contracts, `318` routes, `139` UI, `117` MCP, Waves 1–3 & core runtime, infra/scripts) | Second consecutive zero-change independent clean audit sweep (`7/7` probes PASS, `0` actionable defects; `tests/` untouched per Section 19) | Verified (`2/2` CLOSED)

## Cycle 234 (`v2.10.0.0` / `cp0234`) — Post-`cp0233` Independent Clean Verification Sweep #1 (`PEND-09` `1/2`)
- `PEND-09-POST-CP0233-CLEAN-SWEEP-1-CP0234-PASSED` | Whole codebase (`433` py, `144/144` CI ruff, `589` static contracts, `318` routes, `139` UI, `117` MCP, Waves 1–3 & core runtime, infra/scripts) | Zero-change independent clean audit sweep #1 (`7/7` probes PASS, `0` actionable defects; `tests/` untouched per Section 19) | Verified (`1/2`)

## Cycle 233 (`v2.10.0.0` / `cp0233`) — `CI-RUFF-PARITY` Wave 3 (`124 -> 144/154` Modules) & 16-Module Hygiene
- `BUG-233-01-16-MODULE-E402-E731-F841-HYGIENE` | 16 `thermoai/` modules (`store.py`, `inference_job_runner.py`, `training_job_runner.py`, `yolo26_obb.py`, `ai_training.py`, `flir_radiometry.py`, `missed_diagnostics.py`, `missed_geojson_import.py`, `onnx_detector.py`, `plugins/raw_frame_registration.py`, `runtime_acceptance.py`, `vlm_service.py`, `routes/{onnx_export,modules,negative_samples,projects}.py`) | Resolved 21 `E402`/`E731`/`F841` defects with zero behavioral change | Implemented and verified
- `CI-RUFF-PARITY-WAVE3-144-MODULES` | `.github/workflows/ci.yml` | Expanded extended `ruff check --select E4,E7,E9,F` gate from `124` to `144/154` (`93.5%`) verified clean `thermoai/*.py` modules | Implemented and verified

## Cycle 232 (`v2.10.0.0` / `cp0232`) — Post-`cp0230` Independent Clean Verification Sweep #2 (`PEND-09` CLOSED `2/2`)
- `PEND-09-POST-CP0230-CLEAN-SWEEP-2-CP0232-CLOSED` | Whole codebase (`433` py, `124/124` CI ruff, `589` static contracts, `318` routes, `139` UI, `117` MCP, Waves 1–3 & core runtime, infra/scripts) | Second consecutive zero-change independent clean audit sweep (`7/7` probes PASS, `0` actionable defects; `tests/` untouched per Section 19) | Verified (`2/2` CLOSED)

## Cycle 231 (`v2.10.0.0` / `cp0231`) — Post-`cp0230` Independent Clean Verification Sweep #1 (`PEND-09` `1/2`)
- `PEND-09-POST-CP0230-CLEAN-SWEEP-1-CP0231-PASSED` | Whole codebase (`433` py, `124/124` CI ruff, `589` static contracts, `318` routes, `139` UI, `117` MCP, Waves 1–3 & core runtime, infra/scripts) | Zero-change independent clean audit sweep #1 (`7/7` probes PASS, `0` actionable defects; `tests/` untouched per Section 19) | Verified (`1/2`)

## Cycle 230 (`v2.10.0.0` / `cp0230`) — `CI-RUFF-PARITY` Wave 2 (`41 -> 124` Modules) & Real `E402`/`E731`/`E741` Fixes
- `BUG-230-01-CI-RUFF-E402-FIXES` | `thermoai/test_runner.py`, `thermoai/training_scheduler.py` | Moved 2 mid-file `E402` imports to top of file to prevent `ci.yml:143` `ruff check --select E4,E7,E9,F` failures | Implemented and verified
- `BUG-230-02-E402-E731-E741-CLEANUP` | `thermoai/{copilot_sequence_supervisor,mcp_vlm_eval,batch_detect_compare,inference_worker,vlm_review,yoloe_pass2}.py`, `thermoai/routes/system_integrations.py` | Fixed 2 `E402`, 4 `E731`, and 2 `E741` lint defects | Implemented and verified
- `CI-RUFF-PARITY-WAVE2-124-MODULES` | `.github/workflows/ci.yml` | Expanded extended `ruff check --select E4,E7,E9,F` gate from `41` to `124` verified clean modules (`89.9%` of `[tool.mypy]`) | Implemented and verified

## Cycle 229 (`v2.10.0.0` / `cp0229`) — Minor Version Release (`v2.10.0.0`) & Clean Sweep #2 (`PEND-09` CLOSED `2/2`)
- `MINOR-VERSION-BUMP-V2-10-0-0` | 14 active package/launcher/installer files, `BUILD_INFO_v2.10.0.0.json`, `docs/AUDIT_COVERAGE.tsv`, root docs | Incremented minor version `v2.9.68.98 -> v2.10.0.0` cleanly with 100% `deployment.run_preflight()` and `test_v2_9_67_94`/`test_v2_9_68_10` parity | Implemented and verified
- `PEND-09-POST-CP0227-CLEAN-SWEEP-2-CP0229-CLOSED` | Whole codebase (`433` py, `589` static contracts, `318` routes, `139` UI, `117` MCP, Waves 1–3 & core runtime, infra/scripts) | Second consecutive zero-logic-edit independent clean audit sweep (`6/6` probes PASS, `0` actionable defects; `tests/` untouched per Section 19) | Verified (`2/2` CLOSED)

## Cycle 228 (`v2.9.68.98` / `cp0228`) — Post-`cp0227` Independent Clean Verification Sweep #1 (`PEND-09` `1/2`)
- `PEND-09-POST-CP0227-CLEAN-SWEEP-1-CP0228-PASSED` | Whole codebase (`433` py, `589` static contracts, `318` routes, `139` UI, `117` MCP, Waves 1–3 & core runtime, infra/scripts) | Zero-change independent clean audit sweep #1 (`6/6` probes PASS, `0` actionable defects; `tests/` untouched per Section 19) | Verified (`1/2`)

## Cycle 227 (`v2.9.68.98` / `cp0227`) — Connected-Component Wiring Fixes (`BUG-227-01`, `BUG-227-02`)
- `BUG-227-01-MCP-YOLOE-AND-ONDEMAND-ZIP-INHERITANCE` | `thermoai/mcp_server.py` | Changed `enable_yoloe_pass2` default to `None` and added `create_export_zip: bool | None = None` on `start_inference()` / `solarpv_start_inference()`, omitting unset keys so MCP inherits `DETECTION.AutoYoloePass2=True` & `DETECTION.AutoCreateExportZip=False` | Implemented and verified
- `BUG-227-02-EMAIL-OPTION3-ONDEMAND-ZIP-BUILD` | `thermoai/email_delivery.py` | Added on-demand Option-3 annotated-image `.zip` generation inside `enqueue()` from persisted source evidence when deferred or after Clear Cache | Implemented and verified

## Cycle 226 (`v2.9.68.98` / `cp0226`) — User Feature Wave 3 (`CACHE-CLEAR-AND-ONDEMAND-ZIP-01`)
- `CACHE-CLEAR-01-SETTINGS-CLEAR-ALL-OLD-FILES` | `thermoai/retention.py`, `thermoai/auth.py`, `thermoai/routes/system_integrations.py`, `thermoai/web/index.html` | Added `clear_application_cache()`, admin `POST /api/v1/system/maintenance/clear-cache` (409 active-job guard, removes all old cache/temp/old `.zip` files while preserving DB/settings/models/runs/feedback), and Settings `Clear Cache (Remove Old Files)` button | Implemented and verified
- `ONDEMAND-ZIP-01-BUILD-ZIP-ONLY-WHEN-ASKED` | `thermoai/settings.py`, `thermoai/schemas.py`, `thermoai/inference_job_runner.py`, `thermoai/routes/detection_actions.py`, `thermoai/routes/detection_exports.py`, `thermoai/web/index.html` | Added `DETECTION.AutoCreateExportZip=False` + `DetectRequest.create_export_zip` + DetectPage toggle OFF by default; `.zip` files are built strictly on demand when requested or downloaded (including automatic regeneration after Clear Cache) | Implemented and verified
- `BATCH-YOLOE-DEFAULT-WIRING-FIX` | `thermoai/routes/detection_actions.py` | Inherit `DETECTION.AutoYoloePass2` in batch-folder-job submission when `enable_yoloe_pass2` is omitted | Implemented and verified

## Cycle 225 (`v2.9.68.98` / `cp0225`) — User Feature Wave 2 (`FEEDBACK-ONLY-TRAIN-01`)
- `FEEDBACK-ONLY-TRAIN-01-HARVESTED-FEEDBACK-ONLY-TRAINING` | `thermoai/{training_models,schemas,training,training_preflight,training_worker_services,api,training_job_runner,mcp_server}.py`, `thermoai/web/index.html` | Added `feedback_only_training: bool = False` end-to-end with pooled harvested-feedback splitting, 1-tile safe fallback, 2.0x missed weighting preservation, worker/preflight/normalizer/Copilot/MCP wiring, `TrainSetupView` switch, and 1-click `Train Feedback Only ->` button in `ReviewedFeedbackView` | Implemented and verified

## Cycle 224 (`v2.9.68.98` / `cp0224`) — User Feature Wave 1 (`YOLOE-AUTO-01`)
- `YOLOE-AUTO-01-AUTO-DOWNLOAD-AND-DEFAULT-USAGE` | `thermoai/yoloe_pass2.py`, `thermoai/settings.py`, `thermoai/inference_job_runner.py`, `thermoai/web/index.html` | Added `ensure_yoloe_weights()` auto-downloading official `yoloe-26s-seg.pt` into `app_home/models/yoloe/` (verified HTTPS atomic + Ultralytics fallback), wired `DETECTION.AutoYoloePass2=True`/`YoloeAutoDownload=True`/`YoloeWeights`, auto-enabled Pass-2 in `inference_job_runner.py` & `DetectPage` while preserving all opt-outs and `cp0133`/`cp0134`/`cp0135` test contracts | Implemented and verified

## Cycle 223 (`v2.9.68.98` / `cp0223`) — Independent Audit of `cp0222` & Remediation (`BUG-223-01/02`, `CI-RUFF-PARITY` Wave 1)
- `BUG-223-01-MCP-TIMEOUT-ROUTE-PARITY-AND-QUERY-STRIP` | `thermoai/mcp_server.py` | Replaced 10 phantom route strings in `_MCP_HEAVY_POST_PATHS` & `_MCP_MEDIUM_GET_PATHS` with real mounted backend routes (`0` unmatched MCP paths), stripped query strings/slashes in `resolve_mcp_timeout_for_request()`, added `math.isfinite()` guards | Implemented and verified
- `BUG-223-02-PEP484-EXPLICIT-REEXPORTS` | `thermoai/{dataset_builder,export,folder_supervision,inference_job_runner,missed_geojson_import}.py` | Converted 27 bare backward-compatible re-exports to explicit PEP 484 `X as X` syntax for Ruff `F401` / Mypy compatibility | Implemented and verified
- `CI-RUFF-PARITY-WAVE1-41-MODULES` | `.github/workflows/ci.yml` | Expanded extended `ruff check --select E4,E7,E9,F` gate from 29 to 41 verified E402/F401-clean modules | Implemented and verified

## Cycle 267 (`v2.9.68.98` / `cp0222`) — Post-`cp0221` Clean Verification Sweep #1 (`1/2`) & PDF Reconciliation
- **`PEND-09-POST-CP0221-CLEAN-SWEEP-1-CP0222-PASSED`** | Repo-wide verification (`433` py, `160` prod modules, `303` routes, `12` `.bat`, `271` test suites, all uploaded-PDF controls) | Zero new code defects found (`57/57` checks PASS, `0` failed, `3` pending WS14, `0` `.pyc` leaks); logged optional `CI-RUFF-PARITY` note (`ci.yml:143` `29` files vs `138` mypy).

## Cycle 266 (`v2.9.68.98` / `cp0221`) — Resolved `CHU-TENANT-01` Hosted Chunked-Upload Tenant Isolation
- **`CHU-TENANT-01`** | `thermoai/auth.py`, `thermoai/routes/chunked_uploads.py`, `tests/test_v2_9_68_98_cp0221_chunked_upload_tenant_isolation.py` | Bound `tenant_id` in upload session manifests and enforced `403` cross-tenant isolation across `/status`, `/{chunk_index}`, and `/complete` (`55/55` checks PASS; zero known open offline code bugs).

## Cycle 265 (`v2.9.68.98` / `cp0220`) — Audit-PDF Reconciliation, `BUG-220-01` Fix & `CHU-TENANT-01` Logged
- **`BUG-220-01` & `CHU-TENANT-01`** | `thermoai/auth.py`, `tests/test_v2_9_68_98_cp0220_auth_depth_guard.py`, `PENDING_TASKS.md` | Fixed recursion-depth reset (`depth=1` -> `depth=depth+1`) in `enforce_hosted_tenant_object_access()`, re-verified `22/22` uploaded-PDF audit items intact, logged `CHU-TENANT-01` (`chunked_uploads.py` tenant binding), and verified `54/54` checks PASS.

## Cycle 264 (`v2.9.68.98` / `cp0219`) — Line-by-Line Audit of Recent Implementations: `BUG-219-01`, `BUG-219-02`, `BUG-219-03`
- **`BUG-219-01`, `BUG-219-02`, `BUG-219-03`** | `thermoai/auth.py`, `thermoai/api.py`, `6` `REM-01c` modules, `tests/test_v2_9_68_97_cp0216_rem01c_discovery_and_autovlm.py`, `tests/test_v2_9_68_98_cp0219_recent_impl_audit_fixes.py` | Closed hosted tenant isolation bypasses (3 routes, batch arrays, nested JSON, HPP `multi_items()`), removed 15 unused `F401` imports across `REM-01c` modules, and upgraded `cp0216` technology assertions (`53/53` checks PASS).

## Cycle 263 (`v2.9.68.97` / `cp0218`) — Post-`cp0216` Independent Clean Verification Sweep #2 (`2/2` — `PEND-09` CLOSED)
- **`PEND-09-POST-CP0216-CLEAN-SWEEP-2-CP0218-PASSED`** | Repo-wide adversarial verification (`430` py, `160` prod modules, `10` `Popen` sites, `36` `store.py` SQL sites, `303` routes, `99/99` async MCP tools, `12` `.bat`, `268` test suites) | Zero defects found (`51/51` checks PASS, `0` failed, `3` pending WS14, `0` `.pyc` leaks); `PEND-09` (`2/2`) CLOSED.

## Cycle 262 (`v2.9.68.97` / `cp0217`) — Post-`cp0216` Clean Verification Sweep #1 (`1/2`) & Pending Reconciliation
- **`PEND-09-POST-CP0216-CLEAN-SWEEP-1-CP0217-PASSED`** | Repo-wide verification (`430` py, `303` routes, `99/99` async MCP tools, `268` test suites) | Zero defects found (`50/50` checks PASS, `0` failed, `3` pending WS14, `0` `.pyc` leaks); reconciled `PENDING_TASKS.md`.

## Cycle 261 (`v2.9.68.97` / `cp0216`) — `REM-01c` Strangler-Fig Extraction (`dataset_discovery.py` & `auto_vlm_review.py`)
- **`REM-01C-DATASET-DISCOVERY` & `REM-01C-AUTO-VLM-REVIEW`** | `thermoai/dataset_discovery.py`, `thermoai/dataset_builder.py`, `thermoai/auto_vlm_review.py`, `thermoai/inference_job_runner.py`, `pyproject.toml`, `tests/test_v2_9_68_97_cp0216_rem01c_discovery_and_autovlm.py` | Extracted `-344` LOC from `dataset_builder.py` and `-370` LOC from `inference_job_runner.py` with `100%` re-export parity, expanded `[tool.mypy]` to `138/154` (`89.6%`), and verified `50/50` checks PASS.

## Cycle 260 (`v2.9.68.96` / `cp0215`) — Independent Clean Verification Sweep #2 (`2/2` — `PEND-09` CLOSED)
- **`PEND-09-CLEAN-AUDIT-SWEEP-2-CP0215-PASSED`** | Repo-wide adversarial verification (`427` py, `158` prod modules, `303` routes, `99/99` async MCP tools, `12` `.bat`, `267` test suites) | Zero defects found (`48/48` checks PASS, `0` failed, `3` pending WS14, `0` `.pyc` leaks); `PEND-09` (`2/2`) CLOSED.

## Cycle 259 (`v2.9.68.95` / `cp0214`) — Independent Clean Verification Sweep #1 (`1/2`) & Pending Reconciliation
- **`PEND-09-CLEAN-AUDIT-SWEEP-1-CP0214-PASSED`** | Repo-wide verification (`427` py, `303` routes, `99` async MCP tools, `270` test suites) | Zero defects found (`47/47` checks PASS, `0` failed, `3` pending WS14, `0` `.pyc` leaks); reconciled `PENDING_TASKS.md`.

## Cycle 258 (`v2.9.68.94` / `cp0213`) — Deep Interprocedural Audit: `BUG-213-01` (`/cleanup-bounds` Crash) & `BUG-213-02` (GPU Queue Telemetry)
- **`BUG-213-01`, `BUG-213-02`, `CP0213-SIG`** | `thermoai/labelinspector.py`, `thermoai/web/index.html`, `thermoai/mcp_vlm_eval.py`, `tests/test_v2_9_68_93_cp0212_rem01c_export_and_geojson_split.py`, `tests/test_v2_9_68_94_cp0213_cleanup_bounds_and_interprocedural_audit.py` | Fixed P0 `TypeError` crash & UI toast mismatch on `POST /api/v1/labels/cleanup-bounds`, fixed P1 `get_gpu_system_status()` active queue probe, verified `cp0212` live, and added repo-wide interprocedural signature guard (`47/47` checks PASS).

## Cycle 257 (`v2.9.68.93` / `cp0212`) — `REM-01c` Strangler-Fig Extraction (`export_metadata.py` & `geojson_import_helpers.py`)
- **`REM-01C-EXPORT-METADATA` & `REM-01C-GEOJSON-IMPORT-HELPERS`** | `thermoai/export_metadata.py`, `thermoai/export.py`, `thermoai/geojson_import_helpers.py`, `thermoai/missed_geojson_import.py`, `pyproject.toml`, `tests/test_v2_9_68_93_cp0212_rem01c_export_and_geojson_split.py` | Extracted `-532` LOC from `export.py` and `-423` LOC from `missed_geojson_import.py` with `100%` re-export parity, added both to `[tool.mypy]` (`136/152` = `89.5%`), and verified `44/44` checks PASS.

## Cycle 256 (`v2.9.68.92` / `cp0211`) — `REM-01c` Pure `training_math.py` Extraction & `REV33-CANVAS-01b` UI Hygiene
- **`REM-01C-M03` & `REV33-CANVAS-01B`** | `thermoai/training_math.py`, `thermoai/folder_supervision.py`, `pyproject.toml`, `thermoai/web/index.html`, `tests/test_v2_9_68_92_cp0211_training_math_and_ui_hygiene.py` | Extracted torch/ultralytics-free `training_math.py` (`+compute_obb_probiou_numpy` oracle, `-320` LOC from `folder_supervision.py`, `[tool.mypy]` `134/150` = `89.3%`), deduplicated redundant tail CSS, added `solarpv.*`->`tpai.*` localStorage migration, synced fallback UI version; `42/42` checks PASS.

## Cycle 255 (`v2.9.68.91` / `cp0210`) — Closed `REM-01b` (Mypy `89.3%` & Public Docstrings `98.0%`) + `HR-AUD-09` Live Verification
- **`REM-01B-MYPY-89PCT-AND-DOCSTRINGS-99PCT-CLOSED`** | `pyproject.toml`, `66` `thermoai/*.py` modules, `tests/test_v2_9_68_90_cp0209_hosted_tenant_isolation.py`, `tests/test_v2_9_68_91_cp0210_mypy_and_docstring_coverage.py` | Expanded `[tool.mypy]` to `133/149` (`89.3%`), raised public docstrings to `1150/1174` (`98.0%`) + `144/144` module docstrings, and verified `HR-AUD-09` live (`40/40` checks PASS).

## Cycle 254 (`v2.9.68.90` / `cp0209`) — Closed `HR-AUD-09` Hosted Multi-Tenant Isolation & `SQLiteStore.get_project()`
- **`HR-AUD-09-HOSTED-TENANCY-ENFORCEMENT-AND-TESTS`** | `store.py`, `auth.py`, `api.py`, `routes/projects.py`, `routes/detection_exports.py`, `routes/storage.py`, `routes/job_events.py`, `tests/test_v2_9_68_90_cp0209_hosted_tenant_isolation.py` | Added missing `SQLiteStore.get_project()`/`get_detection_project_id()`, enforced hosted object-level tenant ownership across all routes in `local_api_security` + storage/RAG/SSE/project routes, and verified cross-tenant negative matrix (`38/38` checks PASS).

## Cycle 253 (`v2.9.68.89` / `cp0208`) — Broad 422-Test Live Verification Sweep & `BUG-208-01` GSD Contract Fix
- **`BUG-208-01-GSD-GEODESIC-METHOD-CONTRACT-FIX`** | `thermoai/gsd.py:69` | Restored canonical `'geodesic_affine_vectors_at_raster_centre'` method string (preserving axis-aware lon/lat geodesic math) caught during broad live execution of 422 standalone tests across 166 test modules; `37/37` targeted + `418` broad live tests PASS.

## Cycle 252 (`v2.9.68.88` / `cp0207`) — 99/99 Async `/mcp`, ReviewPage Shortcut/Undo Fix & 32×32 Spatial Grid
- **`BUG-207-01`, `BUG-207-02`, `REV33-CANVAS-01a`** | `thermoai/mcp_server.py`, `thermoai/web/index.html`, `tests/test_v2_9_68_88_cp0207_mcp_full_async_and_canvas_grid.py` | Converted all 49 remaining sync MCP tools to `async def` + `asyncio.to_thread` (`99/99` non-blocking), fixed `ReviewPage` dead `undo()` + unreachable `Ctrl+A` + multi-delete toolbar parity, and implemented `32×32` flat spatial grid viewport culling & O(cell) click hit-testing; `35/35` checks PASS.

## Cycle 251 (`v2.9.68.87` / `cp0206`) — Closed All 6 Urgent ASAP Findings (`ASAP-01`..`ASAP-06`)
- **`ASAP-01`..`ASAP-06`** | `settings.py`, `folder_supervision.py`, `yolo26_obb.py`, `training_job_runner.py`, `mcp_server.py`, `run_api.py`, `api.py`, `yoloe_pass2.py`, `inference.py`, `web/index.html`, `routes/onnx_export.py`, `store.py`, `backup.py`, `18` import-cleaned modules, `tests/test_v2_9_68_87_cp0206_asap_six_closures.py` | Resolved all 6 urgent findings (`Cls_PW`/`IncompleteIgnoreThresh`, MCP async deadlock + keepalive 75, 3 WS14 pytest contracts, YOLOE contiguous `local_cls` + `effective_forward_conf_floor`, canvas pan/select/Delete shortcuts, `onnx_export` docstring + unused imports + SQL allowlists + zero-`.pyc` ZIP); `28/28` checks PASS.

## Cycle 250 (`v2.9.68.86` / `cp0205`) — Packaging Hygiene & Doc-Contract Closure (`PKG-205-01`, `CONTRACT-205-02`)
- **`PKG-205-01` & `CONTRACT-205-02`** | `PENDING_TASKS.md`, archive build/verification gate | Stripped 2 leaked `thermoai/__pycache__/*.pyc` entries from `cp0204` (`887` -> `885` entries), restored `'Active Sequential Implementation Queue'` in `PENDING_TASKS.md`, and verified `24/24` live & static checks PASS (`0` code defects, `263/263` `tests/` untouched).

## Cycle 249 (`v2.9.68.85` / `cp0204`) — Closed `SUPP-STATIC-01` (Zero Production `B101` Asserts & Dead-Code Cleanup)
- **`SUPP-STATIC-01-DEAD-CODE-AND-B101-ASSERTS-CLOSED`** | `batch_detect_compare.py`, `defect_stitching.py`, `inference.py`, `obb.py`, `grayscale_dataset.py`, `geo_nms.py`, `labelinspector.py`, `radiometry.py`, `training.py`, `tests/test_v2_9_68_85_cp0204_supp_static_and_zero_asserts.py` | Replaced all 7 production `B101` asserts (`0` remain repo-wide) & removed all 7 verified zero-reference dead-code items; `19/19` checks PASS (`15/15` live regression tests).

## Cycle 248 (`v2.9.68.84` / `cp0203`) — Post-`cp0202` Clean Verification Sweep #1 (`1/2`) & Pending Backlog Reconciliation
- **`PEND-09-CLEAN-AUDIT-SWEEP-1-POST-CP0202`** | Whole codebase (`416` py, `0` undef prod globals, `303` routes, `0` missing CSS, `246/246` static contracts, `12/12` live audit tests, `262/262` `tests/` untouched) + `PENDING_TASKS.md` reconciled with Supplemental Static-Analysis Appendix (`SUPP-STATIC-01`).

## Cycle 247 (`v2.9.68.83` / `cp0202`) — Second-Pass Connected-Component Closure (`SIM-03`..`SIM-07`)
- **`SIM-03`..`SIM-07`** | `label_cleanup.py`, `api.py`, `job_lifecycle.py`, `yoloe_pass2.py`, `inference_job_runner.py`, `standalone_runner.py`, `ai_provider.py`, `tests/test_v2_9_68_83_cp0202_connected_parity_and_lifecycle.py` | Closed all 5 connected-component/sibling issues found in second-pass verification of `F-01`..`F-07`; `16/16` checks PASS (`12/12` live audit regression tests).

## Cycle 246 (`v2.9.68.82` / `cp0201`) — Independent Code Audit Remediation (`F-01`..`F-07` + Sibling `SIM-01a..e` & `SIM-02`)
- **`F-01`..`F-07` & `SIM-01a..e` / `SIM-02`** | `dataset_stat_cache.py`, `labelinspector.py`, `training.py`, `yoloe_pass2.py`, `ai_provider.py`, `connectors/registry.py`, `core/http_client.py`, `api.py`, `dataset_builder.py`, `inference_job_runner.py`, `store.py`, `tests/test_v2_9_68_82_cp0201_independent_audit_fixes.py` | Resolved all 7 independent audit findings + 6 sibling defects (`0` undefined prod globals repo-wide); `12/12` checks PASS (`8/8` new regression tests live).

## Consolidated Master Implementation Ledger (`cp0181` – `cp0200` · `v2.9.68.63` -> `v2.9.68.81`) — 2026-12-26

- **Current Verified Checkpoint:** `HelioRise_v2.9.68.81_cp0200.zip` (parent `HelioRise_v2.9.68.80_cp0199.zip`, SHA-256 `cbec1141f3bd43d12b1fd5c5ab925a4322d81cfe9c92e1ce56d913a5ffe938bb`)
- **Independent Clean Sweep Status:** **Sweep #1 (`1/2`) PASSED with `0` actionable code defects** across `414` Python files, `303` mounted `/api/*` routes (`0` unmatched static UI routes), `0` missing CSS classes, `244/244` read-only static test contracts, and `10/10` live isolated runtime probes (`260/260` `tests/` untouched).

| Checkpoint / Version | Consolidated Issue IDs | Scope & Verified Implementation Summary | Verification Status |
| :--- | :--- | :--- | :--- |
| `cp0181`–`cp0184` (`v2.9.68.63`–`.66`) | `NEW-01`..`NEW-10` | Indexed SSE multiplex digest, runtime `ConnectorRegistry` wiring, webhook query/SSRF/SecretStore hardening, `Install_Component.ps1` mutex & ONNX rollback, `load_legacy_v1_class_map()` 8-caller routing, fail-closed DNS `OSError`, UI Resume Interrupted Queue button, `|lon|<=90°` geographic GSD axis swap, opt-in legacy brightness scanners, atomic training worker heartbeat + 2 clean sweeps. | Implemented & Verified (offline) |
| `cp0185`–`cp0189` (`v2.9.68.66`–`.70`) | `HR-186..187`, `PNP-01..05`, `CBF-01..08` | Fixed unified ONNX export crash, wired QGIS Deepness UI toggle & YOLOE weights picker, fixed `raw_frame_localization OFF` fallback crash (`PNP-01`), enforced all 8 Module Switchboard gates (`PNP-02..05`), added `modules_state.json` `mtime_ns` cross-process hot-reload (`CBF-01`), Batch Process YOLOE+Auto-VLM parity (`CBF-02`), Recall-Recovery forward confidence floor (`CBF-03`), Backup/Restore state ledgers (`CBF-04`), Undo VLM reset & export freshness (`CBF-05`), hosted SSE project scoping & redaction (`CBF-06`), Label Inspector `_grayscale` mirror sync (`CBF-07`), YOLOE `try/finally` VRAM cleanup (`CBF-08`). | Implemented & Verified (offline) |
| `cp0190`–`cp0191` (`v2.9.68.71`–`.72`) | `SEC23-*`, `HR-191-P0/A1..A9` | Single-read fused RGB+grayscale Make Data (30.6×), bounded concurrent Auto-VLM (3.9×), deterministic detection ordering, fast ZIP deflate; fixed P0 `readLocal` React crash, `DatasetStatCache.invalidate_prefix()`, export staleness annotation, hosted unscoped SSE isolation, disk-tiled YOLOE/VLM cancel propagation, deterministic sort wiring, `build_ollama_domain_model` Switchboard gate, and `enabledModules` UI badges. | Implemented & Verified (offline) |
| `cp0192`–`cp0196` (`v2.9.68.73`–`.77`) | `REV33-MCP-01`, `REV33-COPILOT-01`, `REV33-PERF-01` | Reconciled Rev 3.3 PDF backlog; implemented MCP per-endpoint heavy timeouts (`>=300s`), idempotent GET retry, `run_with_mcp_keepalive()` heartbeats & `EmbeddedMCPRoute` no-buffer headers; implemented `>= 70%` Precision/Recall dual-gate convergence & zero-touch goal-driven Copilot steering (`evaluate_pr_goal_state`); implemented local-slice parallel block-grouped radiometry (9.2×), atomic streaming GeoJSON (`-59.5%` bytes on 5k features), `BatchSitePrefetcher` cross-site CPU/GPU overlap (`-26.2%` wall time), and opt-in ONNX TensorRT FP16 EP + GPU IO Binding. | Implemented & Verified (offline) |
| `cp0197` (`v2.9.68.78`) | `SWP1-01..05` | Closed `_GLOBAL_SITE_PREFETCHER` on worker shutdown, preserved custom P/R targets & `goal_steering` across `resume_interrupted()`, rejected `NaN`/`Inf` before `orjson.dumps()`, forwarded `use_io_binding` in `ONNXRuntimeOBBAdapter`, and wrapped all 11 heavy async MCP tools with collision-free `run_with_mcp_keepalive()`. | Implemented & Verified (offline) |
| `cp0198` (`v2.9.68.79`) | `HR-198-MCP-01..03` | Expanded embedded `REMOTE_TOOLS` (47 -> 69) for full parent-folder & source-code access, enabled source/script extensions with Python AST validation & safe sensitivity filtering inside `DataParentFolder`, added `start_line`/`end_line` reading & surgical `search_text`/`replace_text` patching, and authorized `app_root` under full MCP mode while preserving outside-parent-folder blocking. | Implemented & Verified (offline) |
| `cp0199` (`v2.9.68.80`) | `HR-199-API-01`, `HR-199-SET-01..02` | Added `GET /api/v1/annotation/inspect` closing the final unmatched static UI route (`303/303` routes); added `AI_COPILOT.BaseUrl` & `'local'` provider with cloud loopback guard; added `VLM.BackendMode` (`auto`/`local`/`cloud`/`hybrid`), `CloudFallbackProvider`/`CloudFallbackModel`, Hybrid Local->Cloud failover in `_vlm_providers()`, and Anthropic Claude + Hybrid Settings UI presets. | Implemented & Verified (offline) |
| `cp0200` (`v2.9.68.81`) | `PEND-09-SWEEP-1`, `HR-200-CONSOLIDATE` | **Post-`cp0199` Independent Clean Verification Sweep #1 (`1/2`) PASSED (`0` actionable code defects)** + full consolidation of `MASTER_IMPLEMENTATION_REGISTER.md`, `CANONICAL_DOCS_INDEX.md`, `PENDING_TASKS.md`, `PROJECT_AUDIT.md`, `PROJECT_STATE.json`, `TEST_RESULTS.md`, and `AUDIT_COVERAGE.tsv`. Zero functional code edits; `260/260` `tests/` untouched. | Verified Clean Sweep `1/2` |

---

## Cycle 183 (`v2.9.68.62` / `cp0180`) — Post-`cp0179` Independent Clean Verification Sweep #1 (`PEND-09` `1/2`)
- `HR-180-POST-CP0179-CLEAN-SWEEP-1` | Whole codebase (`562` static test contracts, `414` py, `316` routes, `137` UI, `102` MCP, runtime & infra) | Zero-change independent clean audit sweep #1 (`6/6` probes PASS, `0` actionable defects; `tests/` untouched per Section 19) | Verified (`1/2`)

## Cycle 182 (`v2.9.68.61` / `cp0179`) — WS14 562-Assertion Static Test-Contract Remediation
- `HR-179-WS14-STATIC-TEST-CONTRACT-REMEDIATION` | `thermoai/api.py`, `thermoai/routes/test_runner.py`, `thermoai/routes/copilot_supervisor.py`, `PENDING_TASKS.md` | Refactored extracted routers into `TestRunnerController`/`CopilotSupervisorController` with thin 1-line `@app.*` delegators in `api.py` and restored exact `PENDING_TASKS.md` headings, fixing all 14 latent WS14 static test failures (`562/562` read-only static assertions PASS, `316` unique routes, `0` duplicates) | Implemented and verified

## Cycle 181 (`v2.9.68.60` / `cp0178`) — Post-`cp0176` Independent Clean Verification Sweep #2 (`PEND-09` CLOSED `2/2`)
- `HR-178-PEND09-CLEAN-AUDIT-SWEEP-2-CLOSED` | Whole codebase (`414` py, JSON schemas, `316` routes, `137` UI, `102` MCP, Docker/Caddy/CI/Bandit, runtime checks) | Zero-change independent clean audit sweep #2 (`6/6` probes PASS, `0` actionable defects; `tests/` untouched per Section 19) | Verified (`2/2` CLOSED)

## Cycle 180 (`v2.9.68.59` / `cp0177`) — Post-`cp0176` Independent Clean Verification Sweep #1 (`PEND-09` `1/2`)
- `HR-177-PEND09-CLEAN-AUDIT-SWEEP-1` | Whole codebase (`414` py, `316` routes, `137` UI, `95` MCP, `web/index.html`, `Install_Component.ps1`) | Zero-change independent clean audit sweep #1 (`6/6` probes PASS, `0` actionable defects; `tests/` untouched per Section 19) | Verified (`1/2`)

## Cycle 179 (`v2.9.68.58` / `cp0176`) — Rev 2.6 `PEND-05`: ReviewPage `<canvas>` OBB Overlay & Virtualized Defect Table
- `HR-176-PEND05-REVIEW-CANVAS-OBB-OVERLAY` | `thermoai/web/index.html` | Added viewport-culled HTML5 `<canvas>` OBB overlay (`reviewObbCanvasRef`) painting unselected polygons when `filteredDetections.length > 250` while keeping interactive SVG `<g>` nodes strictly for selected boxes (`Rev 2.6 §10.1 / PEND-05`) | Implemented and verified
- `HR-176-PEND05-REVIEW-VIRTUALIZED-TABLE` | `thermoai/web/index.html` | Added fixed-row window virtualization (`VIRTUAL_ROW_H=40`, overscan `8`, `ResizeObserver`, top/bottom spacers, persistent `Virtual scroll` toggle) to ReviewPage defect table for 10,000+ rows (`Rev 2.6 §10.2 / PEND-05`) | Implemented and verified

## Cycle 178 (`v2.9.68.57` / `cp0175`) — Closed Rev 2.6 `PEND-01` (`Install_Component.ps1` & In-Code `classes_v1` Derivation)
- `HR-175-PEND01-IN-CODE-V1-TAXONOMY-DERIVATION` | `thermoai/config.py`, `pyproject.toml` | Added `derive_v1_taxonomy_doc()` & `load_legacy_v1_class_map()` deriving `solar_pv_qc_full_taxonomy_v1` in-code from `config/classes.json` (100% dict/hash parity with `config/classes_v1.json`) while preserving tamper checks for untouched tests; expanded `[tool.mypy]` to 48 modules (`Rev 2.6 PEND-01`) | Implemented and verified
- `HR-175-PEND01-UNIFIED-INSTALL-COMPONENT-PS1` | `Install_Component.ps1` | Created unified parameterized PowerShell installer supporting all 7 optional component profiles while preserving the 7 `.bat` scripts for all 6 untouched Windows batch-contract test suites (`Rev 2.6 PEND-01`) | Implemented and verified

## Cycle 177 (`v2.9.68.56` / `cp0174`) — Closed Rev 2.6 `PEND-02` 100% (Zero Raw `os.replace()` Outside `thermoai/core/filesystem.py`)
- `HR-174-PEND02-ATOMIC-WRITERS-WAVE2-COMPLETE` | 22 production modules across `thermoai/` | Migrated all remaining 42 inline `os.replace()` calls onto `thermoai/core/filesystem.py` (`atomic_replace_with_retry`, `atomic_write_json`, `atomic_write_text`, `atomic_write_bytes`), achieving `0` raw `os.replace()` calls outside `thermoai/core/filesystem.py` while preserving all exception contracts (`Rev 2.6 PEND-02`) | Implemented and verified

## Cycle 176 (`v2.9.68.55` / `cp0173`) — Deep Audit of Recent `cp0163`–`cp0172` Implementations & 6-Bug Remediation
- `HR-173-AUDIT-FIX-SSE-RBAC` | `thermoai/auth.py` | Restricted `GET /api/v1/events/stream` to `operator` role to prevent hosted viewer leakage of scheduler/Copilot state | Implemented and verified
- `HR-173-AUDIT-FIX-WEBHOOK-GUARDS` | `thermoai/connectors/registry.py`, `thermoai/routes/modules.py` | Blocked built-in module ID overwrite by webhooks, validated finite timeout, included `webhook` metadata on reload, mapped disabled ping status to `ok=False, status="disabled"`, caught `TypeError` as HTTP `422` | Implemented and verified
- `HR-173-AUDIT-FIX-HTTP-CLIENT-ATOMIC` | `thermoai/core/http_client.py` | Added symlink/reparse-point refusal, `O_CREAT|O_EXCL|O_NOFOLLOW` temp staging, and `atomic_replace_with_retry()` to `download_https_binary_atomic()` | Implemented and verified
- `HR-173-AUDIT-FIX-SSE-AUTH-BACKOFF` | `thermoai/web/index.html` | Stopped infinite `401`/`403` reconnect storms in `subscribeUnifiedEvents()` via `authDeniedToken` tracking with token-rotation recovery | Implemented and verified
- `HR-173-AUDIT-FIX-SCHEDULER-RESUME-TERMINAL` | `thermoai/training_scheduler.py` | Fixed `resume_interrupted()` to skip already-failed/cancelled/aborted runs, restore unstarted `"skipped"` runs when resuming a `"stopped"` queue, and guard `_run_loop()` against re-executing terminal items | Implemented and verified
- `HR-173-AUDIT-FIX-SSE-JSON-SERIALIZE` | `thermoai/routes/job_events.py` | Added `default=str` to unified SSE `json.dumps()` and structured `logger.debug()` on recoverable snapshot errors | Implemented and verified

## Cycle 175 (`v2.9.68.54` / `cp0172`) — Rev 2.6 `PEND-02` Wave 1: Canonical Atomic Writers Across 12 Modules
- `HR-172-PEND02-ATOMIC-WRITERS-WAVE1` | `thermoai/core/filesystem.py` + 12 production modules | Added `atomic_replace_with_retry()` & `atomic_write_text()` and migrated 13 inline `os.replace()` sites (`55` -> `42` remaining non-core sites) with `O_NOFOLLOW`, `fsync`, Windows lock-retry backoff, and preserved exception contracts (`Rev 2.6 PEND-02`) | Implemented and verified

## Cycle 174 (`v2.9.68.53` / `cp0171`) — Closed Rev 2.6 `PEND-06` (Unified Authenticated SSE Multiplexer Client & Signals)
- `HR-171-PEND06-UNIFIED-AUTHENTICATED-SSE-MUX` | `thermoai/routes/job_events.py`, `thermoai/web/index.html` | Enriched `/api/v1/events/stream` with `recent_terminal_sig` & `active_training_sig`; added shared ref-counted authenticated `subscribeUnifiedEvents()` (`fetch` `ReadableStream` + Bearer header / `EventSource`) wired into `pollRunAlerts`, `pollLive`, and Scheduler `refreshStatus` (`Rev 2.6 PEND-06`) | Implemented and verified

## Cycle 173 (`v2.9.68.52` / `cp0170`) — Closed Rev 2.6 `PEND-04` (Webhook Wizard & Signed Ping) & `PEND-07` (Historical Docs Dedup)
- `HR-170-PEND04-WEBHOOK-WIZARD-AND-SIGNED-PING` | `thermoai/connectors/registry.py`, `thermoai/routes/modules.py`, `thermoai/web/index.html` | Completed restart-persistent webhook descriptors, encrypted `SecretStore` HMAC secrets, `unregister_webhook_connector()`, SSRF-validated HMAC-signed `ping_webhook_connector()`, `POST/DELETE /api/v1/modules/webhooks` + `POST /api/v1/modules/{module_id}/test-ping`, and Settings → Modules & Connectors wizard UI (`Rev 2.6 PEND-04`) | Implemented and verified
- `HR-170-PEND07-HISTORY-DOCS-DEDUP` | `docs/history/release-logs/` | Removed 20 duplicate branch copies under `v2.1.10.68-line/` and added `ARCHIVE_NOTE.md` (`Rev 2.6 PEND-07`) | Implemented and verified

## Cycle 172 (`v2.9.68.51` / `cp0169`) — `M-01` Strangler-Fig Extraction Batch #2 (`routes/copilot_supervisor.py` & `routes/workspace.py`)
- `HR-169-EXTRACT-COPILOT-SUPERVISOR-ROUTER` | `thermoai/routes/copilot_supervisor.py`, `thermoai/api.py`, `pyproject.toml` | Extracted all 10 scheduler & Copilot endpoints out of `api.py:create_app()` with 100% hosted path-jail & contract parity (`M-01`, `Rev 2.5 §5`) and expanded `[tool.mypy]` to 48 modules | Implemented and verified
- `HR-169-CONSOLIDATE-WORKSPACE-BROWSE-ROUTER` | `thermoai/routes/workspace.py`, `thermoai/api.py` | Consolidated `/api/v1/workspace/browse` into `routes/workspace.py` with backward-compatible `settings=None` and fixed its 3-tuple -> 4-tuple `_workspace_browse_cache` mypy type annotation (`M-01`, `Rev 2.5 §14`) | Implemented and verified

## Cycle 171 (`v2.9.68.50` / `cp0168`) — Post-`cp0166` Independent Clean Verification Sweep #2 (`2/2` Consecutive Clean Passes, `0` defects)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-2-POST-CP0166` | Whole Codebase (`413` `.py`, `0` silent swallows, `0` B310 sinks, `0` dup `_utc_now_iso`, `313` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `47` mypy targets, Bandit B310 removed, CI doc-sync gate) | Zero-defect verification sweep #2 (`2/2` consecutive clean passes; sandbox gate complete; `tests/` untouched per Section 19) | Implemented and verified

## Cycle 170 (`v2.9.68.49` / `cp0167`) — Post-`cp0166` Independent Clean Verification Sweep #1 (`1/2`, `0` defects)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-1-POST-CP0166` | Whole Codebase (`413` `.py`, `0` silent swallows, `0` B310 sinks, `0` dup `_utc_now_iso`, `313` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `47` mypy targets, Bandit B310 removed, CI doc-sync gate) | Zero-defect verification sweep #1 (`1/2` consecutive clean passes; `tests/` untouched per Section 19) | Implemented and verified

## Cycle 169 (`v2.9.68.48` / `cp0166`) — Audited HTTP Client (Bandit B310 Removed) & `routes/test_runner.py` Extraction
- `HR-166-AUDITED-HTTP-CLIENT-REMOVE-B310` | `thermoai/core/http_client.py`, `thermoai/routes/system_integrations.py`, `.github/workflows/security.yml`, `pyproject.toml` | Replaced sole `urlretrieve` sink with redirect-validated, SSRF-guarded, size-capped `download_https_binary_atomic()` and removed `B310` from Bandit exclusions (`Rev 2.5 §5`) | Implemented and verified
- `HR-166-EXTRACT-TEST-RUNNER-ROUTER` | `thermoai/routes/test_runner.py`, `thermoai/api.py`, `pyproject.toml` | Extracted all 9 test-runner endpoints out of `api.py:create_app()` behind one shared hosted security gate with 100% contract parity (`M-01`, `Rev 2.5 §14`) and expanded `[tool.mypy]` to 47 modules | Implemented and verified

## Cycle 168 (`v2.9.68.47` / `cp0165`) — Post-`cp0163` Independent Clean Verification Sweep #2 (`2/2` Consecutive Clean Passes, `0` defects)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-2-POST-CP0163` | Whole Codebase (`411` `.py`, `0` silent swallows repo-wide, `0` duplicate `_utc_now_iso`, `313` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `45` mypy targets, AFK scheduler resume, unified SSE multiplexer, 3-way `DatasetStatCache`, unified 30s WAL auxiliary SQLite, CI doc-sync gate, canonical 25-class + 15 Annexure-1 manifest) | Zero-defect verification sweep #2 (`2/2` consecutive clean passes; sandbox gate complete; `tests/` untouched per Section 19) | Implemented and verified

## Cycle 167 (`v2.9.68.46` / `cp0164`) — Post-`cp0163` Independent Clean Verification Sweep #1 (`1/2`, `0` defects)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-1-POST-CP0163` | Whole Codebase (`411` `.py`, `0` silent swallows repo-wide, `0` duplicate `_utc_now_iso`, `313` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `45` mypy targets, AFK scheduler resume, unified SSE multiplexer, 3-way `DatasetStatCache`, unified 30s WAL auxiliary SQLite, CI doc-sync gate, canonical 25-class manifest) | Zero-defect verification sweep #1 (`1/2` consecutive clean passes; `tests/` untouched per Section 19) | Implemented and verified

## Cycle 166 (`v2.9.68.45` / `cp0163`) — 4-PDF Reconciliation, AFK Scheduler Resume & Unified Multiplexed SSE
- `HR-163-SCHEDULER-AFK-RESUME-INTERRUPTED` | `thermoai/training_scheduler.py`, `thermoai/api.py` | Added `resume_interrupted()` + `POST /api/v1/train/scheduler/resume-interrupted` + `_run_loop(start_index=...)` for unattended AFK restart recovery (`Rev 2.5 §3.1`) | Implemented and verified
- `HR-163-UNIFIED-SSE-MULTIPLEXER` | `thermoai/routes/job_events.py`, `thermoai/api.py`, `pyproject.toml` | Added unified multiplexed SSE stream `GET /api/v1/events/stream` pushing active jobs/scheduler/Copilot strictly on state change (`Rev 2.5 §10.4`) and expanded `[tool.mypy]` to 45 modules | Implemented and verified
- `HR-163-PDF-RECONCILIATION-AUDIT` | `PROJECT_AUDIT.md`, `PENDING_TASKS.md` | Reconciled all items across `Rev 2.5`, `defects-and-remediations.pdf`, `Maintainability Assessment`, and `Mathematical Audit`; all P0/P1/P2 functional & security items complete, optional structural refactors & WS14 GPU/pytest acceptance explicitly cataloged | Implemented and verified

## Cycle 165 (`v2.9.68.44` / `cp0162`) — Post-`cp0161` Independent Clean Verification Sweep #1 (`1/2`, `0` defects)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-1-POST-CP0161` | Whole Codebase (`411` `.py`, `0` silent swallows repo-wide, `0` duplicate `_utc_now_iso`, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `44` mypy targets, 3-way `DatasetStatCache`, unified 30s WAL auxiliary SQLite helper, CI doc-sync gate, canonical 25-class manifest) | Zero-defect verification sweep #1 (`1/2` consecutive clean passes; `tests/` untouched per Section 19) | Implemented and verified

## Cycle 164 (`v2.9.68.43` / `cp0161`) — 3-Way Shared `DatasetStatCache` Wiring & Core Utility Deduplication
- `HR-161-THREE-WAY-DATASET-STAT-CACHE` | `thermoai/dataset_index.py`, `thermoai/training.py`, `thermoai/training_scheduler.py` | Wired shared persisted `DatasetStatCache` into `DatasetIndexService._scan_locked()` (label `class_counts`) and `prepare_virtual_dataset()` (image `sha256`), completing 3-way cache sharing (`Rev 2.5 §4`) | Implemented and verified
- `HR-161-CORE-TIME-AND-HASH-DEDUP` | `copilot_sequence_supervisor.py`, `mcp_vlm_eval.py`, `test_runner.py`, `training_scheduler.py`, `manifest.py`, `export.py`, `training_preflight.py`, `training.py` | Deduplicated all 4 `_utc_now_iso` (+ `_utc_today`) and 4 SHA-256 file hashers onto `thermoai/core/` with 100% alias preservation (`Rev 2.5 §14`) | Implemented and verified

## Cycle 163 (`v2.9.68.42` / `cp0160`) — Post-`cp0158` Independent Clean Verification Sweep #2 (`2/2` Consecutive Clean Passes, `0` defects)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-2-POST-CP0158` | Whole Codebase (`411` `.py`, `0` silent swallows repo-wide, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `44` mypy targets, unified 30s WAL auxiliary SQLite helper, CI doc-sync gate, canonical 25-class manifest) | Zero-defect verification sweep #2 (`2/2` consecutive clean passes; sandbox gate complete; `tests/` untouched per Section 19) | Implemented and verified

## Cycle 162 (`v2.9.68.41` / `cp0159`) — Post-`cp0158` Independent Clean Verification Sweep #1 (`1/2`, `0` defects)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-1-POST-CP0158` | Whole Codebase (`411` `.py`, `0` silent swallows repo-wide, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `44` mypy targets, unified 30s WAL auxiliary SQLite helper, CI doc-sync gate, canonical 25-class manifest) | Zero-defect verification sweep #1 (`1/2` consecutive clean passes; `tests/` untouched per Section 19) | Implemented and verified

## Cycle 161 (`v2.9.68.40` / `cp0158`) — Unified Auxiliary SQLite 30s WAL Helper (`thermoai/core/sqlite.py`)
- `HR-158-UNIFIED-AUX-SQLITE-30S-WAL` | `thermoai/core/sqlite.py`, `ai_copilot.py`, `annotation.py`, `email_delivery.py`, `vlm_review.py`, `vlm_service.py`, `diagnostics.py`, `ingest.py`, `pyproject.toml` | Unified all 14 legacy 5s/10s auxiliary `sqlite3.connect()` calls onto `open_tuned_sqlite()` (`busy_timeout=30000`, `WAL`, `synchronous=NORMAL`, `temp_store=MEMORY`) and expanded `[tool.mypy]` to 44 modules | Implemented and verified

## Cycle 160 (`v2.9.68.39` / `cp0157`) — Post-`cp0155` Independent Clean Verification Sweep #2 (`2/2` Consecutive Clean Passes, `0` defects)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-2-POST-CP0155` | Whole Codebase (`410` `.py`, `0` silent swallows repo-wide, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `43` mypy targets, CI doc-sync gate, canonical 25-class manifest) | Zero-defect verification sweep #2 (`2/2` consecutive clean passes; sandbox gate complete; `tests/` untouched per Section 19) | Implemented and verified

## Cycle 159 (`v2.9.68.38` / `cp0156`) — Post-`cp0155` Independent Clean Verification Sweep #1 (`1/2`, `0` defects)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-1-POST-CP0155` | Whole Codebase (`410` `.py`, `0` silent swallows repo-wide, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `43` mypy targets, CI doc-sync gate, canonical 25-class manifest) | Zero-defect verification sweep #1 (`1/2` consecutive clean passes; `tests/` untouched per Section 19) | Implemented and verified

## Cycle 158 (`v2.9.68.37` / `cp0155`) — Complete IEC/SenseHawk Taxonomy Manifest, Mypy 43-Module Expansion & CI Doc-Sync Gate
- `HR-155-TAXONOMY-MANIFEST-COMPLETE` | `reference/yoloe_thermal_prompts/manifest.json`, `thermoai/inference_job_runner.py`, `thermoai/export.py` | Completed C-Si P1/P2/P3 + Thin-Film IEC + 15 Annexure 1 sub-categories aligned 100% to `config/classes.json` and wired `priority_3` into Auto-VLM & GeoJSON remediation | Implemented and verified
- `HR-155-MYPY-43-AND-CI-DOCSYNC` | `pyproject.toml`, `.github/workflows/ci.yml`, `docs/CANONICAL_DOCS_INDEX.md` | Expanded `[tool.mypy]` 28->43 prod modules (Rev 2.5 §5 + M-08), added automated Release Doc-Sync CI gate, and synced `docs/CANONICAL_DOCS_INDEX.md` (M-07) | Implemented and verified

## Cycle 157 (`v2.9.68.36` / `cp0154`) — Post-`cp0152` Independent Clean Verification Sweep #2 (`2/2` Consecutive Clean Passes, `0` defects)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-2-POST-CP0152` | Whole Codebase (`410` `.py`, `0` silent swallows repo-wide, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, Docker/Caddy/JSON, zero-omission contracts) | Zero-defect verification sweep #2 (`2/2` consecutive clean passes; sandbox gate complete; `tests/` untouched per Section 19) | Implemented and verified

## Cycle 156 (`v2.9.68.35` / `cp0153`) — Post-`cp0152` Independent Clean Verification Sweep #1 (`1/2`, `0` defects)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-1-POST-CP0152` | Whole Codebase (`410` `.py`, `0` silent swallows repo-wide, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, Docker/Caddy/JSON, zero-omission contracts) | Zero-defect verification sweep #1 (`1/2` consecutive clean passes; `tests/` untouched per Section 19) | Implemented and verified

## Cycle 155 (`v2.9.68.34` / `cp0152`) — Deep Audit Bug Fixes & Zero Silent Swallows Repo-Wide
- `HR-152-WORKSPACE-BROWSE-INCLUDE-FILES` | `thermoai/api.py`, `thermoai/web/index.html` | Added `include_files: bool = False` to `GET /api/v1/workspace/browse` and wired `include_files=1` in `browseProjectPath` | Implemented and verified
- `HR-152-PER-CLASS-CONF-FLOOR` | `thermoai/inference_job_runner.py`, `thermoai/inference.py` | Loaded `class_conf_thresholds.json` from resolved `weights_value`, lowered `eff_model_conf` into `adapter.predict()`, and enforced `_effective_conf_thresh_for_class()` across all pipeline gates | Implemented and verified
- `HR-152-DISK-YOLOE-LOCAL-PROMPT-REF` | `thermoai/yoloe_pass2.py` | Centered disk-streaming YOLOE `refer_tile` on prompt region and translated prompt bboxes into local coordinates | Implemented and verified
- `HR-152-ZERO-SILENT-SWALLOWS-REPO-WIDE` | `41` production Python modules | Replaced all `83` remaining silent `except ...: continue` handlers with structured debug logging (`0` bare/pass/continue silent swallows across all `151` prod `.py` files) | Implemented and verified

## Cycle 154 (`v2.9.68.33` / `cp0151`) — Post-Fix Independent Clean Verification Sweep #1 (`1/2`, `0` defects)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-1-POST-CP0150` | Whole Codebase (`410` `.py`, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, Docker/Caddy/JSON, zero-omission contracts) | Zero-defect verification sweep #1 (`1/2` consecutive clean passes; `tests/` untouched per Section 19) | Implemented and verified

## Cycle 153 (`v2.9.68.32` / `cp0150`) — Shared Persisted Dataset Stat Cache, Authenticated SSE (`WEB-06`) & Review Viewport Culling
- `HR-150-SHARED-DATASET-STAT-CACHE` | `thermoai/dataset_stat_cache.py`, `thermoai/training_scheduler.py` | Persisted `(path, mtime_ns, size, sha256, class_counts)` cache wired into scheduler validation class count lookups | Implemented and verified
- `HR-150-AUTH-SSE-FETCH-STREAM` & `HR-150-REVIEW-VIEWPORT-CULLING` | `thermoai/web/index.html` | Authenticated Bearer-token `fetch()` SSE reader (`WEB-06`) and `+15%` spatial viewport culling for `>250` detection overlays in `ReviewPage` (`0` missing CSS) | Implemented and verified

## Cycle 152 (`v2.9.68.31` / `cp0149`) — Critical Bugs #3 & #4 Closed + Granular `cp0130`–`cp0149` Issue Ledger
- `HR-149-BUG3-RECALL-WIRING` | `thermoai/recall_recovery.py`, `copilot_sequence_supervisor.py`, `training.py`, `inference.py`, `inference_job_runner.py` | Wired `cls_pw=1.45`/warm `AdamW` into Copilot, `<=10%` hard-neg tile cap into `prepare_virtual_dataset()`, and sibling `class_conf_thresholds.json` into `InferencePipeline` | Implemented and verified
- `HR-149-BUG3-OBB-GSD` | `thermoai/obb.py`, `thermoai/gsd.py` | Switched `polygon_to_xywha()` to `poly.convex_hull` and inspected `crs.axis_info` on geographic CRS GSD | Implemented and verified
- `HR-149-BUG4-CLOUD-VLM-UI` | `thermoai/settings.py`, `thermoai/ai_provider.py`, `thermoai/web/index.html` | Added `VLM.FallbackToCopilotKey`, 1-click Cloud VLM presets (Gemini 2.5 Flash / GPT-4o clearing `BaseUrl`), replaced `window.confirm()` in Review with `confirmAction()`, and migrated `browseProjectPath` strictly to `/api/v1/workspace/browse` | Implemented and verified
- `AUD-01`–`AUD-10`, `WEB-01`–`WEB-05`, `VLM-01`–`VLM-03`, `CALC-01`–`CALC-04`, `RAD-01`–`RAD-03`, `SEC-01`/`SEC-03`/`SEC-04` (`cp0130`–`cp0148`) | Core backend, workers, radiometry, geospatial, YOLOE Pass-2, Auto-VLM multimodal crops/Undo/GeoJSON, and Web UI | Granular per-issue remediation closed across `cp0130`–`cp0149` (sandbox quicktests PASS; WS14 pytest + 24 GB CUDA GPU verification pending) | Implemented — environment-dependent verification pending

## Cycle 151 (`v2.9.68.30` / `cp0148`) — Critical Bug #1 (Multimodal Auto-VLM Crops/Undo/GeoJSON) & Bug #2 (Tiled Disk-Streaming YOLOE Pass-2)
- `HR-148-BUG1-MULTIMODAL-VLM-CROPS-UNDO-GEOJSON` | `thermoai/inference_job_runner.py`, `thermoai/store.py` | Attached base64 JPEG `[ORTHO | RAW #1 | RAW #2]` thermal crops + `<think>` stripping to `build_default_auto_vlm_verifier()`, fixed SQLite `CHECK`-safe persistence & filtering of `"vlm_auto_reclassified"`, added `record_auto_vlm_review_events()` for 1-click Undo, and registered standalone `<site>_reviewed.geojson` directly as a `"geojson"` export | Implemented and verified
- `HR-148-BUG2-YOLOE-TILED-DISK-STREAMING` | `thermoai/yoloe_pass2.py`, `thermoai/inference_job_runner.py` | Implemented overlapping `1024×1024` tiled YOLOE sweep (`_run_ultralytics_yoloe_tiled`) and disk-streaming tiled fallback (`_run_disk_tiled_yoloe`) with full-ortho coordinate remapping | Implemented and verified

## Cycle 150 (`v2.9.68.29` / `cp0147`) — Auto VLM `smart` / `doubtful_only` / `all` Gate Modes & Detect UI Wiring
- `HR-147-VLM-GATE-DOUBTFUL-ONLY-AND-SMART-UI` | `thermoai/schemas.py`, `thermoai/settings.py`, `thermoai/inference_job_runner.py`, `thermoai/standalone_runner.py`, `thermoai/web/index.html` | Added selectable `doubtful_only` mode alongside default `smart` and `all`, persisted in SettingsStore and wired into Detect UI (`0` missing CSS, `tests/` untouched) | Implemented and verified

## Cycle 149 (`v2.9.68.28` / `cp0146`) — Independent Clean Verification Sweep #2 Post-`cp0144` (`2/2` Consecutive Clean Passes, `0` defects)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-2-POST-CP0144` | Whole Codebase (`409` `.py`, `311` routes, `95` MCP links, `136` UI routes, `743` CSS selectors, Docker/Caddy/JSON, zero-omission contracts) | Zero-defect verification sweep #2 (`2/2` consecutive clean passes; `tests/` untouched per Section 19) | Implemented and verified

## Cycle 148 (`v2.9.68.27` / `cp0145`) — Independent Clean Verification Sweep #1 Post-`cp0144` (`0` defects)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-1-POST-CP0144` | Whole Codebase (`409` `.py`, `311` routes, `95` MCP links, `136` UI routes, `743` CSS selectors, Docker/Caddy/JSON, zero-omission contracts) | Zero-defect verification sweep #1 (`1/2` consecutive clean passes; `tests/` untouched per Section 19) | Implemented and verified

## Cycle 147 (`v2.9.68.26` / `cp0144`) — UI Modules Switchboard, Review VLM Change Column & Silent `continue` Telemetry
- `HR-144-UI-MODULES-SWITCHBOARD` & `HR-144-UI-REVIEW-VLM-CHANGE-COL` | `thermoai/web/index.html` | Wired `Settings -> Modules & Connectors` (`GET/PATCH /api/v1/modules` + `/health`) and Review `VLM Change` filter/column (`0` missing CSS, `136/136` UI routes matched) | Implemented and verified
- `HR-144-SILENT-CONTINUE-TELEMETRY` | `thermoai/api.py`, `thermoai/inference.py`, `thermoai/missed_geojson_import.py`, `thermoai/plugins/raw_frame_registration.py`, `thermoai/routes/chunked_uploads.py` | Replaced all `21` silent `except ...: continue` blocks with structured debug logging | Implemented and verified

## Cycle 146 (`v2.9.68.25` / `cp0143`) — Bounded RAM Eviction, Live YOLOE/VLM Wiring & IEC 62446 Remediation
- `HR-143-ORTHO-RAM-CAP-AND-EVICT` | `thermoai/inference.py`, `thermoai/training_job_runner.py`, `thermoai/vlm_trainer.py` | Enforced `SOLARPV_ORTHO_RAM_CACHE_MAX_MB` and auto-evicted cached orthomosaic RAM before PyTorch/CUDA and VLM LoRA training | Implemented and verified
- `HR-143-LIVE-YOLOE-VLM-WIRING` | `thermoai/inference_job_runner.py` | Plumbed cached `image_rgb` + `gsd_m_per_px` to `YOLOEPass2Connector` and wired fault-isolated `build_default_auto_vlm_verifier()` (`vlm_strict`) | Implemented and verified
- `HR-143-IEC62446-GEOJSON-REMEDIATION` | `thermoai/export.py` | Emitted `iec_severity_level` (`Delta-T > 40 C -> 3`) and SenseHawk `remediation_recommendation` in GeoJSON properties | Implemented and verified

## Cycle 145 (`v2.9.68.24` / `cp0142`) — Independent Clean Verification Sweep #2 (`2/2` Consecutive Clean Passes, `0` defects)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-2` | Whole Codebase (`409` `.py`, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, Docker/Caddy/JSON, zero-omission contracts) | Zero-defect verification sweep #2 (`2/2` consecutive clean passes; sandbox gate complete) | Implemented and verified

## Cycle 144 (`v2.9.68.23` / `cp0141`) — Independent Clean Verification Sweep #1 (`0` defects, Post-`cp0140`)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-1` | Whole Codebase (`409` `.py`, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, Docker/Caddy/JSON) | Zero-defect verification sweep #1 (`1/2` consecutive clean passes) | Implemented and verified

## Cycle 143 (`v2.9.68.22` / `cp0140`) — P0 `InferenceJobRunner` Method Binding & CSS Parity Hotfix
- `HR-140-P0-INFERENCE-RUNNER-METHOD-BINDING` | `thermoai/inference_job_runner.py`, `tests/test_v2_9_68_22_cp0140_runner_method_and_css_fix.py` | Promoted VLM review constants/helper cleanly to module level and restored `InferenceJobRunner.run_detection_job` inside class (`0` undefined symbols across all 409 `.py` files) | Implemented and verified
- `HR-140-CSS-MAX-W-92` & `HR-140-LEGACY-TEST-ALIGNMENT` | `thermoai/web/index.html`, 4 legacy test files | Added `.max-w-[92%]` utility and aligned 4 pre-Rev-2.5 assertions (`cache_size`, `busy_timeout_ms`, version, cross-tech opt-in) | Implemented and verified

## Cycle 142 (`v2.9.68.21` / `cp0139`) — Independent Clean Verification Sweep #1 (`0` defects)
- `HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-1` | Whole Codebase (`408` `.py`, `311` routes, `95` MCP links, `135` UI routes, `745` CSS selectors, Docker/Caddy/JSON) | Zero-defect verification sweep #1 (`1/2` consecutive clean passes) | Implemented and verified

## Cycle 141 (`v2.9.68.20` / `cp0138`) — Implemented & Sandbox-Verified
- `CALC-01` & `CP0138-TILE-ETAG-FAST-PNG` | `thermoai/routes/raster_preview.py` | Added `virtual_size`/`padded_width`/`padded_height`, `pixel_center_native_x`/`y` (`col+0.5, row+0.5`), fast PNG `compress_level=1`, and deterministic `ETag` headers | Implemented and verified
- `SEC-03-COMPLETE-SWEEP` | `thermoai/raster_cache.py`, `thermoai/routes/raster_preview.py`, `thermoai/negative_samples.py`, `thermoai/ingest.py`, `thermoai/routes/chunked_uploads.py` | Replaced all remaining user-facing `rasterio.open()` calls with `_fast_gdal_env` + `_safe_rasterio_open` | Implemented and verified

## Cycle 140 (`v2.9.68.19` / `cp0137`) — Implemented & Sandbox-Verified
- `SEC-04` | `thermoai/secret_store.py` | Key-versioned (`v1:`/`v2:`) Fernet tokens, `MultiFernet` zero-downtime dual-key `rotate_key()`, canonical `atomic_write_bytes`, and legacy raw-key compatibility | Implemented and verified
- `CP0137-RECALL-RECOVERY-POLICY` | `thermoai/recall_recovery.py`, `thermoai/training_live_metrics.py` | Asymmetric `cls_pw=1.45`, 10% hard-negative tile cap, warm fine-tune `AdamW` preset, and automatic `class_conf_thresholds.json` export | Implemented and verified
- `CP0137-ZERO-OMISSION-CONTRACTS` | `tests/contracts/baseline_snapshot.json`, `tests/test_zero_omission_contracts.py` | Frozen baseline parity gate across `311` FastAPI routes, `99` MCP tools, SQLite schema, settings keys, and 41 classes | Implemented and verified

## Cycle 139 (`v2.9.68.18` / `cp0136`) — Implemented & Sandbox-Verified
- `WEB-03` | `thermoai/web/index.html`, `tests/test_v2_9_68_18_cp0136_frontend_core_and_rad01.py` | Verified 100% static UI-to-backend route parity (`135/135` across `334` routes) and locked automated CI check | Implemented and verified
- `WEB-04` & `WEB-05` | `thermoai/web/index.html` | Updated Copilot banner RPD/RPM/`model_used` display and gated all 12 background `setInterval` timers on `isTabVisible()` | Implemented and verified
- `CP0136-CORE-UTILS` | `thermoai/core/{__init__,filesystem,time_utils,hashing}.py`, `thermoai/copilot_sequence_supervisor.py`, `thermoai/connectors/registry.py` | Consolidated canonical atomic writers (`O_NOFOLLOW`, `fsync`, Windows retry backoff), UTC helpers, and SHA-256 helpers | Implemented and verified
- `RAD-01` | `thermoai/radiometry.py` | Added `verify_radiometric_band_metadata()` (blocking 8-bit visual pseudo-Celsius) and `classify_iec_62446_severity()` (`Delta-T > 40 C -> Severity 3`) | Implemented and verified

## Cycle 138 (`v2.9.68.17` / `cp0135`) — Implemented & Sandbox-Verified
- `CP0135-CONNECTOR-REGISTRY` | `thermoai/connectors/{__init__,contracts,registry}.py`, `thermoai/routes/modules.py`, `thermoai/api.py`, `thermoai/auth.py` | 6 typed connector protocols, lazy `ConnectorRegistry`, circuit-breaker sandbox, SSRF-guarded HMAC webhooks, and `GET/PATCH /api/v1/modules` RBAC routes | Implemented and verified
- `CP0135-STANDALONE-ADAPTER` | `thermoai/standalone_runner.py`, `tools/export_standalone_inference.py` | Non-disruptive ASGI-free `PersistencePort` + `InMemoryPersistenceAdapter` + standalone manifest checker preserving 100% of live/batch SQLite workflows | Implemented and verified
- `CALC-04` | `thermoai/geo.py`, `thermoai/export.py`, `thermoai/gsd.py` | `polygon_area_m2_any_crs()`, geodesic `area_m2` for `EPSG:4326` GeoJSON exports, and safe GDAL drivers in `gsd.py` | Implemented and verified

## Cycle 137 (`v2.9.68.16` / `cp0134`) — Implemented & Sandbox-Verified
- `CP0134-YOLOE-PASS2-CONNECTOR` | `thermoai/yoloe_pass2.py`, `thermoai/inference_job_runner.py`, `thermoai/schemas.py` | Lazy-loaded full-orthomosaic untrained YOLOE-26 visual-prompt Pass-2 connector with `*-seg-pf.pt` rejection and graceful skip | Implemented and verified
- `CP0134-FP-GATES-A-B-C` | `thermoai/yoloe_pass2.py` | Layout-agnostic FP Gates A (negative prompts), B (GSD + `theta_site` orientation), and C (3x rectilinear Sobel contrast & peer thermal step) | Implemented and verified
- `CP0134-THERMAL-PROMPT-MANIFEST` | `reference/yoloe_thermal_prompts/manifest.json` | IEC 62446 Poly/Thin-Film remediation taxonomy, `delta_T > 40 C` Severity 3 threshold, Thin-Film Annexure 1 subcategories, and Gate-A negative classes | Implemented and verified
- `CP0134-TRIAGE-MAP-PRESERVED` | `thermoai/inference.py` | Bypassed legacy heuristic brightness scanners under `enable_yoloe_pass2=True` and preserved `triage_map` in `hybrid_triangulation_summary` | Implemented and verified

## Cycle 136 (`v2.9.68.15` / `cp0133`) — Implemented & Sandbox-Verified
- `VLM-02` / `VLM-03` | `thermoai/schemas.py`, `thermoai/store.py`, `thermoai/inference_job_runner.py`, `thermoai/export.py` | Automated `phase="vlm_review"`, idempotent VLM audit columns, immutable `yolo_original_class_*`, default `rejected_fp` exclusion in GeoJSON, and VLM columns in GeoJSON/CSV | Implemented and verified
- `CALC-02` | `thermoai/defect_stitching.py` | Doubled-angle vector averaging (`circular_mean_axis_rad`) for OBB axis consensus | Implemented and verified
- `CALC-03` | `thermoai/dataset_builder.py` | 1.5 px margin / single-tile `>= 0.85` coverage polygon retention in `_components_for_tile()` | Implemented and verified
- `RAD-02` | `thermoai/filesystem.py`, `thermoai/folder_supervision.py` | Unified `canonical_image_key()` and hit/miss counters on folder supervision lookups | Implemented and verified
- `SEC-03` | `thermoai/inference.py`, `thermoai/dataset_builder.py` | Explicit `allowed_drivers=["GTiff", "PNG", "JPEG"]` and `GDAL_SKIP="VRT,DOD,HTTP"` | Implemented and verified

## Cycle 135 (`v2.9.68.14` / `cp0132`) — Implemented & Sandbox-Verified
- `CP0132-SQLITE-POOL` | `thermoai/store.py`, `thermoai/backup.py` | Thread-local SQLite connection pooling (`cache_size=-65536`, `mmap_size=268435456`), pool drain on restore, and batched `update_detections_temperatures()` | Implemented and verified
- `CP0132-POLL-DEDUP` | `thermoai/training_scheduler.py` | Single `live_metrics` snapshot per loop tick gated on telemetry mtime or `can_poll_now()` | Implemented and verified
- `WEB-02` | `thermoai/api.py`, `thermoai/web/index.html` | 5s server mtime cache on `/api/v1/workspace/browse` + 15s client `WORKSPACE_BROWSE_CACHE` and remote modal directory picker | Implemented and verified
- `CP0132-DEEPNESS-ONNX` | `thermoai/schemas.py`, `thermoai/routes/onnx_export.py` | Static QGIS Deepness `YOLO_Ultralytics_obb` ONNX export with embedded `metadata_props` | Implemented and verified
- `AUD-09` | `docker-compose.yml`, `docker-compose.https.yml`, `run_api.py` | `120s` `stop_grace_period`, trusted Caddy ingress subnet `172.29.83.0/24`, and Uvicorn `limit_concurrency` / `timeout_keep_alive` | Implemented and verified

## Cycle 134 (`v2.9.68.13` / `cp0131`) — Implemented & Sandbox-Verified
- `AUD-01` | `thermoai/copilot_sequence_supervisor.py`, `thermoai/training_scheduler.py` | Wired real `ai_provider.chat()` advisor (`build_ai_provider_advisor`), added rolling 60s RPM/TPM + daily RPD quotas, stopped burning quota on deterministic fallback | Implemented and verified
- `HR-131-PLUMBING` & `RAD-03` | `thermoai/training_scheduler.py`, `thermoai/training_job_runner.py` | Plumbed `val_class_counts`, `cls_pw`, `consolidation_epochs`; separated `copilot_aborted` from `stuck_stopped`; translated `optimizer="auto"` -> `AdamW` on warm fine-tunes | Implemented and verified
- `AUD-05` / `SEC-01` | `thermoai/ai_provider.py` | Added DNS-rebinding suffix blocklist and `socket.getaddrinfo()` private/link-local/metadata IP checks before outbound HTTP calls | Implemented and verified

## Cycle 133 (`v2.9.68.12` / `cp0130`) — Implemented & Sandbox-Verified
- `AUD-02` | `thermoai/copilot_sequence_supervisor.py`, `thermoai/training_scheduler.py` | Blocked null-metric champion overwrite and added per-class regression gate (`-2%` mAP@50, `-3%` P/R) | Implemented and verified
- `AUD-03` | `thermoai/api.py` | Removed hosted-mode `McpAutoApproveMode` test-runner bypass across all 3 start routes | Implemented and verified
- `AUD-04` | `thermoai/auth.py`, `thermoai/api.py` | Locked `/api/v1/workspace/browse` to `admin`, checked root symlink, returned hosted relative paths | Implemented and verified
- `AUD-06` | `thermoai/training_scheduler.py` | Technology-scoped `find_latest_completed_best_pt(technology=...)` with explicit `allow_cross_tech_chain` opt-in | Implemented and verified
- `AUD-07` | `thermoai/training_scheduler.py`, `thermoai/routes/job_lifecycle.py`, `thermoai/api.py` | Manual stop/pause/cancel/train automatically invoke `intervene_human()` | Implemented and verified
- `AUD-08` / `WEB-01` | `thermoai/web/index.html` | Added 3 missing CSS utilities (`accent-[var(--accent)]`, `hover:border-cyan-500/50`, `hover:text-cyan-300`) | Implemented and verified
- `VLM-01` | `thermoai/ai_provider.py` | Cloud VLM providers ignore sticky local Ollama loopback `BaseUrl` unless forced by `SOLARPV_VLM_BASE_URL` | Implemented and verified
- `AUD-10` & Hygiene | `thermoai/mcp_server.py`, root tracking docs, `tests/test_v2_9_68_12_cp0130_audit_hardening.py` | Eliminated silent `except ...: pass` and synced all release records to `v2.9.68.12` / `cp0130` | Implemented and verified

## Cycle 132 (`v2.9.68.7` / `cp0079`) — Implemented & Sandbox-Verified
- `HR-79-DEDUP-FEEDBACK-MERGE` | `thermoai/training.py` | Label-aware multi-box feedback consolidation + unioned supervision masks + replay_bank merge | Implemented and verified
- `HR-79-BLANK-NODATA-SKIP` | `thermoai/training.py`, `thermoai/dataset_builder.py` | All-zero NoData tile pre-filter + sparse scanline collar mask + blank PNG suppression | Implemented and verified
- `HR-79-STORE-EMAIL-TEMP-PARITY` | `thermoai/store.py` | Top-level `extra_measurement` calibrated temperature persistence & hydration | Implemented and verified

## Cycle 131 (`v2.9.68.6` / `cp0078`) — Implemented & Sandbox-Verified
- `HR-78-EMAIL-ZIP-JAIL-AND-TEMP-HYDRATION` | `thermoai/email_delivery.py` | Confined `image_zip_path` inside `SOLARPV_HOME`, hydrated `extra_measurement` temperatures in emailed GeoJSON, and hardened `SOLARPV_EMAIL_MAX_MIB` | Implemented and verified
- `HR-78-LABELINSPECTOR-VLM-ISOLATION-AND-LINK-GUARDS` | `thermoai/labelinspector.py` | Enforced strict VLM provider isolation, `<think>` stripping, `allowed_root` `data.yaml` boundary, and `os.walk(followlinks=False)` + symlink rejection | Implemented and verified
- `HR-78-UPLOAD-ZIP-SYMLINK-AND-PT-MAGIC` | `thermoai/routes/chunked_uploads.py` | Added ZIP symlink/case-collision rejection and `.pt` PyTorch archive header verification | Implemented and verified

## Cycle 130 (`v2.9.68.5` / `cp0077`) — Implemented & Sandbox-Verified
- `HR-77-VLM-MATH-IMPORT` | `thermoai/vlm_service.py` | Restored `import math` for `_iec_severity_cue_label` & visual-cue crop preview | Implemented and verified
- `HR-77-COPILOT-LEDGER-RELEASE-AND-PARENT-LINK` | `thermoai/ai_copilot.py`, `thermoai/api.py` | Parent symlink guard + atomic `consumed_at` claim/release/finalize lifecycle | Implemented and verified
- `HR-77-QGIS-FEEDBACK-SYNC` | `thermoai/routes/qgis_plugin.py` | Bidirectional `1.0x` TP & `2.0x` hard-negative feedback sync across QGIS review/undo | Implemented and verified
- `HR-77-MCP-MULTI-TIF-AND-PAUSE-PHASE` | `thermoai/mcp_server.py` | `_job_summary()` `effective_status='paused'` on `pause_job`/`resume_job` + `selected_tif_paths` forwarding | Implemented and verified

## Cycle 122 (`v2.9.68.0` / `cp0069`) — Implemented & Sandbox-Verified
- `HR-69-MAKEDATA-RAM-PRELOAD` | `thermoai/dataset_builder.py`, `thermoai/inference.py` | Default RAM preload with Windows `GlobalMemoryStatusEx`, `_MakeDataMemoryBudget` semaphore & spatially contiguous >RAM fallback | Implemented and verified
- `HR-69-MAKEDATA-VEC-GRID` | `thermoai/dataset_builder.py` | C-vectorized Shapely 2 `STRtree.query()` window preflight + parallel OBB clipping | Implemented and verified
- `HR-69-MAKEDATA-GEOJSON-FAST` | `thermoai/dataset_builder.py` | Single-read GeoJSON SHA-256/bbox cache + $O(1)$ geographic bbox prefilter for Master GeoJSONs | Implemented and verified
- `HR-69-MAKEDATA-FAST-IO-GRAY` | `thermoai/dataset_builder.py`, `thermoai/grayscale_dataset.py` | 32-core CPU scaling, `memoryview` PNG writes, $O(1)$ parent link check & OpenCV/IHDR grayscale mirror | Implemented and verified

## Cycle 120 (`v2.9.67.99` / `cp0067`) — Implemented & Sandbox-Verified
- `HR-67-RAD-01` | `thermoai/radiometry.py` | Multi-view glare reconciliation compares `ordered[-1]` vs `ordered[-2]` and reconciles `ordered[:-1]` | Implemented and verified
- `HR-67-RAD-02` | `thermoai/radiometry.py` | DJI `int16` sentinel check & NaN-safe normalized bilinear reflectance resampling | Implemented and verified
- `HR-67-FLIR-01` | `thermoai/flir_radiometry.py` | FLIR `.seq`/`.fff` size caps, `flirpy` sentinel clamp, stem sanitization & symlink guard | Implemented and verified
- `HR-67-VLM-01` | `thermoai/vlm_service.py`, `thermoai/api.py` | VLM pending-action rollback, run-ownership & status guards, batch tech exclusion/consolidation & O(1) job summary lookup | Implemented and verified

## Cycle 119 (`v2.9.67.99` / `cp0066`) — Implemented & Sandbox-Verified
- `HR-99-INFER-PASS2-CLASS-FILTER` | `thermoai/inference.py`, `thermoai/inference_job_runner.py` | Pass-2 synthetic proposals gated by `allowed_output_classes` across tile/full/batch paths & `_pixel_to_local_metres_matrix` axis guard | Implemented and verified
- `HR-99-OPT3-MULTIVIEW-HOMOGRAPHY-GUARD` | `thermoai/inference.py` | Positive-determinant, finiteness, and convexity gates on Option-3 pairwise raw homographies | Implemented and verified
- `HR-99-RETENTION-FAST-JSON1` | `thermoai/store.py`, `thermoai/retention.py` | SQLite JSON1 fast retention job scan without hydrating >32 KiB detection arrays | Implemented and verified
- `HR-99-INFER-ZIP-WARN-AND-RUN-STOP-PARITY` | `thermoai/inference_job_runner.py`, `thermoai/dataset_jobs.py`, `thermoai/routes/system_integrations.py` | Fixed premature `image_zip_error` return, added `enqueue_run_stopped` parity, and preserved remote tunnel MCP token | Implemented and verified
- `HR-99-TENANT-ALLOWLIST-ISOLATION` (`HR-AUD-09`) | `thermoai/auth.py`, `.env.example`, `HOSTED_DEPLOYMENT.md` | `SOLARPV_ALLOWED_TENANT_ID` OIDC tenant fence | Implemented and verified

## Cycle 115 (`v2.9.67.96` / `cp0062`) — Implemented & Sandbox-Verified
- `HR-96-FAST-CACHE-CLEANUP` | `thermoai/store.py`, `thermoai/training_job_runner.py`, `thermoai/api.py`, `thermoai/routes/projects.py` | O(1) retryable-only dataset ref lookup without `SELECT * FROM jobs` | Implemented and verified
- `HR-96-NONBLOCKING-DATALOADER-TEARDOWN` | `thermoai/training_job_runner.py`, `thermoai/yolo26_obb.py`, `run_training_worker.py` | Bounded daemon DataLoader teardown, queue `cancel_join_thread`, `_shutdown=True` GC guard, hung worker kill | Implemented and verified
- `HR-96-SNAPSHOT-BEFORE-CLEANUP` | `thermoai/training_job_runner.py`, `thermoai/training_worker_services.py` | Terminal snapshot & run-stop alerts published immediately after DB commit and before teardown/cache cleanup | Implemented and verified

## Cycle 114 (`v2.9.67.95` / `cp0061`) — Implemented & Sandbox-Verified
- `HR-95-P1-REGISTRATION-GATES` | `thermoai/plugins/raw_frame_registration.py` | Ortho-collinearity rejection, native quad convexity/bounds check, all-stage GPS/POS drift caps | Implemented and verified
- `HR-95-P2-GEO-EXPORT-AND-REVIEW-GUARDS` | `thermoai/geo.py`, `thermoai/export.py`, `thermoai/web/index.html` | Offline-safe PROJ default, interior-hole & rotated-affine GeoJSON export guards, Review/Detect async generation & `AbortController` guards | Implemented and verified
- `HR-95-HOST-ADMIN-RBAC-AND-TUNNEL-BOUNDARY` | `thermoai/auth.py`, `thermoai/api.py`, `thermoai/routes/system_integrations.py` | Admin RBAC on `local-tunnel`/`preflight`, non-mutating hosted preflight, expanded `via_local_tunnel` host-admin block | Implemented and verified

## Cycle 113 (`v2.9.67.94` / `cp0060`) — Implemented & Sandbox-Verified
- `HR-94-TORCH-CLI-CONTRACT` | `install_torch.py`, `thermoai/routes/system_integrations.py`, `thermoai/web/index.html` | Unified `--channel`/`--verify` CLI & `cu126/cu128/cu130/cu132/cpu/auto` contract | Implemented and verified
- `HR-94-VLM-TORCH-RC` | `thermoai/vlm_trainer.py` | Fail closed on non-zero `install_torch.py` exit status | Implemented and verified
- `HR-94-RAG-HARDENING` | `thermoai/hybrid_pipeline.py`, `thermoai/routes/detection_exports.py` | `O_CREAT|O_EXCL|O_NOFOLLOW` atomic RAG writes, SHA-256 collision-free IDs, project lookup, corrupt-JSON preservation | Implemented and verified
- `HR-94-LOCAL-TUNNEL-SECURITY` & `HR-94-AUTH-IMG-RELOAD` | `thermoai/api.py`, `thermoai/routes/system_integrations.py`, `thermoai/web/index.html` | Loopback-only host-admin boundary for tunnel traffic, `Cf-Visitor` + case-folded HTTPS Origin check, exclusive config writes, `ProtectedImg` 401 prompt + auth-change reload | Implemented and verified
- `HR-94-SILENT-EXCEPT-ZERO` | `thermoai/api.py`, `thermoai/store.py`, `thermoai/routes/system_integrations.py`, `thermoai/training.py` | 0 bare/silent except-pass handlers across all 131 non-test Python files | Implemented and verified
- `HR-94-RELEASE-RECORDS-SYNC` | Root 6 records + `STATUS.md` + `docs/AUDIT_COVERAGE.tsv` | Full `v2.9.67.94` (`cp0060`) release & coverage synchronization | Implemented and verified

# HelioRise 2.9.67.22 · Cycle 41

Audit in progress on codex/solar-pv-2.9.67.22. Local 2.9.67.21 superseded GitHub 8198e6a. Sync commit 1ba6c92 preserved the repository README structure and GitHub-only checks. Corrections 1496543 and 8e91d57. [CI](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/runs/50568946645) and [security](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/runs/50568946692) passed.

Windows Python 3.10 CPU suite passed 728 with 24 skipped, zero failed, 406 warnings. Rasterio emitted a Windows native diagnostic during initialization although raster checks and pytest finished successfully. Investigate that environment before deployment. Ruff and scoped mypy passed. Review displayed actual raster pixels in headless Chrome. High zoom and rapid site switching need separate verification.

Two real surveys produced 58 valid polygons, 63 tiles and 105 overlapping OBB labels. Training preparation split 50/13 with no shared file hashes. This does not measure spatial independence or accuracy. Known crops from three mosaics registered with SIFT within 0.012 px forward and rounded to zero reverse error. Independent drone frames require separate confirmation.

Local median timings on equal outputs were 884.4 to 2.526 ms for a 1024-square collar mask (five runs), 300.28 to 2.46 ms for 600 exact pairs (three runs, sequential lookup comparison). No GPU benchmark.

Next inspect thermoai/plugins/raw_frame_registration.py and the Review tile lifecycle in thermoai/web/index.html. Verify camera-frame registration, manual edits, zoom and reload on matching surveys. CUDA training, real inference, external delivery and two clean whole-application passes remain pending. Automated checks do not establish line-by-line coverage.

### HR-01 · Identity

Old titles and versions differed across the app, API, scripts and README. Aligned visible branding with HelioRise. Kept package, executable, storage and endpoint identifiers compatible. Verified the served title and version.

### HR-02 · UI config

The server depended on an exact version string. Replace the contents of the runtime script by ID. A missing tag now raises an explicit error. Tested hosted and desktop flags.

### HR-03 · FastAPI

An optional Request union made FastAPI treat the MCP request as a body. Use injected Request. Verified startup, OpenAPI and GET status.

### HR-04 · Pairing

Batch selected the first JSON when stems differed. Make Data and batch now share one-to-one exact, normalized and matching numbered block rules. Skip ambiguities and ignore metadata JSON. Real pairs and collision fixtures passed.

### HR-05 · GIS

Use the transformed four-corner footprint for rotated rasters. Include both source paths and CRS in the cache key. Publish atomically and report filtering errors. Tested separate masters and rotation.

### HR-06 · Feedback

Reject an explicitly mismatched asset. Use native four-connected flood fill with a tested Python fallback. Fetch exclusion rows in groups of 250. Validate crop manifests and registration before reporting hard negatives. Count active rows in SQL.

### HR-07 · Job state

Keep comparison in progress through persistence. Limit pre-completion edits to the internal comparison phase. Return failed status for comparison or archive errors and avoid success email on failure. Direct batch failure tests passed. GPU worker path pending.

### HR-08 · Editing

Serialize backup, save and clear through the same reentrant lock. Concurrent backup regression passed on Windows.

### HR-09 · Review

Remove silent 25-page truncation, reject stalled cursors, avoid overlapping polls and add the minimum temperature difference filter. Node exercised long pagination, failure and threshold boundaries.

### HR-10 · Advisor

Track approved training, dataset and detection jobs. Deduplicate pending clicks, clean up subscriptions and restore failed VLM attachments. Enforce inference-only mode for batch dataset actions. Node exercised retry and watcher cleanup.

### HR-11 · Thermal

An identity transform on an unreferenced companion was interpreted as world coordinates. Use the aligned proportional path for this case. Synthetic 59 C hotspot recovered. Alignment still requires co-registered input.

### HR-12 · VLM

Center native detail on a padded patch grid instead of stretching axes independently. Verified pixels and corrected the three-panel fixture to 384 plus 24 header pixels.

### HR-13 · Training

Synthetic sites reused identical image bytes. Made fixtures distinct while retaining leakage checks. No change to 41 classes, protected masks or CUDA requirements.

### HR-14 · Tests

Removed obsolete pre-React tests and inline DOM assumptions. Consolidated release checks, kept mixed backend assertions and added executable UI checks. Symlink creation skips only on Windows error 1314.

### HR-15 · Batch ZIP

Generate both batch archives from active persisted rows after comparison. Reopened an archive with a missed issue and verified CSV, GeoJSON, KML and manifest counts.

### HR-16 · Export

Reuse projected geometry for KML. Fail on missing spatial records. Count omitted optional images and share CSV formula neutralization. Restored GitHub-only CSV coverage with an arithmetic fixture.

### HR-17 · Distribution

Corrected stale builder labels and remaining console messages. Verified versioned source ZIP with clean runtime preflight. Windows EXE build pending.

### HR-18 · CI

Enable CI and security checks on the test branch. Code commit 8e91d57 passed both, including Docker, Windows, Linux, static gates and pinned runtime contracts. No release tag or main merge.
# SolarPV — Master implementation and acceptance register
Baseline: main, v2.1.10.73. This is the single execution queue; historical reports and logs are evidence, not competing queues.
## Rules
- Latest explicit user instructions override older reports. Preserve desktop and single integrated hosted application; independent executable workers allowed, separate containers optional. Do not require distributed services for single-host operation.
- Preserve canonical 41 classes, folder-aware and three spatial-aware masks, loss/supervision, thermal defaults, independent native CRS per orthomosaic, existing output contracts and settings.
- Exclude M-01/M-02, P12/P13 and Supabase. Roadmap 28–31 deferred/optional (31 inference only); do not silently expand scope. Cross-host scaling, OIDC/RBAC and S3/GCS remain separately scoped production extensions, not mandatory for trusted single-operator hosting.
- Read current source and connected callers before changing anything. Remove dead code, redundant passes and duplicated settings only when behavior is preserved. Section 7 cleanup applies first within each stage. Fix bugs, regressions, runtime risks and meaningful efficiency issues; do not rewrite working implementations.
- Record code status independently from acceptance: U=unreconciled, P=partial, I=implemented in source, V=verified at recorded revision, D=deferred/excluded. A historical DONE is not current verification. Hardware acceptance must not block unrelated code implementation. No fabricated test results.
- Continue sequentially, commit actual changes to main, update this register and implementation log. Tests every 10 completed implementations and test-suite review every 30 unless newer explicit instruction overrides. At release, increment version consistently, verify archive and deliver ZIP; no status-only substitute for work.
## Execution queue (one owner per concern)
| ID | Stage / consolidated work | Source mapping | Current checkpoint |
|---|---|---|---|
| C01 | Installation: Windows paths/Unicode, source staging lock and interrupted rollback, reparse checks, dependency pins/wheel rollback, Torch selection, ONNX provider conflicts, all launcher versions | S01–03, P19–20, R6/R22 | P: version/lock/recovery commits present; inspect lock helper, backup regex, Unicode and all callers |
| C02 | Hosting: CPU/GPU profiles, nonroot named volume, disk temp, actual CUDA/ONNX smoke, cgroup limits, health, reverse proxy TLS, environment template, secrets, detached overlay configuration | H02/H04, R8/R9/R23/R25 | P: profiles and smoke code present; validate CUDA wheels, overlay merge and health host allowlist; docs/template pending |
| C03 | Startup/services: route composition, explicit dependencies, worker lifecycle/health/timeout/cancel/recovery, queue ownership and safe shutdown, SQLite migration/backup/restore, retention, logging/redaction, settings dedup | Section 7, B10, M05, P11/P17, R1/R2/R11/R25, H03/H05 | P: extracted services and same-host polling exist; abrupt external death, consolidation and restore guard reconcile |
| C04 | Projects/inputs: secure path jail, recursive indexing, grouped resumable raw/ortho uploads, sidecars, bounded concurrency, quotas, checksum, disk staging, cancellation/resume, raster metadata | B01, F02, H01, P15, R4/R6/R12 | P: grouped browser acceptance and large uploads pending; check nested paths and staging roots |
| C05 | Make Data: per-ortho native CRS, tile geometry/coverage/nodata, labels/masks, GSD, dataset indexing, no default duplicate grayscale, atomic publication, single/batch jobs, progress/cancel/reload/retry | M04, R3/R5/R12/R16, Section 7 | P: background jobs and CRS changes exist; nested progress, sync admission, idempotency, stale recovery and browser resume |
| C06 | Training: efficient loaders, VRAM-aware batch/AMP/prefetch, mask/loss preservation, hard negatives and leakage prevention, dataset membership/path validation, worker cleanup, checkpoint publication and lineage | A01–A14, P01–05, R15/R18/R27 | P: loader/mask/transaction fixes exist; verify cancellation and rollback, nested YAML, dataset integrity and resource usage |
| C07 | Training metrics: live SSE, bounded history, CSV download, shareable metrics, advisor analysis, model comparison, telemetry concurrency | P06–09, H03, R18/R21/R27 | P: existing metrics features; audit actual browser/CSV/share contracts |
| C08 | Model management: registration/hash/lineage, versioning, artifact integrity, ONNX export, explicit 4–6 band model contract, model selection safeguards | M04, R18/R27 | P: reconcile multiband overflow patch and training-to-detection registry |
| C09 | Detection: reader lifetime, nodata/scale/offset, contrast, tile seams/OBB stitching, thresholding, NMS, multiview, raw-primary Option 2 registration/fallback, calibration and GSD, independent CRS, memory/throughput | B02–B16 where applicable, M03/M04, R3/R5/R13/R14/R16/R17 | P: inspect all original B IDs individually; real-site parity and BigTIFF metadata pending |
| C10 | Detect & Review: bounded pagination, XYZ layers, filters, evidence, add/reclassify/exclude/undo, transaction consistency, reviewed samples, browser memory, anomaly copies and history | F01/F03/F04/F06, H05, R19/R20/R21, B16 | P: verify payload sync cursor mutation, asset metadata, retry-safe sample export, geometry validation |
| C11 | Co-Pilot/workflow: shared services for all stages, explicit approval, job chaining, metric recommendations, status/cancel/recovery, settings, hosted opt-in, action history | F05, R26/R27, Section 7 | P: stage tools exist; durable orchestration/idempotency and attachment confinement audit |
| C12 | MCP: expose same project/input/Make Data/training/metrics/model/detect/review/VLM/export/settings operations, bounded responses, approval, audit trail, permissions, asset IDs | R26 | P: check tool schemas, approval helper, summaries, timeout, path-free asset selection and API parity |
| C13 | VLM: evidence crop validation and bounded memory, project pattern memory, proposal ledger, strict class and geometry validation, atomic/idempotent batch review, approved edits | R19/R26/R27, Section 7 | P: proposal consumption before store commit, UUID contract, pattern bounds, evidence staging and retry recovery |
| C14 | Final outputs: reviewed GeoJSON attributes, native CRS transformation/export correctness, raw evidence, ZIP, BigTIFF/JPEG metadata, report/history consistency, end-to-end workflow | B16, R5/R21 | U: full final output audit not completed |
| C15 | Acceptance/release: Windows/POSIX, ASGI, Docker base/full/detached, GPU/CPU fallback, large-site stress, browser resume, worker death, real model/site accuracy, backups, CI, performance, versioned ZIP | R7/R17/R22–25; all validation-only findings | U: historical tests not current certification |
| C16 | Separately scoped extensions: multi-host queue/storage, OIDC/RBAC/tenant isolation, S3/GCS, calibrated photogrammetry, TensorRT, RGB/reflectance, thin-film PID | M05, R8–10/R28–31 | D for current single-host release; do not claim implemented |
## Immediate checkpoints
H02 original requirement: actual accelerator validation; source checks implemented, physical validation pending. H04 original requirement: detached overlay acceptance with actual inference/restart/cancel; base volume/nonroot/health already present. HTTPS/template are broader C02 tasks, not extra H02/H04 closure criteria.
Recent source commits: 9f28233 installer lock, 3a5b745 interrupted recovery, d2f6cfd Torch channel, 9de30ca/3a72fd2 compose args, 5d6f077 provider guard, 235ecd2 GPU overlay, 518ba04 CPU overlay, 556aa13 Torch smoke, 76a4eef/3bacfc3 runtime env, 8513aee startup preflight, a6365db ONNX smoke, f620abc CUDA12 profile, 435a92b CUDA dependencies, 2f2c414 AI env. No new runtime tests verified in these passes.
Next: C01/C02 connected source review and fix outstanding implementation; then C03 onward. Do not repeat already implemented code.
## Provenance and reconciliation gate
R1–R31 refer to SolarPV Pending Implementation Roadmap Status.pdf (304 checks, historical 60 DONE at 3471b15). Original Solar PV Codebase Deep Audit Report (1)(1).pdf supplies detailed B/F/S/H/M/P and Section 7 findings; SolarPV_v2.1.10.71_Updated_Audit.pdf supersedes historical status, not underlying requirements. AUDIT_HANDOVER.md and implementation logs supply later corrections. This register consolidates workstreams, not yet a verified 304-row crosswalk: before closing each stage, reconcile every underlying checklist line and original finding, record unique sub-ID, source reference, code evidence and acceptance outcome here. Do not infer missing details from range labels. Keep historical logs read-only except factual corrections. 

### C02 follow-up
- bdc18f9: detached worker reuses API image rather than rebuilding conflicting profiles; waits for API health.
- ff9f397: optional detached GPU worker overlay. H02/H04 source changes recorded separately from hardware/container acceptance; no runtime verification in this pass. Check actual overlay merge and health configuration during C15; continue C01/C02 outstanding source work.

- C02: e1cab1e aligns container health probe with allowed hosts and disables proxy use; da7b5ca adds missing .env.example. No runtime acceptance executed. Next inspect source installer lock/recovery and hosted proxy/AI settings contracts.

- C01 critical regression: 7e49fee repairs malformed PowerShell recovery regex and duplicated publication/cleanup block introduced in 3a5b745, retains lock and rollback, warns on post-publication backup cleanup failure, excludes private .env files. Source-only verification; Windows parser and installer acceptance pending. Inspect all callers and stale staging recovery next.

### H02–H04 closure (user-directed)
H-02, H-03 and H-04 are CLOSED for implementation tracking. Hardware/runtime validation required: actual accelerator execution and fallback, SSE behavior under hosted load, and Docker detached-worker inference/restart/cancellation. Track these acceptance checks under C15; closure does not certify hardware or runtime results. H-01 and H-05 are unaffected. Continue C01/C02 source audit and correct any newly discovered regressions.

- C01: ab758e9 abandoned version-specific staging cleanup under installer lock; e9cab97 exact CUDA runtime verification before PyTorch wheel reuse. Main launcher and training installer inspected; remaining Unicode path exchange, ONNX provider coexistence, launcher marker/version checks and dependency rollback. Windows/GPU acceptance not executed. H02–H04 remain closed for implementation tracking per user direction.

- C01: 3aca335 preserves installed ONNX profile during launcher repair; launcher now rejects multiple installed ONNX distributions before reuse. Existing optional installers stage replacement and rollback wheels; concurrency and full dependency rollback remain to audit. No Windows execution verified.

- C01 Unicode: c68a62d explicit UTF-8 Python discovery and saved path decoding; 314a80a/0c6550d/7d6eb82/74c32ff/9b704e7/babcb2e/00e8247 align all seven CMD entrypoints with UTF-8 and disable delayed expansion. Windows Unicode path acceptance pending; do not claim full Unicode certification. Next dependency concurrency, rollback and marker validation. H02–H04 closure unchanged.

- C01: 23ba9a0 checks installed core/raster/image requirements against current pyproject before trusting runtime marker. Selected ONNX extra version check and dependency transaction concurrency/rollback remain open. No runtime tests executed. H02–H04 closed unchanged.

- C01: 575f7a4 validates selected ONNX extra constraints before marker reuse and uses the same profile for repair. Concurrent dependency transactions and complete rollback remain open. H02–H04 closed; hardware validation under C15.

### Mandatory implementation audit gate
For every implementation, inspect the target and connected callers, callees, shared helpers, configuration, API/UI/worker contracts and applicable tests before editing. After editing, re-read the actual committed source and affected components; check syntax, imports, undefined names, signatures, data contracts, error paths, resource cleanup, concurrency, regressions, duplicate logic and especially runtime errors. Correct discovered defects before advancing. Execute applicable validation when available and record exact results; distinguish source inspection from runtime acceptance and explicitly record unavailable environments. Preserve existing functionality and desktop/hosted compatibility. This gate applies to every stage C01–C16, including cleanup and prior fixes touched by new changes.

- Demo priority override: user explicitly deferred remaining C01 full dependency rollback, detached worker protection and packaging hardening. Do not mark runtime acceptance verified. Prioritize startup and demo-critical runtime failures, then proceed to C02/C03. Existing H02–H04 implementation closure unchanged.

### Roadmap 3 raster infrastructure — current checkpoint
Full repository audit resumed; demo-specific prioritization superseded. Do not manually trigger or rerun CI; automatic push workflows remain unchanged. No further test edits without instruction.
- Existing persistent reader pool retained. 29c1c93 waits for active readers and cleanup before returning; c68772c prevents cross-process cache reuse.
- 486d2de band-wise high-precision normalization; ea63d01 validates native dimensions, CRS, transform and window bounds; a49f4ad budgets prepared tile buffers; 4f2f16c skips fully invalid tiles even with zero coverage threshold.
- 4b1847e adds two regression tests before the no-CI instruction; results not verified.
- R3 remains partial: inspect scale/offset overflow, map cache lifecycle, all raster consumers and CRS propagation. Large-raster and concurrent memory acceptance unverified; 256 MiB prepared-buffer target excludes GDAL/model/temporary allocations. Cancellation waits for active I/O. No runtime certification or release ZIP.

### R3 implementation closure checkpoint
R3 CLOSED for source implementation tracking; C15 runtime acceptance remains outstanding. Persistent readers, strict windows, nodata filtering, prepared-buffer budget, application-specific cache admission/drain and per-asset native CRS/WKT propagation implemented. Latest CRS chain: 6b30cc0, 830f15e, 4aa9a77, 041b382, af93e50. Cache lifecycle: 2a9af87, ed2f79f, ef8fe8c, d7376c9, 797c131, c9ce972, 892ce1e. Earlier source corrections: 99af2ba, 990be9e, 7d0cc38, d4edf83, b756338, 0cf087a, 6373c13. No further precision enhancements requested. C15: verify large/BigTIFF, concurrent memory, native CRS round trips, actual GDAL release, shutdown with stalled I/O, application restart and process isolation; do not claim fork safety or runtime certification. No manual CI or test edits in this pass. Automatic push workflows unchanged. Continue next applicable roadmap item; fix any newly discovered regressions.

### R6 filesystem security checkpoint
Source hardening: f7aab51, 72f82bd, a03df13, 39d2bf2, fe645e8, 0b906e3, 0689ddc, 4d17c14. Existing path jail and archive allowlist retained; private POSIX storage checks, junction rejection, restore containment and staging cleanup strengthened. R6 remains partial pending complete connected-path audit, Windows ACL/ownership acceptance, crash orphan cleanup and concurrent replacement threat review. Multi-tenant isolation deferred until multi-tenancy is introduced. Make Data sync routes invoke service path validation; full Make Data audit remains next. No manual CI or test edits.

### Original Roadmaps 1–6 reconciliation (2026-12-14, current source at dbfe5d1)
Source: SolarPV Pending Implementation Roadmap Status.pdf (historical 3471b15). Historical DONE counts do not establish current verification.
| Roadmap | Source checkpoint | Remaining source audit/implementation | Runtime acceptance under C15 |
|---|---|---|---|
| R1 API modularization | P: models and routers/services extracted; api.py still ~3433 lines and owns routes and closures | Complete route, dependency, executor and storage composition; audit UI/MCP/DI | Live route-table and independent service tests |
| R2 independent workers | P: runtimes/services/dispatch, stop and ownership present | Audit health, timeout, crash recovery, cancel, telemetry, configuration | Three independently executable processes and kill/restart/cancel |
| R3 raster infrastructure | I: source closed earlier | No newly confirmed source gap | Memory, BigTIFF, native CRS and handle cleanup |
| R4 hosted uploads | P: chunk/resume/order/integrity/quota/metadata present; 8741cf2 hardens partial and manifest cleanup | Complete multi-process concurrent chunk/status/finalize/cleanup and nested destination threat review | Browser/ASGI and POSIX/Windows concurrency |
| R5 geospatial correctness | P: edge snapping, tile/affine validation, class-aware NMS/stitching; dbfe5d1 preserves OBB provenance | Class consistency, seam/edge duplicates and output round-trip review | Rotated/site-reference numerical parity |
| R6 filesystem security | P: path jail, reparse checks, archive containment and cleanup strengthened | Complete connected-path/concurrent replacement review; tenant isolation D until needed | Windows ACL/ownership, symlink/crash adversarial acceptance |

Fixes: https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/8741cf2a3bf74b9a6588f5c5f2902586f83bb905 and https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/dbfe5d18020c0648d2511cc67d863f6d6860212c. Re-read committed source; no local full test execution, manual CI trigger or test edits. R3 source closure retained; do not claim R1/R2/R4/R5/R6 closed without remaining source audit.

### 2026-12-14 — R6 linked-cancellation and FIFO replacement fixes
- d029d064219557e09a726d89ad7f5a149c04901c (thermoai/inference_worker.py): cancellation exception handling uses is_regular_nonsymlink_file() rather than Path.is_file(); avoids following a replaced cancellation-marker symlink and matches safe cleanup semantics.
- 0b92f47fd44157420dea70cc3b38c4d0a9c47854 (thermoai/filesystem.py): verified read-only file opens now add O_NONBLOCK when supported; POSIX regular-file semantics are unchanged, but a swapped-in FIFO cannot indefinitely block before the existing descriptor identity check. Windows does not expose O_NONBLOCK through this path; platform acceptance remains C15.
- Connected source: inference_worker cancel marker creation/cleanup and worker runtime, filesystem file descriptor open/copy/hash helpers, backup archive and upload read callers were inspected; source fetch confirmed the updated targets. Existing link/reparse and inode identity checks retained. No manual CI or test modifications; no runtime certification.
- R6 remains source-audit partial: linked ancestors/ownership across all remaining paths, Windows ACL, archive/restore race and adversarial concurrent replacement acceptance require more review. Runtime-only tasks belong to C15 and do not certify implementation. R3 source remains closed; other original R1–R6 source gaps unchanged.

### 2026-12-14 — R1/R4 source follow-up (main 112852e)
- R1 5c6a2b90178482dccec3a1ee3f8e5d72fd9bf961: moved excluded hard-negative export POST from api.py to existing negative_samples router with explicit store/app_home injections; retained route, request/response, exception classification and technology-specific output paths.
- R1 05ea537b49c078212df21453b718dca0cda91225: extracted four read-only inference result/summary/status and VLM project-pattern routes into routes/detection_status.py, with explicit store/app_home/ledger dependencies. Existing URLs, evidence restoration and response structure retained. api.py reduced from 3433 lines before these extractions to 3350 lines. R1 still partial: many AI/training/detect/export routes and service closures remain in application composition.
- R4 112852e20ed63c0192280bcdf83ec7d5b686a4bf: resumable chunk-status inventory is now inspected under the same per-session cross-process lock as chunk write, completion and TTL cleanup; concurrent finalization cannot remove the staging directory mid-scan. Existing bounded pagination, chunk byte counters and status output unchanged. Status may wait for active completion on a single-host filesystem; full multiprocess/browser concurrency acceptance remains C15.
- Post-commit source fetch inspected the modified API registrations, new detection_status router, relocated negative-sample endpoint and upload_status indentation/return. No confirmed duplicate route method/path among these moved handlers. Full app FastAPI route-table, import/runtime, ASGI, Windows, Linux and real-site tests are not certified. Automatic push CI observed latest 112852e jobs pending; previous rapid-push CI jobs were cancelled. CI was neither manually triggered nor rerun; tests not edited.
- Source status: R1 partial; R2 partial; R3 implemented/source-closed; R4 partial; R5 partial; R6 partial. Never claim runtime acceptance or all roadmap requirements closed without the remaining source and end-to-end checks. Track hardware/runtime validation independently in C15.

### Current user-directed priority — R1 deferred; R2–R6 and F01–F06 active
R1 API modularization is deferred by user direction. F01 authenticated image/download helpers, F02 grouped resumable uploads, F03 tile cache cleanup, F04 rotation and history, F05 approval and job monitoring, F06 geometry guards have existing source implementations. Current targeted inspection covered authenticated image/download helpers, folder upload loop, rotation handlers, native cache cleanup and Co-Pilot approval handler. Commit a526fa3de0b7e0ce03aeee616d33a11d0587fc1f adds cancellation to upload status pagination and rejects malformed/non-finite rotation geometry. No duplicate feature implementation. Full connected-component audit and browser/runtime acceptance are not complete; do not mark F01–F06 fully verified. R2/R4/R5/R6 remain partial; R3 source-closed. No tests run or edited in this execution.

### R4–R6 connected-source follow-up
- eb3e3ab and 668dd5b: reject linked cleanup roots before resolution; handle PathBoundaryError (ValueError) in cleanup.
- cae9ffa: reject all Windows name-surrogate reparse tags while retaining non-surrogate cloud placeholders.
- 89245de: reject non-finite polygon coordinates after inverse model scaling.
- Inspected session/quota locks, manifest validation/publication, expiry, completion destination and chunk reads; shared filesystem helpers, tile window generation, padding masks, affine mapping and class-aware tile NMS. Existing implementations retained. R4/R5/R6 remain partial: complete caller audit and concurrent/rotated/reference/Windows runtime acceptance not performed. R1 deferred; no test edits or manual CI.

### F-series further manual frontend inspection
3512b9c: guard active inference monitoring and dirty review identity; remove duplicate snapshot. f375557: historical reopening respects dirty state. Inspected authenticated fetch and five image callers, streaming download fallback, hosted folder/resume flow, native tile release, review save/reopen and Co-Pilot monitoring. F01–F06 source features present; targeted frontend audit performed, complete backend connected-component audit and runtime acceptance not certified. No manual CI or test changes. R1 deferred.

### R11/R12 connected-source checkpoint
1be7a10: revalidate index directories, retry failed metadata, persist unexpected traversal failure. 374b024: remove generated backup download after response. eb7a35b: fence superseded scan publication and root failure updates. Inspected index service and routes, store recovery/backup, maintenance routes and backup retention helper inventory. Remaining source gaps: scan publication failure reporting, cross-process admission, POSIX case-sensitive root key migration, training metadata/history and retention reconciliation. Tenant isolation deferred; no runtime tests performed. R11/R12 remain partial.

### User-directed R11/R12 scope closure
Remaining POSIX case-sensitive root-key migration, stronger cross-process indexing admission, publication-failure status recovery, and further training metadata/job-history/retention reconciliation are explicitly deferred by user direction. Tenant isolation remains deferred. R11/R12 are closed for the current implementation scope, with these exceptions recorded as deferred, not fixed or verified. Existing implementations and commits 1be7a10, 374b024, eb7a35b retained. Runtime acceptance remains C15; no tests run. R1 remains deferred.

### User-directed R13 exclusion
R13 (Geo-NMS and camera-pose-aware suppression) is not required for the current scope. Skip further implementation; retain existing suppression and geospatial functionality unchanged. This is a scope exclusion, not a claim of implementation or verification.

### R13 revised scope — implemented and closed for source implementation
Supersedes previous R13 exclusion: user requires Geo-NMS and ground-coordinate duplicate suppression only. 71337c0 adds optional validated native affine ground geometry to existing spatial NMS, preserving pixel output and aliases; 62f9a3c wires orthomosaic and registered raw-frame NMS; 27ff4bb wires raw/ortho gap-fill comparisons. Inspected tile mapping, NMS class/provenance handling, consensus and fusion coordinate contracts. Native CRS units (geographic degrees where applicable), not geodesic distances; no cross-CRS fusion introduced. Camera-pose additions, footprint extensions, threshold benchmarking and image-space comparison are not required. Existing overlapping-tile functionality retained. R13 closed for requested implementation scope; runtime acceptance not executed, C15 remains separate.

### 2026-12-14 — Legacy 27-item matrix current-source reconciliation
See docs/ROADMAP_27_CURRENT_RECONCILIATION.md for all 27 statuses and the scope exclusions. New commits: c5e091f (run-scoped native CRS/WGS84 coordinate lookup), 014a4e3/2603ba0 (XYZ layer controls and filter sync), abd7bd0 (Co-Pilot active-job isolation, 12 concurrent tile fetches), 44e77ee (dynamic 128–256 decoded tile cache and spreadsheet-safe review CSV), 5087a78/fad2cca (hosted data-root checks on image and tile/coordinate routes), 35d3cfc/4571c4b (regression tests), a4043e2 (overlay layout), 5f6cba9 (raster errors), and prior f412f78 (MCP approved experiment comparison). Current source status is distinct from runtime acceptance; the latest-head CI and real browser/GPU/site checks are not certified. R1, R8–10, extra R11/R12 refinements and non-required R13 features remain excluded/deferred.

### Hosted 401 refresh follow-up
- fe958c61df8081e30ebd449e9d142c9117258253: when an initial hosted request receives 401 with a cached token, invalidate only that attempted token before prompting so the cached token is not silently reused; parallel requests share the existing prompt.
- b7ba264b0b9d628587f01e3ff49d569463f9475e: a rejected retry clears only the token it used, preserving a newer concurrently refreshed token.
- Frontend JavaScript compiled with the function parser; isolated stale-token 401 retry was executed with a mocked fetch and verified the old token was removed before retry with the new token. Full browser and ASGI runtime acceptance remain C15.


### 2026-12-14 — Hosted inference queue, test reconciliation and CI remediation
- **Delivered source:** SQLite durable external inference enqueue with exact-project semantic duplicate suppression, separate run for different settings, FIFO by database insertion sequence, queue positions/totals, and one shared training/inference GPU claim; cancellation before claim uses existing atomic lifecycle service. Commits: ec718c40, 952820b9, b73502d1, 91c059e4, c89a9404. The queue API is `GET /api/v1/queue/accelerator` to avoid collision with dynamic `GET /api/v1/jobs/{job_id}`; only independent hosted inference workers use this external enqueue path. Desktop dispatch remains unchanged.
- **Delivered web UI:** Detect & Review now displays GPU running/waiting totals, own queue position, and an expandable active-job list. It polls while relevant and uses text-only safe DOM updates (13dd9678).
- **Regression additions:** New tests exercise semantic dedupe, FIFO with same timestamp, cross-SQLite-store concurrent request admission, pre-claim cancellation, training/inference GPU exclusion, hosted queue API authentication/status and lock contention (f87895e, 017bab4, e3c1f59); static browser UI test updated (fa170c4).
- **Older CI failures reconciled:** last completed original build 49203310923 (7bc1bd3) showed five Linux tests failing, Windows five tests (including missing installer fixture), and Docker preflight version-marker error. Production bug fixed: reject raster scaled float64 values beyond float32 display/model capacity as NaN (189daa8e); restored dataset builder version marker (af77e5d). Stale fixtures updated without weakening production guards: orphan partial UUID filename (75440e4), persistent publish-lock artifact (6701308), Windows required PowerShell launcher source fixtures (ba47ddc), MCP tool-inventory assertions (2933ac9). Release ZIP filename now follows the package's authoritative version instead of v2.1.10.71 (ba0c1ca).
- **Verification:** Source-level reviews and JS parser succeeded, but do **not** mark latest-head CI/security, real cloud GPU, full Windows, concurrency under load or actual-browser acceptance as passed until corresponding workflow and live system evidence is available. The earlier security workflow 49203310917 passed. Multiuser projects/accounts/RBAC and training-job queueing are not implemented; hosted instance currently shares a bearer token and data workspace.


### 2026-12-14 — Queued model-identity regression follow-up
- **Source** 95490cb5659a2566f865e496ea12b2abfdef2428: hosted active-request deduplication now requires both semantic request equality and the original run's model_version ID. If the model artifact changes in-place and produces a different registered model version, a new queued job is created rather than incorrectly reusing the old one.
- **Regression** 3c95a9b399374e69a028675b86ca2da565446970: the hosted HTTP queue test mutates the checkpoint at the same file path, verifies independent queued job IDs, and checks updated queue positions/cancellation.
- This does not grant independent user permissions. Keep the hosted deployment under a trusted shared token until individual authentication/RBAC is implemented. CI/security acceptance on the latest head remains pending until successful workflow results.


### 2026-12-14 — Confirmed full CI + security acceptance on source checkpoint 53f8f9e
- [GitHub CI run 49205454617](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/runs/49205454617) **SUCCESS**. Ubuntu Python 3.11: 552 passed/2 skipped; Ubuntu Python 3.12: 552 passed/2 skipped; Windows Python 3.11: 549 passed/5 skipped. Docker hosted runtime and named-volume non-root persistence PASS; YOLO26 runtime tests PASS; Ruff/mypy PASS; release archive packaged as SolarPV_v2.1.10.73.
- [Security run 49205454636](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/runs/49205454636) **SUCCESS**. CodeQL Python/Actions, Bandit, dependency audits (inference, training, localization, Windows DirectML), and security-boundary regression suite PASS.
- Runtime acceptance now establishes one-host Docker startup, FastAPI route table, real HTTP/ASGI upload behavior, non-root volume ownership, and restart persistence on GitHub-hosted Linux. This is **not** live GPU training/inference validation, multiuser RBAC, concurrent browser editing validation, on-prem Windows installer acceptance beyond covered tests, or a public HTTPS deployment acceptance.
- The tested source checkpoint is 53f8f9e87a27c4fb064b4cae0e1aa5a7b8e9deb5; later documentation-only commits should not be mistaken for source changes or silently assumed to have a new completed CI run.


### 2026-12-17 — Cycle 1 Continuous Full-Codebase Audit Snapshot (v2.9.21)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2921-01 | Cycle 1 | Raw-Frame Registration (PyCOLMAP) | `thermoai/plugins/raw_frame_registration.py` (`register_frame_pycolmap`, L718) | High | `with sqlite3.connect(...)` commits/rolls back transactions without closing the file descriptor, blocking Windows `TemporaryDirectory` cleanup (`WinError 32`). | Wrapped `sqlite3.connect(str(database_path))` in `contextlib.closing(...)`. | Implemented and verified (AST + SQLite fd closure test). |
| AUD-2921-02 | Cycle 1 | API Readiness & Detached Worker Healthchecks | `thermoai/routes/operations.py` (`readyz`), `thermoai/inference_worker.py`, `run_training_worker.py` | High | `with store.connect()` leaked open SQLite connections on periodic orchestrator probes, retaining WAL locks that can block `wal_checkpoint(TRUNCATE)` during backup/restore. | Wrapped `store.connect()` in `contextlib.closing(...)` across all three probes and 5 test modules. | Implemented and verified (SQLite WAL checkpoint + backup/restore smoke test). |
| AUD-2921-03 | Cycle 1 | Hosted Multi-Service Docker Topology | `docker-compose.multi.yml` (`api`, `inference-worker`, `training-worker`) | Medium | `api` healthcheck used `urlopen` without `ProxyHandler({})` and hardcoded port `8000`; workers lacked `SOLARPV_DATA_ROOT=/data` and S3/GCS env pass-through. | Aligned `api` healthcheck with `Dockerfile` (`ProxyHandler({})`, `PORT`, `.read()`) and added `SOLARPV_DATA_ROOT` + S3/GCS env pass-through to all three services. | Source-code verified. |
| AUD-2921-04 | Cycle 1 | Web UI Make Data → Train Handoff | `thermoai/web/index.html` (`useMadeDatasetBtn`, `useMadeGrayDatasetBtn`) | Medium | `{once: true}` removed click listeners after first click while leaving visible buttons enabled when navigating back to Make Data. | Removed `{once: true}` from both single-build and batch-build button listeners. | Implemented and verified (JS lexer & DOM handler audit). |
| AUD-2921-05 | Cycle 1 | Windows Launcher Diagnostics & Version Parity | `Launch_Solar_PV_Thermography_Detection_App.bat` (`:preflightfail`) + 11 version files | Low | Hardcoded `deployment_preflight_v2.9.20.json` in `:preflightfail` message risked stale version reporting across upgrades. | Parameterized path to `deployment_preflight_v%APP_VERSION%.json` and synchronized all 10 preflight-checked version files to `2.9.21`. | Implemented and verified (`deployment.py` version consistency check). |

#### Cycle 1 Counters (v2.9.21 Checkpoint)
- **Current audit cycle:** Cycle 1 (Baseline and critical correctness — in progress)
- **Total active files (excluding `docs/history/`):** 303 (668 total archive entries)
- **Files manually/AST audited in depth:** 48 active files + 211 Python files syntax/undefined-name/SQLite-lifecycle scanned
- **Files pending line-by-line deep domain audit:** 255 active files
- **Components audited:** Installation/Launchers, Docker/Compose/CI, Startup/Preflight, Worker Healthchecks, SQLite Connection Lifecycle
- **Components pending deep line-by-line audit:** Make Data (`dataset_builder.py`), Training (`training.py`, `training_job_runner.py`, `folder_supervision.py`, `yolo26_obb.py`), Inference (`inference.py`, `inference_job_runner.py`, `onnx_detector.py`), Geospatial/Radiometry (`radiometry.py`, `obb.py`, `geo_nms.py`), Export/Delivery (`export.py`, `email_delivery.py`), Detect & Review/VLM/Co-Pilot/MCP (`api.py`, `store.py`, `vlm_review.py`, `ai_copilot.py`, `mcp_server.py`, `web/index.html`)
- **Issues identified:** 5 | **Issues resolved:** 5 | **Issues pending:** 0 | **Regressions identified:** 0


### 2026-12-17 — Cycle 1 Full-Module & Windows `.exe` Packaging Audit Snapshot (v2.9.22)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2922-01 | Cycle 1 | Frozen `.exe` Process & Worker Multiplexing | `run_api.py` (`main`, `_dispatch_internal_subcommand`, `_ensure_standard_streams`), `thermoai/api.py`, `thermoai/routes/system_integrations.py` | Critical | In a PyInstaller `.exe`, `sys.executable` points to `SolarPV.exe` rather than `python.exe`, causing DataLoader multiprocessing fork bombs (without `freeze_support()`), `AttributeError` on `None` stdout/stderr in `--noconsole` mode, and broken `-c` / `-m` / `run_training_worker.py` subprocess launches. | Added `multiprocessing.freeze_support()`, `_ensure_standard_streams()`, and `--internal-{dialog,training-worker,inference-worker,mcp-server,preflight,onnx-parity}` dispatch in `run_api.py`, wired across `api.py` and `system_integrations.py` when `is_frozen_exe()` is True. | Implemented and verified (`test_v2_9_22_exe_and_audit_fixes.py`). |
| AUD-2922-02 | Cycle 1 | Frozen `.exe` Bundled Resource & Preflight Resolution | `thermoai/bundle_paths.py`, `config.py`, `export.py`, `yolo26_obb.py`, `ui.py`, `radiometry.py`, `deployment.py` | High | `Path(__file__).resolve().parents[1]` and preflight checks for loose `.bat`/`.ps1` files & `pip check` fail inside frozen `_MEIPASS`/`_internal` bundles, and `dji_irp.exe` flashed console windows on Windows GUI builds. | Created `thermoai/bundle_paths.py` (`resolve_bundled_path`, `bundle_root`, `windows_no_window_flags`), wired taxonomy/UI/DJI-SDK lookups and frozen-safe preflight validation, and added `CREATE_NO_WINDOW` to `dji_irp` subprocesses. | Implemented and verified (`test_v2_9_22_exe_and_audit_fixes.py`). |
| AUD-2922-03 | Cycle 1 | Desktop Hosted-Docker Launcher & Health Probe | `thermoai/routes/system_integrations.py` (`_docker_compose_files`, `get_docker_host_status`, `get_docker_host_logs`, `stop_docker_host`) | High | `get_docker_host_status` probed `/health` (404; actual route is `/api/v1/healthz`) without `ProxyHandler({})` or `Host` allowlist header; `gpu-worker` profile omitted `docker-compose.inference-worker.yml`; `ps`/`logs`/`down` omitted profile `-f` overlays. | Switched probe to `/api/v1/healthz` via `ProxyHandler({})` with allowlisted `Host`, chained `gpu` + `inference-worker` + `gpu-worker` compose files, and passed `*_docker_compose_files(parsed)` to `ps`, `logs`, and `down --remove-orphans`. | Source-code & AST verified. |
| AUD-2922-04 | Cycle 1 | Email Automatic & Failure Alert Persistence | `thermoai/email_delivery.py`, `thermoai/inference_job_runner.py`, `thermoai/routes/system_integrations.py`, `thermoai/web/index.html` | Medium | `SOLARPV_EMAIL_AUTO` and `SOLARPV_EMAIL_FAILURE` were read only from `os.getenv(...)`, ignoring encrypted `SecretStore` settings and lacking UI controls for desktop/`.exe` users. | Added both keys to `_EMAIL_KEYS`, added `auto_enabled()` / `failure_notifications_enabled()`, wired API config endpoints + `InferenceJobRunner`, and added `#emAuto` & `#emFailure` checkboxes in `web/index.html`. | Implemented and verified (`test_v2_9_22_exe_and_audit_fixes.py` + JS lexer suite). |
| AUD-2922-05 | Cycle 1 | Turnkey Windows `.exe` Build Specification | `SolarPV.spec`, `Build_Windows_EXE.bat` | Medium | Repository lacked a reproducible PyInstaller specification and build script packaging all 41-class configs, UI HTML, DJI Thermal SDK v1.9 native binaries, and hidden lazy-loaded submodules. | Added `SolarPV.spec` (`onedir` build with all data/SDK/submodule hooks) and `Build_Windows_EXE.bat` (auto-discovers venv, installs PyInstaller if needed, builds `.exe`, and runs `--internal-preflight`). | AST & file-structure verified; Windows binary build pending Windows host. |

#### Updated Audit Counters (v2.9.22 Checkpoint)
- **Current audit cycle:** Cycle 1 complete for baseline critical correctness & `.exe` freeze-readiness → advancing to Cycle 2/3 deep domain & connected-workflow verification
- **Total active files (excluding `docs/history/`):** 307 (672 total archive entries)
- **Runtime Python files AST, undefined-name, resource-handle (`with`), `__file__`, and `subprocess` audited:** 115 / 115 runtime `.py` files (100% static + structural pass; ~85 active files manually read line-by-line)
- **Issues identified cumulative (v2.9.21–v2.9.22):** 10 | **Issues resolved:** 10 | **Issues pending:** 0 | **Regressions identified:** 0


### 2026-12-17 — Audit & Bug-Fix Pass on v2.9.23–v2.9.25 New Implementations (v2.9.26)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2926-01 | Cycle 2 | Experience Replay Mix | `thermoai/training_job_runner.py` (L243, L450–515, L570), `thermoai/api.py` (L2456) | Critical | `_source_module_type` was unimported (`NameError`); defaulting `mix_src_root` to `dataset_parent_value` duplicated primary images without `known_absent_classes`, crashing `prepare_virtual_dataset`; deleted `mix_*` folders crashed manifest lineage check at L573; `replay_source_dir` bypassed hosted path-jail. | Imported `_source_module_type`, scaled `replay_bank` sampling to `replay_mix_fraction`, deduplicated external `replay_source_dir` by path + SHA-256 while preserving `known_absent_classes`, excluded `mix_*` from lineage checks, and added `replay_source_dir` to hosted path-jail validation. | Implemented and verified (`test_v2_9_26_training_and_metrics_fixes.py` + AST F821 scan). |
| AUD-2926-02 | Cycle 2 | Classwise Validation Accuracy & `on_val_end` Hook | `thermoai/training_live_metrics.py` (`extract_classwise_metrics`, `write_classwise_metrics`), `thermoai/yolo26_obb.py`, `thermoai/training.py` | High | `nt_per_class` on Ultralytics `OBBValidator` was unread (leaving `instances=0` and `summary_active` empty); `box.p`/`ap50` fallback indexed `0..K-1` instead of `ap_class_index`; `on_val_end` passes `validator` (no `.epoch`), causing `epoch=None` and duplicate table logs with `on_fit_epoch_end`. | Read `validator.nt_per_class`/`nt_per_image`, mapped `box` arrays via `ap_indices`, resolved trainer `epoch`/`save_dir` in `publish_classwise_validation_metrics`, and deduplicated identical per-epoch log tables. | Implemented and verified (`test_v2_9_26_training_and_metrics_fixes.py`). |
| AUD-2926-03 | Cycle 2 | Freeze BatchNorm Stats | `thermoai/folder_supervision.py`, `thermoai/yolo26_obb.py`, `thermoai/training_job_runner.py` | Medium | `freeze_bn_stats` omitted `nn.SyncBatchNorm`, was not set on `YOLO26OBBAdapter.build_model()`, and was not restored on resume or saved to `run_metadata.json`. | Added `nn.SyncBatchNorm`, set `_freeze_bn_stats` in `build_model()`, restored from `resumed_meta`, and persisted to `run_metadata.json`. | Implemented and verified (`test_v2_9_26_training_and_metrics_fixes.py`). |
| AUD-2926-04 | Cycle 2 | Live Metrics Snapshot & Clear Metrics UI | `thermoai/api.py` (`get_training_snapshot`), `thermoai/web/index.html` | High | `get_training_snapshot()` omitted `phase`/`message` and stuck on finished detached jobs; opening Metrics while a new run had `run_name=null` selected `visible[0]` (reloading old historical metrics over the cleared display); manual `Clear metrics` left stale status badge. | Enriched `get_training_snapshot()` with `phase`/`message`/`preparing` and terminal rollover; added `__live_preparing__` option + `followLiveTrainingRun` state + badge reset + UI preference persistence. | Implemented and verified (JS lexer + UI regression tests). |


### 2026-12-17 — Cycle 2/3 Deep Inference, Review & Export Audit Snapshot (v2.9.27)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2927-01 | Cycle 2 | Detect & Review UI (`submitReview`, `fetchAllRunDetectionsForAsset`, `exportReview`) | `thermoai/web/index.html` (L5794–5803, L5903–5910, L5972) | Critical | `const res` was block-scoped to `else` in `submitReview()`, throwing `ReferenceError: res is not defined` on `Space`/`Enter`/`Save` for manual or `Alt+Drag` boxes; auto-saved `man-...` rows were appended twice in `fetchAllRunDetectionsForAsset()`; `exportReview()` ignored `D.deletedIds`. | Hoisted `savedStatus`, persisted `/review` for SQLite-saved `man-...` boxes with local fallback, deduplicated `man-...` IDs by `existingIds`, and filtered `D.deletedIds` in `exportReview()`. | Implemented and verified (`test_v2_9_27_inference_review_export_fixes.py` + JS lexer suite). |
| AUD-2927-02 | Cycle 2 | Reviewed GeoJSON Export (Native CRS & Reclassification Radiometry) | `thermoai/routes/detection_exports.py` (`export_detection_geojson`), `thermoai/export.py` | High | `export_assets` omitted `crs_wkt`; reclassifying between mechanical-zero and thermal classes without moving the box skipped `poly_changed` temperature re-measurement or left stale `measurement_state`. | Added `"crs_wkt": stored.get("crs_wkt")`, allowed `"mechanical_zero"` in `build_inference_geojson`, and unconditionally zeroed or re-measured raw temperatures across `raw_markers[:2]` on mechanical↔thermal reclassification. | Implemented and verified (`test_v2_9_27_inference_review_export_fixes.py`). |
| AUD-2927-03 | Cycle 2 | Multi-View Anomaly Copy, Raw-to-Ortho Temperature Mapping & Option 2 Performance | `thermoai/inference.py` (`run_standalone_batch`, `_map_raw_detection_to_orthomosaic`, `run_orthomosaic_with_raw_fallback`) | High | Anomaly folder copying ran before `_verify_standalone_raw_multiview`, copying clean/glare-rejected frames; `_map_raw_detection_to_orthomosaic` omitted `t_min_c`/`t_mean_c`; Option 2 `raw_image_results` retained consensus-rejected mapped glare; Option 2 glare radiometry ran serially. | Deferred anomaly copy/manifest past multi-view verification, copied only `>= conf_thresh` raw frames during Option 2 raw pass, filtered rejected mapped detections from `raw_image_results`, preserved `t_min_c`/`t_mean_c`, and parallelized `per_raw_image_queries` via `ThreadPoolExecutor`. | Implemented and verified (`test_v2_9_27_inference_review_export_fixes.py`). |
| AUD-2927-04 | Cycle 2 | QGIS Plugin Live Review Parity | `thermoai/routes/qgis_plugin.py` (`plugin_export_geojson`) | Medium | `plugin_export_geojson` read only initial `job["result"]["assets"]` JSON, missing subsequent SQLite review status changes, exclusions, class/OBB edits, and manual boxes. | Overlaid `store.list_detections(run_id, include_retired=False, include_excluded=True)` onto georeferenced assets before filtering and building GeoJSON. | Source-code & AST verified. |


### 2026-12-17 — Cycle 3/4 VLM, Co-Pilot, Label Inspector, Negative Samples & Annotation Audit Snapshot (v2.9.28)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2928-01 | Cycle 3 | VLM Proposal Atomic Claim/Rollback & Structured JSON Parsing (`C13`) | `thermoai/vlm_review.py` (`_parse_json_response`, `VLMReviewLedger.release_consumed`), `thermoai/api.py` (`batch_reclassify_detections`) | High | `vlm_review_ledger.validate(..., consume=True)` committed `consumed_at` before `store.batch_reclassify_detections()`, permanently burning the VLM proposal if the DB commit failed; `_parse_json_response()` failed whenever Gemini/Anthropic included prose around JSON. | Added `release_consumed()` rollback on `store.batch_reclassify_detections()` exceptions and added fenced/raw JSON object extraction fallback in `_parse_json_response()`. | Implemented and verified (`test_v2_9_28_vlm_labels_annotation_fixes.py`). |
| AUD-2928-02 | Cycle 3 | 16-Bit / Float32 Thermal PNG Preview & VLM Crop Normalization | `thermoai/vlm_review.py` (`encode_crop_jpeg_bytes`), `thermoai/negative_samples.py` (`preview_negative_source`), `thermoai/annotation.py` (`render_overview_png`) | High | Calling Pillow `.convert("RGB")` directly on `I`, `I;16`, or `F` thermal PNGs clipped all pixels `> 255` to pure white `(255, 255, 255)`. | Normalized `I` / `I;16*` / `F` images via `_scale_channel()` percentile stretch before `.convert("RGB")`. | Implemented and verified (`test_v2_9_28_vlm_labels_annotation_fixes.py`). |
| AUD-2928-03 | Cycle 3 | Label Inspector Data-Loss Protection, `.png.aux.xml` Cleanup & Atomic Writes | `thermoai/labelinspector.py` (`save_label`) | High | Clearing all boxes permanently unlinked the source image without a backup and missed `<image>.png.aux.xml` PAM sidecars (`with_suffix(".aux.xml")` checked `<stem>.aux.xml` only); non-empty label writes truncated in-place. | Backed up cleared images and sidecars under `_label_backups/<session>/`, added `p.with_name(p.name + ".aux.xml")` cleanup, and used atomic `tmp` + `os.replace` for label saves. | Implemented and verified (`test_v2_9_28_vlm_labels_annotation_fixes.py`). |
| AUD-2928-04 | Cycle 3 | Annotation Exporter `crs_wkt` & YAML Path Quoting + Co-Pilot Chained Job UI | `thermoai/annotation.py` (`export_dataset`), `thermoai/web/index.html` (`addCopilotAction`) | Medium | `annotation.py` wrote unquoted `path:` in `data.yaml` (corrupting paths with `#` or `: `) and omitted `crs_wkt`; `addCopilotAction` did not attach job monitors for `train_from_make_data_job` / `detect_from_training_job` or mark reviewed ZIP stale after VLM edits. | JSON-quoted `path:` in `data.yaml`, passed `crs_wkt or crs` to `write_png_georeference()`, wired chained job monitors and `markReviewedZipStale()`, and disabled spent single-use tokens cleanly on failure. | Implemented and verified (`test_v2_9_28_vlm_labels_annotation_fixes.py` + JS lexer suite). |


### 2026-12-17 — Cycle 4/5 Classwise Sync Hardening, MCP, AI Advisor & Stitching Audit Snapshot (v2.9.29)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2929-01 | Cycle 4 | Classwise Validation Sync (Zero-TP Epochs, `final_eval` `save_dir`, UI Auto-Selection, Shared/MCP) | `thermoai/training_live_metrics.py`, `thermoai/yolo26_obb.py`, `thermoai/training_job_runner.py`, `thermoai/routes/training_metrics.py`, `thermoai/web/index.html` | Critical | Ultralytics skips `metrics.process()` when `stats["tp"].any()` is `False`, leaving `ap_class_index=[]` and `map50=None` (`—`) on early epochs; `final_eval()` overwrote `validator.save_dir` to `runs/obb/val` and single-stage runs omitted `mirror_metrics_dir=run_dir`; UI `selectedClasswiseSet` stayed empty if initialized on a 0-evaluated snapshot; `/shared-metrics` and MCP stripped `classwise`. | Emitted `0.0` for `nt_per_class > 0` on 0-TP epochs with canonical 41-class names fallback; prioritized `trainer.save_dir` and passed `mirror_metrics_dir=run_dir` universally; added `classwiseUserCustomSelection` auto-sync, `summary_active` signature, sub-tab repaint, and `/shared-metrics` + MCP `classwise` fields. | Implemented and verified (`test_v2_9_29_classwise_sync_and_mcp_fixes.py`). |
| AUD-2929-02 | Cycle 4 | MCP Server (`head_object`, `get_accelerator_queue`, `_copilot_approval_message`) | `thermoai/mcp_server.py` (L217, L355, L447, L507–516) | High | `head_object()` passed invalid `json_body=` (`TypeError`); `get_accelerator_queue()` passed `?limit=` inside `path` which `request()` rejects (`ValueError`); `review_detection` and `batch_review_detections` lacked detailed approval prompts. | Switched `head_object` to `payload=`, added allowlisted `queue_limit` query handling in `SolarPVApiClient.request()`, and added explicit approval summaries for `review_detection` and `batch_review_detections`. | Implemented and verified (`test_v2_9_29_classwise_sync_and_mcp_fixes.py` + `test_mcp_server.py`). |
| AUD-2929-03 | Cycle 4 | AI Training Advisor & Experiment Planner | `thermoai/ai_training.py` (`_extract_ai_json_object`, `request_recommendation`, `request_experiment_plan`, `summarize_training_sources`) | Medium | Prose-wrapped JSON responses from Gemini/Anthropic failed `json.loads`; `summarize_training_sources` used escaped literal `b"negative\\0"` and omitted `_add_file_identity(digest, image_path)` on negative samples. | Added `_extract_ai_json_object()` and fixed NUL separators + per-file identity hashing for negative samples. | Implemented and verified (`test_v2_9_29_classwise_sync_and_mcp_fixes.py`). |
| AUD-2929-04 | Cycle 4 | Cross-Tile Logical Defect Stitching | `thermoai/defect_stitching.py` (`stitch_tile_spanning_detections`) | Medium | Exception handler logged stale outer `class_name`; stitched multi-tile defects did not merge `source_frame_aliases`, `consensus_frame_count`, or peak `t_max_c`/`delta_t_c`. | Resolved cluster's own class name on exception and merged `source_frame_aliases`, `consensus_frame_count`, and peak finite `t_max_c`/`delta_t_c` across fragments. | Implemented and verified (`test_v2_9_29_classwise_sync_and_mcp_fixes.py`). |


### 2026-12-17 — Separate Standard vs Sequential Metrics Subtabs & Cycle 5 POS/Radiometry Audit Snapshot (v2.9.30)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2930-01 | User Request + Cycle 5 | Separate Standard & Sequential Metrics Subtabs + Native Per-Stage Epochs | `thermoai/training.py` (`read_run_metrics`, `list_training_runs`), `thermoai/training_job_runner.py`, `thermoai/web/index.html` | High | Mixing normal and sequential runs in one dropdown and concatenating sequential stage epochs into cumulative `1..K*N` numbers made `Epoch X / N` banners, charts, and tables confusing. | Added separate `Standard Metrics` and `Sequential Metrics` subtabs, run-type filtering (`is_sequential`), per-stage native `1..N` `stages[]` payloads with per-stage classwise metrics, interactive stage selector/pills + stage summary view, and stage-aware CSV downloads. | Implemented and verified (`test_v2_9_30_separate_seq_metrics_and_pos_audit.py` + `test_v2_9_8_fixes.py`). |
| AUD-2930-02 | Cycle 5 | Camera POS Whitespace Headers, Metashape XML `<reference lon/lat>`, & XMP DMS/Hemisphere Parsing | `thermoai/plugins/raw_frame_registration.py` (`_table_rows`, `_parse_xmp_gps_coord`, `_xml_poses`) | High | Whitespace POS files with `"Image Name"` and `< 8` columns failed `len(header_fields) >= 8` and skipped all rows; Metashape XML checked `camera.attrib` instead of child `<reference>`/`<location>` for `lon`/`lat`; XMP `23,33.0S` / `GPSLatitudeRef="S"` failed `_number()` or lost sign. | Merged `"Image/Photo/File Name"` for `>= 4` columns, checked `used_geographic_attrs` on child XML tags, and added `_parse_xmp_gps_coord()` for DMS and `S`/`W` signs. | Implemented and verified (`test_v2_9_30_separate_seq_metrics_and_pos_audit.py`). |
| AUD-2930-03 | Cycle 5 | Radiometry Repeated `dji_irp` / `flyr` Extraction Overhead & Make Data YAML Header | `thermoai/radiometry.py` (`extract_celsius_map`), `thermoai/dataset_builder.py` | Medium | `extract_celsius_map()` re-ran `dji_irp` / `flyr` 3–4 times on identical raw frames during Option 2 and live box moves; `dataset_builder.py` had a hardcoded `v2.1.10.71` YAML comment. | Added thread-safe 20-entry read-only `_CELSIUS_MAP_CACHE` keyed by file identity `(path, mtime_ns, size)` and dynamic `thermoai.__version__` in `data.yaml`. | Implemented and verified (`test_v2_9_30_separate_seq_metrics_and_pos_audit.py`). |


### 2026-12-17 — Default Cross-Class + Containment NMS & Module-Dimension Minimum-Size Filter (v2.9.31)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2931-01 | User Request | Default Cross-Class & Containment NMS | `thermoai/schemas.py`, `thermoai/obb.py`, `thermoai/geo_nms.py`, `thermoai/inference.py`, `thermoai/web/index.html` | High | `class_agnostic_nms` defaulted to `False`, `same_source` only checked `IoU >= 0.80` (no containment), full-frame raw predictions skipped `deduplicate_tile_detections`, and Option 2 `_same_issue_on_map` required matching class IDs, allowing stacked/nested boxes on one module. | Set `class_agnostic_nms = True` by default across backend & UI, added `>= 0.65` containment suppression (guarded by `area_ratio <= 4.5` and layout-container exemptions), deduplicated full-frame raw predictions, and wired `class_agnostic` into Option 2 fusion. | Implemented and verified (`test_v2_9_31_default_nms_and_module_size_filter.py`). |
| AUD-2931-02 | User Request | Module-Dimension Minimum-Size Deletion | `thermoai/inference.py` (`_pixel_to_local_metres_matrix`, `filter_detections_by_module_dimensions`), `thermoai/inference_job_runner.py`, `thermoai/web/index.html` | High | `use_module_dimensions` (`width_m × height_m`) was stored as passive export metadata only, leaving chopped half-module edge slivers and sub-panel boxes in output. | Added exact projected + geodesic `EPSG:4326` local-metre projection (plus calibrated drone XMP/EXIF raw GSD) and two-pass `< 60%` module-size deletion (pre-NMS for single-module classes, post-stitching for multi-module classes; BOS equipment exempt). | Implemented and verified (`test_v2_9_31_default_nms_and_module_size_filter.py`). |


### 2026-12-17 — Detect & Review Save All & Manual GeoJSON Missed-Issue Importer (v2.9.32)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2932-01 | User Request | Detect & Review Unified Save All + Latest-Change-Wins Ledger | `thermoai/routes/detection_actions.py` (`save_all_detections`), `thermoai/schemas.py`, `thermoai/web/index.html` (`saveAllDetectionChanges`, `D.pendingById`) | High | Edits across notes, statuses, canvas deletions, and OBB/class changes required separate buttons, and returning background autosaves could overwrite newer edits. | Added `POST /api/v1/detect/{job_id}/save-all`, toolbar + Review panel **Save all** buttons (`Ctrl+S`), live `#reviewNotes` capture, persistent `SQLiteStore.retire_detection()`, and revision-guarded (`_editRev`) `D.pendingById` batch syncing. | Implemented and verified (`test_v2_9_32_save_all_and_missed_geojson.py`). |
| AUD-2932-02 | User Request | Automatic Sync & In-Place Overwrite of Modified Manual Boxes in Reviewed Missed Issues | `thermoai/annotation.py` (`export_reviewed_missed_issue`, `delete_reviewed_missed_issue`), `thermoai/store.py` (`record_reviewed_missed_issue`, `_serialize_detection_rows`) | High | Modifying a `man-...` box after autosave raised HTTP 422 (`already registered in Reviewed Missed Issues`), and reloaded manual boxes lacked `manual: true` / `saved_to_training: true`. | Replaced duplicate rejection with clean in-place sample replacement (removing superseded `class_XX` sample folders), added `delete_reviewed_missed_issue()`, preserved `manual` & `saved_to_training` in `_serialize_detection_rows()`, and enabled 5° rotation on manual OBBs. | Implemented and verified (`test_v2_9_32_save_all_and_missed_geojson.py`). |
| AUD-2932-03 | User Request | Manual QC GeoJSON Spatial Diff -> Import Only Missed Issues | `thermoai/missed_geojson_import.py` (`import_missed_issues_from_geojson`), `thermoai/annotation.py` (`export_reviewed_missed_issues_batch`), `thermoai/routes/detection_actions.py`, `thermoai/web/index.html` | High | Re-drawing missed issues by hand when an external manual QC GeoJSON already exists for the orthomosaic required tedious manual re-annotation. | Added CRS-aware GeoJSON projection, OBB fitting, `STRtree` spatial diffing against active detections, single-reader cached-tile batch export to `Reviewed Missed Issues`, and browser file-picker + path UI in Detect & Review. | Implemented and verified (`test_v2_9_32_save_all_and_missed_geojson.py`). |


### 2026-12-17 — Full-Asset GeoJSON Canvas Rendering & Cycle 5/6 Email, Hosted Security, QGIS & VLM Audit Snapshot (v2.9.33)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2933-01 | Cycle 6 | Email Delivery (`enqueue`) | `thermoai/email_delivery.py`, `thermoai/inference_job_runner.py`, `thermoai/routes/system_integrations.py` | Critical | `detections_compacted=True` omitted inline `asset["detections"]`, causing empty 0-feature emailed GeoJSONs; inline excluded detections caused `ValueError`. | Added `_hydrate_compacted_email_assets()` from SQLite and excluded-aware feature count check. | Implemented and verified (`test_v2_9_33_email_hosted_rbac_vlm_audit.py`). |
| AUD-2933-02 | Cycle 5 | Hosted Path-Jail & Symlink Confinement | `thermoai/routes/detection_actions.py`, `thermoai/api.py` | High | `build_actions_router` lacked `hosted_data_root`/`upload_root` enforcement on `geojson_path` and `asset_path`. | Enforced `_constrain_hosted_input_path` (`reject_linked_path_components` + `resolve_within_root`). | Implemented and verified (`test_v2_9_33_email_hosted_rbac_vlm_audit.py`). |
| AUD-2933-03 | Cycle 5 | Hosted RBAC Reviewer Coverage | `thermoai/auth.py` (`required_role_for_request`) | High | `/save-all`, `/import-missed-geojson`, `/project-single-issue`, and `/api/v1/train/ai/review/*` defaulted to `"operator"`. | Authorized `"reviewer"` role for all review actions. | Implemented and verified (`test_v2_9_33_email_hosted_rbac_vlm_audit.py`). |
| AUD-2933-04 | Cycle 5 | Manual GeoJSON Excluded/Rejected Filter | `thermoai/missed_geojson_import.py` | Medium | Features marked `excluded: true` or `review_status: "rejected"` were imported as training samples. | Skipped excluded/rejected features and unified Shapely 1.x/2.x `STRtree` indexing. | Implemented and verified (`test_v2_9_33_email_hosted_rbac_vlm_audit.py`). |
| AUD-2933-05 | Cycle 5 | QGIS Plugin Compacted GeoJSON Matching | `thermoai/routes/qgis_plugin.py` | Medium | Raw string equality on `asset_path` could miss compacted detections; manifest omitted `save_all` & `import_missed_geojson`. | Normalized `asset_path` comparisons and updated `plugin_manifest()`. | Implemented and verified (`py_compile` + AST). |
| AUD-2933-06 | Cycle 5 | VLM GeoTIFF Crop NoData Masking | `thermoai/vlm_review.py` | High | Unmasked `-9999` GeoTIFF NoData pixels washed out VLM crops to pure white. | Read GeoTIFF windows with `masked=True` and ignored masked NoData in `_scale_channel()`. | Implemented and verified (`test_v2_9_33_email_hosted_rbac_vlm_audit.py`). |
| AUD-2933-07 | Cycle 6 | Headless Worker FastAPI Decoupling | `thermoai/annotation.py`, `thermoai/routes/detection_actions.py` | Medium | Top-level `fastapi` import in `annotation.py` coupled headless training workers to web dependencies. | Deferred `fastapi` import inside `annotation.build_router()`. | Implemented and verified (`test_v2_9_32_save_all_and_missed_geojson.py`). |
| AUD-2933-08 | User Report + Cycle 6 | Full-Asset Canvas Rendering for Imported GeoJSON Boxes (`>100` Detections) | `thermoai/web/index.html` (`refreshDetectionPage`, `renderDetectTable`, `drawDetect`, `selectDetection`) | Critical | `D.pageSize = 100` loaded only Page 1 (`#1..#100` ordered by `created_at`), hiding imported `man-geo-...` boxes (`#168..#351`) from `drawDetect()` and `ntDraw()`. | Streamed all active asset detections (`limit: 2000` cursor loop) into `D.list` for full-map rendering while client-slicing `#detectTable` at 100 rows/page, added `#fbbf24` amber-gold manual/GeoJSON styling, `#fSource` filter, auto-selection on import, and viewport-aware class labels. | Implemented and verified (`test_v2_9_33_email_hosted_rbac_vlm_audit.py`). |


### 2026-12-17 — Cycle 7 Independent Comprehensive Re-Audit Snapshot (v2.9.34)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2934-01 | Cycle 7 | 16-Bit / Float32 Raw Thermal Preview Scaling | `thermoai/routes/raster_preview.py` (`preview_image`) | High | `/api/v1/image` called `source.convert("RGB")` directly on non-georeferenced `I;16*`/`I`/`F` thermal images, clipping values `>255` to solid white. | Applied `_scale_channel(np.asarray(source, dtype=np.float32))` for `I`, `F`, and `I;16*` modes before RGB conversion and thumbnailing. | Implemented and verified (`test_v2_9_34_cycle7_audit_fixes.py`). |
| AUD-2934-02 | Cycle 7 | Hosted ONNX Export Path-Jail & Training Concurrency Guard | `thermoai/routes/onnx_export.py` (`_validate_onnx_export_paths`), `thermoai/api.py` | High | `build_onnx_export_router` lacked `hosted_data_root` confinement for relative paths / symlinked ancestors and omitted `queued`/`paused`/`cancelling` training states. | Wired `hosted_data_root`, enforced `reject_linked_path_components` + `resolve_within_root` + `is_link_or_reparse_point`, and blocked export across all active training states. | Implemented and verified (`test_v2_9_34_cycle7_audit_fixes.py`). |
| AUD-2934-03 | Cycle 7 | Chunked Upload Extensions & UTF-8 BOM GeoJSON Support | `thermoai/routes/chunked_uploads.py` (`_ALLOWED_SUFFIXES`, `complete_upload`) | High | Large `>12 MB` `.json` manual GeoJSONs, `.gpkg` module footprints, `.bmp`/`.webp` frames, and UTF-8 BOM `.geojson` files failed `/api/v1/uploads/chunked` with HTTP 415. | Added `.json`, `.gpkg` (SQLite header check), `.bmp`, and `.webp` to `_ALLOWED_SUFFIXES` and decoded `.geojson`/`.json` via `utf-8-sig`. | Implemented and verified (`test_v2_9_34_cycle7_audit_fixes.py`). |
| AUD-2934-04 | Cycle 7 | Co-Pilot `VLM` Settings Discovery & Docker AI/VLM Env Forwarding | `thermoai/ai_copilot.py`, `docker-compose.yml`, `docker-compose.multi.yml` | Medium | `VLM` settings section lacked aliases/descriptions in Co-Pilot tools, and Docker Compose omitted `SOLARPV_AI_PROVIDER`, `SOLARPV_AI_FALLBACK_PROVIDERS`, and `SOLARPV_VLM_*`. | Added `vlm`/`vision`/`vlmreview` aliases + tool descriptions in `ai_copilot.py` and forwarded AI/VLM env vars in both Docker Compose manifests. | Implemented and verified (`test_v2_9_34_cycle7_audit_fixes.py`). |
| AUD-2934-05 | Cycle 7 | CI Release Archive Deduplication | `.github/workflows/ci.yml` (`package-release`) | Low | `package-release` archived repo `BUILD_INFO_v*.json` and then called `writestr` with the same filename, producing duplicate ZIP entries, and did not exclude `dist`/`build`. | Excluded `dist`/`build` and skipped `BUILD_INFO_v*` files prior to `archive.writestr(...)`. | Implemented and verified (`test_v2_9_34_cycle7_audit_fixes.py`). |
| AUD-2934-06 | Cycle 7 | PyInstaller Frozen `.exe` Crypto & JWT Hidden Imports | `SolarPV.spec` (`hiddenimports`, `binaries`) | Medium | Lazily imported `cryptography.fernet` and `jwt` could be omitted from frozen Windows `.exe` bundles, breaking encrypted API key/email storage. | Added `cryptography`, `cryptography.fernet`, `jwt`, and `yaml` to `hiddenimports` and `collect_dynamic_libs("cryptography")` in `SolarPV.spec`. | Implemented and verified (`test_v2_9_34_cycle7_audit_fixes.py`). |


### 2026-12-17 — Cycle 7 Security, Persistence & Geospatial Audit Snapshot (v2.9.35)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2935-01 | Cycle 7 | Hosted Path-Jail on Annotation Workspace | `thermoai/annotation.py` (`_constrain_annotation_path`, `build_router`), `thermoai/api.py` | High | `build_annotation_router()` did not accept `allowed_root`, allowing relative `../` or symlinked paths in `/api/v1/annotation/*` to escape `SOLARPV_DATA_ROOT` in hosted mode. | Wired `allowed_root=hosted_data_root` and enforced `reject_linked_path_components` + `resolve_within_root` (HTTP 403 on `PathBoundaryError`) across `/asset`, `/tile`, `/overview`, and `/export-dataset`. | Implemented and verified (`test_v2_9_35_cycle7_security_store_geo_audit.py`). |
| AUD-2935-02 | Cycle 7 | Hosted Path-Jail on Negative Samples Routes | `thermoai/routes/negative_samples.py` (`_constrain_negative_sample_path`, `build_router`), `thermoai/api.py` | High | `/api/v1/train/negative-samples/*` resolved relative paths against process CWD without `SOLARPV_DATA_ROOT` confinement in hosted mode. | Wired `allowed_root=hosted_data_root` and constrained preview, tile, clip, and folder registration paths to `SOLARPV_DATA_ROOT` or `app_home/negative_samples`. | Implemented and verified (`test_v2_9_35_cycle7_security_store_geo_audit.py`). |
| AUD-2935-03 | Cycle 7 | Symlink/Junction Confinement in `LocalObjectStorage` & Hosted Picker | `thermoai/object_storage.py` (`LocalObjectStorage._resolve`), `thermoai/routes/workspace.py` (`hosted_files`) | High | `LocalObjectStorage._resolve` skipped `reject_linked_path_components`, and `hosted_files` resolved relative `path` against CWD while checking only `is_symlink()` (missing Windows junctions). | Added `reject_linked_path_components` to `LocalObjectStorage._resolve` and updated `hosted_files` to root relative paths under `hosted_data_root` and filter via `is_link_or_reparse_point`. | Implemented and verified (`test_v2_9_35_cycle7_security_store_geo_audit.py`). |
| AUD-2935-04 | Cycle 7 | Project Run `detection_count` Hydration & Report CSV Hardening | `thermoai/store.py` (`list_project_records`), `thermoai/routes/projects.py` (`download_project_report`) | High | `runs` rows lacked `detection_count`, making project CSV/JSON reports always emit `0`, and CSV cells/headers lacked formula-prefix neutralization and filename sanitization. | Hydrated active `detection_count` per run via grouped SQL query in `list_project_records`, added `_safe_csv_cell()`, and sanitized `Content-Disposition` filenames. | Implemented and verified (`test_v2_9_35_cycle7_security_store_geo_audit.py`). |
| AUD-2935-05 | Cycle 7 | Hosted Admin RBAC & Secret Redaction on Worker Logs | `thermoai/auth.py` (`required_role_for_request`), `thermoai/routes/system_integrations.py` (`get_worker_logs`) | Medium | `GET /api/v1/system/worker-logs` and `GET /api/v1/system/email/config` allowed `"viewer"` role in hosted mode, and `get_worker_logs` read whole `.log` files without symlink checks or secret redaction. | Required `"admin"` role for those diagnostic/config endpoints and read worker logs via `diagnostics._read_log_tail()` (`O_NOFOLLOW`, `512 KiB` bound, secret/path redaction). | Implemented and verified (`test_v2_9_35_cycle7_security_store_geo_audit.py`). |
| AUD-2935-06 | Cycle 7 | Module Association Nonlinear Reprojection Repair & `O(1)` Tree Map | `thermoai/module_association.py` (`load_module_catalog`, `_pixel_polygon_to_map`, `associate_detection`) | Medium | Nonlinear CRS reprojection could introduce minor vertex self-touches that aborted footprint loading, and geometry-returning `STRtree` fallback used `O(N)` `.equals()` scans. | Applied `shapely.make_valid()` post-transform and added `geom_id_to_index` (`O(1)` lookup) on `ModuleCatalog`. | Implemented and verified (`test_v2_9_35_cycle7_security_store_geo_audit.py`). |


### 2026-12-17 — Cycle 7 Worker, Indexing, Grayscale & MCP Audit Snapshot + Two Clean Comprehensive Re-Audit Passes (v2.9.36)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2936-01 | Cycle 7 | Detached Queue-Polled Training Worker Parity | `run_training_worker.py` (`_poll_training_queue`) | High | `--poll-queue` mode omitted `SOLARPV_TRAINING_JOB_TIMEOUT_SECONDS`, terminal DB state verification, `worker_dir` symlink checks, and `.cancel`/`.pause` marker cleanup. | Added symlink validation, timeout timer, terminal-state fallback (`JobTimeout` / `WorkerIncomplete`), `BaseException` handling, and `finally` marker cleanup. | Implemented and verified (`test_v2_9_36_worker_index_grayscale_mcp_audit.py`). |
| AUD-2936-02 | Cycle 7 | BigTIFF (`.btf`) Dataset Indexing | `thermoai/dataset_index.py` (`_RASTER_SUFFIXES`) | Medium | `_RASTER_SUFFIXES` omitted `.btf`, classifying BigTIFF orthomosaics as `"other"` and skipping GeoTIFF header inspection. | Added `".btf"` to `_RASTER_SUFFIXES`. | Implemented and verified (`test_v2_9_36_worker_index_grayscale_mcp_audit.py`). |
| AUD-2936-03 | Cycle 7 | Atomic JSON Export Hardening | `thermoai/export.py` (`_atomic_write_json`) | Medium | Fixed `.tmp` filename could collide under concurrency, lacked symlink checks and `os.fsync`, and could leave `.tmp` artifacts on error. | Added `is_link_or_reparse_point` guard, unique UUID `.tmp` exclusive open (`"xb"`), `os.fsync`, `os.replace`, and `finally` cleanup. | Implemented and verified (`test_v2_9_36_worker_index_grayscale_mcp_audit.py`). |
| AUD-2936-04 | Cycle 7 | Grayscale Mirror RGBA NoData & Manifest Path Remapping | `thermoai/grayscale_dataset.py` (`_save_grayscale`, `_rewrite_manifest`) | Medium | Transparent white `(255,255,255,0)` RGBA pixels converted to `255` white in `"L"` mode, and `_rewrite_manifest` missed dataset-local absolute `image_path`/`label_path` entries. | Alpha-composited RGBA/LA onto black before `"L"` conversion, wrote atomically via temp file, and remapped relative + dataset-local absolute `image_path`/`label_path`/`image_paths`/`label_paths`. | Implemented and verified (`test_v2_9_36_worker_index_grayscale_mcp_audit.py`). |
| AUD-2936-05 | Cycle 7 | MCP Directory Key Redaction | `thermoai/mcp_server.py` (`_sanitize_mcp_value`) | Low | Keys ending in `_dir` (`dataset_dir`, `out_dir`, `virtual_dataset_dir`) or `source_root` on non-standard mount points were not stripped by key name. | Added `source_root` and `endswith("_dir")` to `_sanitize_mcp_value` key redaction. | Implemented and verified (`test_v2_9_36_worker_index_grayscale_mcp_audit.py`). |


### 2026-12-18 — Hybrid Pass-1/2 + 3-2-1 Triangulation, VLM LoRA SFT & IEC RAG, Make Dataset Multi-Tile Spanning Fix & Studio UI (v2.9.37)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2937-01 | Cycle 8 | Tilted Multi-Tile Tracker/String/Combiner-Offline Export & NoData Masking | `thermoai/dataset_builder.py`, `thermoai/defect_stitching.py`, `thermoai/inference.py` | Critical | Rotated `minimum_rotated_rectangle` corner overhang (`0.02–1.5 px`) at tile seams dropped tiles as `partial_issue_in_tile`; `combiner_box_offline` absent from spanning group. | Added `_fit_inbounds_obb_corners()`, `combiner_box_offline` spanning/stitching, NoData border-partial masking (`nodata_mask_boxes`), and spine recovery windows. | Verified on `PCS 11.json` & `16 Jun 2026` GeoJSONs. |
| AUD-2937-02 | Cycle 8 | Hybrid Missed-Defect Pipeline, 3-2-1 Triangulation & VLM LoRA SFT / RAG | `thermoai/hybrid_pipeline.py`, `thermoai/inference.py`, `thermoai/vlm_review.py`, `thermoai/routes/detection_exports.py` | High | Needed unified Pass-1/Pass-2 Delta-T + linear row recovery, 3-2-1 multi-frame triangulation with single-frame re-send, IEC/Site RAG triage, and VLM SFT package export. | Implemented `thermoai/hybrid_pipeline.py`, wired Pass-2 + 3-2-1 crop re-detection into Option 2 & orthomosaic linear coalescing, automatic RAG injection into VLM Review, and `/api/v1/vlm/export-sft-rag`. | Verified (`test_v2_9_37_hybrid_spanning_ui_vlm_rag_audit.py`). |
| AUD-2937-03 | Cycle 8 | OpenAPI `/endpoints` 500, Local VLM, Multi-Issue NMS & Studio UI | `thermoai/annotation.py`, `thermoai/settings.py`, `thermoai/ai_provider.py`, `thermoai/obb.py`, `thermoai/geo_nms.py`, `thermoai/web/index.html` | High | Deferred `Response` import caused 500; local VLM lacked keyless `BaseUrl`; 2-module umbrella boxes swallowed adjacent defects; sidebars were congested. | Fixed `response_model=None` + route fallback, added `local` VLM + `BaseUrl`, pre-NMS umbrella suppression, sub-tabbed Studio UI (100% control parity), `#ff2bf2` Added-Issue colour, Raw Lightbox, and YOLO Dataset ZIP. | Verified across 5 consecutive audit runs (`0` failures). |


### 2026-12-18 — Universal FLIR & Sentera Radiometry + Line-by-Line Inference Hardening (v2.9.38)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2938-01 | Cycle 9 | Universal Zero-`flyr` FLIR Radiometry | `thermoai/flir_radiometry.py`, `thermoai/radiometry.py`, `pyproject.toml`, `SolarPV.spec` | Critical | `flyr` failed on FLIR byte-swapped 16-bit PNGs, big-endian FFFs, TLinear cores (Boson/Vue Pro R/Hadron/XT2), `.fff`/`.seq`, and R-TIFFs. | Replaced `flyr` with 4-tier `flir_radiometry.py` (native multi-segment APP1/FFF Planck + TLinear decoder with PNG byte-swap repair, R-TIFF decoder, ExifTool CLI fallback, optional `flirpy`). | Verified (`test_universal_flir_rjpeg_byteswapped_png_bigendian_fff_and_tlinear`). |
| AUD-2938-02 | Cycle 9 | Sentera 6X / 6X Thermal Pro Cross-Check | `thermoai/flir_radiometry.py`, `thermoai/radiometry.py` | High | Naive channel-0 slice & narrow `23315..45315` median heuristic misread multispectral bands as `0.04 K`, rejected cold-sky / `>250°C` frames, and treated float32 Kelvin as Celsius. | Added `LWIR` band selection, multispectral reflectance band rejection, full-range centi-Kelvin (`DN/100 - 273.15`), and Kelvin vs. Celsius float32 disambiguation. | Verified (`test_sentera_6x_thermal_centikelvin_arcing_coldsky_kelvin_float_and_multispectral_rejection`). |
| AUD-2938-03 | Cycle 9 | Line-by-Line Inference Runtime Audit (11 Fixes) | `defect_stitching.py`, `hybrid_pipeline.py`, `inference.py`, `raw_frame_registration.py`, `radiometry.py`, `inference_job_runner.py` | High | `union()` rejected 3-tile combiner/end-cap stitches; Pass-2 skipped mutual dedup & matched layout boxes on resend; Option 3 early-return leaked `0.12` boxes & clipped 16-bit SIFT; `closing` unimported in PyCOLMAP path. | Applied all 11 runtime fixes and added dedicated regression tests. | Verified across 5 consecutive audit passes (`0` failures). |


### 2026-12-18 — VLM `needs_review` Triage Scoping, Site RAG + Delta-T Context, Multi-Turn Loop & Audit Fixes (v2.9.40)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2940-01 | Cycle 10 | VLM `needs_review` Default Scoping & Multi-Turn Read Loop | `thermoai/api.py`, `thermoai/ai_copilot.py`, `thermoai/mcp_server.py`, `thermoai/ai_provider.py`, `thermoai/web/index.html` | High | `list_detections` lacked `review_status`, `analyze_detection_patterns` sent already `confirmed`/`rejected` items in batches, 1-round chat required 3 messages, and default 3-RPM limiter slept 20s/batch. | Added `review_status` filter (default `needs_review` in VLM mode), skipped settled items in batch crop analysis, added 3-round read-tool loop, defaulted `SOLARPV_AI_MAX_RPM=0`, enabled saved manual VLM audit, and added 1-click `Triage review queue`. | Verified (`test_vlm_needs_review_only_filtering_and_multiturn_read_loop`). |
| AUD-2940-02 | Cycle 10 | Project-Scoped Site SOP RAG & Calibrated Delta-T Prompt Context | `thermoai/vlm_review.py`, `thermoai/api.py` | High | `vlm_review.py` checked `SOLARPV_APP_HOME` without `project_id` and stripped `delta_t_c`/`t_max_c`/`consensus_frame_count` from crop headers. | Wired `app_home`, `project_id`, `module_type`, and per-crop `T_max`/`T_peer_min`/`Delta_T`/`triangulated_frames` into `analyze_detection_patterns` & RAG retrieval. | Verified (`test_vlm_prompt_receives_custom_project_rag_rules_and_calibrated_delta_t_telemetry`). |
| AUD-2940-03 | Cycle 10 | Recent `v2.9.37`–`v2.9.39` Audit Fixes | `store.py`, `hybrid_pipeline.py`, `flir_radiometry.py`, `ingest.py`, `inference.py`, `inference_paths.py`, `detection_exports.py`, `auth.py` | Medium–High | `store.list_jobs` missing on project-wide SFT export; `<=0°C` winter ExifTool temps reset to `20°C`; raw `.fff`/`.seq` lacked visual ingest; `.zip` extracted folders lacked retention marker; YOLO export lacked seam recovery. | Added `SQLiteStore.list_jobs`, fixed winter Celsius parsing, added `.fff`/multi-frame `.seq` visual ingest & splitting, added YOLO export seam recovery, added `.solarpv-completed-upload` markers, and granted `reviewer` RBAC on `/api/v1/vlm/rag/*`. | Verified (`test_project_wide_vlm_sft_export_without_job_id_and_winter_flir_and_seq_ingest`). |


### 2026-12-18 — Strict Thermal Reflectance Map Radiometry, QGIS Vector Suite (`V` Slanting), Clear/Replace GeoJSON & API Catalog Upgrade (v2.9.41)

| Issue ID | Cycle | Component | Source File & Symbol | Severity | Root Cause | Implemented Correction | Verification & Status |
|---|---|---|---|---|---|---|---|
| AUD-2941-01 | Cycle 11 | Strict Raw-Image & Thermal Reflectance Map Radiometry + Combiner-Box-Hot Escape | `radiometry.py`, `inference.py`, `inference_job_runner.py`, `detection_actions.py`, `store.py` | Critical | Visual RGB orthomosaics hold colour-mapped display values rather than temperatures; short `1x-2x` peer step stayed inside Combiner-Box-Hot blocks. | Strictly restricted temperatures to raw thermal frames and explicit `reflectance_map_path` (`measure_reflectance_map_temperatures` + `POST /api/v1/detect/{job_id}/reflectance-map`) with `48x` probe ladder & `p12` hot-plateau escape. | Verified (`test_strict_reflectance_map_temperatures_combiner_box_hot_escape_and_no_rgb_fabrication`). |
| AUD-2941-02 | Cycle 11 | GeoJSON Canvas Display, `Clear All`, `V` Free Corner Slanting & QGIS Vector Tools | `store.py`, `missed_geojson_import.py`, `detection_actions.py`, `index.html` | High | `table`/`strings` skipped; active class filters hid imports; stale `assets.path` on `sha256` match; `BoxEditor` locked drawn rectangles via `d.rect`. | Added `clear-all`, `open-manual-workspace`, `replace_existing`, UI `include_layout_features=true`, filter reset, `V` free corner/edge slanting, `O` 3-pt box, `S` split, `M` merge, `Q` square 90°, `+ Negative Region (G)`, floating Quick Review HUD, and decongested sidebar. | Verified (`test_clear_all_reflectance_store_api_copilot_rbac_and_ui_controls`). |
| AUD-2941-03 | Cycle 11 | Single `String Hot` Recovery & Full API / Plugin v1.1 / Endpoints Tab Sync | `obb.py`, `geo_nms.py`, `hybrid_pipeline.py`, `qgis_plugin.py`, `ai_copilot.py`, `mcp_server.py`, `system_integrations.py` | High | Point `Hotspot` suppressed `String Hot` via `inter/smaller >= 0.65`; `/api/v1/system/endpoints` collapsed multi-method routes to 1st method's role. | Exempted `{5,6,10,20,33}` from sub-box containment suppression, added `detect_thermal_linear_string_anomalies`, synced Plugin v1.1 + Co-Pilot + MCP, and upgraded per-method `/api/v1/system/endpoints` + UI catalog. | Verified (`test_single_string_hot_not_suppressed_by_point_hotspot_and_thermal_strip_recovery`). |


### 2026-12-18 — v2.9.42 Detection & Review Bug-Fix Audit & Isolated External Client Boundary
- **DR-42-01 (Client Isolation, `thermoai/api.py`, `thermoai/routes/qgis_plugin.py`)**: Added `SOLARPV_ENABLE_EXTERNAL_CLIENT_API` boolean gate so external GIS client/plugin endpoints remain optional and cleanly removable (`404` when `0`) with zero coupling in core SolarPV; excluded RGB-to-Thermal from WebApp per explicit user scope. Status: Implemented and verified.
- **DR-42-02 (Reclassify/Edit Thermal & `edited` Persistence, `thermoai/store.py`, `thermoai/routes/detection_actions.py`)**: Synced `measurement_json` (`edited=True`, `mechanical_zero` on mechanical classes, stale thermal clearing + automatic raw-frame / reflectance-map re-measurement on OBB move or mechanical-to-thermal reclassification) across `edit_detection_geometry_and_class`, `batch_reclassify_detections`, and `/save-all`. Status: Implemented and verified.
- **DR-42-03 (Undo 3–16 Vertex Option-2 Polygons & Thermal Restore, `thermoai/store.py`)**: Added `_validate_restored_detection_polygon` and measurement snapshot restoration in `undo_last_detection_action`. Status: Implemented and verified.
- **DR-42-04 (O(1) Module Association, Hosted Negative Clip Root & Paginated `filtered_count`, `thermoai/api.py`, `thermoai/routes/detection_review.py`, `thermoai/routes/negative_samples.py`)**: Replaced full-run hydration in `refresh_detection_module_association` with O(1) indexed SQLite lookup, allowed hosted negative-sample clipping from `cache/ai_detection_inputs`, and fixed `filtered_count` on multi-page filtered queries. Status: Implemented and verified.
- **DR-42-05 (Option-2 Pass-2 Floor, Multiview Error Status, Stitched Defect Thermal Consistency, AABB Geo-NMS & Sub-Pixel Export Guard, `thermoai/inference.py`, `thermoai/defect_stitching.py`, `thermoai/geo_nms.py`, `thermoai/export.py`)**: Preserved `[pass2_conf_floor .. raw_consensus_floor)` candidates in Option 2, preserved `decode_error`/`inference_error` in non-overlapping multiview fallback, kept `t_max_c - t_min_c == delta_t_c` on stitched defects, accelerated `geospatial_nms` with AABB bounds checks, and absorbed `<= 1e-3 px` float round-trip edge jitter in GeoJSON/annotated JPEG exports. Status: Implemented and verified.
- **DR-42-06 (Detect & Review UI State, Shortcuts & Thermal CSV/JSON Exports, `thermoai/web/index.html`)**: Fixed `Ctrl+Z` pending-queue desync, filtered Quick-HUD Confirm/Reject advance, Spacebar confirm-and-next, `Delete`/`Backspace` `ED.remove()`, live facet stats, persistent left class cards, cross-job `reopenDetection` cleanup, Native Viewer >4-vertex drag, and CSV/JSON thermal columns. Status: Implemented and verified.


### 2026-12-18 — v2.9.43 Make Data, Training Throughput, Email Delivery, Label Inspector & Section-7 Dedup Pass
- **MD-43-01 (Make Data BigTIFF & GeoJSON Pairing, `thermoai/dataset_builder.py`, `thermoai/routes/detection_exports.py`)**: Added `.btf` to `_RASTER_SUFFIXES`, restricted `_is_issue_geojson` to regular FeatureCollection JSON objects (`<= 256 MiB`), populated `source_height` on seam-recovery `TileWindow`s, and avoided full-orthomosaic pre-reads on sparse tile sets. Status: Implemented and verified.
- **TR-43-02 (Single-Pass Stat-Cached Training Prep & Replay Scan Gating, `thermoai/training.py`, `thermoai/training_job_runner.py`)**: Consolidated 4–5× label file reads and per-row GEOS `Polygon` instantiation into stat-cached `_validate_and_count_single_obb_label` + `_cached_image_mode_category`, and gated `execute_training_job` source-image SHA-256 pre-scans when replay mix/bank is inactive. Status: Implemented and verified.
- **EM-43-03 (Email GeoJSON Rejected-Detection Exclusion, `thermoai/email_delivery.py`)**: Filtered `review_status == 'rejected'` false positives from emailed GeoJSON attachments across both inline and SQLite-hydrated runs. Status: Implemented and verified.
- **LI-43-04 (Label Inspector Bowtie Guard, `.webp`/`.btf` & Single YAML Parse, `thermoai/labelinspector.py`, `thermoai/web/index.html`)**: Rejected self-crossing 4-corner bowtie polygons in `parse_label_text` and `parseLbl`, added `.webp`/`.btf` support, and eliminated triple `data.yaml` parsing per `/open`. Status: Implemented and verified.
- **RT-43-05 (Retention Walker Deduplication & Registration Handle Cleanup, `thermoai/retention.py`, `thermoai/plugins/raw_frame_registration.py`)**: Deduplicated upload reference walking into `_collect_referenced_top_entries`, closed `OrthomosaicRegistrar.ds` on constructor exceptions, and added `.fff`/`.seq` decoding in `_read_raw`. Status: Implemented and verified.

### 2026-12-18 — v2.9.44 Detect & Review Workflow Verification Pass
- **DR-44-01 (VLM/Co-Pilot Approval Live Refresh, `thermoai/web/index.html`)**: Replaced dead `loadJobDetections` reference with `refreshDetectionPage(true)` + `updateVlmFocusedIssue()`. Status: Implemented and verified.
- **DR-44-02 (Reflectance Live Projection & GeoJSON Export Fallback + Reviewed ZIP PID Alias, `thermoai/routes/detection_exports.py`)**: Added `measure_reflectance_map_temperatures` fallback in `project_single_issue_to_raw` and `export_detection_geojson`, and `inference_display_name` in `_build_reviewed_image_detection_zip`. Status: Implemented and verified.
- **DR-44-03 (Active Model `weightsPath`/`p.weightsPath` State Sync, `thermoai/api.py`)**: Synced browser `p.weightsPath` and server `weightsPath` keys. Status: Implemented and verified.

### 2026-12-18 — v2.9.45 Co-Pilot, MCP, VLM, Chunked Uploads, Training Workers & Backup/Restore Audit Pass (C03–C04, C11–C14)
- **CP-45-01 (Co-Pilot Reflectance Forwarding, Job Progress Redaction & RPM Status, `thermoai/api.py`, `thermoai/routes/system_integrations.py`)**: Forwarded `reflectance_map_path` in `start_detection`, stripped internal file/owner keys from `get_job` progress, used `get_job_status` in `list_visual_patterns`, and aligned `ai_max_rpm` default (`0`). Status: Implemented and verified.
- **VL-45-02 (VLM Foreign Keys, Pattern Delete API/MCP, UUID Canonicalization & 250-Batch Cap, `thermoai/vlm_review.py`, `thermoai/routes/detection_status.py`, `thermoai/auth.py`, `thermoai/api.py`, `thermoai/mcp_server.py`)**: Added `PRAGMA foreign_keys=ON`, `delete_pattern()` + `DELETE /api/v1/detect/{job_id}/vlm-patterns/{pattern_id}` + `solarpv_delete_visual_pattern`, canonical UUID matching, and 250-item `/review/batch` parity. Status: Implemented and verified.
- **MC-45-03 (MCP Key Redaction, Upload Dotfile/Deferred-Mkdir & Atomic LocalObjectStorage, `thermoai/mcp_server.py`, `thermoai/routes/chunked_uploads.py`, `thermoai/object_storage.py`)**: Stripped `*_file`/`*_yaml`/`*_log`/`dispatch_owner` in MCP responses, blocked dotfile upload names & deferred folder creation until post-validation, and made `LocalObjectStorage` writes atomic. Status: Implemented and verified.
- **WK-45-04 (TrainingWorkerService Terminal-State Parity & Restore Guards, `thermoai/training_worker_service.py`, `run_training_worker.py`, `thermoai/routes/maintenance.py`, `thermoai/backup.py`)**: Enforced terminal DB state & `O_NOFOLLOW` timeout markers in `TrainingWorkerService.run()`, blocked restore during `paused`/`preparing` jobs, and cleared `ai_pending_actions.sqlite3` on restore. Status: Implemented and verified.

### 2026-12-18 — v2.9.46 Cycle 7 Launcher, Docker Detached-Worker Overlay & Settings Durability Pass (C01–C02, C07–C08)
- **DK-46-01 (Detached Worker Cloud/Data-Root Env & External Client Toggle, `docker-compose*.yml`, `.env.example`)**: Forwarded `SOLARPV_DATA_ROOT` and AWS/GCS env vars in `docker-compose.inference-worker.yml` and `SOLARPV_ENABLE_EXTERNAL_CLIENT_API` in `docker-compose.yml`/`docker-compose.multi.yml`/`.env.example`. Status: Implemented and verified.
- **IN-46-02 (Windows Launcher CPU/DirectML & Ultralytics Patch Window, `Launch_Solar_PV_Thermography_Detection_App.bat`, `Install_Training_Components.bat`)**: Replaced brittle `torch.cuda.is_available()` + exact `8.4.231` equality check with GPU-presence-gated check and `>=8.4.231,<8.5.0` version window. Status: Implemented and verified.
- **ST-46-03 (SettingsStore Symlink Guard & `fsync` Durability, `thermoai/settings.py`)**: Added symlink/reparse rejection and `os.fsync()` before `os.replace()`. Status: Implemented and verified.

### 2026-12-18 — v2.9.47 Cycle 7 Whole-Repository Regression & Utility Closure Pass
- **RG-47-01 (`registration_worker_count` Bounded Concurrency Fix, `thermoai/inference.py`)**: Restored `default=2, max=4` cap so multi-frame registration cannot oversubscribe SIFT/LightGlue/PyCOLMAP memory and `test_inference_worker_runtime.py` passes 100%. Status: Implemented and verified.
- **RG-47-02 (`configure_app_logging` Stale Handler Cleanup & Worker Env Restore, `thermoai/diagnostics.py`, `run_training_worker.py`, `thermoai/training_job_runner.py`)**: Detached and closed stale `_solarpv_log_path` handlers on `app_home` switch, restored `SOLARPV_HOME` on `_poll_training_queue` exit, and added PyYAML-free fallback in `_checkpoint_deterministic_setting`. Status: Implemented and verified.
- **UT-47-03 (BigTIFF COG Parity, Sequence/Sidecar GSD & Crash-Safe `UIStateStore`/`write_manifest`, `thermoai/cog.py`, `thermoai/gsd.py`, `thermoai/ui_state.py`, `thermoai/manifest.py`)**: Added `.btf` to `cog.py`, sequence transform & sidecar fallback to `gsd.py`, and symlink refusal + `os.fsync` atomic temp writes to `ui_state.py` and `manifest.py`. Status: Implemented and verified.
- **TS-47-04 (Full-Suite Regression Audit, `tests/test_v2_9_44_*.py`, `tests/test_audit_hotfixes.py`, `tests/test_v2_9_47_*.py`)**: Verified frontend-to-backend DOM/JS/route parity (0 missing inline handlers, 0 unguarded DOM IDs, 105/105 `/api/v1/*` routes matched) and executed all runnable unit/integration tests across all repository modules with 0 failures. Status: Implemented and verified.

### 2026-12-18 — v2.9.48 Fast GUI Startup Optimization & Cycle 8 Schema/CI/Affine/Email Audit Pass
- **PF-48-01 (Launcher Fast-Upgrade & Single-Pass Clean Install, `Launch_Solar_PV_Thermography_Detection_App.bat`, `thermoai/deployment.py`)**: Bypassed multi-minute `pip check` / CUDA / optional-install probes on version upgrades when `runtime_dependencies_v8.txt` exists, removed duplicate PowerShell `Check_Real_Directory.ps1` cold spawns, gated optional auto-installs once per revision, and added `--skip-pip-check`. Status: Implemented and verified.
- **PF-48-02 (Non-Blocking `create_app()`, Fast Loopback Bind & O(1) String-Filtered Retention, `run_api.py`, `thermoai/api.py`, `thermoai/routes/chunked_uploads.py`, `thermoai/retention.py`)**: Deferred startup retention & upload sweeps to post-boot daemon threads, skipped non-path `Path.resolve()` calls in `_collect_referenced_top_entries()`, bound loopback port before probing, and polled `/api/v1/healthz` at 40ms. Status: Implemented and verified.
- **PF-48-03 (Instant Browser First Paint & Active-Tab-First Hydration, `thermoai/web/index.html`)**: Unblocked `initializeApplicationUI()` from `GET /api/v1/ui-state` via synchronous `seedLocalUIStateSync()` + background reconciliation and staggered non-active tab / email requests. Status: Implemented and verified.
- **SC-48-04 (Draft 2020-12 JSON-Schema Parity, Pure-Python Affine Fallback, CI `@v4`/`@v5` Fix & Email Outbox Hardening, `schemas/*.json`, `thermoai/geo.py`, `thermoai/georeference.py`, `thermoai/export.py`, `thermoai/gsd.py`, `thermoai/email_delivery.py`, `.github/workflows/security.yml`, `Start_Hosted_Docker.bat`)**: Verified GeoJSON/manifest schema validation, pure-Python `_SimpleAffine` + PNG sidecar GSD fallback, valid GitHub Actions tags, and email CRLF/symlink/port hardening. Status: Implemented and verified.

### 2026-12-18 — v2.9.49 Detect & Review Radiometry, Option 2 Layer De-bloat & Viewport Layout Pass
- **RD-49-01 (Pure-Python XMP/EXIF Planck Decoder & Raw-ADU Sub-Zero Heuristic Guard, `thermoai/flir_radiometry.py`, `thermoai/radiometry.py`)**: Decoded XMP/EXIF Planck constants natively and blocked untagged `uint16` raw Planck ADU counts (`~6,200..6,600` / `~24,800..26,300`) from misconverting via `0.04K`/`0.01K` TLinear into bogus `-25.2°C .. -10.4°C` temperatures. Status: Implemented and verified.
- **IN-49-02 (Option 2 0-Detection Raw Layer De-bloat, `thermoai/inference.py`)**: Set `detail_only=True` on 0-detection raw frames in Option 2 so `result['assets']` retains only the primary georeferenced orthomosaic plus raw frames with actual unmapped raw-only detections. Status: Implemented and verified.
- **UI-49-03 (Viewport Overflow Containment, Single-Row Quick Review HUD, Collapsible PDF Guidance & Canvas Label Backdrop, `thermoai/web/index.html`)**: Contained `<main>`/`.ws` height within viewport, prevented `#detQuickReviewHud` 2-line wrapping/clipping, collapsed `#defectGuidance` into `<details>` to surface **Nearest 2 raw images**, guarded stale negative ADU temperatures in `formatDetThermalSummary()`, and added dark contrast backdrops to canvas labels. Status: Implemented and verified.

### 2026-12-18 — v2.9.50 Default-ON Poly->hotspot / Thin-Film->cell_failure Consolidation & Multi-Module Vector Resolution
- **RM-50-01 (Default-ON Technology Consolidation in Make Dataset, Training, GeoJSON Import & Detection, `thermoai/module_types.py`, `thermoai/dataset_builder.py`, `thermoai/training.py`, `thermoai/inference.py`, `thermoai/inference_job_runner.py`, `thermoai/missed_geojson_import.py`, `thermoai/schemas.py`, `thermoai/web/index.html`)**: Defaulted `map_selected_classes_to_hotspot=True` (`Poly -> hotspot [1]` including `suspected_soiling` and excluding cell-hot classes; `Thin-film -> cell_failure [21]` keeping `cell_failure` name unchanged, excluding `suspected_soiling` as Poly-only, and keeping positional classes `36..39` separate); wired `remapped_absent_classes` negative supervision and `consolidate_detections_for_module_type()`. Status: Implemented and verified.
- **OB-50-02 (Two-Module & Multi-Issue Vector Splitting / Umbrella Suppression, `thermoai/obb.py`, `thermoai/geo_nms.py`, `thermoai/inference.py`, `thermoai/module_association.py`)**: Added pre-NMS umbrella suppression in `deduplicate_detections()`, Option-2 post-fusion umbrella dedup, oriented inter-module dark-gap OBB splitting/trimming (`split_or_trim_multi_module_boxes`), and multi-footprint OBB splitting (`split_multi_module_footprint_detections`). Status: Implemented and verified.

### 2026-12-18 — v2.9.51 Detect & Review P/H Shortcuts, Raw-Image Presence Check & Missed-Detection Root-Cause Logs
- **UI-51-01 (Detect & Review `P` Draw-Polygon & `H` Pan-Map Mutual-Exclusion Workflow, `thermoai/web/index.html`)**: Bound `P` to 4-corner polygon drawing (`poly4`) with live preview and `H` to map pan (`toggleHand('D')`) with clean mutual tool switching and Shortcuts modal documentation. Status: Implemented and verified.
- **DG-51-02 (On-Demand Raw-Image Presence Verification for Orthomosaic Issues, `thermoai/missed_diagnostics.py`, `thermoai/routes/detection_actions.py`, `thermoai/inference.py`, `thermoai/flir_radiometry.py`, `thermoai/web/index.html`)**: Implemented `check_issue_in_raw_images()` + `/api/v1/detect/{job_id}/check-issue-in-raw-images`, normalized Pillow `int32` 16-bit TIFF + small-hotspot TLinear validation, and supported `image`/`image_path` keys in `project_ortho_box_to_nearest_raw_frames()`. Status: Implemented and verified.
- **DG-51-03 (Automatic Missed-Detection Root-Cause Diagnosis, Seam-Straddling Manual Export Fix & Persistent Logs, `thermoai/missed_diagnostics.py`, `thermoai/annotation.py`, `thermoai/store.py`, `thermoai/missed_geojson_import.py`, `thermoai/routes/system_integrations.py`, `thermoai/export.py`)**: Added centered `TileWindow` fallback for seam-spanning user-drawn missed issues in `annotation.py`, attached `missed_diagnosis` and `[Why missed: ...]` to user-added and GeoJSON-imported missed defects, and logged to `<SOLARPV_HOME>/logs/missed_detections_diagnostics.{log,jsonl}`. Status: Implemented and verified.

### 2026-12-18 — v2.9.52 Batch Folder Detect & GeoJSON Auto-Add Missed Tab + Settings Full-Path Folder Map + Cycle 9 Audit
- **BD-52-01 (Detect & Review `Batch Folder` Auto-Detect, GeoJSON Diff & Missed-Issue Auto-Adder, `thermoai/batch_detect_compare.py`, `thermoai/routes/detection_actions.py`, `thermoai/schemas.py`, `thermoai/web/index.html`)**: Added recursive orthomosaic + GeoJSON folder pairing (`discover_batch_detect_pairs`), automated sequential/programmatic detection + GeoJSON diffing (`run_batch_folder_detect_and_compare`), automatic missed-issue insertion + 2.0× retraining export + Why-Missed diagnostics, and per-site `Open on Map` UI cards. Status: Implemented and verified.
- **FM-52-02 (Settings Full-Width Path Inputs & Complete Untruncated Storage Folder Map, `thermoai/folder_map.py`, `thermoai/routes/system_integrations.py`, `thermoai/auth.py`, `thermoai/web/index.html`)**: Expanded `.prm.prm-path` inputs to full width and rendered a live 35-location untruncated `Application Data & Storage Folder Map` below `Folder Paths` in Settings with Copy/Open actions and admin RBAC protection in hosted mode. Status: Implemented and verified.
- **TL-52-03 (Cycle 9 `tile_affine` Pure-Python Fallback, `thermoai/tiling.py`)**: Removed the last hard `ImportError` on optional `affine` in `tile_affine()`. Status: Implemented and verified.

### 2026-12-18 — v2.9.53 Standalone VLM Auditor, Local Ollama Vision Fix, Persistent VLM SFT Folder & Multi-Module Size Exemptions
- **MS-53-01 (Multi-Module Size Filter Exemptions vs Single-Module Short Circuit, `thermoai/inference.py`)**: Added `string_failure` (5), `string_reverse_polarity` (6), `tracker_malfunction` (10), and `table_disorientation` (20) to `_NON_MODULE_SIZED_CLASS_INDICES` while preserving `module_reverse_polarity` (4) as single-module-sized. Status: Implemented and verified.
- **VL-53-02 (Persistent `vlm_sft_packages` Folder & Folder Map Visibility, `thermoai/hybrid_pipeline.py`, `thermoai/routes/detection_exports.py`, `thermoai/folder_map.py`, `thermoai/vlm_review.py`)**: Persisted exported VLM SFT + RAG packages under `<SOLARPV_HOME>/vlm_sft_packages/<project_id>/` (removed post-download deletion), added `GET /api/v1/vlm/sft-packages`, added `tifffile` crop fallback, and surfaced the directory in Settings Folder Map. Status: Implemented and verified.
- **VL-53-03 (Standalone Vision-First VLM Service & Local Ollama `qwen2.5vl:7b` Compatibility, `thermoai/vlm_service.py`, `thermoai/ai_provider.py`, `thermoai/api.py`, `thermoai/web/index.html`)**: Decoupled VLM Review from AI Co-Pilot (`/api/v1/vlm/chat`), sent 20%-padded crops directly without function-calling `tools`, added Ollama native `/api/chat` multimodal fallback + detailed HTTP 400 diagnostics, fixed `#vlmFocusedCard` layout & `/clear`, and wired operator teaching (`this is a <class>, save it to your memory`) to approval-bound reclassification + visual pattern & RAG memory persistence. Status: Implemented and verified.

### 2026-12-18 — v2.9.54 Thin-Film 36..39 -> cell_failure Consolidation (PID Excluded) + Cycle 10–11 Audit & Consecutive Clean Pass
- **TF-54-01 (Thin-Film Positional Cell-Hot Consolidation & Suspected Crack / PID Non-Consolidation, `thermoai/module_types.py`, `thermoai/dataset_builder.py`, `thermoai/missed_geojson_import.py`, `thermoai/vlm_service.py`, `thermoai/defect_reference.py`, `thermoai/web/index.html`)**: Added `full_interior_cell_hot` (36), `partial_interior_cell_hot` (37), `full_edge_cell_hot` (38), and `partial_edge_cell_hot` (39) to `THIN_FILM_CONSOLIDATED_SOURCE_CLASSES` -> `cell_failure` (21) while preserving `potential_induced_degradation` (`Suspected Crack Module`, 7) un-consolidated across all technologies and guarding `suspected_crack` aliases. Status: Implemented and verified.
- **BK-54-02 (Backup Restore `vlm_pending_actions` Token Purge, `thermoai/backup.py`)**: Cleared stale `vlm_pending_actions` rows during `restore_application_backup()` matching `ai_pending_actions.sqlite3` security semantics. Status: Implemented and verified.
- **EX-54-03 (Reviewed YOLO Dataset Export Supervision Metadata & API Catalog Separation, `thermoai/routes/detection_exports.py`, `thermoai/routes/system_integrations.py`, `Ensure_Application_Directories.ps1`)**: Wrote `known_absent_classes` and `remapped_absent_classes` into reviewed YOLO export `data.yaml`, separated `VLM Auditor, SFT & RAG` vs `AI Co-Pilot` in the API catalog, and provisioned `vlm_sft_packages`/`vlm_rag` in Windows setup. Status: Implemented and verified.

### 2026-12-18 — v2.9.55 Universal Image Uploads, Ctrl+Tab / Subtab Shortcuts & Cycle 12–13 Audit Fixes
- **UP-55-01 (Universal Image & Folder Upload Support + Multimodal VLM Image Upload/Paste, `thermoai/vlm_service.py`, `thermoai/schemas.py`, `thermoai/routes/chunked_uploads.py`, `thermoai/web/index.html`)**: Added browser image/folder upload, drag-drop, and `Ctrl+V` clipboard paste across VLM Review (`image_data_urls` / `attachment_ids`), Sidebar AI Co-Pilot, Annotate, Make Dataset, Train, Negative Samples, Detect Batch Folder, and Label Inspector, and allowed `.yaml/.yml/.pgw/.prj/.tfw/.jgw/.wld` in chunked uploads. Status: Implemented and verified.
- **KB-55-02 (`Ctrl+Tab` / `Ctrl+Shift+Tab` Workspace Cycling, Subtab Shortcuts & Inspector `V` Fix, `thermoai/web/index.html`)**: Wired `cycleWorkspaceTab()` (`Ctrl+Tab`, `Ctrl+Shift+Tab`, `Alt+[/]`, `Ctrl+PgUp/PgDn`, `Alt/Ctrl+1..8`), `cycleActiveSubtab()` (`Alt+,/.`, `Alt+/`), `triggerActiveWorkspaceUpload()` (`Ctrl+U`), `Ctrl+O`, `Ctrl+Enter`, `Alt+V`/`Alt+M`, deduplicated Detect keydown branches, and fixed Inspector `R -> V` tool switching. Status: Implemented and verified.
- **EX-55-03 (Cycle 12–13 GeoJSON/CSV/JSON Export Parity, QGIS Plugin Compacted Count & PID Undo, PyYAML-Optional Label Inspector & Support Bundle Logs, `thermoai/export.py`, `thermoai/routes/detection_exports.py`, `thermoai/routes/qgis_plugin.py`, `thermoai/labelinspector.py`, `thermoai/diagnostics.py`)**: Preserved `missed_diagnosis` and `raw_image_check` across all exports, enforced GeoJSON `measurement_state` enum, fixed compacted `detection_count` and PID undo alias in `qgis_plugin.py`, added PyYAML-optional `data.yaml` reader, and included redacted missed/worker logs in support bundles. Status: Implemented and verified.

### 2026-12-19 — v2.9.56 Cycle 14–15 OGC KML 2.2 Export, Hosted VLM Attachment/Retention Parity & RBAC/UI Hardening
- **EX-56-01 (OGC KML 2.2 Export Across Core, REST API, External GIS Plugin & Detect UI, `thermoai/export.py`, `thermoai/routes/detection_exports.py`, `thermoai/routes/qgis_plugin.py`, `thermoai/web/index.html`)**: Implemented `build_inference_kml()` + `ExportService.export_kml()`, unified `_prepare_reviewed_georeferenced_export()` across `export-geojson` and `export-kml`, added `/api/v1/plugin/jobs/{job_id}/kml`, and added the Detect & Review `KML` toolbar action. Status: Implemented and verified.
- **VL-56-02 (Standalone `/api/v1/vlm/attachments` & Co-Pilot-Disabled Hosted Sidebar/Hotkey Isolation, `thermoai/routes/copilot_support.py`, `thermoai/api.py`, `thermoai/ui.py`, `thermoai/web/index.html`)**: Decoupled VLM image attachment uploads/deletes from `/api/v1/train/ai/*` so hosted deployments with `ai_copilot_enabled=False` support large/GeoTIFF VLM uploads without HTTP 404, aligned `sidebarMode = 'vlm'` with initial DOM, cleared `aiAttachments` after `sendSideAIChat()`, and guarded `Alt/Ctrl+1..8` against `TABS.length`. Status: Implemented and verified.
- **RT-56-03 (Hosted `SOLARPV_DATA_ROOT` Upload Retention, Reviewer RBAC & All-Tab Path Persistence, `thermoai/retention.py`, `thermoai/auth.py`, `thermoai/web/index.html`)**: Swept `hosted_data_root/uploads/{complete,plugin}` in `cleanup_managed_artifacts()`, allowed `reviewer` RBAC on `/check-issue-in-raw-images` and `/export-kml`, and bound restart persistence across all 23 workspace path inputs. Status: Implemented and verified.

### 2026-12-19 — v2.9.57 GeoJSON Auto-Grading (1x TP / 2x Missed / 2x FP BCE), Module-in-String Suppression, 4–6 Frame Thermal/Glare Consensus & 3-Panel VLM Strip
- **OB-57-01 (Hierarchical Sub-Defect Containment Suppression Inside Spanning Strings, `thermoai/obb.py`, `thermoai/geo_nms.py`, `thermoai/missed_geojson_import.py`)**: Suppressed/ignored `Module Hot`, `Hotspot`, `Bypass Diode`, and `Cell Failure` boxes `>=65%` contained inside `String Hot` (`5`), `String Short Circuit` (`6`), or `Combiner Box Offline` (`33`) across NMS, Geo-NMS, and GeoJSON diffing. Status: Implemented and verified.
- **TR-57-02 (GeoJSON Auto-Grading: `1.0x` Confirmed Positives + `2.0x` Hard-Negative BCE Loss Penalty, `thermoai/missed_geojson_import.py`, `thermoai/batch_detect_compare.py`, `thermoai/annotation.py`, `thermoai/negative_samples.py`, `thermoai/training.py`, `thermoai/folder_supervision.py`, `thermoai/web/index.html`)**: Exported matched YOLO true positives at `1.0x` weight (`confirmed_positives/`), kept missed defects at `2.0x`, auto-cropped unmatched false positives into `hard_negatives/` (`hard_negative_2x`), and applied a `2.0x` negative-target BCE multiplier in `_MaskAwareBCE`. Status: Implemented and verified.
- **HY-57-03 (4–6 Frame Thermal Hotspot Proposals, Glare Filter, 3-Panel VLM Strip, Live ΔT Filter & Phase 2 RGB+VLM Plan, `thermoai/hybrid_pipeline.py`, `thermoai/vlm_service.py`, `thermoai/routes/projects.py`, `thermoai/web/index.html`, `docs/RGB_VLM_VISUAL_RECLASSIFICATION_PLAN.md`)**: Added `detect_thermal_hotspot_proposals()`, 4+ view 1-frame sun-glare suppression, `[ORTHO | RAW #1 | RAW #2]` VLM composite crops, live `Min ΔT°` filter/sort, 1-click Projects `Open on Canvas`, and the Phase 2 RGB+VLM visual reclassification architecture outline. Status: Implemented and verified.

### 2026-12-19 — v2.9.57.1 Live Pass-2 Hotspot Proposal Wiring, VLM Triage Fix, 3-Panel VLM Triage/SFT Parity & 1-Click Harvest-to-Train UX
- **IN-57.1-01 (Live `inference.py` Thermal Hotspot Proposal Wiring Across Option 1/2/3, `thermoai/inference.py`)**: Connected `detect_thermal_hotspot_proposals()` into tiled orthomosaic inference, Option-2 raw-frame Pass-2 triangulation, and standalone raw inference under `hybrid_missed_defect_pipeline=True` while keeping raw panel-grid detection on hold per operator direction. Status: Implemented and verified.
- **VL-57.1-02 (VLM `triage_queue` Call Fix + 3-Panel Multi-View Strip Parity in Queue Triage & VLM LoRA SFT Export, `thermoai/vlm_service.py`, `thermoai/vlm_review.py`, `thermoai/hybrid_pipeline.py`)**: Fixed `provider`/`pattern_memory` kwargs in `handle_standalone_vlm_chat(..., mode='triage_queue')` and routed `analyze_detection_patterns()` and `export_vlm_sft_and_rag_package()` crops through `build_multiview_vlm_composite_jpeg()` when `raw_image_markers` exist. Status: Implemented and verified.
- **UI-57.1-03 (Batch Folder Harvest Totals, 1-Click `Send Harvested Feedback to Train` & Queue `Open on Canvas`, `thermoai/web/index.html`)**: Surfaced `TP 1.0x`, `Missed 2.0x`, `FP Hard Neg 2.0x`, and `In-String Ignored` counts in Batch Folder, wired `sendHarvestedFeedbackToTrain()`, and added `Open on Canvas` buttons in `#gpuQueueJobs`. Status: Implemented and verified.

### 2026-12-19 — v2.9.57.2 Cycle 18 Hard-Negative Crop Parity, Qwen2.5-VL LoRA/Ollama Packaging & Single-Site Harvest Handoff
- **HN-57.2-01 (Georeferenced PNG/JPEG & Rasterio-Optional GeoTIFF Hard-Negative Crop Mining, `thermoai/negative_samples.py`)**: Permitted `georeferenced` source-pixel coordinates on non-TIFF orthomosaics and added `tifffile` crop fallback on `.tif/.tiff/.btf` so `penalize_unmatched_false_positives=True` exports `2.0x` hard-negative PNGs cleanly across all supported raster/image formats. Status: Implemented and verified.
- **VL-57.2-02 (Qwen2.5-VL `--template qwen2_5_vl`, PID SFT Display Alias & `Modelfile.ollama`, `thermoai/hybrid_pipeline.py`)**: Updated `train_vlm_lora.py` to `--template qwen2_5_vl`, applied `inference_display_name()` (`Suspected Crack Module`) to SFT targets, and emitted `Modelfile.ollama` inside VLM SFT+RAG packages. Status: Implemented and verified.
- **BD-57.2-03 (Programmatic Batch Hybrid Pass-2 Parameters & Single-Site GeoJSON Harvest Readout, `thermoai/batch_detect_compare.py`, `thermoai/web/index.html`)**: Forwarded `hybrid_missed_defect_pipeline`/`pass2_conf_floor`/`pass2_min_delta_t_c` in `run_batch_folder_detect_and_compare()` and surfaced harvest counters + `Send Harvested Feedback to Train` on single-site GeoJSON Import. Status: Implemented and verified.

### 2026-12-19 — v2.9.57.3 Cycle 19 Training Worker Confirmed-Positive Fix, Rejected-Sample Purge & VLM RAG Backup Parity
- **TR-57.3-01 (Training Worker `reviewed_confirmed_positives` Inclusion & `group_negative_weights` Manifest Validation, `thermoai/training_job_runner.py`, `thermoai/training.py`, `thermoai/supervision.py`)**: Loaded `reviewed_confirmed_positives/<project_id>` alongside `reviewed_missed_issues/<project_id>` inside `TrainingJobRunner`, exposed `confirmed_positive_feedback_images` in dataset summaries, and validated `group_negative_weights` bounds in `validate_manifest_payload()`. Status: Implemented and verified.
- **AN-57.3-02 (Stale Confirmed-Positive Training Sample Purge on Reject/Exclude/Clear/Replace, `thermoai/annotation.py`, `thermoai/routes/detection_actions.py`, `thermoai/routes/qgis_plugin.py`, `thermoai/missed_geojson_import.py`, `thermoai/vlm_service.py`)**: Extended `delete_reviewed_missed_issue()` to `(?:man|tp)-*`, added `remove_confirmed_positive_feedback_for_detection()`, and purged `tp-geo-*` positive samples whenever a detection is rejected, excluded, deleted, cleared, or replaced. Status: Implemented and verified.
- **BK-57.3-03 (Per-Project VLM Site SOP & Learned RAG Rules Backup/Restore Parity, `thermoai/backup.py`)**: Archived and restored `vlm_rag/*_rules.json` with SHA-256 verification, rollback copies, and symlink refusal when present. Status: Implemented and verified.

### 2026-12-19 — v2.9.57.4 Cycle 20–21 Direct REST & Co-Pilot Purge/Alias Parity, MCP/Co-Pilot Hybrid & Feedback Forwarding & Train Scan Chips
- **AN-57.4-01 (Direct Single-Detection REST & Co-Pilot Confirmed-Positive Purge + PID Undo/Batch Alias Parity, `thermoai/routes/detection_actions.py`, `thermoai/api.py`)**: Added `tp-geo-*` positive-feedback purge to `/api/v1/detections/{id}/{review,exclude}` and Co-Pilot `{remove_detection,review_detection,batch_review_detections}`, and applied `inference_display_name()` (`Suspected Crack Module`) to `/api/v1/detections/{id}/undo` and `batch_reclassify_detections`. Status: Implemented and verified.
- **CP-57.4-02 (AI Co-Pilot & MCP Reviewed-Feedback, Technology-Filter & Hybrid Pass-2 Parity, `thermoai/ai_copilot.py`, `thermoai/api.py`, `thermoai/mcp_server.py`, `thermoai/web/index.html`)**: Wired `include_reviewed_missed_issues`, `technology_filter`, and `hybrid_missed_defect_pipeline` across UI context snapshot, Co-Pilot tool schemas/inheritance, `execute_copilot_action`, and MCP `solarpv_start_training` / `solarpv_start_inference`. Status: Implemented and verified.
- **UI-57.4-03 (Train Dataset Scan 1.0x-TP / 2.0x-Missed / 2.0x-Hard-Negative BCE Readiness Badges, `thermoai/web/index.html`)**: Displayed `confirmed_positive_feedback_images`, `reviewed_missed_issues_images`, and `hard_negative_2x_samples_staged` chips in `prepareTrainingDataset()`. Status: Implemented and verified.

### 2026-12-19 — v2.9.57.5 Site-Adaptive Calibrated-Celsius Hotspot Proposals & DJI GSD Fix, In-App VLM Fine-Tuning/Ollama Studio UI & `qwen2_vl` Fix
- **HY-57.5-01 (Site-Adaptive Calibrated-Celsius Hotspot Proposals & DJI Microbolometer GSD Fallback, `thermoai/hybrid_pipeline.py`, `thermoai/inference.py`)**: Added calibrated `celsius_map` + local MAD/Gaussian peer-ring hotspot proposal detection (immune to 8-bit AGC tone compression) and physical focal-length/microbolometer GSD estimation for DJI thermal R-JPEGs (`MAVIC2-ENTERPRISE-ADVANCED`, `M3T`, `M30T`, `H20T`). Status: Implemented and verified against real DJI R-JPEGs.
- **VL-57.5-02 (Complete In-App VLM Fine-Tuning & Ollama Domain-Model Studio UI + LLaMA-Factory `qwen2_vl` Fix, `thermoai/vlm_trainer.py`, `thermoai/routes/vlm_training.py`, `thermoai/schemas.py`, `thermoai/api.py`, `thermoai/folder_map.py`, `thermoai/web/index.html`)**: Added `#vlmTrainView` in Train with all LoRA/QLoRA/Ollama controls, `/api/v1/train/vlm/{status,prepare,start,build-ollama,cancel}` operator-guarded endpoints, GPU collision guard, and canonical `qwen2_vl` template normalization. Status: Implemented and verified.
- **PL-57.5-03 (Multi-Site Task 3 Raw-Frame Panel-Grid Blueprint, `docs/TASK3_RAW_PANEL_GRID_PLAN.md`)**: Recorded the site-adaptive, confidence-gated 5-stage raw-frame panel-grid architecture plan with zero hardcoded site parameters. Status: Documented (implementation held on user direction).

### 2026-12-19 — v2.9.58 Final A–Z Audit: Auto-Batch GeoJSON-Only Review, Human-Only 2x Hard Negatives, In-UI Feedback Manager, VLM/Co-Pilot Separation, Grayscale Inference & Live GeoJSON Export/Email
- **BA-58-01 (Auto-Batch GeoJSON-Only Review Tagged Detected vs Missed + Human-Review-Only 2x Hard-Negative Sync, `thermoai/missed_geojson_import.py`, `thermoai/negative_samples.py`, `thermoai/routes/detection_actions.py`, `thermoai/web/index.html`)**: Added `review_geojson_only=True` for Batch Folder so only imported GeoJSON issues appear in Review with `Detected ✓` vs `Missed !` badges/filters, disabled automatic unmatched-FP penalties by default, and harvested `2.0x` hard negatives strictly from human-rejected/excluded detections (with Undo cleanup). Status: Implemented and verified.
- **FB-58-02 (In-UI Reviewed Feedback & Hard-Negative Manager, `thermoai/feedback_manager.py`, `thermoai/routes/feedback.py`, `thermoai/web/index.html`)**: Added `/api/v1/train/feedback*` and `#feedbackView` in Train for thumbnail inspection, per-item removal, and 1-click clearing of Missed, Confirmed TP, and Hard-Negative pools. Status: Implemented and verified.
- **AU-58-03 (Strict VLM/Co-Pilot Zero-Fallback Separation, Option 1/2/3 Grayscale Mode, Live Save-All GeoJSON Email/Export & Helium UI Polish, `thermoai/ai_provider.py`, `thermoai/api.py`, `thermoai/email_delivery.py`, `thermoai/inference.py`, `thermoai/routes/system_integrations.py`, `thermoai/web/index.html`)**: Eliminated `target='vlm'` Co-Pilot fallback, added `POST /api/v1/vlm/test`, added `force_grayscale` across Option 1/2/3, hydrated emailed GeoJSON from live SQLite `Save all` state, and added sticky headers + 1-click toolbar `GeoJSON` export. Status: Implemented and verified.

### 2026-12-19 — v2.9.58.1 Startup `create_app()` Hotfix & Whole-Repository `symtable` Scope Guard
- **ST-58.1-01 (`create_app()` Startup NameError Hotfix, `thermoai/api.py`)**: Fixed `settings_store=settings` and `hosted_mode=(deploy_mode == 'hosted')` in `VLMTrainingManager` initialization during `create_app()`. Status: Implemented and verified via live `create_app()` execution.
- **ST-58.1-02 (Whole-Repository `symtable` Undefined-Symbol Audit & Fixes, `thermoai/inference.py`, `thermoai/routes/detection_actions.py`, `thermoai/routes/system_integrations.py`, `tests/test_v2_9_58_1_startup_and_symtable_scope_guard.py`)**: Fixed undefined `mode`/`unmapped`/`item` references in Option-2 raw fallback, added `json` import to `detection_actions.py`, added `is_link_or_reparse_point` & `subprocess` imports to `system_integrations.py`, and enforced zero undefined symbols across 100% of `.py` files via `symtable`. Status: Implemented and verified.

### 2026-12-19 — v2.9.59 Helium Enterprise Engineering UI/UX Enhancement & Cycle 25–26 Audit Closure
- **UI-59-01 (Helium Enterprise Engineering Design System, Progressive-Disclosure Toolbars, Drag-Resizable Docks, Settings Search & Table Density, `thermoai/web/index.html`)**: Applied neutral Slate/Graphite & architectural light themes, `Run History` & `Exports` progressive-disclosure toolbar menus, drag-resizable splitters across `#lay-det`/`#lay-annot`/`#lay-insp`/`#vlmReviewPanel`, instant `#settingsSearchInput` + category jump pills, `#btnDetTableDensity`, `#i-send` SVG symbol, `loadProtectedImage()` feedback thumbnails, and 6-subtab Train keyboard cycling with 100% component preservation. Status: Implemented and verified.
- **DI-59-02 (`man-det-*` 1.0x Confirmed-Positive Pool Isolation on Save-All & Human-Rejected 2.0x Hard-Negative Sync, `thermoai/annotation.py`, `thermoai/routes/detection_actions.py`, `thermoai/negative_samples.py`)**: Prevented `save_reviewed_missed_issue()` from duplicating `man-det-*` (`1.0x` TP) into `reviewed_missed_issues` (`2.0x`), purged `man-det-*` from `reviewed_confirmed_positives` on Delete/Reject/Exclude/Clear-All, and enabled `2.0x` hard-negative mining when a reviewer rejects/excludes `man-det-*`. Status: Implemented and verified.
- **SEC-59-03 (Feedback Manager CWE-22 Path-Jail Hardening, `replay_*`/`mix_*` Cache Retention & 40-Entry Storage Folder Map, `thermoai/feedback_manager.py`, `thermoai/routes/feedback.py`, `thermoai/retention.py`, `thermoai/folder_map.py`, `.env.example`)**: Enforced `_validate_project_id`, `reject_linked_path_components`, and `resolve_within_root` across feedback endpoints, added `?bucket=` + round-robin interleaving, fixed `cleanup_managed_artifacts()` prefix filter to sweep aged `replay_*`/`mix_*` caches, and added `reviewed_confirmed_positives`, `hard_negatives_2x`, and `vlm_lora_models` to `folder_map.py`. Status: Implemented and verified.

## Cycle 31–32 — v2.9.64–v2.9.65 Master One-Time Training Pipeline Audit, v2.9.63.1 Merge, Fail-Closed Preflight Gate, Inference-Only Lock & CodeQL Hardening
- **TRN-65-01 (`thermoai/folder_supervision.py`, `thermoai/supervision.py`, `thermoai/training.py`, `thermoai/training_job_runner.py`, `thermoai/training_preflight.py`)**: Fixed epoch-boundary trailing-microbatch `_step_active_classes` reset, cross-device row/EMA snapshots, `try/finally` step cleanup, pre-loss live tensor checks, strict-absence group-ID & replay preservation (`known_absent_classes` + `remapped_absent_classes`), SHA-256 train/val duplicate leakage blocker, `other` technology 328-combination parity, and fail-closed `POST /api/v1/train/preflight` + `preflight_receipt.json`. Status: Implemented and verified.
- **SEC-65-02 (`thermoai/api.py`, `thermoai/inference_paths.py`, `thermoai/negative_samples.py`, `thermoai/batch_detect_compare.py`, `thermoai/inference_job_runner.py`, `thermoai/inference_worker.py`, `thermoai/labelinspector.py`, `docker-compose.inference-only.yml`)**: Merged all valid `v2.9.63.1` runtime/UI/CI fixes (rejecting invalid `@v7` GitHub Action tags), enforced `SOLARPV_INFERENCE_ONLY=1`, and hardened CodeQL `#138/#140/#141/#143` path sinks. Status: Implemented and verified.

## Cycle 33 — v2.9.66 Universal Binary `.zip` Run Emission & Frontend Lifecycle/Bowtie/CSV/Paste Audit Fixes
- **EXP-66-01 (`thermoai/export.py`, `thermoai/inference_job_runner.py`, `thermoai/batch_detect_compare.py`, `thermoai/routes/detection_exports.py`, `thermoai/training_preflight.py`, `thermoai/training_job_runner.py`, `thermoai/routes/training_metrics.py`)**: Enabled binary `.zip` package emission, refresh, and on-demand download across Orthomosaic-Only, Batch Folder, Raw/Combined, and Training runs (`/api/v1/train/export-zip`). Status: Implemented and verified.
- **UI-66-02 (`thermoai/web/index.html`, `thermoai/routes/detection_metadata.py`)**: Fixed undefined `subscribeJobLifecycle()` in Make Dataset, added self-intersecting polygon rejection in `parseYoloObb()`, added diagnostic columns to Review CSV export, rendered `defectGuidance` in Review Inspector, and added `Ctrl+Tab` tab cycling + `Ctrl+V` VLM image paste. Status: Implemented and verified.

## Cycle 34 — v2.9.67 Hosted Grayscale Path-Jail, Single-Site Make-Data-to-Train Supervision Fix, Active-Job Retention Guard, Training Worker Heartbeat & Dataset/ONNX Binary `.zip` Packages
- **SEC-67-01 (`thermoai/routes/dataset_build.py`)**: Enforced `service.allowed_root` (`reject_linked_path_components` + `resolve_within_root`) on `/api/v1/dataset/grayscale-mirror` and `/api/v1/dataset/export-zip`. Status: Implemented and verified.
- **TRN-67-02 (`thermoai/api.py`, `thermoai/training_job_runner.py`)**: Routed single-site `train_from_make_data_job` and standalone unmasked `data.yaml` requests through `prepare_virtual_dataset()` so `supervision_manifest.json` and disjoint train/val splits are guaranteed. Status: Implemented and verified.
- **RET-67-03 (`thermoai/retention.py`)**: Protected active `seq_<job_id>`, `replay_<job_id>`, and `mix_<job_id>` directories during active runs and swept aged orphaned `seq_*` directories. Status: Implemented and verified.
- **WRK-67-04 (`run_training_worker.py`)**: Added atomic `training_worker_heartbeat.json` liveness writes and health-probe reporting. Status: Implemented and verified.
- **EXP-67-05 (`thermoai/routes/onnx_export.py`, `thermoai/dataset_package.py`, `thermoai/dataset_jobs.py`, `thermoai/web/index.html`)**: Fixed ONNX registry `release.variant` recording and added binary `.zip` emission & download endpoints for Dataset and ONNX Export runs. Status: Implemented and verified.

## Cycle 35 — v2.9.67.2 24GB GPU Two-Stage YOLO26m + Qwen3-VL-8B/32B Integration, Make Data `'auto'` Fix, Testing-Folder Default Validation, Poly Hotspot Mask Fidelity, QGIS `'S'` Select-All & Universal Log/VLM Downloads
- **VLM-67.2-01 (`thermoai/vlm_review.py`, `thermoai/vlm_service.py`, `thermoai/vlm_trainer.py`, `thermoai/hybrid_pipeline.py`, `thermoai/ai_provider.py`, `Install_VLM_LoRA_Components.bat`)**: Integrated `Qwen3-VL-8B-Instruct` & `Qwen3-VL-32B-Instruct`, direct `bbox_2d` `[0-1000]` OBB refinement, dynamic resolution (32px stride, non-squashed 3-panel strips), LLaMA-Factory `qwen3_vl` + Unsloth `FastVisionModel` LoRA scripts, `<think>` stripping, 8B vs 32B A/B benchmark (`/api/v1/vlm/compare`), and `VLMReviewLedger` `consume`/`get_pattern_with_examples` fixes. Status: Implemented and verified.
- **TRN-67.2-02 (`thermoai/schemas.py`, `thermoai/dataset_builder.py`, `thermoai/annotation.py`, `thermoai/settings.py`, `thermoai/routes/training_metrics.py`, `thermoai/routes/vlm_training.py`, `thermoai/web/index.html`)**: Fixed Make Data `'auto'` HTTP 422 bug, defaulted Train validation split to `testing_dataset`, added IR/RGB GPU Fresh & Fine-Tune presets, propagated Poly Hotspot-only `known_absent_classes`/`remapped_absent_classes` into Batch/Review harvested `data.yaml`, added Epoch-1 live batch UI sync, QGIS `'S'` Select-All in Review, and universal log/VLM artifact downloads. Status: Implemented and verified.


## Cycle 38 (Increments 1–2) — v2.9.67.13–v2.9.67.14 Review/Save-All Integrity, RGB Cleanup, 24GB GPU Batching, Master GeoJSON Collar Guard & Parallel Scan
- **REV-67.13-01 (`thermoai/web/index.html`, `thermoai/routes/detection_actions.py`, `thermoai/annotation.py`, `thermoai/api.py`)**: Tracked review deletions across `Save all`/`Undo`, synced confirmed model edits to `reviewed_confirmed_positives`, removed RGB training presets & duplicate React keys, restored `Select All [S]` bulk toolbar actions, removed orthomosaic `Site Map` pin markers, and added full inference/missed job-log downloads. Status: Implemented and verified (source + AST/symtable).
- **INF-67.14-01 (`thermoai/yolo26_obb.py`, `thermoai/inference.py`, `thermoai/settings.py`, `thermoai/inference_job_runner.py`, `thermoai/batch_detect_compare.py`)**: Added `torch.inference_mode()`, multi-GPU FP16 check, auto `batch=24` on `>=20 GiB` CUDA GPUs (cap `64`), `1 GiB` tile prefetch queue budget, and batched/ONNX support in `batch_detect_compare`. Status: Implemented and verified (source + AST/symtable; physical 24 GB GPU benchmark pending).
- **GEO-67.14-02 (`thermoai/batch_detect_compare.py`, `thermoai/missed_geojson_import.py`)**: Fixed projected-CRS handling and path-hash deduplication in `_filter_geojson_to_raster_bounds()` and added exterior border-collar flood masking (`0`/`255` padding) so rotated solar block orthomosaics ignore adjacent block vectors. Status: Implemented and verified.
- **TRN-67.14-03 (`thermoai/dataset_jobs.py`, `thermoai/routes/dataset_build.py`, `thermoai/dataset_builder.py`, `thermoai/training.py`)**: Gated parallel Make Data strictly to inference (blocking with `409` during active training) and parallelized `discover_dataset_yamls()` (pruning leaf `images`/`labels` dirs), `technology_filter` YAML reads, and `>=256`-image OBB label scans. Status: Implemented and verified.
- **INF-67.15-01 (`thermoai/routes/detection_actions.py`, `thermoai/inference_job_runner.py`, `thermoai/api.py`, `thermoai/web/index.html`)**: Worker-dispatched SQLite persistent Batch Folder queue + non-unmounting workspace tab persistence. Status: Implementation pending (Increment 3).
- **UI-67.16-01 (`thermoai/web/index.html`, `thermoai/annotation.py`, `thermoai/routes/detection_actions.py`, `tests/*`)**: Native XYZ tile streaming + bilinear overview rendering, `open_manual_workspace` asset-link fix, full version synchronization, and test fixture alignment. Status: Implementation pending (Increment 4).

## Cycle 38 — v2.9.67.13 to v2.9.67.16 Four-Increment Production Closure
- **INC-1 (`v2.9.67.13`)**: Save-All deletion retirement + `1.0x` confirmed positive sync, RGB preset removal, `Select All [S]` toolbar, orthomosaic marker cleanup, and full worker/missed log downloads. Status: Source-verified.
- **INC-2 (`v2.9.67.14`)**: 24 GB GPU batch saturation (`batch=24` auto on >=20 GiB CUDA, `64` cap, `1 GiB` prefetch, `torch.inference_mode()`), Master GeoJSON rotated-collar flood masking, inference-only Make-Data concurrency, and parallel pruned dataset YAML/label scanning. Status: Source-verified.
- **INC-3 (`v2.9.67.15`)**: Persistent SQLite worker-drained Batch Folder queue (`thermoai.inference_worker`, post-inference GeoJSON auto-grading in `InferenceJobRunner`, `after_current`/`immediate` cancel) and non-unmounting workspace tab + F5 refresh persistence. Status: Source-verified.
- **INC-4 (`v2.9.67.16`)**: Live viewport-culled XYZ tile pyramid streaming (`/api/v1/runs/{run_id}/tiles/...`) up to `24x` zoom on Map Review & `NativeTileModal`, bilinear GeoTIFF overviews + untagged collar sentinel exclusion + `?enhance=1` thermal contrast stretch, `open_manual_workspace` `run_assets` linking, and full version/test fixture alignment. Status: Source-verified; live ASGI/CUDA 24 GB workstation runtime verification pending.
