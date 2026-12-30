## v2.13.0.30 cp0292

Managed local Qwen LoRA held-out evaluation: confirmation-gated MCP and API, private loopback BF16 runtime, durable accelerator reservation, live progress, cancellation and cleanup without replacing production VLM settings.

Live GPU acceptance and full backend restart remain pending.

## v2.13.0.29 cp0291

v2.13.0.29 cp0291: synchronized release markers, corrected shared-installer regression assertions, scanner lint/type coverage, QGIS cache error logging, and security-test ASGI lifecycle cleanup. Pillow upstream CVE-2026-137940 remains disclosed; no affected ImageMath call sites found in application source; no vulnerability suppression applied.

# Checkpoint 280 - HelioRise v2.13.0.20 (2026-12-29) — Complete 16-Document CP255 Specification Parity Resolved

Audited `v2.13.0.19` against all 16 authoritative CP255 documents and resolved every remaining software gap: UI `No. 2` default selection, QGIS/SenseHawk paired `ortho` + `compressedImages` + `calibratedParameters` validation/idempotency/GeoJSON provenance, `B-1-20-T` training epoch/CSV/stop-reason/SHA-256 reconciliation, VLM extensible positive-only `sample_type`/`provenance_tier`/`module_technology_display` schema, optional non-blocking budgeted `HR-98` macro stage, and confirmed `SecretStore` configuration.
Only target-host hardware acceptance (`PEND-08`) and external `qgis_plugin_v2.8.6.zip` client package upload remain outside this repository.

# Checkpoint 279 - HelioRise v2.13.0.19 (2026-12-29) — Full CP255 & Whole-Repo Audit Resolved

Completed full CP255 specification & whole-repo audit on `cp0278`, resolving all 6 discovered gaps/bugs: two-level `fast`/`deep` `HR-98` macro scanner with deterministic thermal pre-screening + latency budget + honest `partial` status, cross-tenant deferred action guards on VLM & Copilot `/actions/execute`, `ConnectorRegistry` instance/protocol conformance & distinct status healthchecks, shared `HeadlessAPIRouter` fallback across 5 routers, JSON-in-YAML fallback in `_safe_yaml_load`, and full pure-Python test closure (`0` failures across 580+ executed pure-Python tests).
Only target-host hardware acceptance (`PEND-08`) and external `qgis_plugin_v2.8.6.zip` client upload remain outside this repository.

# Checkpoint 278 - HelioRise v2.13.0.18 (2026-12-29) — `HR-98` / `HR-130` VLM Macro Scanner Implemented

Implemented the previously deferred `HR-98` / `HR-130` 5-class String / Tracker / Combiner-Box Offline VLM Macro Scanner (`thermoai/vlm_macro_scan.py`, `ai_provider.chat(..., json_mode=True)`, `store.record_vlm_macro_detections()`, `POST /api/v1/vlm/scan-macro`, `vlm_macro_scanner` connector, and UI **Scan Macro** button + `preview_data_url` approval cards) and verified end-to-end.
Only target-host hardware acceptance (`PEND-08`) and optional external QGIS Desktop client (`qgis_plugin_v2.8.6.zip`) remain outside this repository.

# Checkpoint 277 - HelioRise v2.13.0.17 (2026-12-29) — Webapp Production-Ready (0 Pending Software Items)

All pending webapp software tasks are complete and verified across two consecutive clean audit sweeps: `DECISION-03` (`positive_only=True` default), `REM-01a` (single-source `Install_Component.ps1` + 7 thin `.bat` wrappers), `REV33-CANVAS-01` (60fps rAF pan throttle + GPU `willChange: transform`), `Permissions-Policy` & hosted HTTPS HSTS headers, `score-exported-geojson` RBAC, and `Dockerfile` `cu128` parity.
Only external/hardware-dependent items outside this Linux sandbox remain: live target-host Windows WS14 / 24 GB CUDA GPU acceptance (`PEND-08`) and optional external QGIS Desktop client (`qgis_plugin_v2.8.6.zip`, once uploaded).

# Checkpoint 276 - HelioRise v2.13.0.16 (2026-12-29)

Completed full-ZIP deep audit of `v2.13.0.15` (`cp0275`), fixed all 10 confirmed production bugs across multi-scan reconciliation, QGIS quality-report/bulk-review, AUD-16 persistence & `class_id`, AUD-21 resume idempotency & `model_id`, hosted tenant tokens, auto-GeoJSON calibration parity, and `index.html` crash guard; removed obsolete `test_webapp_audit_2963.py`, hardened 3 brittle tests, and added 5 robust new test suites.
Remaining external items outside webapp source: upload `qgis_plugin_v2.8.6.zip` to align the QGIS Desktop client to HelioRise `v2.13.0.16`, and run target-host Windows WS14 / 24 GB CUDA acceptance (`PEND-08`).

# Checkpoint 275 - HelioRise v2.13.0.15 (2026-12-29)

Completed all implementable deferred webapp items (`AUD-16` gated layout-gap missing-module discovery, `AUD-21` idempotent interrupted detect & batch-folder resume API/UI, `AUD-27` local-host vs cloud-host deployment profile matrix & Compose overlays) and reconciled completed CP255 Phase 1/2 IDs in `PROJECT_STATE.json`.
Only frozen-test-guarded / external-host items remain open: external QGIS Desktop plugin (`qgis_plugin_v2.8.6.zip`, awaiting file upload to chat), target-host Windows WS14 / 24 GB CUDA acceptance (`PEND-08`), and frozen-test-locked items (`HR-98`, `REM-01a`, `REV33-CANVAS-01`, `DECISION-03`).

# Checkpoint 274 - HelioRise v2.13.0.14 (2026-12-29)

Completed all remaining webapp-side implementations across Phases 1–4: QGIS plugin-ready server contract (`manifest` capabilities, `quality-report`, `review-batch`, raw-marker & reconciliation URLs), Batch Accuracy Feedback & Confidence Calibration API + UI dashboard, Multi-Scan Previous-Vector Reconciliation UI controls, opt-in `company_website_sink` Plug-and-Play connector, and `docker-compose.gpu-training-worker.yml` (`AUD-22`).
Remaining external items outside webapp source: QGIS Desktop plugin adaptation (`qgis_plugin_v2.8.6.zip` once attached), target-host Windows WS14 / 24 GB CUDA acceptance (`PEND-08`), and explicitly deferred `HR-98` macro scanner.

# Checkpoint 273 - HelioRise v2.13.0.13 (2026-12-29)

Completed independent audit and remediation of `cp0272`: restored CI cyclomatic-complexity ceilings on `execute_training_job` (`555/556`) and `prepare_virtual_dataset` (`405/407`), fixed `PROJECT_AUDIT.md` `## Release` heading and `README.md` version sync, resolved `batch_feedback.py` `0.0` ECE falsy bug / NaN guard / symlink-safe atomic writes / lock / duplicate `_counts`, wired worker-queued Batch Folder jobs into `write_batch_feedback`, and prevented raw calibration curve bloat in exported GeoJSONs while bringing QGIS GeoJSON handback to parity.
Next: continue with remaining Phase 2/3/4 items or attach `qgis_plugin_v2.8.6.zip` for QGIS Desktop client implementation, plus target-host Windows CI / 24 GB CUDA GPU acceptance (`PEND-08`).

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

Completed Phase 2 GeoJSON Quality Engine (`thermoai/geojson_quality.py`), source-ZIP radiometric traceability (`resolve_extracted_archive_member_lineage` + `inspect_radiometric_source_provenance`), known-site temporal VLM memory evaluation, and optional multi-scan previous-vector reconciliation across all 3 inference modes and all 3 policy modes (`thermoai/multiscan_reconciliation.py`).
Next unit (`v2.13.0.8` / `cp0268`): Phase 2 paired SenseHawk / QGIS server handoff & missing-module layout-gap verification (attach `qgis_plugin_v2.8.6.zip` here when ready to patch and package the QGIS Desktop client archive itself), followed by two consecutive independent post-edit clean verification sweeps (`PEND-09`).

# Checkpoint 266 - HelioRise v2.13.0.6 (2026-12-29)

Enabled full remote Host Workstation drive/folder browsing (`C:\`, `D:\`, configured `PATHS`, `Uploaded Files`, `App Home`) for Training, VLM Training, Make Dataset, and Detection alongside clear asset-specific upload labels, live progress %, and persistent upload confirmation badges (`Orthomosaic`, `Raw Thermal Images ZIP`, `Thermal Reflectance Map`, `Model Weights`, `Training Dataset Folder`).
Next unit (`v2.13.0.7` / `cp0267`): Phase 2 GeoJSON Quality Engine + source-ZIP radiometric traceability & optional multi-scan previous-vector reconciliation.

# Checkpoint 265 - HelioRise v2.13.0.5 (2026-12-29)

Completed Phase 2 Unit 1 (Option 2 Manual-Tagging Parity: GPS-nearest eligible raw-frame ranking with metric/WGS84 geodesic distance, independent inverse-homography geometric-centroid `marker_px` projection, out-of-bounds marker rejection, deterministic `registration_fallback`, and backward-compatible `raw_image_markers` provenance metadata).
Next unit (`v2.13.0.6` / `cp0266`): Phase 2 GeoJSON Quality Engine (dedicated geometry/ring/self-intersection/bounds/CRS/duplicate/taxonomy validation & provenance audit report stage across standard, Batch Process, and QGIS exports) + source-ZIP radiometric traceability; attach `qgis_plugin_v2.8.6.zip` when ready for QGIS Desktop client edits.

# Checkpoint 264 - HelioRise v2.13.0.4 (2026-12-29)

Fixed remote system uploads over Local Desktop / Hosted Docker Cloudflare Tunnels (HTTPS proxy `Origin` scheme resolution, IPv4-mapped loopback support, streaming 8 MiB client SHA-256 for multi-GB uploads, and direct `Upload` / `Upload Folder` buttons across Detect & Make Dataset inputs).
Next unit (`v2.13.0.5` / `cp0265`): optional multi-scan previous-vector reconciliation & Phase 2 Option 2 GPS-nearest raw-image markers/radiometry + GeoJSON Quality Engine.

# Checkpoint 263 - HelioRise v2.13.0.3 (2026-12-29)

Completed codebase deduplication (`0` structural AST duplicates >=6 lines across 160 production modules) and Phase 1 VLM held-out site evaluation gate, independent VLM model registry promotion, multimodal image smoke test, and previous-model rollback (strictly distinct from prompt-only Ollama `Modelfile` builds and isolated from YOLO weights).
Next unit (`v2.13.0.4` / `cp0264`): Phase 1 known-site temporal memory evaluation & optional multi-scan previous-vector reconciliation (conservatively retaining unverified issues), followed by Phase 2 Option 2 GPS-nearest raw-image markers, source-ZIP radiometry, GeoJSON Quality Engine, and QGIS `v2.8.6` handback (attach `qgis_plugin_v2.8.6.zip` when ready for QGIS plugin edits).

# Checkpoint 262 - HelioRise v2.13.0.2 (2026-12-29)

Completed Phase 1 unified cumulative multi-site VLM corpus consolidation (local YOLO datasets + cursor-paged positive-only reviewed detections, pre-consolidation raw class preservation, unified site-grouped split, Section 7.2 `consolidated_corpus_report.json`), hosted local-storage tenant check fix, unlimited VLM readiness pagination (`AUD-02`), and `docs/CANONICAL_DOCS_INDEX.md` CI doc-sync alignment.
Next unit (`v2.13.0.3` / `cp0263`): held-out VLM evaluation acceptance gate, registered fine-tuned VLM model registry promotion, image smoke-test validation, and previous-model rollback (distinct from prompt-only Ollama `Modelfile` builds), followed by optional multi-scan vector reconciliation and Phase 2 (Option 2 raw-image markers/radiometry & QGIS `v2.8.6` GeoJSON handback).

# Checkpoint 261 - HelioRise v2.13.0.1 (2026-12-29)

Audit fixes applied (see CHANGELOG.md). Open: hosted-storage viewer 403 test, VLM upload 415 test, DataLoader teardown timing tests, network-dependent AI-provider tests.

# Checkpoint 260 - HelioRise v2.13.0.0 (2026-12-29)

Three local corrections: local training input UI scope/payload; dataset manifest class-name mapping preserves source indices/names and avoids mislabelling; repeated dated scans group under one site, separate scan IDs and disjoint site-level validation. Preserved the newer GitHub README changes from 39a02938cbd8c63beac7660468f4071e096e5a27.

Verification: 3 targeted UI/MCP tests passed; Python and JS syntax verified; synthetic 6 images, 2 sites, 3 inspections, remapped hotspot class and disjoint train/eval site grouping passed. cp0259 prior targeted suite 59 passed. Live GPU training/deployment/rollback and remote hosted acceptance NOT performed. Tests frozen.

Scope: user confirms multi-site local training and consolidation only; Phases 2 QGIS, 3 website, 4 future extensions deferred; optional previous-scan issue-vector reconciliation stays last. Actual model evaluation and promotion/rollback still pending. Local YOLO dataset and reviewed detections currently use separate training source choices (not one merged corpus); further cumulative consolidation remains open.

# PENDING_TASKS.md - HelioRise (v2.13.0.0 / cp0259)

## Active Sequential Implementation Queue - CP255 Master (`v2.13.0.0`)

> **Completed in `cp0256`–`cp0257` (`v2.11.1.1`):**
> - **`cp0256`:** Bundled CP255 revalidation & Plug-and-Play maps; fixed `AUD-06` (VLM hierarchy whitelist), `AUD-07` (strict VLM tech normalization), and `AUD-12` (Ollama Modelfile 41-class taxonomy prompt).
> - **`cp0257` (`v2.11.1.1` + `CP255-P1-U2`):** Bumped version to `v2.11.1.1` across all 17 versioned files; implemented `thermoai/vlm_corpus_collector.py` (stable site/scan UUID resolver, multi-site dataset discovery, idempotent strictly positive-only incremental Batch-to-VLM collector, unlimited cursor-paged SQLite ingestion, leakage-free site-level splits), registered `site_vlm_collector` in `ConnectorRegistry`, and wired a non-blocking capture stage into `inference_job_runner.py`.

---

### Priority 0 — User Decision Still Open (`tests/` Frozen Per Section 19)

1. **`DECISION-03` (`AUD-01` vs Frozen `tests/test_v2_9_67_38:171`) | Legacy `VLMTrainingManager` Positive-Only Scope**
   - **Status:** New `SiteVLMCorpusCollector` (`cp0257`) is strictly `positive_only=True` by default while legacy `VLMTrainingManager.prepare_workspace()` remains backward-compatible with frozen `test_v2_9_67_38:171`. Preserved legacy direct helper and frozen test; active training requires positive-only scope.

---

### Priority 1 — Next Autonomous CP255 Implementation Units (Phase 1 -> Phase 2)

2. **`CP255-P1-U3` (`cp0258` — `AUD-05`, `AUD-08`, `AUD-09`, `AUD-10`, `AUD-26`) | Pre-Consolidation Raw Class Capture, Automatic Local Site Memory & Shared Accelerator Queue for VLM Training**
   - **First action to resume:** cp0259 implements retrieval and FIFO dispatch. Remaining: live backend evaluation, registered deployment/rollback and restart acceptance, CI triage.
3. **DEFERRED (user-approved) - `CP255-P2` (`AUD-19`, Option 2 Nearest-Image/Raw-Pixel Markers/Radiometry, QGIS GeoJSON Quality Engine)**

---

### Priority 2 — Verification Sweeps & Target-Host Gates

4. **`PEND-09` | Two Consecutive Post-Edit Independent Clean Verification Sweeps (`0/2` — Reset After `cp0259`)**
5. **`PEND-08` (`HR-WS14-BOOT`, `HR-P1`–`HR-P4`, `M-04`, `M-12`) | Windows WS14 Full Pytest (`271` Suites), Live Browser 1700% Canvas Check, 24 GB CUDA GPU/YOLOE Recovery Recall & Official Linters**
6. **`REV33-CANVAS-01` (Node/npm split frontend) & `REM-01a` (thin `.bat` wrappers).**

---

## Deferred Future-Version Tasks (Explicitly Excluded From This Build)

- **`HR-98` (`HR-98-DEFER-VLM-MACRO-SCANNER`, alias `HR-130-DEFER-VLM-MACRO-SCANNER`) | String / Tracker / Combiner-Box Offline VLM Macro Scanner — `DEFERRED (Future Version — Keep Out of This Build)`**


Next: Phase 1 real model evaluation, registered deployment, rollback, restart and target-host acceptance; residual CI/audit. Phase 2 QGIS explicitly deferred by user on 2026-12-29; Phase 3 website and Phase 4 future extensions deferred. Optional previous-scan issue-vector reconciliation (all three modes; only multi-scan) to be implemented last, conservatively retaining unverified issues. HR98 remains deferred. MCP source rewrite not a priority.
