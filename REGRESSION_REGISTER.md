## v2.13.0.30 cp0292

Managed local Qwen LoRA held-out evaluation: confirmation-gated MCP and API, private loopback BF16 runtime, durable accelerator reservation, live progress, cancellation and cleanup without replacing production VLM settings.

Live GPU acceptance and full backend restart remain pending.

## v2.13.0.29 cp0291

v2.13.0.29 cp0291: synchronized release markers, corrected shared-installer regression assertions, scanner lint/type coverage, QGIS cache error logging, and security-test ASGI lifecycle cleanup. Pillow upstream CVE-2026-137940 remains disclosed; no affected ImageMath call sites found in application source; no vulnerability suppression applied.

# Checkpoint 280 - HelioRise v2.13.0.20 (2026-12-29)

Closed all 5 CP255 16-doc specification parity gaps (`No. 2` UI default, SenseHawk paired handoff + strict pair check + idempotency + GeoJSON provenance, `B-1-20-T` epoch/CSV/stop-reason reconciliation, VLM extensible positive-only schema, and optional non-blocking `HR-98` macro stage) with `tests/test_cp0280_cp255_spec_parity.py`.

# Checkpoint 279 - HelioRise v2.13.0.19 (2026-12-29)

Resolved cross-tenant deferred action IDOR on `/api/v1/vlm/actions/execute` & `/api/v1/train/ai/actions/execute`, `CompanyWebsiteExportSink` class-vs-instance `lazy_load` `TypeError`, `HeadlessAPIRouter` `Cannot instantiate typing.Any` in 5 routers, `HR-98` two-level thermal pre-screening + latency budget + `partial` status, `_safe_yaml_load` JSON fallback, and `test_v2_9_67_38` `DECISION-03` SFT assertion.

# Checkpoint 278 - HelioRise v2.13.0.18 (2026-12-29)

Implemented `HR-98` / `HR-130` VLM Macro Scanner end-to-end with `tests/test_v2_9_68_7_cp0081_hr98_defer_vlm_macro_scanner.py` covering all 5 macro classes, `run_assets JOIN assets` fallback, `json_mode=True`, approval-gated `store.record_vlm_macro_detections()`, repeat-scan dedup, foreign `asset_id` rejection, GeoJSON Quality Engine export, RBAC, `ConnectorRegistry`, and UI `Scan Macro` + `preview_data_url`.

# Checkpoint 277 - HelioRise v2.13.0.17 (2026-12-29)

Closed all remaining webapp items (`DECISION-03`, `REM-01a` including `Install_Component.ps1` `try/finally` mutex release, `REV33-CANVAS-01` 60fps rAF pan + GPU layer promotion, `Permissions-Policy` + hosted HTTPS HSTS, `score-exported-geojson` RBAC, and `Dockerfile` `cu128` parity) with `tests/test_production_readiness_cp0277.py` and updated installer/VLM tests.

# Checkpoint 276 - HelioRise v2.13.0.16 (2026-12-29)

Closed all 10 bugs found by full-ZIP audit (live running-job multi-scan reconciliation, QGIS `quality_engine` lookup, QGIS bulk-review feedback sync, AUD-16 `persist_inference_result` & `class_id`, AUD-21 `store.list_jobs` kwarg & batch `model_id` resolution, hosted tenant `_SKIP_PATH_TOKENS`, auto-GeoJSON calibration parity, and `asArray` UI guard), plus added 5 new regression test suites.

# Checkpoint 275 - HelioRise v2.13.0.15 (2026-12-29)

Implemented `AUD-16` gated layout-gap missing-module discovery, `AUD-21` idempotent interrupted inference & batch-folder resume endpoints + UI button, and `AUD-27` local-host vs cloud-host deployment profiles while preserving 100% compatibility with all frozen regression guards (`HR-98`, `.bat` installer assertions, CSS parity, 7/7 CI CC ceilings, and 277/277 untouched `tests/`).

# Checkpoint 274 - HelioRise v2.13.0.14 (2026-12-29)

Completed webapp-side QGIS plugin handback APIs (`quality-report`, `review-batch`, manifest capabilities), Batch Accuracy Feedback UI/API (`GET /api/v1/detect/batch-feedback`, `POST /reset`), Multi-Scan Previous-Vector Reconciliation UI controls, SSRF/secret-redacted `company_website_sink`, and `docker-compose.gpu-training-worker.yml`. Zero AST duplicates, zero missing CSS classes, all 7 CI CC ceilings met, and `tests/` untouched (277/277 SHA-256 verified).

# Checkpoint 273 - HelioRise v2.13.0.13 (2026-12-29)

Closed `cp0272` CI regressions (`execute_training_job` CC 559>556, `prepare_virtual_dataset` CC 411>407, missing `## Release` heading in `PROJECT_AUDIT.md`, stale `README.md` v2.13.0.8), `batch_feedback.py` falsy `0.0` ECE bug, non-finite confidence leak, symlink-unsafe `_write_json`, duplicate `_counts`, missing worker-queue batch feedback persistence, and GeoJSON `metadata.confidence_calibration` bloat. `tests/` untouched (277/277 SHA-256 verified).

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

Closed GeoJSON Quality Engine gap (`AUD-19`: class-aware duplicate suppression, cross-class overlap QC flagging without merging distinct classes, signed-URL/secret redaction, honest `ready_for_human_qc` vs `verified` status), source-ZIP member radiometric lineage, and conservative multi-scan previous-vector retention across all 3 inference modes. `tests/` untouched (274/274 SHA-256 verified).

# Checkpoint 266 - HelioRise v2.13.0.6 (2026-12-29)

Closed `ReferenceError: get is not defined` on remote `[📁]` browse clicks, closed `DataParentFolder`-only remote browse lock that blocked accessing other Host PC drives/training folders over Local Tunnel, closed hosted-mode `operator` 403 on `/api/v1/workspace/browse` (while keeping `viewer` denied and `SOLARPV_DATA_ROOT` jailed), and added asset-specific upload progress & confirmation notifications. `tests/` untouched (274/274 SHA-256 verified).

# Checkpoint 265 - HelioRise v2.13.0.5 (2026-12-29)

Closed Option 2 gap where registration rows lacked normalized camera GPS/POS fields, `marker_px` used vertex mean instead of independent `H^-1` projection of the polygon geometric centroid, `preferred_image_names` could override a clearly nearer GPS-valid frame, and out-of-bounds projected anchors could appear in `nearest_raw_images`. `tests/` untouched (274/274 SHA-256 verified).

# Checkpoint 264 - HelioRise v2.13.0.4 (2026-12-29)

Closed remote tunnel/proxy `POST`/`PUT` upload `403 Cross-origin requests are not permitted` (`Cf-Visitor`/`X-Forwarded-Proto` + `::ffff:127.0.0.1` + live `docker_tunnel_hosts`), browser `file.arrayBuffer()` OOM on large remote uploads, and Browse-only fields lacking client-side `Upload`/`Upload Folder` buttons. `tests/` untouched (274/274 SHA-256 verified).

# Checkpoint 263 - HelioRise v2.13.0.3 (2026-12-29)

Eliminated duplicate dataset YAML parser, duplicate site-split logic, duplicate `_opt_float` AST bodies, duplicate `training_live_metrics` temp-file writer, duplicate worker DB path-jail boilerplate, and inline `api.py` file SHA-256 loop; prevented prompt-only Ollama wrapper from registering/promoting as fine-tuned VLM weights and prevented failed smoke tests or VLM rollbacks from mutating active VLM/YOLO settings. `tests/` untouched (274/274 SHA-256 verified).

# Checkpoint 262 - HelioRise v2.13.0.2 (2026-12-29)

Closed hosted local-storage non-default JWT 403 false denial while preserving remote/cross-tenant/foreign-project fail-closed isolation; closed split YOLO-vs-reviewed VLM corpus limitation, `vlm_trainer.py` 50-job/10k-detection readiness cap (`AUD-02`), PyYAML-optional manifest `module_type` propagation, and `docs/CANONICAL_DOCS_INDEX.md` CI version drift. `tests/` untouched (274/274 SHA-256 verified).

# Checkpoint 261 - HelioRise v2.13.0.1 (2026-12-29)

Audit fixes: muted-text CSS token, Pillow per-Python pin, redefined imports; MCP allowlist and accelerator-stub tests updated. Suite (no torch): see TEST_RESULTS.md.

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

# Regression checkpoint - HelioRise v2.12.0.0 / cp0258 (2026-12-29)

12 completed local implementation/fix units: raw YOLO provenance; positive corpus trust/correction withdrawal; per-asset corpus attribution; shared durable VLM accelerator admission; LoRA parameter fidelity; restrictive symlink diagnostics; Pillow constraint; Callable import; pending queue heading; disk preflight ordering; NoData validity; durable job-event ordering and terminal handshake. Trusted site-memory snapshot foundation also verified; actual retrieval, full GPU queue dispatch, live backend validation and Phase 2 remain open.

Latest batch: 45 passed (job event, inference worker runtime, worker control). Local site-memory revision/withdrawal and equal-timestamp SQLite event ordering independent probes passed. Prior targeted batches: 35, 47 (2 skipped), 8 and 10 tests passed (overlapping suites). Full local collection blocked by absent defusedxml; rasterio DLL warning observed. Baseline GitHub Security failed and CI reported Ubuntu 15 / Windows 23 failures; residual issues and fresh CI remain open. No GPU training initiated; tests/ unchanged.

Earlier checkpoint records follow.

# REGRESSION_REGISTER.md — HelioRise (`v2.11.1.1` / `cp0257`)

## v2.11.1.1 (cp0257) Multi-Site Positive-Only VLM Collector & Version Sync Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `CP255-P1-U2-MULTISITE-DISCOVERY-AND-POSITIVE-ONLY-VLM-COLLECTOR` | Legacy VLM SFT capped at 50 jobs/10k rows, lacked local site/scan UUIDs, mixed rejected FPs into training, and had no site-level leakage-free split or Plug-and-Play Batch collector | `1_multisite_collector_pnp_and_version_runtime_verification` (same-site repeated scans share `site_id`/differ `scan_id`, multi-site discovery, positive-only idempotent dedup, rejected exclusion, site-level split 0 overlap, Plug-and-Play ON/OFF toggle, cursor-paged SQLiteStore ingestion) | Batch-to-VLM Collection, Multi-Site Discovery, VLM SFT Corpus, Plug-and-Play Registry | Independent runtime quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest) |

## v2.11.0.0 (cp0256) CP255 Phase-1 VLM Taxonomy & Hierarchy Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `CP255-AUD-07-STRICT-VLM-TECH-CONTEXT` | `build_default_auto_vlm_verifier()` mapped every non-thin-film `module_type` (`None`, `other`, `mixed`) to `crystalline_silicon` | `1_aud06_aud07_aud12_and_pnp_runtime_verification` (`None`/`other` -> `unknown`, `mixed` -> `mixed`, `cdte` -> `thin_film`, `poly` -> `crystalline_silicon`) | Automated VLM Review, Prompt Context | Independent runtime quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest) |
| `CP255-AUD-06-VLM-HIERARCHY-WHITELIST` | Auto VLM Review accepted arbitrary cross-family reclassifications (e.g., `hotspot -> tracker_malfunction`) | `1_aud06_aud07_aud12_and_pnp_runtime_verification` (`hotspot -> diode_failure` allowed; `hotspot -> tracker_malfunction` routed to `uncertain`/`needs_review`) | Automated VLM Review, GeoJSON Class Integrity | Independent runtime quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest) |
| `CP255-AUD-12-OLLAMA-MODELFILE-TAXONOMY` | `Modelfile.ollama` told the VLM to apply coarse YOLO consolidation (`Poly -> Hotspot vs Thin-Film -> Cell Failure`) | `1_aud06_aud07_aud12_and_pnp_runtime_verification` (asserted consolidation string removed & detailed 41-class guidance present) | VLM Ollama Model Builder | Independent static/runtime check (`tests/` untouched per §19) | PASS (sandbox quicktest) |

## v2.11.0.0 (cp0255) Canvas High-Zoom Fix & YOLOE-26 6-Priority Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BUG-255-01-REVIEW-CANVAS-VIEWPORT-HD-OVERLAY` | `> 250`-box Review `<canvas>` inside CSS `scale(17)` stretched a 2048px bitmap into giant fuzzy blue clouds | `1_yoloe_6_priorities_and_canvas_fix_runtime_verification` (DOM placement outside `scale(zoom)` + `0px` inverse-projection math) | Review Map Canvas | Independent math & DOM quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest; live browser pending) |
| `YOLOE-REC-01..06` | Missing global cross-tile YOLOE dedup, stale post-YOLOE `detection_count`, clustered exemplar selection, loose candidate OBB hull validation, no Recovery Recall / FP-rate measurement | `1_yoloe_6_priorities_and_canvas_fix_runtime_verification` (spatially dispersed exemplars, `YoloeMaxPromptsPerClass=5`, hollow/needle/giant/off-edge OBB rejection, cross-tile dedup keeping conf 0.68 over 0.42, synced counters `1->2`, exact Recovery Recall `0.50` / FP `0.50`) | YOLOE-26 Pass-2 Recovery, Inference Counters, GeoJSON Compare | Independent runtime quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest; WS14 CUDA/live recall pending) |

## v2.11.0.0 (cp0254) User-Confirmed `DECISION-01` / `DECISION-02` & Minor Version Sync

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `DECISION-01-CLOSED-MCP-8MB` | `tests/test_mcp_server.py:163` tested legacy `2 MiB + 1` cap while `mcp_server.py:30` enforced `8 MiB` | `1_decision01_02_and_version_sync_verification` (`SolarPVApiClient` accepts 3 MiB JSON & rejects `8 MiB + 1` with `MCPServiceError("size limit")`) + updated `tests/test_mcp_server.py:163` | MCP Server Response Ceiling | Isolated runtime guard + WS14 pytest pending | PASS (sandbox runtime; WS14 pytest pending) |
| `DECISION-02-CLOSED-SSE-UI-TEST-AND-RAW-DOCSTRING` | `tests/test_vlm_review_ui.py` expected sync `setInterval` even under Node 20+ global `fetch`; `cp0108` test emitted `SyntaxWarning` on `\:` | `1_decision01_02_and_version_sync_verification` (`compile(..., SyntaxWarning=error)` clean + dual SSE/polling test harness verified) | Review UI Job Lifecycle & Pytest Hygiene | Strict compile & contract verification + WS14 Node 20+ pytest pending | PASS (sandbox static; WS14 Node 20+ pending) |
| `VERSION-BUMP-V2.11.0.0` | Version increment requested across package, launchers, UI bootstrap, HTTP User-Agent, and `BUILD_INFO` | `1_decision01_02_and_version_sync_verification` (17/17 files `v2.11.0.0`, `run_preflight` `version_consistency=passed`, `render_ui_html` `"appVersion": "2.11.0.0"`) | Packaging, Preflight, Launchers, UI | Preflight & clean-extraction smoke | PASS (sandbox runtime) |

## v2.10.0.0 (cp0253) Senior Diff Review Bugfix Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BUG-253-01-STANDALONE-SQLITESTORE-CRASH` | `run_standalone_detection(..., store=SQLiteStore(...))` raised `ValueError: Unsupported run mode: inference` at `standalone_runner.py:142` and failed on 0-asset persistence | `1_bug253_01_02_03_fixes_runtime_verification` (exercised with both real `SQLiteStore` [0 & 1 det] and `InMemoryPersistenceAdapter`) | Standalone CLI/Edge Inference | Independent runtime quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest) |
| `BUG-253-02-SQLITE-DEAD-THREAD-POOL-LEAK` | Short-lived threads calling `SQLiteStore.connect()` leaked open connections (64 MiB cache + 256 MiB mmap each) permanently in `_pooled_conns` | `1_bug253_01_02_03_fixes_runtime_verification` (8 short-lived worker threads -> 0 leaked dead connections) | SQLiteStore Thread Pool, Background Workers | Independent runtime quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest) |
| `BUG-253-03-AUTO-VLM-NAN-AND-BAD-CLASS-CRASH` | `NaN` confidence bypassed `min_apply_conf` (marking valid defect `rejected_fp`/`excluded=True`), and invalid `target_class_index` crashed `run_automated_vlm_review_on_assets()` | `1_bug253_01_02_03_fixes_runtime_verification` (`NaN`, `999`, `True` class index all safely routed to `uncertain`) | Automated Post-Inference VLM Review | Independent runtime quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest) |

## v2.10.0.0 (cp0252) `AUDIT-FOLLOWUP-04` Wave 4 Stage Decomposition Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REM-01C-RADIOMETRY-STAGE-EXTRACT-W4` | `measure_reflectance_map_temperatures` carried `377` LOC / CC `163` with inline polygon projection and per-detection calibrated °C measurement | `1_wave4_radiometry_and_vlm_stage_helpers_runtime_quicktests` (proportional projection + mechanical-zero guard + synthetic 65°C/35°C hotspot ΔT measurement) + `2_ci_ceilings_interprocedural_contracts_preflight_section19` | Thermal Reflectance Map Radiometry, Glare Filtering, Peer Baseline ΔT | Independent runtime & static-contract quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest) |
| `REM-01C-VLM-CHAT-STAGE-EXTRACT-W4` | `handle_standalone_vlm_chat` carried `434` LOC / CC `152` across inline queue triage and focused action staging | `1_wave4_radiometry_and_vlm_stage_helpers_runtime_quicktests` (empty queue triage, focused reclassify + save_visual_pattern action staging, unfocused RAG rule save) + `2_ci_ceilings_interprocedural_contracts_preflight_section19` | VLM Studio Chat, Queue Triage, Approval-Gated Action Staging, RAG Memory | Independent runtime & static-contract quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest) |

## v2.10.0.0 (cp0251) Post-Wave-3 Independent Clean Verification Sweep #2 (`2/2` CLOSED)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PEND-09-POST-WAVE3-CLEAN-SWEEP-2-CP0251-CLOSED` | Post-Wave-3 `missed_geojson_import.py` refactor (`cp0249`) required 2 consecutive zero-new-defect comprehensive sweeps | 8 independent probes (AST/symtable/cancel-swallows + `7/7` CI ceilings, interprocedural signatures + `154/154` Ruff + `130/154` imports, `589/589` static contracts, routes/UI/MCP/CSS/XSS/timers/RBAC, all 19 Wave-1/2/3 helpers + `cp0239`–`cp0242` guards, core subsystems runtime, `15/15` `v2.10.0.0` + Preflight + Section 19, clean-extraction ZIP smoke) | Whole Application (sandbox scope) | Independent clean sweep #2 (`tests/` untouched per §19) | PASS (`2/2` CLOSED) |

## v2.10.0.0 (cp0250) Post-Wave-3 Independent Clean Verification Sweep #1 (`1/2`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PEND-09-POST-WAVE3-CLEAN-SWEEP-1-CP0250-PASSED` | Post-Wave-3 `missed_geojson_import.py` refactor (`cp0249`) requires 2 consecutive zero-new-defect comprehensive sweeps | 8 independent probes (AST/symtable/cancel-swallows + `7/7` CI ceilings, interprocedural signatures + `154/154` Ruff + `130/154` imports, `589/589` static contracts, routes/UI/MCP/CSS/XSS/timers/RBAC, all 19 Wave-1/2/3 helpers + `cp0239`–`cp0242` guards, core subsystems runtime, `15/15` `v2.10.0.0` + Preflight + Section 19, clean-extraction ZIP smoke) | Whole Application (sandbox scope) | Independent clean sweep #1 (`tests/` untouched per §19) | PASS (`1/2`) |

## v2.10.0.0 (cp0249) `AUDIT-FOLLOWUP-04` Wave 3 Stage Decomposition Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REM-01C-MISSED-GEOJSON-STAGE-EXTRACT-W3` | `import_missed_issues_from_geojson` carried `1154` LOC / CC `439` across inline nodata masking, missed-candidate export/diagnosis, review-only retirement, and TP/FP grading | `1_wave3_missed_geojson_stage_helpers_runtime_quicktests` (all 4 stage helpers exercised at runtime) + `2_ci_ceilings_interprocedural_contracts_preflight_section19` (`7/7` CI ceilings + `589/589` static contracts PASS) | GeoJSON Missed-Issue Import, Batch Compare, Reviewed Feedback & Hard-Negative Export | Independent runtime & static-contract quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest) |

## v2.10.0.0 (cp0248) Post-Wave-2 Independent Clean Verification Sweep #2 (`2/2` CLOSED)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PEND-09-POST-WAVE2-CLEAN-SWEEP-2-CP0248-CLOSED` | Post-Wave-2 complexity refactors (`cp0245`–`cp0246`) required 2 consecutive zero-new-defect comprehensive sweeps | 8 independent probes (AST/symtable/cancel-swallows + `7/7` CI ceilings, interprocedural signatures + `154/154` Ruff + `130/154` imports, `589/589` static contracts, routes/UI/MCP/CSS/XSS/timers/RBAC, 15 Wave-1/Wave-2 helpers + `cp0239`–`cp0242` guards + `defect_reference`, Waves 1–3 runtime, `15/15` `v2.10.0.0` + Preflight + Section 19, clean-extraction ZIP smoke) | Whole Application (sandbox scope) | Independent clean sweep #2 (`tests/` untouched per §19) | PASS (`2/2` CLOSED) |

## v2.10.0.0 (cp0247) Post-Wave-2 Independent Clean Verification Sweep #1 (`1/2`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PEND-09-POST-WAVE2-CLEAN-SWEEP-1-CP0247-PASSED` | Post-Wave-2 complexity refactors (`cp0245`–`cp0246`) require 2 consecutive zero-new-defect comprehensive sweeps | 8 independent probes (AST/symtable/cancel-swallows + `7/7` CI ceilings, interprocedural signatures + `154/154` Ruff + `130/154` imports, `589/589` static contracts, routes/UI/MCP/CSS/XSS/timers/RBAC, 15 Wave-1/Wave-2 helpers + `cp0239`–`cp0242` guards, Waves 1–3 runtime, `15/15` `v2.10.0.0` + Preflight + Section 19, clean-extraction ZIP smoke) | Whole Application (sandbox scope) | Independent clean sweep #1 (`tests/` untouched per §19) | PASS (`1/2`) |

## v2.10.0.0 (cp0246) `AUDIT-FOLLOWUP-04` Wave 2 Stage Decomposition Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REM-01C-PREPARE-DATASET-STAGE-EXTRACT-W2` | `prepare_virtual_dataset` carried `1467` LOC / CC `504` with 6 heavy nested dedup/merge/filter/count helpers coupled inline | `1_wave2_extracted_helpers_runtime_quicktests` (tech-filter, negative conflict, HR-79 multi-box merge, split count accumulation, end-to-end `prepare_virtual_dataset`) + `2_ci_ceilings_interprocedural_contracts_preflight_section19` (`589/589` static contracts PASS) | Dataset Scan & Prepare, Content Dedup, Feedback Multi-Box Merge | Independent runtime & static-contract quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest) |
| `REM-01C-INFERENCE-RUNNER-STAGE-EXTRACT-W2` | `run_detection_job` carried `1253` LOC / CC `358` with inline telemetry, progress, and YOLOE-26 Pass-2 loops | `1_wave2_extracted_helpers_runtime_quicktests` (telemetry sampling, progress stage transition, YOLOE Pass-2 `InferenceCancelled` propagation) + `2_ci_ceilings_interprocedural_contracts_preflight_section19` | Inference Job Lifecycle, Telemetry, YOLOE-26 Pass-2 | Independent runtime & static-contract quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest) |

## v2.10.0.0 (cp0245) `AUDIT-FOLLOWUP-04` Wave 1 & CI Complexity Gate Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REM-01C-TRAIN-RUNNER-STAGE-EXTRACT-W1` | `execute_training_job` carried `2112` LOC / McCabe CC `663` with 6 heavy nested lifecycle functions coupled inline | `1_extracted_stage_helpers_runtime_unit_quicktests` (all 6 stage helpers exercised: sibling-safe cache cleanup, lineage dedup, pause state, early/mid cancel, CUDA OOM batch backoff 8->5) + `2_ci_complexity_gate_interprocedural_contracts_preflight_section19` (`589/589` static contracts PASS) | Training Lifecycle, Cache Cleanup, Dataset Lineage, Overnight OOM Recovery | Independent runtime & static-contract quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest) |
| `CI-COMPLEXITY-GATE-01` | Top hotspots grew checkpoint-over-checkpoint with no automated CI complexity ceiling | `2_ci_complexity_gate_interprocedural_contracts_preflight_section19` (`7/7` tracked hotspot ceilings verified against `.github/workflows/ci.yml`) | GitHub Actions Static Quality Gate | Automated CI AST McCabe gate + sandbox verification | PASS (sandbox quicktest) |

## v2.10.0.0 (cp0244) Post-`cp0242` Independent Re-Audit Sweep #2 (`2/2` CLOSED)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PEND-09-POST-CP0242-REAUDIT-SWEEP-2-CP0244-CLOSED` | Post-`cp0242` audit-fix loop (`cp0239`–`cp0242`) required 2 consecutive zero-new-defect comprehensive sweeps | 8 independent probes (AST/symtable/cancel-swallows, interprocedural signatures + `154/154` Ruff, `589/589` static contracts, routes/UI/MCP/CSS/XSS/timers/fail-closed RBAC, `cp0239`–`cp0242` runtime guards, Waves 1–3 runtime, `15/15` `v2.10.0.0` + Preflight + Section 19, clean-extraction ZIP smoke) | Whole Application (sandbox scope) | Independent re-audit sweep #2 (`tests/` untouched per §19) | PASS (`2/2` CLOSED) |

## v2.10.0.0 (cp0243) Post-`cp0242` Independent Re-Audit Sweep #1 (`1/2`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PEND-09-POST-CP0242-REAUDIT-SWEEP-1-CP0243-PASSED` | Post-`cp0242` audit-fix loop (`cp0239`–`cp0242`) requires 2 consecutive zero-new-defect comprehensive sweeps | 8 independent probes (AST/symtable/cancel-swallows/dangerous-calls/locks, interprocedural signatures + `154/154` Ruff, `589/589` static contracts, routes/UI/MCP/CSS/XSS/timers/fail-closed RBAC, `cp0239`–`cp0242` runtime guards, Waves 1–3 runtime, `15/15` `v2.10.0.0` + Preflight + Section 19, clean-extraction ZIP smoke) | Whole Application (sandbox scope) | Independent re-audit sweep #1 (`tests/` untouched per §19) | PASS (`1/2`) |

## v2.10.0.0 (cp0242) Cancellation-Propagation & Observability Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BUG-242-01-CANCELLATION-PROPAGATION-SEVEN-SITES` | Broad `except Exception:` blocks in `inference.py`, `radiometry.py`, `inference_job_runner.py`, and `yoloe_pass2.py` caught `InferenceCancelled`, turning cancelled jobs into `inference_error` or ignoring cancellation | `1_bug242_01_02_cancellation_propagation` (runtime `InferenceCancelled` propagation on `radiometry` [rasterio & fallback] + `yoloe_pass2` + repo-wide AST scan = 0 swallows) | Inference Tiling, Reflectance Radiometry, YOLOE Pass-2, Auto VLM Review, ZIP Export | Independent runtime & AST quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest) |
| `BUG-242-02-SILENT-EXCEPT-OBSERVABILITY` | 8 non-trivial `except Exception: return` handlers silently discarded errors without logging | `2_interprocedural_ast_589_contracts_preflight_section19` | Detection Actions, Dataset Builder, FLIR/DJI Radiometry, VLM, Training Runner, YOLOE, Inference | Independent AST & import check (`tests/` untouched per §19) | PASS (sandbox quicktest) |

## v2.10.0.0 (cp0241) Targeted Audit & Frontend XSS Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BUG-241-01-MISSED-DIAGNOSTICS-ADAPTER-LOAD` | `missed_diagnostics.py:240` called nonexistent `adapter.load()`/`load_Inference_model()`, silently swallowed by `except Exception: return None` | `1_bug241_01_02_03_04_runtime_quicktests` (signature-bound mock verifying `build_model` -> `predict` -> `close` returns real hit) | Missed-Defect Model Probe | Independent sandbox quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest) |
| `BUG-241-02-IPV6-LOOPBACK-PROVIDER-URL` | `ai_provider.py:59,121` rejected `http://[::1]:8080/v1` because Python marks IPv6 `::1` as `is_reserved=True` | `1_bug241_01_02_03_04_runtime_quicktests` (`::1` allowed; `fe80::1`, `::`, `169.254.169.254` blocked) | Local IPv6 AI/VLM Providers | Existing `test_ai_provider_security.py` (unrun per §19) + independent sandbox quicktest | PASS (sandbox quicktest) |
| `BUG-241-03-MISSING-TYPE-IMPORTS-AND-README-SYNC` | `retention.py:600` (`SQLiteStore`), `routes/detection_exports.py:1180+` (`Request`), and `README.md` (`v2.9.67.96`) had missing imports / stale version | `1_bug241_01_02_03_04_runtime_quicktests` + `2_interprocedural_ast_589_contracts_preflight_section19` | VLM RAG Routes, Retention Typing, Docs | Independent sandbox check (`tests/` untouched per §19) | PASS (sandbox quicktest) |
| `BUG-241-04-FRONTEND-XSS-AUDIT-AND-WINDOW-OPEN` | `thermoai/web/index.html` needed XSS/injection audit (`AUDIT-FOLLOWUP-03`); `window.open()` lacked `noopener,noreferrer` | `1_bug241_01_02_03_04_runtime_quicktests` + static DOM sink scan (`0` first-party XSS sinks) | Frontend Security | Independent sandbox scan (`tests/` untouched per §19) | PASS (sandbox quicktest) |

## v2.10.0.0 (cp0240) Deep Security Review Guards (`AUDIT-FOLLOWUP-01` & `02`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BUG-240-01-MCP-PARENT-FOLDER-JAIL-HARDENING` | MCP jail missed plural path fields (`selected_tif_paths`, `training_only_yamls`), `source_image`, `PUT /api/v1/settings` `DETECTION.YoloeWeightsPath`/credentials/case variants, UNC/device/null/drive-relative paths, and host-mutation routes | `1_bug240_01_mcp_jail_attack_vectors_runtime` (16 attack vectors blocked + legitimate calls allowed) | MCP Parent-Folder Jail, Settings, Dataset Build, Detect | Independent sandbox security quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest) |
| `BUG-240-02-SYSTEM-INTEGRATIONS-PORT-AND-ENV-INJECTION` | `start_docker_tunnel()` interpolated unvalidated `port` into `cloudflared --url`; `save_cloud_storage_env()` allowed CR/LF/NUL `.env` injection | `2_bug240_02_03_vlm_actions_and_system_integrations` | Docker Tunnel, Cloud Storage `.env` | Independent sandbox check (`tests/` untouched per §19) | PASS (sandbox quicktest) |
| `BUG-240-03-VLM-ACTION-BOUNDARY-HARDENING` | `execute_vlm_approved_action()` lacked strict int/polygon checks, batch caps, pre-consume job validation, and `save_visual_pattern` technology-exclusion guard | `2_bug240_02_03_vlm_actions_and_system_integrations` | VLM Review Approved Actions | Independent sandbox quicktest (`tests/` untouched per §19) | PASS (sandbox quicktest) |

## v2.10.0.0 (cp0239) Independent Audit Remediation Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BUG-239-01-FEEDBACK-DEDUP-SIGNATURE-CRASH` | `training_job_runner.py:744` called `deduplicate_reviewed_feedback_keep_latest(app_home, project_id)` -> `TypeError` (defined with 1 arg) | `1_interprocedural_call_signatures_all_160_prod_files` + `2_bug239_01_02_03_04_runtime_quicktests` | Feedback-only & reviewed-feedback training | Existing `test_cp0213_interprocedural_thermoai_call_signatures_have_zero_invalid_kwargs` (unrun in sandbox per §19) + independent interprocedural AST check | PASS (sandbox quicktest) |
| `BUG-239-02-YOLOE-DOWNLOAD-TIMEOUT-KWARG-CRASH` | `yoloe_pass2.py:216` passed `timeout=180.0` instead of `timeout_seconds=180.0` to `download_https_binary_atomic()` -> `TypeError` | `1_interprocedural_call_signatures_all_160_prod_files` + `2_bug239_01_02_03_04_runtime_quicktests` (bound against real `inspect.signature`) | YOLOE-26 automatic weights download (`YOLOE-AUTO-01`) | Existing `test_cp0213_interprocedural_thermoai_call_signatures_have_zero_invalid_kwargs` (unrun in sandbox per §19) + independent signature-bound runtime check | PASS (sandbox quicktest) |
| `BUG-239-03-CANONICAL-TOCTOU-SAFE-SHA256-FILE` | Three separate `sha256_file` implementations; `core/hashing.py` lacked `open_regular_file_verified()` TOCTOU/symlink protection | `2_bug239_01_02_03_04_runtime_quicktests` (AST uniqueness = 1 def in `filesystem.py` + symlink refusal across `core.hashing`, `filesystem`, `backup`, `manifest`) | Exports, ONNX, Preflight, Ingest, Backup/Restore | Independent AST uniqueness + symlink quicktest (dedicated `tests/` test pending WS14 authorization) | PASS (sandbox quicktest) |
| `BUG-239-04-FAIL-CLOSED-RBAC-DEFAULT-ADMIN` | `auth.py::required_role_for_request()` defaulted unmapped mutating routes to `"operator"` (fail-open) | `2_bug239_01_02_03_04_runtime_quicktests` (unknown routes -> `"admin"`, all mounted operator/reviewer/viewer/admin routes verified) | Hosted RBAC Authorization | Independent RBAC quicktest (dedicated `tests/` test pending WS14 authorization) | PASS (sandbox quicktest) |

## v2.10.0.0 (cp0238) Post-`cp0236` Clean Verification Sweep #2 (`2/2` CLOSED)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PEND-09-POST-CP0236-CLEAN-SWEEP-2-CP0238-CLOSED` | Post-`cp0236` (`CI-RUFF-PARITY` 100% — `154/154` `thermoai/*.py` modules) clean-pass gate required 2 consecutive zero-defect whole-codebase sweeps | 7 independent sweeps (`433` py + JSON schemas, `154/154` whole-package CI ruff `E4,E7,E9,F`, `589/589` static contracts, `318` routes/`139` UI/`117` MCP/CSS/7 JS blocks/12 timers/RBAC, Waves 1–3 + core runtime incl. Scheduler resume & Symlink SSRF, `14/14` `v2.10.0.0` + Preflight + Section 19, clean-extraction ZIP smoke) | Whole Application & CI Static Quality Gate | Independent verification sweep #2 (`tests/` untouched per Section 19) | PASS (`2/2` CLOSED) |

## v2.10.0.0 (cp0237) Post-`cp0236` Clean Verification Sweep #1 (`1/2`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PEND-09-POST-CP0236-CLEAN-SWEEP-1-CP0237-PASSED` | Post-`cp0236` (`CI-RUFF-PARITY` 100% — `154/154` `thermoai/*.py` modules) clean-pass gate requires 2 consecutive zero-defect whole-codebase sweeps | 7 independent sweeps (`433` py + JSON schemas, `154/154` whole-package CI ruff `E4,E7,E9,F`, `589/589` static contracts, `318` routes/`139` UI/`117` MCP/CSS/7 JS blocks/12 timers/RBAC, Waves 1–3 + core runtime incl. Scheduler resume & Symlink SSRF, `14/14` `v2.10.0.0` + Preflight + Section 19, clean-extraction ZIP smoke) | Whole Application & CI Static Quality Gate | Independent verification sweep #1 (`tests/` untouched per Section 19) | PASS (`1/2`) |

## v2.10.0.0 (cp0236) `CI-RUFF-PARITY` 100% Whole-Package Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BUG-236-01-FINAL-10-MODULES-RUFF-HYGIENE` | Final 10 `thermoai/` modules had `E401`/`E402`/`E701`/`E702`/`E731`/`E741`/`F841` defects blocking whole-package `ruff check thermoai --select E4,E7,E9,F` | `1_whole_package_154_ruff_and_patched_imports` (all 10 modules import with 0 cycles + `154/154` AST Ruff clean) + `2_ast_symtable_and_589_static_test_contracts` | API, Annotation, Dataset Builder, Export, Folder Supervision, Inference, Label Inspector, Radiometry, Detection Actions, Preflight | Independent AST Ruff & import probe (`tests/` untouched per Section 19) | PASS |
| `CI-RUFF-PARITY-100PCT-WHOLE-PACKAGE-THERMOAI` | `.github/workflows/ci.yml:143` covered 144/154 `thermoai/*.py` modules instead of whole-package `thermoai` | `1_whole_package_154_ruff_and_patched_imports` (`154/154` = `100.0%` verified clean + `589/589` static contracts PASS) | GitHub Actions Static Quality Gate | Independent AST Ruff probe (`tests/` untouched per Section 19) | PASS |

## v2.10.0.0 (cp0235) Post-`cp0233` Clean Verification Sweep #2 (`2/2` CLOSED)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PEND-09-POST-CP0233-CLEAN-SWEEP-2-CP0235-CLOSED` | Post-`cp0233` (`CI-RUFF-PARITY` Wave 3 — `144/154` modules + 16-module lint hygiene) clean-pass gate required 2 consecutive zero-defect whole-codebase sweeps | 7 independent sweeps (`433` py + JSON schemas, `144/144` CI ruff `E4,E7,E9,F`, `589/589` static contracts, `318` routes/`139` UI/`117` MCP/CSS/7 JS blocks/12 timers/RBAC, Waves 1–3 + core runtime incl. Scheduler resume & Symlink SSRF, `14/14` `v2.10.0.0` + Preflight + Section 19, clean-extraction ZIP smoke) | Whole Application & CI Static Quality Gate | Independent verification sweep #2 (`tests/` untouched per Section 19) | PASS (`2/2` CLOSED) |

## v2.10.0.0 (cp0234) Post-`cp0233` Clean Verification Sweep #1 (`1/2`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PEND-09-POST-CP0233-CLEAN-SWEEP-1-CP0234-PASSED` | Post-`cp0233` (`CI-RUFF-PARITY` Wave 3 — `144/154` modules + 16-module lint hygiene) clean-pass gate requires 2 consecutive zero-defect whole-codebase sweeps | 7 independent sweeps (`433` py + JSON schemas, `144/144` CI ruff `E4,E7,E9,F`, `589/589` static contracts, `318` routes/`139` UI/`117` MCP/CSS/7 JS blocks/12 timers/RBAC, Waves 1–3 + core runtime incl. Scheduler resume & Symlink SSRF, `14/14` `v2.10.0.0` + Preflight + Section 19, clean-extraction ZIP smoke) | Whole Application & CI Static Quality Gate | Independent verification sweep #1 (`tests/` untouched per Section 19) | PASS (`1/2`) |

## v2.10.0.0 (cp0233) `CI-RUFF-PARITY` Wave 3 & 16-Module Lint Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BUG-233-01-16-MODULE-E402-E731-F841-HYGIENE` | 21 `E402`/`E731`/`F841` issues across 16 core modules blocked extended Ruff CI parity | `1_ci_ruff_wave3_and_patched_imports` (all 16 modules imported with 0 cycles + `144/144` AST Ruff clean) + `2_ast_symtable_and_589_static_test_contracts` | Store, Inference/Training Workers, Radiometry, ONNX, VLM, Routes, CI Gate | Independent AST Ruff & import probe (`tests/` untouched per Section 19) | PASS |
| `CI-RUFF-PARITY-WAVE3-144-MODULES` | `.github/workflows/ci.yml:143` extended `ruff E4,E7,E9,F` covered `124/154` `thermoai/*.py` modules | `1_ci_ruff_wave3_and_patched_imports` (`144/144` verified clean modules) | GitHub Actions Static Quality Gate | Independent AST Ruff probe (`tests/` untouched per Section 19) | PASS |

## v2.10.0.0 (cp0232) Post-`cp0230` Clean Verification Sweep #2 (`2/2` CLOSED)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PEND-09-POST-CP0230-CLEAN-SWEEP-2-CP0232-CLOSED` | Post-`cp0230` (`CI-RUFF-PARITY` Wave 2 + 9 lint fixes) clean-pass gate required 2 consecutive zero-defect whole-codebase sweeps | 7 independent sweeps (`433` py + JSON schemas, `124/124` CI ruff `E4,E7,E9,F`, `589/589` static contracts, `318` routes/`139` UI/`117` MCP/CSS/7 JS blocks/12 timers/RBAC, Waves 1–3 + core runtime incl. Scheduler resume & Symlink SSRF, `14/14` `v2.10.0.0` + Preflight + Section 19, clean-extraction ZIP smoke) | Whole Application & CI Static Quality Gate | Independent verification sweep #2 (`tests/` untouched per Section 19) | PASS (`2/2` CLOSED) |

## v2.10.0.0 (cp0231) Post-`cp0230` Clean Verification Sweep #1 (`1/2`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PEND-09-POST-CP0230-CLEAN-SWEEP-1-CP0231-PASSED` | Post-`cp0230` (`CI-RUFF-PARITY` Wave 2 + 9 lint fixes) clean-pass gate requires 2 consecutive zero-defect whole-codebase sweeps | 7 independent sweeps (`433` py + JSON schemas, `124/124` CI ruff `E4,E7,E9,F`, `589/589` static contracts, `318` routes/`139` UI/`117` MCP/CSS/6 UI views JS/12 timers/RBAC, Waves 1–3 + core runtime incl. Scheduler resume, `14/14` `v2.10.0.0` + Preflight + Section 19, clean-extraction ZIP smoke) | Whole Application & CI Static Quality Gate | Independent verification sweep #1 (`tests/` untouched per Section 19) | PASS (`1/2`) |

## v2.10.0.0 (cp0230) `CI-RUFF-PARITY` Wave 2 & Lint Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BUG-230-01-CI-RUFF-E402-FIXES` | Mid-file `E402` imports in `test_runner.py:81` and `training_scheduler.py:31` would fail existing `ci.yml:143` `ruff check --select E4,E7,E9,F` | `1_ci_ruff_modules_and_patched_imports_runtime` (AST E4/E7/E9/F linter + runtime import smoke) | GitHub Actions Static Quality Gate, Test Runner, Scheduler | Independent AST Ruff check (`tests/` untouched per Section 19) | PASS |
| `BUG-230-02-E402-E731-E741-CLEANUP` | `E402` (`copilot_sequence_supervisor`, `mcp_vlm_eval`), `E731` (`batch_detect_compare`, `inference_worker`, `vlm_review`, `yoloe_pass2`), and `E741` (`routes/system_integrations`) blocked extended Ruff parity | `1_ci_ruff_modules_and_patched_imports_runtime` + `2_ast_symtable_and_589_static_test_contracts` | Batch Detection, Inference Worker, VLM Review, YOLOE Pass-2, Copilot, System Integrations | Independent AST Ruff check (`tests/` untouched per Section 19) | PASS |
| `CI-RUFF-PARITY-WAVE2-124-MODULES` | `.github/workflows/ci.yml:143` extended `ruff E4,E7,E9,F` covered only `41/138` mypy modules | `1_ci_ruff_modules_and_patched_imports_runtime` (`124/124` verified clean modules) | GitHub Actions Static Quality Gate | Independent AST Ruff check (`tests/` untouched per Section 19) | PASS |

## v2.10.0.0 (cp0229) Minor Version Release & Post-`cp0227` Clean Sweep #2 (`2/2` CLOSED)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PEND-09-POST-CP0227-CLEAN-SWEEP-2-CP0229-CLOSED` | Post-Waves 1–3 & `cp0227` clean-pass gate required 2 consecutive zero-defect whole-codebase sweeps + minor version parity (`v2.10.0.0`) | 6 independent sweeps (`433` py + JSON schemas, `589/589` static contracts, `318` routes/`139` UI/`117` MCP/CSS/6 UI views JS/12 timers/RBAC, Waves 1–3 + core runtime incl. Scheduler resume, `14/14` `v2.10.0.0` version consistency + Preflight + Section 19, clean-extraction ZIP smoke) | Whole Application & Packaging (`v2.10.0.0`) | Independent verification sweep #2 (`tests/` untouched per Section 19) | PASS (`2/2` CLOSED) |

## v2.9.68.98 (cp0228) Post-`cp0227` Clean Verification Sweep #1 (`1/2`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PEND-09-POST-CP0227-CLEAN-SWEEP-1-CP0228-PASSED` | Post-Waves 1–3 & `cp0227` clean-pass gate requires 2 consecutive zero-defect whole-codebase sweeps | 6 independent sweeps (`433` py + JSON schemas, `589/589` static contracts, `318` routes/`139` UI/`117` MCP/CSS/6 UI views JS/12 timers/RBAC, Waves 1–3 + core runtime, infra/scripts/Preflight/Section 19, clean-extraction ZIP smoke) | Whole Application (Waves 1–3 + Core Pipelines) | Independent verification sweep #1 (`tests/` untouched per Section 19) | PASS (`1/2`) |

## v2.9.68.98 (cp0227) Connected-Component Wiring Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BUG-227-01-MCP-YOLOE-AND-ONDEMAND-ZIP-INHERITANCE` | MCP `start_inference()` unconditionally sent `"enable_yoloe_pass2": False`, silently disabling automatic YOLOE-26 Pass-2 on all MCP runs | `1_bug227_mcp_and_email_ondemand_runtime` (verifies omitted payload keys when `None` + explicit `False`/`True` pass-through) | MCP Inference, YOLOE-26 Auto-Pass-2, On-Demand ZIP | Independent quicktest (`tests/` untouched per Section 19) | PASS |
| `BUG-227-02-EMAIL-OPTION3-ONDEMAND-ZIP-BUILD` | Option-3 email `enqueue()` failed when `.zip` was deferred (`on_demand=True`) or removed by Clear Cache | `1_bug227_mcp_and_email_ondemand_runtime` (on-demand ZIP build with source evidence + exact missing-ZIP ValueError without evidence) | Option-3 Email Delivery, On-Demand ZIP, Clear Cache | Independent quicktest (`tests/` untouched per Section 19) | PASS |

## v2.9.68.98 (cp0226) Wave 3 (`CACHE-CLEAR-AND-ONDEMAND-ZIP-01`) Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `CACHE-CLEAR-01-SETTINGS-CLEAR-ALL-OLD-FILES` | Settings lacked a Clear Cache option removing all old cache files, temp uploads, and old generated `.zip` archives | `1_clear_cache_rbac_and_ondemand_zip_runtime` (`admin` RBAC, deletes old `cache/*`, `uploads/chunked/*`, `projects/*/exports/*.zip`, `backups/*.zip` while preserving `app.sqlite3`, `models/`, `reviewed_missed_issues/`, `keep.geojson`, `cache/pip/`) + `2_routes_ui_mcp_css_and_js_balance` | Settings Storage & Maintenance, Cache Hygiene | Independent quicktest (`tests/` untouched per Section 19) | PASS |
| `ONDEMAND-ZIP-01-BUILD-ZIP-ONLY-WHEN-ASKED` | Detection and batch jobs unconditionally wrote `.zip` archives on disk even when the user did not ask for a ZIP | `1_clear_cache_rbac_and_ondemand_zip_runtime` (`DETECTION.AutoCreateExportZip=False`) + `2_routes_ui_mcp_css_and_js_balance` + `3_ast_589_contracts_preflight_and_section19` | Detection Pipeline, Batch Folder Jobs, On-Demand ZIP Download | Independent quicktest (`tests/` untouched per Section 19) | PASS |
| `BATCH-YOLOE-DEFAULT-WIRING-FIX` | Batch folder submission defaulted `enable_yoloe_pass2=False` explicitly, overriding `DETECTION.AutoYoloePass2=True` | `3_ast_589_contracts_preflight_and_section19` | Batch Folder Detection & YOLOE-26 Pass-2 | Independent quicktest (`tests/` untouched per Section 19) | PASS |

## v2.9.68.98 (cp0225) Wave 2 (`FEEDBACK-ONLY-TRAIN-01`) Verification Guard

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `FEEDBACK-ONLY-TRAIN-01-HARVESTED-FEEDBACK-ONLY-TRAINING` | Training required a non-empty dataset parent folder and failed split validation when only harvested feedback datasets were supplied | `1_feedback_only_training_e2e_runtime` (real synthetic multi-folder 1x TP + 2x Missed feedback split with `parent_dir=None`, 1-tile fallback, empty pool error) + `2_ast_symtable_and_589_static_test_contracts` + `3_ui_js_css_preflight_and_section19` | Training Setup, Scan & Prepare, Preflight, Training Worker, Copilot/MCP, Reviewed Feedback Pools | Independent quicktest (`tests/` untouched per Section 19) | PASS |

## v2.9.68.98 (cp0224) Wave 1 (`YOLOE-AUTO-01`) Verification Guard

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `YOLOE-AUTO-01-AUTO-DOWNLOAD-AND-DEFAULT-USAGE` | YOLOE-26 Pass-2 defaulted OFF and skipped when weights were not pre-downloaded; `_predict_single_tile_ultralytics` loaded raw un-resolved path | `1_yoloe_auto_download_and_settings_runtime` (auto-download into `models/yoloe`, cache reuse, offline block, `-seg-pf.pt` rejection, `cp0134` explicit missing path parity, Settings defaults) + `3_ui_css_preflight_and_section19` | Detection Pipeline, YOLOE-26 Pass-2, Settings (`DETECTION`), DetectPage UI | Independent quicktest (`tests/` untouched per Section 19) | PASS |

## v2.9.68.98 (cp0223) Independent Audit Remediation Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BUG-223-01-MCP-TIMEOUT-ROUTE-PARITY-AND-QUERY-STRIP` | `_MCP_HEAVY_POST_PATHS` & `_MCP_MEDIUM_GET_PATHS` in `thermoai/mcp_server.py` listed 10 non-existent routes while real heavy endpoints fell back to 30s timeouts, and `?query` strings bypassed timeout lookup | `1_bug223_mcp_timeout_and_reexports_runtime` + `2_routes_ui_mcp_100pct_parity_and_css` (0 unmatched MCP paths; 300s/90s verified on `/backup/restore`, `/system/test-runner/start`, `/dataset/make-job?async=1`, `/train/metrics?run_name=run1`, `/support/bundle`; `NaN`/`Inf` safely defaulted) | MCP Client Timeout Escalation & Long-Running Tools | Independent quicktest (`tests/` untouched per Section 19) | PASS |
| `BUG-223-02-PEP484-EXPLICIT-REEXPORTS` | 27 bare Strangler-Fig re-exports in 5 `REM-01c` modules lacked explicit PEP 484 `X as X` syntax, risking Ruff `F401` / Mypy implicit-reexport warnings | `1_bug223_mcp_timeout_and_reexports_runtime` + `3_ast_symtable_and_589_static_test_contracts` | `dataset_builder`, `export`, `folder_supervision`, `inference_job_runner`, `missed_geojson_import` | Independent quicktest (`tests/` untouched per Section 19) | PASS |
| `CI-RUFF-PARITY-WAVE1-41-MODULES` | `.github/workflows/ci.yml:143` extended `ruff E4,E7,E9,F` covered only 29 files (missing newly extracted `REM-01c`/`core`/`connectors`/`routes` modules) | `4_preflight_ci_ruff_and_section19` (`41/41` verified clean modules in `ci.yml:143`) | GitHub Actions Static Quality Gate | Independent quicktest (`tests/` untouched per Section 19) | PASS |

## v2.9.68.98 (cp0221) Chunked-Upload Tenant Isolation Guard (`CHU-TENANT-01`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `CHU-TENANT-01` | `chunked_uploads.py` did not persist or verify `tenant_id` on `upload_id` sessions across `/status`, `/{chunk_index}`, and `/complete` | Cross-tenant `tenant_allows_upload_manifest` positive/negative/legacy tests + route-wiring check across all 5 `get_manifest` sites | Hosted Chunked Uploads (`HR-AUD-09`) | `tests/test_v2_9_68_98_cp0221_chunked_upload_tenant_isolation.py::test_chu_tenant_01_chunked_upload_manifest_tenant_isolation_and_route_wiring` | PASS |

## v2.9.68.98 (cp0220) Auth Depth-Guard Regression

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BUG-220-01` | `_add_key_value()` reset `depth=1`, bypassing `depth > 8` on alternating `list -> dict` payloads | 1,200-level alternating list/dict JSON + shallow cross-tenant denial | Hosted Multi-Tenant Middleware (`HR-AUD-09`) | `tests/test_v2_9_68_98_cp0220_auth_depth_guard.py::test_bug220_01_alternating_list_dict_nesting_respects_depth_cap` | PASS |

## v2.9.68.98 (cp0219) Recent-Implementation Audit Guards (`BUG-219-01` & `BUG-219-02`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BUG-219-01` | `enforce_hosted_tenant_object_access()` missed `/dataset/jobs/{id}`, `/detect/batch-folder-job/{id}`, `/plugin/detections/{id}`, batch list keys (`job_ids`/`run_ids`/`project_ids`/`detection_ids`), nested JSON dicts, and HPP duplicate query params | Live multi-tenant SQLiteStore cross-tenant negative matrix across routes, batch arrays, nested JSON & HPP | Hosted Multi-Tenant Isolation (`HR-AUD-09`) | `tests/test_v2_9_68_98_cp0219_recent_impl_audit_fixes.py::test_bug219_01_tenant_enforcement_blocks_batch_arrays_nested_dicts_hpp_and_all_object_routes` | PASS |
| `BUG-219-02` | 15 unused `F401` imports left across 6 `REM-01c` extracted/parent modules | Whole-file AST unused-import scanner across all 10 `REM-01c` extracted + parent modules | CI/WS14 Ruff Lint & Code Hygiene | `tests/test_v2_9_68_98_cp0219_recent_impl_audit_fixes.py::test_bug219_02_zero_unused_imports_in_rem01c_extracted_and_parent_modules` | PASS |

## v2.9.68.97 (cp0216) Modular Extraction Re-Export & Runtime Guards (`REM-01c`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REM-01c-discovery` | Folder pair discovery, reflectance filtering & stem matching coupled inside 2,724-LOC `dataset_builder.py` | Live temp folder with ortho + reflectance companion + issue GeoJSON + metadata JSON | Make Dataset Batch Folder Discovery | `tests/test_v2_9_68_97_cp0216_rem01c_discovery_and_autovlm.py::test_rem01c_dataset_discovery_extraction_reexports_and_live_pairing` | PASS |
| `REM-01c-autovlm` | Automated VLM 3-panel crop encoding & batch verification coupled inside 1,804-LOC `inference_job_runner.py` | Live stub verifier execution + re-export identity checks | Automated Post-Inference VLM Verification | `tests/test_v2_9_68_97_cp0216_rem01c_discovery_and_autovlm.py::test_rem01c_auto_vlm_review_extraction_reexports_and_live_verifier_hook` | PASS |

## v2.9.68.94 (cp0213) Interprocedural Runtime-Error & Telemetry Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BUG-213-01` | `POST /api/v1/labels/cleanup-bounds` crashed with `TypeError` (swapped args + invalid `yaml_path=` kwarg) & UI toast read nonexistent `modified_label_files` | Out-of-bounds OBB dataset + paired `_grayscale` mirror + source/UI contract check | Label Inspector `Clean Bounds` & Grayscale Mirror Sync | `tests/test_v2_9_68_94_cp0213_cleanup_bounds_and_interprocedural_audit.py::test_bug213_01_cleanup_bounds_signature_grayscale_sync_and_ui_toast` | PASS |
| `BUG-213-02` | `get_gpu_system_status()` checked nonexistent `store.list_active_jobs()`, always reporting `active_queue_jobs=0` | Live SQLiteStore with queued inference job | MCP GPU Status Telemetry | `tests/test_v2_9_68_94_cp0213_cleanup_bounds_and_interprocedural_audit.py::test_bug213_02_gpu_status_reports_real_sqlite_active_queue_jobs` | PASS |
| `CP0213-SIG` | Internal cross-module calls could drift in kwargs/arity unnoticed until runtime | Whole-repo interprocedural AST signature verifier (`158` prod `.py` files) | All Cross-Module `thermoai` Calls | `tests/test_v2_9_68_94_cp0213_cleanup_bounds_and_interprocedural_audit.py::test_cp0213_interprocedural_thermoai_call_signatures_have_zero_invalid_kwargs` | PASS |

## v2.9.68.93 (cp0212) Modular Decomposition Re-Export Parity Guards (`REM-01c`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REM-01c-export` | EXIF/GPS/TIFF metadata helpers coupled inside 2,775-LOC `export.py` | Direct identity + rational/GPS/JSON metadata unit tests | Annotated Image Export & EXIF Preservation | `tests/test_v2_9_68_93_cp0212_rem01c_export_and_geojson_split.py::test_rem01c_export_metadata_extraction_and_reexport_parity` | PASS |
| `REM-01c-geojson` | GeoJSON hashing, alias resolver & OBB projection coupled inside 1,620-LOC `missed_geojson_import.py` | Direct identity + SHA-256 order-invariance + alias + pixel projection parity tests | Missed GeoJSON Import & Batch Auto-Grade | `tests/test_v2_9_68_93_cp0212_rem01c_export_and_geojson_split.py::test_rem01c_geojson_import_helpers_extraction_and_reexport_parity` | PASS |

## v2.9.68.92 (cp0211) Pure Training Math & UI Hygiene Guards (`REM-01c` / `REV33-CANVAS-01b`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REM-01c-M03` | Pure OBB NWD/ProbIoU math, stride alignment, OneCycleLR & manifest helpers were coupled inside `folder_supervision.py` behind heavy `torch`/`ultralytics` imports | Torch-free import + golden-tensor NWD/ProbIoU/stride/OneCycleLR/options unit tests | Training Math, Preflight Oracles & Mypy Gate | `tests/test_v2_9_68_92_cp0211_training_math_and_ui_hygiene.py::test_rem01c_training_math_is_torch_free_and_numerically_sound` | PASS |
| `REV33-CANVAS-01b` | Redundant tail CSS utility rules, legacy `solarpv.*` localStorage duplication, and stale `2.9.68.11` fallback `RUNTIME_CFG.appVersion` in `index.html` | CSS tail dedup scan + `localStorage` migration check + strict JS tokenizer | Frontend Persistence & CSS Hygiene | `tests/test_v2_9_68_92_cp0211_training_math_and_ui_hygiene.py::test_rev33_canvas_01b_css_tail_dedup_and_localstorage_migration` | PASS |

## v2.9.68.91 (cp0210) Typing & Docstring Governance Guards (`REM-01b`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REM-01b-mypy` | `[tool.mypy]` covered only `48/149` (`32.2%`) modules; `flir_radiometry.py`/`export.py`/`system_integrations.py` carried blanket or Windows-unused `# type: ignore`s | Repo-wide `[tool.mypy]` & AST annotation hygiene scan | Static Type Safety & WS14 Mypy Gate | `tests/test_v2_9_68_91_cp0210_mypy_and_docstring_coverage.py::test_rem01b_mypy_coverage_above_85_percent_and_strict_annotation_hygiene` | PASS |
| `REM-01b-docs` | Public docstring coverage was `65.1%` and 3 route modules lacked module docstrings | Repo-wide AST docstring audit across `thermoai/` | Maintainability & API Discoverability | `tests/test_v2_9_68_91_cp0210_mypy_and_docstring_coverage.py::test_rem01b_public_docstring_coverage_above_90_percent` | PASS |

## v2.9.68.90 (cp0209) Hosted Multi-Tenant Isolation Guards (`HR-AUD-09`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-AUD-09` | Hosted routes did not enforce object-level `tenant_id` ownership; `SQLiteStore.get_project()` was absent causing latent `AttributeError` on VLM RAG routes & bypassing `job_events.py` tenant fencing | Live SQLite store with `tenant-alpha`, `tenant-beta`, and `default` projects + runs/jobs/detections/RAG/storage URIs | Hosted Multi-Tenant API, Projects, Jobs, Runs, Detections, Exports, RAG, Storage, SSE | `tests/test_v2_9_68_90_cp0209_hosted_tenant_isolation.py::test_hr_aud_09_sqlite_get_project_and_cross_tenant_negative_matrix` | PASS |

## v2.9.68.89 (cp0208) Broad-Suite Regression Catch

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BUG-208-01` | `estimate_gsd_from_transform()` returned `'geodesic_affine_vectors_at_raster_centre_axis_aware'`, breaking `test_gsd.py:28` and `test_v2_9_68_17_cp0135:142` | Geographic EPSG:4326 transform at lat=45° | Geographic CRS GSD & GeoJSON Area Metadata | `tests/test_v2_9_68_17_cp0135_connectors_standalone_and_calc04.py::test_calc04_geographic_crs_gsd_cos_lat_and_geodesic_area_in_geojson` | PASS |

## v2.9.68.88 (cp0207) Full Async MCP, Review Shortcuts & Spatial Grid Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `BUG-207-02` | 49 sync `def solarpv_*` tools & 10 `_require_full_connector_mode` callers could still block Uvicorn's single event loop on embedded `/mcp` | AST audit across all 99 tools inside `create_mcp_server()` | Embedded `/mcp` & ChatGPT/IDE Connectors | `tests/test_v2_9_68_88_cp0207_mcp_full_async_and_canvas_grid.py::test_bug207_02_all_99_mcp_tools_are_async_and_offload_to_thread` | PASS |
| `BUG-207-01` / `REV33-CANVAS-01a` | Dead `undo()` reference & unreachable `Ctrl+A` in `ReviewPage`; O(N) linear `quadBbox()` scan per pan/click frame | Source guard + strict JS tokenizer check (`test_v2_9_67_31`) | Map Review Shortcuts, Multi-Delete & 10k+ OBB Pan/Click | `tests/test_v2_9_68_88_cp0207_mcp_full_async_and_canvas_grid.py::test_bug207_01_and_rev33_canvas_01a_review_shortcuts_and_spatial_grid` | PASS |

## v2.9.68.87 (cp0206) Urgent ASAP Guards (`ASAP-01`..`ASAP-06`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `ASAP-01` / `ASAP-05a` | `TrainingSchedulerService._build_train_request()` emitted `Cls_PW`, raising `SettingsError: Unknown training setting: Cls_PW`; `_MaskAwareBCE` lacked positive-anchor recall weighting & used 0.65 cutoff | Scheduler request -> `FIELDS['TRAINING']` `coerce()` loop | Autonomous Scheduler & OBB Recall Loss | `tests/test_v2_9_68_87_cp0206_asap_six_closures.py::test_asap01_and_asap05a_scheduler_build_train_request_coerces_cls_pw_and_incomplete_thresh` | PASS |
| `ASAP-02` | Sync `service.*` calls inside `async def solarpv_*` & `_approved()` deadlocked embedded `/mcp` on Uvicorn's single event loop; keepalive was 15s | Whole-file AST check across all async MCP handlers + `run_api.py` keepalive check | Embedded `/mcp` & ChatGPT/IDE Connectors | `tests/test_v2_9_68_87_cp0206_asap_six_closures.py::test_asap02_mcp_async_tools_offload_service_calls_and_keepalive_75` | PASS |
| `ASAP-03` | 3 WS14 pytest contracts (`cp0081`, `cp0124`, `v2959_parity`) drifted | Live execution of `cp0081`, `cp0124` (contract check), and `v2959_parity` | WS14 Pytest Suite | `tests/test_v2_9_68_7_cp0081_hr98_defer_vlm_macro_scanner.py`, `test_v2_9_68_10_cp0124_full_cross_layer_contract_audit.py`, `test_v2_9_67_30_v2959_parity_and_mapping_metrics.py` | PASS |
| `ASAP-04` | Disk YOLOE passed non-contiguous `local_cls` IDs to `set_prompts()`; `effective_forward_conf_floor()` unused in `inference.py` | Dispersed `[0, 5, 9]` exemplars remapped to `[0, 1, 2]` + `contiguous_to_orig_pid` | Disk YOLOE Pass 2 & Per-Class Recall Floor | `tests/test_v2_9_68_87_cp0206_asap_six_closures.py::test_asap04_yoloe_contiguous_local_cls_remapping_and_forward_conf_floor` | PASS |
| `ASAP-05b` / `ASAP-06` | Canvas drag spawned stray polygons; `onnx_export.py` docstring on line 2; unused imports; dynamic SQL missing frozenset allowlists | Source & AST guards across `index.html`, `onnx_export.py`, `store.py`, `backup.py` | Review/Annotate/Inspector UX & Static Hygiene | `tests/test_v2_9_68_87_cp0206_asap_six_closures.py::test_asap05b_and_asap06_canvas_pan_shortcuts_docstring_and_sql_allowlists` | PASS |

## v2.9.68.86 (cp0205) Packaging Hygiene & Doc-Contract Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PKG-205-01` | `cp0204` ZIP included 2 leaked `thermoai/__pycache__/*.pyc` entries | Central directory scan on `HelioRise_v2.9.68.85_cp0204.zip` | Release Archive Hygiene | Hard post-export zero-`__pycache__`/`.pyc` ZIP gate | PASS |
| `CONTRACT-205-02` | `PENDING_TASKS.md` dropped `'Active Sequential Implementation Queue'` heading | `tests/test_v2_9_68_7_cp0081_hr98_defer_vlm_macro_scanner.py` live execution | WS14 Pytest Doc Contract | `tests/test_v2_9_68_7_cp0081_hr98_defer_vlm_macro_scanner.py` (`3/3` live) | PASS |

## v2.9.68.85 (cp0204) Supplemental Static-Analysis Guards (`SUPP-STATIC-01`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `SUPP-STATIC-01a` | 7 production `assert` statements (`B101`) stripped under `python -O` (`batch_detect_compare.py`, `defect_stitching.py`, `inference.py`, `obb.py`) | Repo-wide AST `ast.Assert` scan across all production `.py` files + live OBB NMS/dedup check | Batch Compare, Defect Stitching, Tiled Inference, OBB NMS | `tests/test_v2_9_68_85_cp0204_supp_static_and_zero_asserts.py::test_supp_static_01_zero_production_assert_statements` | PASS |
| `SUPP-STATIC-01b` | 1 unused `ImageChops` import & 6 unreferenced dead private helpers (`_polygon_iou`, `_read_names`, `_read_display_names`, `_read_colors`, `_find_dji_dirp_library`, `_remove_deleted_images_from_image_lists`) | Module attribute & source absence assertions across 5 modules | Grayscale, GeoNMS, Label Inspector, Radiometry, Training | `tests/test_v2_9_68_85_cp0204_supp_static_and_zero_asserts.py::test_supp_static_01_removed_dead_symbols_and_imports_remain_absent` | PASS |

## v2.9.68.83 (cp0202) Connected-Component & Parity Guards (`SIM-03`..`SIM-07`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `SIM-03` | `label_cleanup.py` used predictable `.cleanup.tmp` and skipped `DatasetStatCache` invalidation | Dataset with out-of-bounds OBB row + warm `DatasetStatCache` | Label Cleanup & Stat Cache | `tests/test_v2_9_68_83_cp0202_connected_parity_and_lifecycle.py::test_sim03_label_cleanup_atomic_write_and_stat_cache_invalidation` | PASS |
| `SIM-04` / `SIM-07` | `app_lifespan` did not close `connector_registry`; 2 `os.open` sites lacked `os.close(fd)` fallback on `fdopen` error | Source guard on `api.py` & `job_lifecycle.py` | FastAPI Shutdown & Marker Writes | `tests/test_v2_9_68_83_cp0202_connected_parity_and_lifecycle.py::test_sim04_and_sim07_api_lifespan_closes_connector_registry_and_fd_cleanup` | PASS |
| `SIM-05` | Disk YOLOE Gate C evaluated raw `mask_xy` with pre-mapping `delta_t_c`; summary omitted prompt retention counts | Real flat & sharp PNG rasters run on BOTH in-memory & disk `run_on_orthomosaic()` | YOLOE-26 Pass 2 Disk/Memory Parity | `tests/test_v2_9_68_83_cp0202_connected_parity_and_lifecycle.py::test_sim05_yoloe_in_memory_vs_disk_path_gate_c_parity` | PASS |
| `SIM-08` | `yoloe_pass2.py` evaluated `cand.get('mask_xy') or cand.get('polygon')` on NumPy `ndarray`, crashing every real Ultralytics YOLOE mask prediction with `ValueError` | Real `np.ndarray` `mask_xy` proposal in `test_sim05` | YOLOE-26 Pass 2 Mask-to-OBB Pipeline | `tests/test_v2_9_68_83_cp0202_connected_parity_and_lifecycle.py::test_sim05_yoloe_in_memory_vs_disk_path_gate_c_parity` | PASS |
| `SIM-06` | `BackendMode='local'` could send sticky cloud model tag/URL to Ollama | 4-mode `SettingsStore` contract across `auto`/`local`/`cloud`/`hybrid` | Settings -> VLM Routing | `tests/test_v2_9_68_83_cp0202_connected_parity_and_lifecycle.py::test_sim06_vlm_backend_mode_full_four_mode_contract` | PASS |

## v2.9.68.82 (cp0201) Independent Code Audit & Sibling Bug Guards (`F-01`..`F-07`, `SIM-01`..`SIM-02`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `F-01` | `invalidate_dataset_stat_cache` locked undefined `_CACHE_LOCK` (`NameError`); `labelinspector` suppressed it | Direct call on temp dir raised `NameError` before fix | Label Inspector & DatasetStatCache | `tests/test_v2_9_68_82_cp0201_independent_audit_fixes.py::test_f01_invalidate_dataset_stat_cache_evicts_across_multiple_instances` | PASS |
| `F-02` / `SIM-02` | `int(float(token))` crashed on `inf` (`OverflowError`) and silently truncated `1.5` -> `1` in `dataset_stat_cache.py` & 3 sites in `training.py` | Label file with `inf`, `-inf`, `nan`, `1.5`, `-1`, `999` | Dataset Stat Cache & Training Split Scanner | `tests/test_v2_9_68_82_cp0201_independent_audit_fixes.py::test_f02_and_sim02_strict_yolo_class_token_parsing` | PASS |
| `F-03` | Disk-streamed YOLOE Pass 2 bypassed Gate C when `celsius_map=None` | Uniform flat RGB tile vs sharp edge tile via `_evaluate_tile_local_gate_c` | Large-Ortho YOLOE-26 Pass 2 | `tests/test_v2_9_68_82_cp0201_independent_audit_fixes.py::test_f03_yoloe_gate_c_parity_between_memory_and_disk_paths` | PASS |
| `F-04` | `BackendMode='cloud'` paired cloud provider with local `qwen3-vl:8b-instruct` model name | `SettingsStore` with `BackendMode='cloud'`, `Provider='local'`, `Model='qwen3-vl:8b-instruct'` | Cloud VLM Routing | `tests/test_v2_9_68_82_cp0201_independent_audit_fixes.py::test_f04_cloud_vlm_mode_uses_cloud_fallback_model_not_local_ollama_tag` | PASS |
| `F-05` | Per-call `ThreadPoolExecutor` & uncapped post-timeout callbacks leaked threads | Cooperative `cancel_event` timeout + 4-callback saturation probe | ConnectorRegistry Sandbox | `tests/test_v2_9_68_82_cp0201_independent_audit_fixes.py::test_f05_connector_sandbox_cooperative_cancel_and_inflight_saturation_cap` | PASS |
| `F-06` | Disk YOLOE prompt window centered on first box dropped spatially distant exemplars | 3 exemplars spread across `8192x8192` site | Disk-Streamed YOLOE Prompting | `tests/test_v2_9_68_82_cp0201_independent_audit_fixes.py::test_f06_distributed_disk_reference_canvas_preserves_dispersed_exemplars` | PASS |
| `F-07` | `os.open()` ran before `opener.open()`, leaking fd on network error | Failing mock opener + `os.open` spy | Audited HTTPS Downloads | `tests/test_v2_9_68_82_cp0201_independent_audit_fixes.py::test_f07_download_helper_does_not_leak_fd_or_temp_file_when_open_fails` | PASS |
| `SIM-01a..e` | 5 sibling undefined-global `NameError` bugs (`sha256_file`, `staged_dir`, `uuid`, 2x `load_legacy_v1_class_map`) | Whole-repo `symtable` global resolution scan across all prod `.py` | ONNX Export, Fused Grayscale Make Data, Legacy v1 Inference/Store | `tests/test_v2_9_68_82_cp0201_independent_audit_fixes.py::test_sim01_zero_undefined_module_globals_across_production_codebase` | PASS |

## v2.9.68.80 (cp0199) API Route Parity & Settings API-Connection Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-199-API-01` | `GET /api/v1/annotation/inspect` called at `index.html:16367, 23689` returned 404 | UI-to-backend route parity scanner (`0` unmatched routes across 303 endpoints) + AST route check in `annotation.py` | Feedback Zoom Modal & Review Raster Sync | Isolated check (`cp0199`) | PASS |
| `HR-199-SET-01` | `AI_COPILOT` lacked `BaseUrl`/`local` in Settings and ignored saved BaseUrl in `ai_provider.py` | Isolated `SettingsStore` + `ai_provider.configured_providers(target='copilot')` test with custom gateway, local Ollama, and loopback-bypass on cloud Gemini | Settings -> AI Advisor API Connections | Isolated quicktest (`cp0199`) | PASS |
| `HR-199-SET-02` | `VLM` lacked `BackendMode` (`hybrid` Local->Cloud failover) and Anthropic Claude preset in Settings | Isolated `SettingsStore` + `ai_provider.configured_vlm_only_providers()` test confirming `BackendMode='hybrid'` returns `[Provider('local',...), Provider('gemini',...)]` & `BackendMode='cloud'` bypasses loopback URL | Settings -> VLM API Connections | Isolated quicktest (`cp0199`) | PASS |

## v2.9.68.79 (cp0198) Full-Access MCP Parent-Folder & Source-Editing Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-198-MCP-01` | Embedded remote MCP `REMOTE_TOOLS` stripped `solarpv_delete_data_file`, `solarpv_delete_source_file`, `solarpv_reload_workers`, `solarpv_run_all_tests`, `solarpv_get_system_logs` | Isolated `REMOTE_TOOLS` membership assertion (69 tools; preserves all 47 prior tools) | Remote/Embedded `/mcp` Full Access | Isolated quicktest (`cp0198`) | PASS |
| `HR-198-MCP-02` | Parent-folder data tools rejected `.py`/`.html`/`.js`/`.bat`/`.ps1` files & falsely blocked `secret_store.py` | Isolated CRUD test on `.py`, `.html`, `secret_store.py`, invalid `.py` AST rejection, and `.env`/`.key` rejection inside `DataParentFolder` | MCP Parent-Folder Access | Isolated quicktest (`cp0198`) | PASS |
| `HR-198-MCP-03` | `write_mcp_data_file` lacked surgical patch & `read_mcp_data_metadata_file` lacked line-slicing; `app_root` blocked in full jail | Isolated line-slice read + `search_text`/`replace_text` patch + full-mode `app_root` allowed & `outside_folder` blocked | MCP Parent-Folder & Source Editing | Isolated quicktest (`cp0198`) | PASS |

## v2.9.68.78 (cp0197) Independent Sweep #1 Guards (`SWP1-01..05`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `SWP1-01` | `_shutdown_runtime()` left `_GLOBAL_SITE_PREFETCHER` running | Isolated `_shutdown_runtime` check | Inference Worker Shutdown | Isolated check (`cp0197`) | PASS |
| `SWP1-02` | `resume_interrupted()` wiped custom `target_precision`/`target_recall` & `goal_steering` | Isolated `attach_session(preserve_existing_steering=True)` quicktest | Interrupted Scheduler Resume | Isolated quicktest (`cp0197`) | PASS |
| `SWP1-03` | `write_geojson_streaming` allowed `orjson` to emit `null` for `NaN`/`Inf` | Isolated `write_geojson_streaming` `float('nan')`/`float('inf')` ValueError quicktest | GeoJSON Export | Isolated quicktest (`cp0197`) | PASS |
| `SWP1-04` | `ONNXRuntimeOBBAdapter` omitted `use_io_binding` kwarg | Isolated `ONNXRuntimeOBBAdapter(..., use_io_binding=True)` check | ONNX GPU Inference | Isolated quicktest (`cp0197`) | PASS |
| `SWP1-05` | 10 heavy async MCP tools ran blocking `service.*` on event loop; `label` kwarg risked collision | Static/AST check (`11/11` heavy async MCP tools) + `run_with_mcp_keepalive` forwarding `label` kwarg to wrapped fn | Remote/Local MCP | Isolated quicktest (`cp0197`) | PASS |

## v2.9.68.77 (cp0196) `REV33-PERF-01` Batch 2 Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REV33-PERF-01C` | ONNXDetector lacked TensorRT FP16 EP and GPU IO Binding | Isolated mock-ORT TensorRT FP16 + IO Binding quicktest (`auto` stays CUDA-first; explicit TensorRT enables `trt_fp16_enable`; IO Binding executes & falls back safely) | ONNX CUDA/TensorRT Inference | Isolated quicktest (`cp0196`) | PASS |
| `REV33-PERF-01D` | Multi-site batch worker waited synchronously on Site N+1 GeoTIFF inspect after Site N GPU pass | 3-site CPU/GPU overlap benchmark (`602.8ms -> 444.8ms`, `-26.2%` wall time, identical outputs) | Multi-Site Batch Inference Worker | Isolated benchmark (`cp0196`) | PASS |

## v2.9.68.76 (cp0195) `REV33-PERF-01` Radiometry & Streaming GeoJSON Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REV33-PERF-01A` | Per-detection full-frame `(H,W)` boolean mask allocation & serial radiometry | 120 rotated OBBs on 1600×1600 float32 array (`469.7ms -> 51.3ms`, exact value parity) | Raw & Reflectance-Map Radiometry | Isolated benchmark & parity (`cp0195`) | PASS |
| `REV33-PERF-01B` | Large GeoJSON exports built one huge indented string in RAM | 5,000-feature GeoJSON streaming benchmark (`441.4ms -> 394.8ms`, `-59.5%` bytes, SHA-256 verified) | Reviewed GeoJSON Export | Isolated benchmark & parity (`cp0195`) | PASS |

## v2.9.68.75 (cp0194) `REV33-COPILOT-01` Goal-Driven `>= 70%` P/R Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REV33-COPILOT-01` | Copilot stopped/transitioned on mAP alone without checking `>=70%` P & R or steering conservative/noisy runs | Isolated quicktest: `P=0.88/R=0.45` stays active + steers `cls_pw=1.55`/`mosaic=0.85`; `P=0.48/R=0.82` steers `cls_pw=1.0`/`cls=0.65`; `P=0.76/R=0.74` converges; legacy `P=None/R=None` stays 100% compatible | Autonomous Sequence Copilot & MCP | Isolated quicktest (`cp0194`) | PASS |

## v2.9.68.74 (cp0193) `REV33-MCP-01` Timeout & Keepalive Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REV33-MCP-01` | Heavy MCP endpoints hit 30s timeout; blocking sync calls froze asyncio loop with 0 keepalive heartbeats; reverse proxy buffered `/mcp` | Isolated quicktests: heavy POST `>=300s` & GET retry on transient `TimeoutError` + `run_with_mcp_keepalive` progress ticks + `_with_keepalive_headers` | Local/Remote MCP (`stdio`, `streamable-http`, `/mcp`) | Isolated quicktest (`cp0193`) | PASS |

## v2.9.68.72 (cp0191) Independent Audit Bug-Fix Guards (`HR-191-*`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-191-P0-READLOCAL-CRASH` | DetectPage threw `ReferenceError: readLocal is not defined` on mount | Bundle-wide undefined-helper scan (`0` `readLocal` refs) + `usePersistedState` check | Detect UI | Isolated check (`cp0191`) | PASS |
| `HR-191-A1` | `labelinspector.py` imported non-existent `thermoai.training.invalidate_dataset_stat_cache` | Isolated `DatasetStatCache` + `_sync_sibling_grayscale_label` eviction quicktest | Label Inspector & DatasetStatCache | Isolated quicktest (`cp0191`) | PASS |
| `HR-191-A2` | `is_run_export_stale()` never called when listing exports | Isolated `register_export` -> `review_detection` -> `list_project_records('exports')` `stale=True` quicktest | Reviewed Exports | Isolated quicktest (`cp0191`) | PASS |
| `HR-191-A4` | Hosted SSE leaked cross-tenant jobs when `project_id` omitted | Isolated `get_multiplex_job_digest(allowed_project_ids=[p1])` quicktest | Hosted Multiplexed SSE | Isolated quicktest (`cp0191`) | PASS |
| `HR-191-A5/A6` | Disk-tiled YOLOE & runner YOLOE/Auto-VLM ignored job cancel | Isolated `cancel_check` abort quicktest (`run_automated_vlm_review_on_assets` stops immediately) | Inference Cancellation | Isolated quicktest (`cp0191`) | PASS |
| `HR-191-A7/A8/A9` | `sort_detections_deterministically` unwired; `build_ollama_domain_model` bypassed OFF gate; `enabledModules` unused in DetectPage | Isolated `VLMTrainerError` Switchboard OFF quicktest + static wiring checks | Inference, VLM Studio, Detect UI | Isolated quicktest (`cp0191`) | PASS |

## v2.9.68.71 (cp0190) Rev 3.0 Section 23 Parallelization & `CBF-05` SQL Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-190-SEC23-FUSED-GRAYSCALE-MAKEDATA` | Grayscale mirror re-read & decoded every PNG tile from disk | 32x 512px synthetic benchmark comparing legacy vs `prewritten_gray_dir` (`859.7ms -> 28.1ms`) | Make Data + Grayscale Mirror | Isolated benchmark (`cp0190`) | PASS |
| `HR-190-SEC23-CONCURRENT-AUTO-VLM` | Auto-VLM verified flagged detections strictly 1-by-1 | 16-item serial vs `max_concurrency=4` parity & timing benchmark (`493.4ms -> 127.4ms`) | Gate-D Auto-VLM Review | Isolated benchmark (`cp0190`) | PASS |
| `HR-190-SEC23-DETERMINISTIC-ORDER-AND-FAST-ZIP` | Parallel merge order & zlib level-6 overhead on pre-compressed images | Deterministic `sort_detections_deterministically` parity check + `compresslevel=1` | Parallel Inference & ZIP Export | Isolated quicktest (`cp0190`) | PASS |
| `HR-190-CBF05-07-RUNTIME-VERIFIED` | Undo updated `measurement_json` only without resetting SQLite `vlm_changed`/`vlm_action` columns | Live SQLite quicktest verifying `vlm_changed=0` & `vlm_action='reverted_by_human'` in SQLite + SSE scoping + `_grayscale` sync | Review Undo, Hosted SSE & Label Inspector | Isolated quicktest (`cp0190`) | PASS |

## v2.9.68.70 (cp0189) Rev 3.0 Section 22 Batch 2 Guards (`CBF-02..07`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `CBF-02` | Batch Process dropped YOLOE Pass 2 & Auto-VLM overrides | Static/schema parity check across `detection_actions.py` & `index.html` | Multi-Site Batch Process | Isolated check (`cp0189`) | PASS |
| `CBF-03` | Lowered per-class recall thresholds clipped by global `conf_thresh` | Isolated `InferencePipeline.effective_forward_conf_floor()` quicktest (`0.18` -> `0.18`, `0.03` clamped `0.10`) | Recall-Recovery Inference | Isolated quicktest (`cp0189`) | PASS |
| `CBF-04` | Backup ZIP dropped `modules_state.json`, `run_ledger.json`, `class_conf_thresholds.json` | Isolated `create_backup_file` + `restore_backup_file` round-trip quicktest | System Backup & Restore | Isolated quicktest (`cp0189`) | PASS |
| `CBF-05` | Undo left stale `vlm_changed=1`; no export staleness check | Isolated `undo_last_detection_action` + `is_run_export_stale` quicktest | VLM Review Undo & GeoJSON Export | Isolated quicktest (`cp0189`) | PASS |
| `CBF-06` | SSE multiplexer leaked cross-project jobs & host paths in hosted mode | Isolated `get_multiplex_job_digest(project_id=..., redact_paths=True)` quicktest | Hosted Multiplexed SSE | Isolated quicktest (`cp0189`) | PASS |
| `CBF-07` | Label Inspector edits left `_grayscale` mirror stale | Isolated `_sync_sibling_grayscale_label` save & delete quicktest | Label Inspector & Grayscale Training | Isolated quicktest (`cp0189`) | PASS |

## v2.9.68.69 (cp0188) Rev 3.0 Section 22 Batch 1 Guards (`PNP-01..05`, `CBF-01`, `CBF-08`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `PNP-01` | Option-2 crashed with `ValueError` when `raw_frame_localization` toggled OFF | AST + branch control-flow check in `inference_job_runner.py` | Option 2 Inference + Switchboard | Isolated check (`cp0188`) | PASS |
| `CBF-01` | Detached worker cached stale `modules_state.json` indefinitely | Isolated 2-instance `ConnectorRegistry` cross-process hot-reload quicktest | Detached Inference/Training Workers | Isolated quicktest (`cp0188`) | PASS |
| `PNP-02` | `copilot_supervisor`/`vlm_lora_studio`/`mcp_server`/`email_delivery` ignored OFF toggle | Isolated quicktests (`email_delivery.enabled()`, `vlm_trainer`, `api.py` 503, `training_scheduler`) | Modules Switchboard Runtime | Isolated quicktest (`cp0188`) | PASS |
| `PNP-03` | Switchboard `yoloe_pass2` ON ignored; `standalone_runner` missed `asset_path` | Isolated `standalone_runner` + `inference_job_runner` check | YOLOE Pass 2 & Standalone Runner | Isolated check (`cp0188`) | PASS |
| `PNP-04/05` | `entry_point` plugins never fired; stale `vlm.reviewed` default; missing `enabledModules` UI sync | Isolated plugin `dispatch_event()` quicktest + JS/CSS check | Plugin Bus & Settings UI | Isolated quicktest (`cp0188`) | PASS |
| `CBF-08` | Cancelled/errored YOLOE Pass-2 leaked CUDA VRAM | Isolated `YOLOEPass2Connector` error-path `_release_model_vram()` quicktest | YOLOE Pass 2 VRAM Lifecycle | Isolated quicktest (`cp0188`) | PASS |

## v2.9.68.68 (cp0187) Switchboard & YOLOE-26 Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-187-YOLOE-UI-WEIGHTS-PICKER` | Detect UI had `enable_yoloe_pass2` toggle but no `yoloe_weights_path` picker | Static JSX/CSS + isolated `YOLOEPass2Connector` mock-predictor quicktest (Gates A/B/C, `-seg-pf.pt` rejection) | Detect UI & YOLOE-26 Pass 2 | Isolated quicktest (`cp0187`) | PASS |

## v2.9.68.67 (cp0186) Consolidation & MCP/API/UI Wiring Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-186-FIX-UNIFIED-ONNX-EXPORT-CRASH` | `POST /api/v1/models/export` (`format='onnx'`) imported nonexistent `YOLO26OBBModel` & skipped QGIS Deepness/webhooks | Isolated AST + source contract check confirming `YOLO26OBBAdapter` + Deepness + `export.completed` | MCP & Unified ONNX Export | Isolated quicktest (`cp0186`) | PASS |
| `HR-186-WIRE-MCP-FULL-CAPABILITIES` | MCP tools could not pass YOLOE-26 Pass 2, Auto VLM, Recall Recovery `cls_pw`, QGIS Deepness, or `resume_interrupted_queue` | Isolated `SolarPVMCPService` mock-transport quicktest verifying exact JSON payloads sent to `/api/v1/detect`, `/api/v1/train`, `/api/v1/models/export`, `/api/v1/train/scheduler/resume-interrupted`, and `/api/v1/modules` | MCP Agent Automation | Isolated quicktest (`cp0186`) | PASS |
| `HR-186-FIX-WEBHOOK-SECRET-CLEAR` | `POST /api/v1/modules/webhooks` converted `secret=''` to `None`, preventing clearing stored HMAC secrets | Isolated quicktest verifying `None` preserves vs `''` clears | Modules Webhook API | Isolated quicktest (`cp0186`) | PASS |
| `HR-186-WIRE-QGIS-DEEPNESS-UI-TOGGLE` | Export ONNX Web UI lacked `qgis_deepness` toggle | Static JSX/JS delimiter balance + 0 missing CSS check | Export ONNX Web UI | Static JS/CSS check (`cp0186`) | PASS |

## v2.9.68.66 (cp0185) Cross-PDF Audit Reconciliation

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-185-CROSS-PDF-AUDIT-RECONCILIATION` | Full reconciliation across `cp0006`, `cp0010`, `v2.9.67.30` & `Rev 2.7` audits | 22-point source verification + clean-extraction manifest/preflight/SQLite smoke | Entire Application (`v2.9.68.66`) | Reconciliation check (`cp0185`) | PASS |

## v2.9.68.66 (cp0184) Post-`cp0182` Clean Verification Sweep #2 (`2/2` CLOSED)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-184-POST-CP0182-CLEAN-SWEEP-2-CLOSED` | Verification-only whole-codebase sweep #2 after `NEW-01..10` (`2/2` closed, `0` defects) | 6 independent probes (`244/244` static test contracts, 414 py AST/security scan, 316 routes/138 UI/101 MCP/0 CSS/Docker/PS1 parity, `NEW-02..10` runtime quicktests, preflight & ZIP SHA-256) | Entire Application (`v2.9.68.66`) | Independent sweep (`cp0184`) | PASS |

## v2.9.68.65 (cp0183) Post-`cp0182` Clean Verification Sweep #1 (`1/2`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-183-POST-CP0182-CLEAN-SWEEP-1` | Verification-only whole-codebase sweep #1 after `NEW-01..10` (`0` defects) | 6 independent probes (`244/244` static test contracts, 414 py AST/security scan, route/CSS/Docker/PS1 parity, `NEW-02..10` runtime quicktests, preflight & ZIP SHA-256) | Entire Application (`v2.9.68.65`) | Independent sweep (`cp0183`) | PASS |

## v2.9.68.64 (cp0182) Rev 2.7 Step 2 Guards (`NEW-06`..`NEW-10`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `NEW-06` | 8 prod modules read `classes_v1.json` directly instead of `load_legacy_v1_class_map()` | Isolated quicktest verifying `load_legacy_v1_class_map()` derives identical v1 hash without `classes_v1.json` + AST scan of all 8 callers | Legacy v1 Taxonomy Loading | Isolated quicktest (`cp0182`) | PASS |
| `NEW-07` | `_validate_resolved_provider_host()` failed open on `OSError` | Isolated quicktest mocking `socket.getaddrinfo` raising `OSError` and asserting `AIProviderError` | AI/VLM Outbound SSRF Guard | Isolated quicktest (`cp0182`) | PASS |
| `NEW-08` | `POST /api/v1/train/scheduler/resume-interrupted` had no UI button | Static JS delimiter & JSX route-binding check in `TrainSchedulerView` | Run Scheduler AFK Recovery | Static JS/UI check (`cp0182`) | PASS |
| `NEW-09` | Geographic lat-first CRS swap failed when `|lon| <= 90` (India/Europe/Africa) | Isolated quicktest verifying India `(13.0, 77.6)` lat-first & lon-first GSD orientation logic | Geographic GeoTIFF GSD | Isolated quicktest (`cp0182`) | PASS |
| `NEW-10` | Legacy 8-bit brightness scanners ran on default `DetectRequest`; raw `os.replace()` in `run_training_worker.py` | Isolated quicktest verifying `DetectRequest` defaults `enable_legacy_heuristic_pass2=False` + `atomic_write_json` heartbeat write + 0 non-core `os.replace()` | Default Inference Pass 2 & Training Heartbeat | Isolated quicktest (`cp0182`) | PASS |

## v2.9.68.63 (cp0181) Rev 2.7 Step 1 Guards (`NEW-02`..`NEW-05`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Check | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `NEW-02` | `/api/v1/events/stream` ran `SELECT * FROM jobs` decoding `result_json` every 1s | Isolated SQLite quicktest on `get_multiplex_job_digest(limit_active=50)` with oversized `result_json` | Unified SSE Multiplexer | Isolated quicktest (`cp0181`) | PASS |
| `NEW-03` | `ConnectorRegistry` switches & webhooks unwired in live workers/exports | Isolated quicktest verifying `is_enabled` gating + sandboxed `dispatch_event()` delivery & circuit breaker | Detection, Training, ONNX Export, Modules UI | Isolated quicktest (`cp0181`) | PASS |
| `NEW-04` | Webhooks rejected query strings, allowed hosted loopback SSRF, collided `SecretStore` keys, wiped `has_secret` on `secret=None` | Isolated quicktest: Teams query URL, hosted `127.0.0.1` reject, `a.b` vs `a_b` secret isolation, `secret=None` preserve | External Webhook Connectors | Isolated quicktest (`cp0181`) | PASS |
| `NEW-05` | `Install_Component.ps1` ignored `-SkipLock` and uninstalled ONNX without rollback backup | Static PowerShell contract check verifying mutex lock + pre-uninstall `prevOrtSpec` backup + `catch` restore | Windows ONNX/Component Installers | Static contract check (`cp0181`) | PASS |

## v2.9.68.62 (cp0180) Post-`cp0179` Independent Clean Verification Sweep #1 (`1/2`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-180-POST-CP0179-CLEAN-SWEEP-1` | Post-`cp0179` clean-pass gate requires 2 consecutive zero-defect sweeps including the 562-assertion static test-contract gate (`Rev 2.6 PEND-09 / HR-127`) | 6 independent sweeps (`562/562` static test contracts, `414` py + JSON schemas, `316` routes/`137` UI/`102` MCP/CSS/timers/RBAC, runtime subsystems, infra/Preflight/Section 19, clean-extraction ZIP smoke) | Whole Application & WS14 Static Test-Contract Integrity | Independent verification sweep #1 (`tests/` untouched per Section 19) | PASS (`1/2`) |

## v2.9.68.61 (cp0179) WS14 Static Test-Contract Remediation

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-179-WS14-STATIC-TEST-CONTRACT-REMEDIATION` | Moving `@app.*` test-runner/scheduler/Copilot decorators out of `api.py` (`cp0166`/`cp0167`) and renaming `PENDING_TASKS.md` headings (`cp0178`) broke 14 static substring assertions in 6 untouched `tests/*.py` files (`cp0081`, `cp0100`, `cp0105`, `cp0110`, `cp0117`, `cp0118`) | `1_readonly_562_static_test_contracts` (read-only AST scan of all `562` static file assertions across all `260` `tests/` files -> `562/562` PASS) + `2_ast_symtable_and_unique_route_parity` (`316` unique routes, `0` duplicates) | WS14 `pytest` Suite (`Run All Tests`), Test Runner Routes, Scheduler & Copilot Routes, Deferred-Task Doc Contract | Independent read-only static contract scanner (`tests/` untouched per Section 19) | PASS (`562/562`) |

## v2.9.68.60 (cp0178) Independent Clean Verification Sweep #2 (`2/2` — `PEND-09` CLOSED)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-178-PEND09-CLEAN-AUDIT-SWEEP-2-CLOSED` | Post-`cp0176` clean-pass gate required a second consecutive zero-defect whole-codebase sweep (`Rev 2.6 PEND-09 / HR-127`) | 6 independent sweeps (`414` py + JSON schemas, `316` routes/`137` UI/`102` MCP/CSS/timers/RBAC, OBB/`VLM-01`/Copilot `AUD-02`/Scheduler resume runtime, Docker/Caddy/CI/Bandit configs, taxonomy/connectors/preflight/Section 19, clean-extraction ZIP smoke) | Whole Application (Backend, Frontend, Security, Infra, Packaging) | Independent verification sweep #2 (`tests/` untouched per Section 19) | PASS (`2/2` CLOSED) |

## v2.9.68.59 (cp0177) Independent Clean Verification Sweep #1 (`1/2`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-177-PEND09-CLEAN-AUDIT-SWEEP-1` | Post-`cp0176` clean-pass gate requires 2 consecutive zero-defect whole-codebase sweeps (`Rev 2.6 PEND-09 / HR-127`) | 6 independent sweeps (`414` py AST/symtable/B310/atomic, `316` routes/`137` UI/`95` MCP/RBAC, `0` missing CSS/balanced JS/visibility timers, runtime taxonomy/connectors/SSRF/storage/backup, preflight/PS1/Section 19, clean-extraction ZIP smoke) | Whole Application (Backend, Frontend, Security, Storage, Packaging) | Independent verification sweep #1 (`tests/` untouched per Section 19) | PASS (`1/2`) |

## v2.9.68.58 (cp0176) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-176-PEND05-REVIEW-CANVAS-OBB-OVERLAY` | Mounting hundreds/thousands of SVG `<g>` nodes on large orthomosaics caused pan/zoom DOM thrashing (`Rev 2.6 §10.1 / PEND-05`) | `1_reviewpage_canvas_obb_virtual_table_js_css` (`reviewObbCanvasRef` `<canvas>` unselected OBB layer `>250` boxes + `svgOverlayDetections` selected-only SVG + balanced `ReviewPage` JS + `0` missing CSS) | ReviewPage Orthomosaic Map & OBB Overlay | Independent quicktest (`tests/` untouched per Section 19) | PASS |
| `HR-176-PEND05-REVIEW-VIRTUALIZED-TABLE` | ReviewPage defect table lacked fixed-row window virtualization for 10,000+ detections (`Rev 2.6 §10.2 / PEND-05`) | `1_reviewpage_canvas_obb_virtual_table_js_css` (`VIRTUAL_ROW_H=40`, `tableScrollRef`, top/bottom spacers, `Virtual scroll` toggle preserving classic pagination, hook order intact) | ReviewPage Defect Table | Independent quicktest (`tests/` untouched per Section 19) | PASS |

## v2.9.68.57 (cp0175) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-175-PEND01-IN-CODE-V1-TAXONOMY-DERIVATION` | `thermoai/config.py` required a duplicate `classes_v1.json` file on disk with no in-code derivation from `config/classes.json` (`Rev 2.6 PEND-01`) | `2_pend01_v1_derivation_and_ps1_installer` (`derive_v1_taxonomy_doc(v2) == v1_disk`, solo `classes.json` loads & derives identical v1 hash, tampered `classes_v1.json` still raises `ConfigError("preserve all legacy")`) | Taxonomy Loading, Legacy v1 Model Compatibility | Independent quicktest (`tests/` untouched per Section 19) | PASS |
| `HR-175-PEND01-UNIFIED-INSTALL-COMPONENT-PS1` | 7 Windows optional component installers lacked a unified parameterized PowerShell entrypoint (`Rev 2.6 PEND-01`) | `2_pend01_v1_derivation_and_ps1_installer` (`Install_Component.ps1` validates all 7 profiles, balanced braces, `--pip-check-only --heal`, `venv_vlm_lora`, and all 7 `.bat` scripts remain intact for untouched batch tests) | Windows Component Installation & Automation | Independent quicktest (`tests/` untouched per Section 19) | PASS |

## v2.9.68.56 (cp0174) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-174-PEND02-ATOMIC-WRITERS-WAVE2-COMPLETE` | 42 remaining inline `os.replace()` calls across 22 production modules lacked unified Windows lock-retry backoff and symlink protection (`Rev 2.6 PEND-02`) | `1_ast_symtable_zero_noncore_os_replace` (`0` raw `os.replace()` outside `thermoai/core/filesystem.py`) + `2_migrated_subsystems_runtime_and_error_contracts` (`SettingsStore`, `UIStateStore`, `Backup/Restore`, `InferenceEvidence`, `LocalObjectStorage` runtime + symlink exception contracts) | Settings, UI State, Backup/Restore, Exports, Uploads, Object Storage, Training & Inference Persistence | Independent quicktest (`tests/` untouched per Section 19) | PASS |

## v2.9.68.55 (cp0173) Audit-Driven Bug Fixes (`cp0163`–`cp0172` Audit)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-173-AUDIT-FIX-SSE-RBAC` | `GET /api/v1/events/stream` defaulted to `viewer` role in `auth.py`, exposing scheduler & Copilot state to read-only hosted viewers | `2_verify_all_6_recent_implementation_bug_fixes` (`required_role_for_request("GET", "/api/v1/events/stream") == "operator"`) | Hosted RBAC, Unified SSE Stream | Independent quicktest (`tests/` untouched per Section 19) | PASS |
| `HR-173-AUDIT-FIX-WEBHOOK-GUARDS` | Webhook registration allowed overwriting built-in `module_id`s (e.g. `yoloe_pass2`), accepted `NaN` timeouts, omitted `webhook` metadata on reload, and reported disabled ping as `"ok"` | `2_verify_all_6_recent_implementation_bug_fixes` (built-in overwrite rejected, NaN rejected, reload metadata present, disabled ping -> `ok=False, status="disabled"`, TypeError -> 422) | Modules & Connectors Switchboard, External Webhooks | Independent quicktest (`tests/` untouched per Section 19) | PASS |
| `HR-173-AUDIT-FIX-HTTP-CLIENT-ATOMIC` | `core/http_client.py:download_https_binary_atomic()` lacked symlink/reparse-point refusal, `O_NOFOLLOW` temp open, and `atomic_replace_with_retry()` | `2_verify_all_6_recent_implementation_bug_fixes` (symlink destination raises `PermissionError` before network open) | Cloudflared Desktop Installer, Outbound HTTPS Downloads | Independent quicktest (`tests/` untouched per Section 19) | PASS |
| `HR-173-AUDIT-FIX-SSE-AUTH-BACKOFF` | `subscribeUnifiedEvents()` retried infinitely on HTTP `401`/`403` for viewers or expired tokens | `1_static_symtable_css_js_and_zero_b310` (`authDeniedToken` + `401`/`403` guard + balanced JS) | Hosted Frontend SSE Multiplexer | Independent quicktest (`tests/` untouched per Section 19) | PASS |
| `HR-173-AUDIT-FIX-SCHEDULER-RESUME-TERMINAL` | `resume_interrupted()` re-ran previously `"failed"` runs and refused unstarted `"skipped"` runs when resuming a `"stopped"` queue | `2_verify_all_6_recent_implementation_bug_fixes` (Case A skips failed Run 1; Case B resumes unstarted skipped Run 1 on stopped queue) | AFK Training Scheduler Recovery | Independent quicktest (`tests/` untouched per Section 19) | PASS |
| `HR-173-AUDIT-FIX-SSE-JSON-SERIALIZE` | `routes/job_events.py` lacked `default=str` and debug logging in unified SSE snapshot loop | `2_verify_all_6_recent_implementation_bug_fixes` (`default=str` + `logger.debug` verified) | Unified SSE Stream Reliability | Independent quicktest (`tests/` untouched per Section 19) | PASS |

## v2.9.68.54 (cp0172) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-172-PEND02-ATOMIC-WRITERS-WAVE1` | 12 production modules duplicated inline temp-file + `os.replace()` blocks without unified `O_NOFOLLOW`, `fsync`, and Windows lock-retry backoff (`Rev 2.6 PEND-02`) | Independent quicktest `2_atomic_writers_and_migrated_callers` (core `atomic_write_*` + `atomic_replace_with_retry`, `allow_nan=False` rejection, symlink refusal preserving `PermissionError`/`ExportError`/`ValueError`, roundtrip checks across migrated modules; `55` -> `42` non-core `os.replace()`) | Backup, Preflight, Diagnostics, Exports, Manifest, Training Metadata/Metrics/Scheduler, VLM Trainer, ONNX Export | Independent quicktest (`tests/` untouched per Section 19) | PASS |

## v2.9.68.53 (cp0171) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-171-PEND06-UNIFIED-AUTHENTICATED-SSE-MUX` | `pollRunAlerts`, `pollLive`, and Scheduler `refreshStatus` polled REST endpoints every 3–5s even while idle because frontend had no authenticated consumer for `GET /api/v1/events/stream` (`Rev 2.6 PEND-06`) | Independent quicktest `1_ast_symtable_css_js_timers_and_sse_mux` + `2_sse_snapshot_and_ui_api_route_parity` (`subscribeUnifiedEvents` balanced JS + Bearer `fetch` stream + 3 wired consumers + `recent_terminal_sig`/`active_training_sig` + `0` missing CSS + `100%` UI->API parity) | Run Alerts, Live Training Metrics, Scheduler & Copilot Status, Hosted Auth SSE | Independent quicktest (`tests/` untouched per Section 19) | PASS |

## v2.9.68.52 (cp0170) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-170-PEND04-WEBHOOK-WIZARD-AND-SIGNED-PING` | Registered external webhook connectors were not restored as descriptors on restart, lacked encrypted HMAC secret storage, test-ping/delete APIs, and Settings UI wizard (`Rev 2.6 PEND-04`) | Independent quicktest `2_webhook_lifecycle_hmac_ping_and_pend07` (SSRF metadata URL rejected, encrypted `SecretStore` secret excluded from JSON, restart reload restores descriptor, live loopback signed ping verifies HMAC-SHA256 header, unregister removes cleanly; `0` missing CSS & balanced JS) | Plug-and-Play Modules & Connectors Switchboard, External Webhooks | Independent quicktest (`tests/` untouched per Section 19) | PASS |
| `HR-170-PEND07-HISTORY-DOCS-DEDUP` | `docs/history/release-logs/v2.1.10.68-line/` duplicated 20 historical release log filenames (`Rev 2.6 PEND-07`) | Independent quicktest `2_webhook_lifecycle_hmac_ping_and_pend07` (`v2.1.10.68-line/` removed, `ARCHIVE_NOTE.md` present, 0 test references) | Release Documentation Tree | Independent quicktest (`tests/` untouched per Section 19) | PASS |

## v2.9.68.51 (cp0169) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-169-EXTRACT-COPILOT-SUPERVISOR-ROUTER` | 10 training scheduler & Copilot endpoints bloated `api.py:create_app()` | Independent quicktest `2_router_extraction_and_baseline_parity` (all 10 routes in `routes/copilot_supervisor.py`, `0` duplicates, `100%` baseline route parity, `48/48` mypy targets) | Training Scheduler, Autonomous Copilot Supervisor | Independent quicktest (target-host pytest pending) | PASS |
| `HR-169-CONSOLIDATE-WORKSPACE-BROWSE-ROUTER` | `/api/v1/workspace/browse` lived inline in `api.py` separated from `routes/workspace.py` and had a 3-tuple vs 4-tuple `_workspace_browse_cache` type bug | Independent quicktest `2_router_extraction_and_baseline_parity` (`/api/v1/workspace/browse` in `routes/workspace.py`, 4-tuple annotation verified, `0` duplicates) | Remote Workspace Folder/File Picker | Independent quicktest (`tests/` untouched per Section 19) | PASS |

## v2.9.68.50 (cp0168) Clean Verification Sweep #2 (Post-`cp0166`, `2/2` Consecutive Clean Passes)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-2-POST-CP0166` | Post-`cp0166` independent whole-codebase clean verification sweep #2 (`2/2` consecutive clean passes) | Full AST/symtable/undefined-symbol/zero-silent-swallow/zero-B310/zero-dup-utc/security/route/MCP/UI/CSS/mypy47/CI-docsync/Docker/JSON audit + zero-omission contracts + core runtime/security quicktests (`tests/` untouched per Section 19) | Entire Application Surface (`413` `.py`, `313` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `47` mypy targets) | Independent Clean Sweep #2 probes + `tests/contracts/baseline_snapshot.json` parity | PASS (0 defects, 2/2 clean passes) |

## v2.9.68.49 (cp0167) Clean Verification Sweep #1 (Post-`cp0166`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-1-POST-CP0166` | Post-`cp0166` independent whole-codebase clean verification sweep #1 (`1/2`) | Full AST/symtable/undefined-symbol/zero-silent-swallow/zero-B310/zero-dup-utc/security/route/MCP/UI/CSS/mypy47/CI-docsync/Docker/JSON audit + zero-omission contracts + core runtime/security quicktests (`tests/` untouched per Section 19) | Entire Application Surface (`413` `.py`, `313` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `47` mypy targets) | Independent Clean Sweep #1 probes + `tests/contracts/baseline_snapshot.json` parity | PASS (0 defects, 1/2 clean passes) |

## v2.9.68.48 (cp0166) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-166-AUDITED-HTTP-CLIENT-REMOVE-B310` | `routes/system_integrations.py:1882` used unguarded `urllib.request.urlretrieve` with no timeout/size cap/redirect validation, forcing Bandit `-s B310` skip | Independent quicktest `1_ast_symtable_zero_silent_and_zero_b310` + `2_http_client_ssrf_and_test_runner_router_parity` (`0` B310 sinks across `thermoai/`, `B310` removed from `security.yml`, 6 negative SSRF/scheme cases rejected) | Cloudflared Desktop Installer, Outbound HTTPS Security, Bandit CI Gate | Independent quicktest (`tests/` untouched per Section 19) | PASS |
| `HR-166-EXTRACT-TEST-RUNNER-ROUTER` | 9 test-runner endpoints inline in `api.py:create_app()` duplicated hosted-mode `SOLARPV_ALLOW_HOSTED_TEST_RUNNER` check 3x | Independent quicktest `2_http_client_ssrf_and_test_runner_router_parity` (all 9 routes in `routes/test_runner.py`, `0` duplicates, `100%` baseline route parity, `47/47` mypy targets) | Unified Test Runner & Hosted Security | Independent quicktest (target-host pytest pending) | PASS |

## v2.9.68.47 (cp0165) Clean Verification Sweep #2 (Post-`cp0163`, `2/2` Consecutive Clean Passes)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-2-POST-CP0163` | Post-`cp0163` independent whole-codebase clean verification sweep #2 (`2/2` consecutive clean passes) | Full AST/symtable/undefined-symbol/zero-silent-swallow/zero-dup-utc/security/route/MCP/UI/CSS/JS-delimiter/mypy45/AFK-resume/SSE-mux/3-way-StatCache/aux-SQLite/CI-docsync/Docker/JSON audit + zero-omission contracts + end-to-end independent quicktests (`tests/` untouched per Section 19) | Entire Application Surface (`411` `.py`, `313` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `45` mypy targets) | Independent Clean Sweep #2 probes + `tests/contracts/baseline_snapshot.json` parity | PASS (0 defects, 2/2 clean passes) |

## v2.9.68.46 (cp0164) Clean Verification Sweep #1 (Post-`cp0163`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-1-POST-CP0163` | Post-`cp0163` independent whole-codebase clean verification sweep #1 (`1/2`) | Full AST/symtable/undefined-symbol/zero-silent-swallow/zero-dup-utc/security/route/MCP/UI/CSS/JS-delimiter/mypy45/AFK-resume/SSE-mux/3-way-StatCache/aux-SQLite/CI-docsync/Docker/JSON audit + zero-omission contracts + end-to-end independent quicktests (`tests/` untouched per Section 19) | Entire Application Surface (`411` `.py`, `313` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `45` mypy targets) | Independent Clean Sweep #1 probes + `tests/contracts/baseline_snapshot.json` parity | PASS (0 defects, 1/2 clean passes) |

## v2.9.68.45 (cp0163) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-163-SCHEDULER-AFK-RESUME-INTERRUPTED` | Interrupted multi-run scheduler queues after server restart had no resume hook and forced operators to restart completed runs from scratch | Independent quicktest `2_scheduler_resume_interrupted_and_unified_sse` (reloads interrupted 3-run queue, resumes from Run 1, skips completed Run 0, preserves Poly->Thin-Film isolation, completes Runs 1–2 & re-attaches Copilot; `tests/` untouched per Section 19) | Training Scheduler AFK Recovery, Autonomous Copilot Supervisor | Independent quicktest (target-host pytest pending) | PASS |
| `HR-163-UNIFIED-SSE-MULTIPLEXER` | No unified multiplexed SSE stream (`GET /api/v1/events/stream`) for active jobs + scheduler + Copilot updates | Independent quicktest `2_scheduler_resume_interrupted_and_unified_sse` (route registration, GZip `/events/stream` exemption, state_provider wiring & 45/45 mypy targets) | Live Job & Scheduler SSE Streaming | Independent quicktest (target-host FastAPI/pytest pending) | PASS |

## v2.9.68.44 (cp0162) Clean Verification Sweep #1 (Post-`cp0161`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-1-POST-CP0161` | Post-`cp0161` independent whole-codebase clean verification sweep #1 (`1/2`) | Full AST/symtable/undefined-symbol/zero-silent-swallow/zero-dup-utc/security/route/MCP/UI/CSS/JS-delimiter/mypy44/3-way-StatCache/aux-SQLite/CI-docsync/Docker/JSON audit + zero-omission contracts + end-to-end independent quicktests (`tests/` untouched per Section 19) | Entire Application Surface (`411` `.py`, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `44` mypy targets) | Independent Clean Sweep #1 probes + `tests/contracts/baseline_snapshot.json` parity | PASS (0 defects, 1/2 clean passes) |

## v2.9.68.43 (cp0161) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-161-THREE-WAY-DATASET-STAT-CACHE` | `DatasetStatCache` was wired only in `training_scheduler.py`, leaving `dataset_index.py` and `prepare_virtual_dataset()` uncached across restarts | Independent quicktest `2_shared_stat_cache_three_way_and_utility_dedup` (`DatasetIndexService.scan()` writes `cache/dataset_stat_cache.json` with `class_counts`, reloaded identically; `training.py` persists/flushes SHA-256; `tests/` untouched per Section 19) | Dataset Indexing, Virtual Dataset Preparation, Copilot Validation Class Counts | Independent quicktest (target-host pytest pending) | PASS |
| `HR-161-CORE-TIME-AND-HASH-DEDUP` | 4 duplicate `_utc_now_iso` functions and 4 duplicate SHA-256 file hashers across production modules | Independent quicktest `2_shared_stat_cache_three_way_and_utility_dedup` (`0` duplicate `def _utc_now_iso`, identity checks for all canonical aliases) | Core Time & Hashing Utilities | Independent quicktest (`tests/` untouched per Section 19) | PASS |

## v2.9.68.42 (cp0160) Clean Verification Sweep #2 (Post-`cp0158`, `2/2` Consecutive Clean Passes)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-2-POST-CP0158` | Post-`cp0158` independent whole-codebase clean verification sweep #2 (`2/2` consecutive clean passes) | Full AST/symtable/undefined-symbol/zero-silent-swallow/security/route/MCP/UI/CSS/JS-delimiter/mypy44/aux-SQLite/CI-docsync/Docker/JSON audit + zero-omission contracts + end-to-end independent quicktests across all `cp0130`–`cp0158` subsystems (`tests/` untouched per Section 19) | Entire Application Surface (`411` `.py`, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `44` mypy targets) | Independent Clean Sweep #2 probes + `tests/contracts/baseline_snapshot.json` parity | PASS (0 defects, 2/2 clean passes) |

## v2.9.68.41 (cp0159) Clean Verification Sweep #1 (Post-`cp0158`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-1-POST-CP0158` | Post-`cp0158` independent whole-codebase clean verification sweep #1 (`1/2`) | Full AST/symtable/undefined-symbol/zero-silent-swallow/security/route/MCP/UI/CSS/JS-delimiter/mypy44/aux-SQLite/CI-docsync/Docker/JSON audit + zero-omission contracts + end-to-end independent quicktests (`tests/` untouched per Section 19) | Entire Application Surface (`411` `.py`, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `44` mypy targets) | Independent Clean Sweep #1 probes + `tests/contracts/baseline_snapshot.json` parity | PASS (0 defects, 1/2 clean passes) |

## v2.9.68.40 (cp0158) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-158-UNIFIED-AUX-SQLITE-30S-WAL` | 7 auxiliary SQLite modules used inconsistent 5s/10s `sqlite3.connect()` timeouts without `busy_timeout=30000`, `WAL`, or `synchronous=NORMAL` | Independent quicktest `2_unified_auxiliary_sqlite_30s_wal` (verifies `busy_timeout=30000`, `WAL`, `foreign_keys`, round-trip writes & `0` raw `sqlite3.connect` across all 7 modules; `tests/` untouched per Section 19) | Co-Pilot Action Ledger, Annotation Export Index, Email Outbox, VLM Review Ledger, VLM Chat/Pending Actions, Diagnostics, MBTiles Ingest | Independent quicktest (target-host pytest pending) | PASS |

## v2.9.68.39 (cp0157) Clean Verification Sweep #2 (Post-`cp0155`, `2/2` Consecutive Clean Passes)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-2-POST-CP0155` | Post-`cp0155` independent whole-codebase clean verification sweep #2 (`2/2` consecutive clean passes) | Full AST/symtable/undefined-symbol/zero-silent-swallow/security/route/MCP/UI/CSS/JS-delimiter/mypy43/CI-docsync/Docker/JSON audit + zero-omission contracts + end-to-end independent quicktests across all `cp0130`–`cp0155` subsystems (`tests/` untouched per Section 19) | Entire Application Surface (`410` `.py`, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `43` mypy targets) | Independent Clean Sweep #2 probes + `tests/contracts/baseline_snapshot.json` parity | PASS (0 defects, 2/2 clean passes) |

## v2.9.68.38 (cp0156) Clean Verification Sweep #1 (Post-`cp0155`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-1-POST-CP0155` | Post-`cp0155` independent whole-codebase clean verification sweep #1 (`1/2`) | Full AST/symtable/undefined-symbol/zero-silent-swallow/security/route/MCP/UI/CSS/JS-delimiter/mypy43/CI-docsync/Docker/JSON audit + zero-omission contracts + end-to-end independent quicktests (`tests/` untouched per Section 19) | Entire Application Surface (`410` `.py`, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors, `43` mypy targets) | Independent Clean Sweep #1 probes + `tests/contracts/baseline_snapshot.json` parity | PASS (0 defects, 1/2 clean passes) |

## v2.9.68.37 (cp0155) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-155-TAXONOMY-MANIFEST-COMPLETE` | `reference/yoloe_thermal_prompts/manifest.json` omitted C-Si Priority 3 & several Priority 1/2/Thin-Film classes and used non-canonical spellings (`cracked_module`, `center_brace_hot`) | Independent quicktest `2_manifest_taxonomy_and_geojson_enrichment` (verifies 100% alignment with `config/classes.json` + C-Si Priority 3 & Thin-Film `centre_brace_hot` GeoJSON remediation) | YOLOE Pass-2 Reference Bank, Auto-VLM Prompts, GeoJSON Remediation Enrichment | Independent quicktest (`tests/` untouched per Section 19) | PASS |
| `HR-155-MYPY-43-AND-CI-DOCSYNC` | `pyproject.toml` `[tool.mypy]` covered only 28 files; `ci.yml` lacked a doc-sync gate; `docs/CANONICAL_DOCS_INDEX.md` stuck at `v2.9.67.96` | Independent quicktest `3_mypy43_targets_and_ci_docsync_gate` (verifies 43/43 mypy paths exist + CI doc-sync check present + version sync) | CI Static Quality Gate, Release Hygiene | Independent quicktest (target-host `mypy` run pending) | PASS |

## v2.9.68.36 (cp0154) Clean Verification Sweep #2 (Post-`cp0152`, `2/2` Consecutive Clean Passes)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-2-POST-CP0152` | Post-`cp0152` independent whole-codebase clean verification sweep #2 (`2/2` consecutive clean passes) | Full AST/symtable/undefined-symbol/zero-silent-swallow/security/route/MCP/UI/CSS/JS-delimiter/Docker/JSON audit + zero-omission contracts + end-to-end independent quicktests across all `cp0130`–`cp0152` subsystems (`tests/` untouched per Section 19) | Entire Application Surface (`410` `.py`, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors) | Independent Clean Sweep #2 probes + `tests/contracts/baseline_snapshot.json` parity | PASS (0 defects, 2/2 clean passes) |

## v2.9.68.35 (cp0153) Clean Verification Sweep #1 (Post-`cp0152`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-1-POST-CP0152` | Post-`cp0152` independent whole-codebase clean verification sweep #1 (`1/2`) | Full AST/symtable/undefined-symbol/zero-silent-swallow/security/route/MCP/UI/CSS/JS-delimiter/Docker/JSON audit + zero-omission contracts + end-to-end independent quicktests (`tests/` untouched per Section 19) | Entire Application Surface (`410` `.py`, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors) | Independent Clean Sweep #1 probes + `tests/contracts/baseline_snapshot.json` parity | PASS (0 defects, 1/2 clean passes) |

## v2.9.68.34 (cp0152) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-152-WORKSPACE-BROWSE-INCLUDE-FILES` | `GET /api/v1/workspace/browse` returned only directories, hiding `.tif`/`.pt`/`.geojson` files in remote file picker after `cp0149` | Independent quicktest `2_fix1_fix2_fix3_end_to_end` (`include_files: bool = False`, `is_regular_nonsymlink_file`, UI `include_files=1`) | Remote File Picker, Workspace Browse API | Independent quicktest (target-host pytest/Node pending) | PASS |
| `HR-152-PER-CLASS-CONF-FLOOR` & `HR-152-DISK-YOLOE-LOCAL-PROMPT-REF` | `adapter.predict(conf=request.conf)` dropped recall-recovered detections `< request.conf` before per-class filter; disk YOLOE passed full-ortho prompt bboxes against top-left `refer_tile` | Independent quicktest `2_fix1_fix2_fix3_end_to_end` (`run_orthomosaic` keeping class 5 at `0.19 >= 0.18` while filtering class 1 at `0.28 < 0.35`; disk YOLOE local prompt bounds verified inside `refer_tile`) | Pass-1 Recall Recovery, Disk-Streaming YOLOE Pass-2 | Independent quicktest (target-host pytest/CUDA pending) | PASS |
| `HR-152-ZERO-SILENT-SWALLOWS-REPO-WIDE` | `83` silent `except ...: continue` handlers remained across `41` prod Python files | Independent AST/symtable probe `1_whole_repo_zero_silent_swallows_ast_symtable` (`0` bare `except`, `0` silent `pass`, `0` silent `continue` across all `151` prod `.py` files) | All 151 Production Python Modules | Independent AST/symtable sweep (`tests/` untouched per Section 19) | PASS |

## v2.9.68.33 (cp0151) Clean Verification Sweep #1 (Post-`cp0150`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-1-POST-CP0150` | Post-fix independent whole-codebase clean verification sweep #1 after Bugs #1–#4 & `cp0150` | Full AST/symtable/undefined-symbol/silent-continue/security/route/MCP/UI/CSS/JS-delimiter/Docker/JSON audit + zero-omission contracts + Bugs #1–#4 & `cp0150` independent quicktests (`tests/` untouched per Section 19) | Entire Application Surface (`410` `.py`, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors) | Independent Clean Sweep #1 probes + `tests/contracts/baseline_snapshot.json` parity | PASS (0 defects, 1/2 clean passes) |

## v2.9.68.32 (cp0150) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-150-SHARED-DATASET-STAT-CACHE` | Repeated dataset scans & scheduler lookups lacked a shared persisted `(path, mtime_ns, size, sha256, class_counts)` stat cache | Independent quicktest `2_shared_dataset_stat_cache` (verifies persistence, O(1) hit, automatic mtime/size invalidation, and `training_scheduler.py` wiring; `tests/` untouched per Section 19) | Dataset Scanning, Copilot Validation Class Counts, Training Scheduler | Independent quicktest (target-host pytest pending) | PASS |
| `HR-150-AUTH-SSE-AND-VIEWPORT-CULL` | Hosted-token sessions fell back to 1.5s polling instead of SSE (`WEB-06`); Review SVG rendered all off-screen polygons on 1k–10k+ detection sites | Independent quicktest `3_frontend_auth_sse_viewport_cull_and_css` (verifies Bearer `fetch()` SSE stream, balanced JS delimiters, `+15%` viewport culling `>250`, and `0` missing CSS) | Hosted SSE Lifecycle, Large-Site Review Map Rendering | Independent quicktest (target-host pytest/Node pending) | PASS |

## v2.9.68.31 (cp0149) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-149-BUG3-RECALL-OBB-GSD-WIRING` | `recall_recovery.py` helpers unwired from Copilot/training/inference; `obb.py:polygon_to_xywha` used raw non-hull vertices; `gsd.py` ignored `crs.axis_info` | Independent quicktest `2_bug3_recall_obb_gsd_live_wiring` (concave L-poly OBB fit, axis-aware geographic GSD, Copilot `cls_pw=1.45`/`warmup=0.5`, sibling `class_conf_thresholds.json` inference filtering; `tests/` untouched per Section 19) | OBB Geometry, Geographic GSD, Copilot Fine-Tuning, Virtual Dataset Prep, Pass-1 Inference | Independent quicktest (target-host pytest pending) | PASS |
| `HR-149-BUG4-FRONTEND-PRESETS-CONFIRM-BROWSE` | Missing Cloud VLM presets & `FallbackToCopilotKey`; `window.confirm()` in Review; `browseProjectPath` still called `/api/v1/system/mcp-source/project-files` | Independent quicktest `3_bug4_fallback_key_cloud_presets_confirm_and_browse` (`FallbackToCopilotKey` isolation/reuse, 0 `window.confirm(`, `/api/v1/workspace/browse`, 0 missing CSS) | Settings VLM Presets, Key Isolation, Review UX, Workspace Browser | Independent quicktest (target-host pytest/Node pending) | PASS |

## v2.9.68.30 (cp0148) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-148-BUG1-MULTIMODAL-VLM-CROPS-UNDO-GEOJSON` | `build_default_auto_vlm_verifier()` sent text-only JSON without thermal pixels; `persist_inference_result()` failed `CHECK` constraint on `"vlm_auto_reclassified"`; Auto-VLM wrote no `review_events` for 1-click Undo and did not directly register `<site>_reviewed.geojson` | Independent quicktest `2_bug1_multimodal_vlm_crops_and_sqlite_undo` (verifies `[ORTHO + RAW]` JPEG data URIs, `<think>` stripping, SQLite `CHECK`-safe persistence, `record_auto_vlm_review_events()`, and `undo_last_detection_action()`; `tests/` untouched per Section 19) | Auto VLM Review, SQLite Persistence & Review Undo, GeoJSON Export | Independent quicktest (target-host pytest pending) | PASS |
| `HR-148-BUG2-YOLOE-TILED-DISK-STREAMING` | `YOLOEPass2Connector` ran un-tiled full-image `predict()` and skipped whenever orthomosaic exceeded RAM cache (`image_rgb=None`) | Independent quicktest `3_bug2_yoloe_tiled_sweep_and_disk_streaming` (`2500×2000` -> `>=6` `1024×1024` tiles; `1400×1400` disk-streaming with `image_rgb=None` -> `4` tiles + exact offset remapping) | YOLOE-26 Pass-2, Large Multi-GB Orthomosaics | Independent quicktest (target-host pytest/CUDA pending) | PASS |

## v2.9.68.29 (cp0147) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-147-VLM-GATE-DOUBTFUL-ONLY-AND-SMART-UI` | No selectable `doubtful_only` gate mode in schema/runner/Settings/Detect UI; Detect UI did not send `auto_vlm_review`, `auto_vlm_gate_mode`, or `enable_yoloe_pass2` | Independent quicktest `2_vlm_gate_modes_smart_doubtful_all_behavior` (`doubtful_only`=2/4, `smart`=3/4, `all`=4/4) + `3_frontend_detect_ui_vlm_gate_and_css_parity` (`0` missing CSS; `tests/` untouched per Section 19) | Auto VLM Review, SettingsStore, Detect UI, Standalone Runner | Independent quicktest (target-host pytest/Node pending) | PASS |

## v2.9.68.28 (cp0146) Clean Verification Sweep #2 (Post-`cp0144`, `2/2` Consecutive Clean Passes)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-2-POST-CP0144` | Independent whole-codebase clean verification sweep #2 (`2/2` consecutive clean passes post-`cp0144`) | Full AST/symtable/undefined-symbol/silent-continue/security/route/MCP/UI/CSS/Docker/JSON audit + zero-omission contracts + Auto VLM smart gate & IEC Severity 3 + runtime/pool/secret/connector/standalone quicktests (`tests/` untouched per Section 19) | Entire Application Surface (`409` `.py`, `311` routes, `95` MCP links, `136` UI routes, `743` CSS selectors) | Independent Clean Sweep #2 probes + `tests/contracts/baseline_snapshot.json` parity | PASS (0 defects, 2/2 clean passes) |

## v2.9.68.27 (cp0145) Clean Verification Sweep #1 (Post-`cp0144`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-1-POST-CP0144` | Independent whole-codebase clean verification sweep #1 after `cp0143`–`cp0144` enhancements | Full AST/symtable/undefined-symbol/silent-continue/security/route/MCP/UI/CSS/JS-delimiter/Docker/JSON audit + zero-omission contracts + 9 self-contained runtime quicktests (`tests/` untouched per Section 19) | Entire Application Surface (`409` `.py`, `311` routes, `95` MCP links, `136` UI routes, `743` CSS selectors) | Independent Clean Sweep #1 probes + `tests/contracts/baseline_snapshot.json` parity | PASS (0 defects, 1/2 clean passes) |

## v2.9.68.26 (cp0144) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-144-UI-MODULES-SWITCHBOARD` & `VLM-03-UI` | Backend `/api/v1/modules` had no Settings UI toggle panel and Review table lacked a filterable `VLM Change` badge column | Independent static UI/CSS/route parity probe `2_frontend_modules_vlm_col_css_and_route_parity` (`0` missing CSS, `136/136` UI routes matched) | Settings UI, Review Table, Module Switchboard | Independent quicktest (target-host pytest/Node pending) | PASS |
| `HR-144-SILENT-CONTINUE-TELEMETRY` | 21 `except ...: continue` handlers silently swallowed exceptions across 5 core pipeline modules | Independent AST/symtable probe `1_ast_symtable_undefined_and_silent_continue` (`0` silent `continue` in all 5 modules) | API, Inference, GeoJSON Import, Raw Registration, Chunked Uploads | Independent quicktest (target-host pytest pending) | PASS |

## v2.9.68.25 (cp0143) Independent Verification Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-143-ORTHO-RAM-CAP-AND-EVICT` | `_try_preload_orthomosaic_in_memory()` ignored `SOLARPV_ORTHO_RAM_CACHE_MAX_MB` and left cached multi-GB orthomosaics allocated during training / VLM LoRA | Independent quicktest `2_ortho_ram_cache_cap_and_eviction` (`tests/` untouched per Section 19) | Orthomosaic RAM Cache, PyTorch Training, VLM LoRA | Independent quicktest (target-host pytest pending) | PASS |
| `HR-143-LIVE-YOLOE-VLM-WIRING` | `inference_job_runner.py` passed `image_rgb=None` to `YOLOEPass2Connector` and returned `async_vlm_deferred_to_review` instead of calling configured VLM provider | Independent quicktest `3_live_auto_vlm_verifier_and_yoloe_plumbing` with mocked `ai_provider.chat` | YOLOE-26 Pass-2, Automated Gate-D VLM Review | Independent quicktest (target-host pytest pending) | PASS |
| `HR-143-IEC62446-GEOJSON-REMEDIATION` | GeoJSON exports omitted IEC 62446 `iec_severity_level` (`Delta-T > 40 C -> 3`) and SenseHawk `remediation_recommendation` | Independent quicktest `4_iec_severity_and_remediation_geojson` (`44.5 C` hotspot & `14.0 C` string) | GeoJSON Export, O&M Reporting | Independent quicktest (target-host pytest pending) | PASS |

## v2.9.68.24 (cp0142) Clean Verification Sweep #2 (`2/2` Consecutive Clean Passes)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-2` | Independent whole-codebase clean verification sweep #2 (`2/2` consecutive clean passes post-`cp0140`) | Independent AST/symtable/undefined-symbol/security/route/MCP/UI/CSS/Docker/JSON audit + zero-omission baseline contract parity + 9 self-contained runtime quicktests (repo test suite untouched) | Entire Application Surface (`409` `.py`, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors) | Independent Clean Sweep #2 probes + `tests/contracts/baseline_snapshot.json` parity | PASS (0 defects, 2/2 clean passes) |

## v2.9.68.23 (cp0141) Clean Verification Sweep #1 (Post-`cp0140`)

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-1` | Independent whole-codebase clean verification sweep #1 after `cp0140` P0 fix | Full static AST/symtable/undefined-symbol/security/route/MCP/UI/CSS/Docker/JSON sweep + zero-omission contracts + `cp0130`–`cp0140` & legacy regression suites | Entire Application Surface (`409` `.py`, `311` routes, `95` MCP links, `135` UI routes, `743` CSS selectors) | `tests/test_zero_omission_contracts.py` + `tests/test_v2_9_58_1_startup_and_symtable_scope_guard.py` + `tests/test_v2_9_68_22_cp0140_runner_method_and_css_fix.py` + full targeted suite | PASS (0 defects) |

## v2.9.68.22 (cp0140) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-140-P0-INFERENCE-RUNNER-METHOD-BINDING` | `cp0133` patch indented `_VLM_HIGH_CONFUSION_CLASSES` inside `InferenceJobRunner` and detached `def run_detection_job(self, ...)` to module level (symtable NameError + missing method on runner) | `hasattr(InferenceJobRunner, "run_detection_job")` + `create_inference_runtime()` + whole-repo symtable/AST undefined-name scans (`test_v2_9_58_1`, `test_v2_9_68_9_cp0104`) | All Detection & Inference Jobs, Headless Worker Runtime, VLM Review | `tests/test_v2_9_68_22_cp0140_runner_method_and_css_fix.py::test_cp0140_inference_job_runner_method_binding_and_vlm_module_scope` | PASS |
| `HR-140-CSS-MAX-W-92` | `.max-w-[92%]` missing from inline `<style>` in `thermoai/web/index.html` (`test_v2_9_67_33` failure) | Inline `<style>` check + full `test_v2_9_67_33` CSS contract scan | Web UI Styling, Frontend CI Gate | `tests/test_v2_9_68_22_cp0140_runner_method_and_css_fix.py::test_cp0140_max_w_92_css_utility_present` | PASS |

## v2.9.68.21 (cp0139) Clean Verification Sweep #1

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-127-CLEAN-PASS-1` | Independent whole-codebase clean verification sweep #1 after `cp0130`–`cp0138` implementation wave | Full static AST/symtable/security/route/MCP/UI/CSS/Docker/JSON sweep + zero-omission contract gate + `cp0130`–`cp0138` & legacy regression suite | Entire Application Surface (`408` `.py`, `311` routes, `95` MCP links, `135` UI routes, `745` CSS selectors) | `tests/test_zero_omission_contracts.py` + `tests/test_v2_9_68_20_cp0138_calc01_tiles_and_audit_pass1.py` + full offline suite | PASS (0 defects) |

## v2.9.68.20 (cp0138) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `CALC-01` & `SEC-03-SWEEP` | `tiles/info` omitted `virtual_size`/`padded_*`, `/coordinates` omitted pixel-center affine coordinates, tiles lacked `ETag`/fast PNG level; 5 user-facing raster modules still called raw `rasterio.open()` | Static & contract checks across `raster_preview.py`, `raster_cache.py`, `negative_samples.py`, `ingest.py`, `chunked_uploads.py` | XYZ Tile Pyramid, Pixel Coordinate Lookup, Raster Ingest Security | `tests/test_v2_9_68_20_cp0138_calc01_tiles_and_audit_pass1.py::test_calc01_tile_pyramid_metadata_etag_and_sec03_rasterio_open_sweep` | PASS |
| `CP0138-STATIC-PASS1` | Whole-codebase hygiene & security regression risk across 150 prod Python files | Full AST/symtable/hygiene sweep (`bare_except`, `silent_pass`, `untimed_subproc`, `torch.load`, `yaml.load`, `mutable_defaults`) | All 150 Production Python Modules | `tests/test_v2_9_68_20_cp0138_calc01_tiles_and_audit_pass1.py::test_whole_codebase_static_security_and_hygiene_pass1` | PASS |

## v2.9.68.19 (cp0137) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `SEC-04` | Encrypted API keys lacked key-version headers (`v1:`) and zero-downtime dual-key rotation | `SecretStore` `v1:` write, `rotate_key()` -> `v2:` with `v1:` decrypt during transition, and legacy raw Fernet key migration | SecretStore, AI/VLM Key Persistence & Rotation | `tests/test_v2_9_68_19_cp0137_contracts_recall_and_sec04.py::test_sec04_versioned_secret_store_dual_key_rotation_and_legacy_compat` | PASS |
| `CP0137-RECALL-RECOVERY` | No codified asymmetric `cls_pw=1.45` / 10% hard-neg cap / per-class threshold calibration export (`class_conf_thresholds.json`) | `cap_hard_negative_tile_count(900, 500)`, `recommend_warm_finetune_hparams()`, `calibrate_per_class_conf_thresholds()`, `write_classwise_metrics()` | Training Recall Recovery, Validation Export, Inference Calibration | `tests/test_v2_9_68_19_cp0137_contracts_recall_and_sec04.py::test_recall_recovery_helpers_and_class_conf_thresholds_export` | PASS |
| `CP0137-ZERO-OMISSION` | Refactors lacked an automated frozen baseline contract check for routes, MCP tools, SQLite columns, settings keys, and 41 classes | `tests/contracts/baseline_snapshot.json` parity verification across all 5 contract surfaces | Whole-App API, MCP, SQLite, Settings, Taxonomy | `tests/test_zero_omission_contracts.py` | PASS |

## v2.9.68.18 (cp0136) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `WEB-03` | 7 UI annotation/label route literals flagged as potentially unmatched in static OpenAPI scan | Whole-tree router discovery (`334` routes) vs all `135` static `/api/v1/*` strings in `index.html` | Web UI -> FastAPI Route Parity | `tests/test_v2_9_68_18_cp0136_frontend_core_and_rad01.py::test_web03_zero_unmatched_ui_api_routes_across_all_routers` | PASS |
| `WEB-04` & `WEB-05` | Sequence Copilot banner displayed stale Helium `50` RPD without RPM/`model_used`; 12 `setInterval` timers polled hidden background tabs | `index.html` Copilot banner + all 12 `setInterval` `isTabVisible()` gates + full CSS parity scan | Sequence Tab UX, Browser Background Polling, CSS Parity | `tests/test_v2_9_68_18_cp0136_frontend_core_and_rad01.py::test_web04_web05_copilot_banner_visibility_gated_timers_and_zero_missing_css` | PASS |
| `CP0136-CORE-UTILS` & `RAD-01` | Scattered atomic writers lacked unified `O_NOFOLLOW`/`fsync`/Windows retry; 8-bit RGB lacked explicit radiometric metadata verifier and IEC 62446 `>40 C` severity helper | Atomic write symlink rejection + SHA-256 parity + 8-bit RGB / float32 / uint16 metadata checks + `classify_iec_62446_severity(40.1)` | Atomic Persistence, Radiometry, IEC 62446 Severity | `tests/test_v2_9_68_18_cp0136_frontend_core_and_rad01.py::test_core_atomic_io_hashing_time_and_rad01_radiometric_guards` | PASS |

## v2.9.68.17 (cp0135) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `CP0135-CONNECTOR-REGISTRY` | Optional modules lacked lazy ON/OFF switchboard, circuit-breaker sandbox, SSRF-checked webhooks, and `/api/v1/modules` RBAC | `ConnectorRegistry` lazy toggle persistence, 2-failure circuit breaker + cooldown recovery, `.nip.io` webhook rejection, `GET/PATCH/POST /api/v1/modules` RBAC checks | Modular Switchboard, External Plugins, Hosted RBAC | `tests/test_v2_9_68_17_cp0135_connectors_standalone_and_calc04.py::test_connector_registry_lazy_toggle_circuit_breaker_webhook_ssrf_and_rbac` | PASS |
| `CP0135-STANDALONE-ADAPTER` | No ASGI-free in-memory persistence facade or standalone manifest verifier for future edge/CLI packaging | Import-hook blocking `fastapi`/`starlette`/`uvicorn`/`thermoai.api` during `run_standalone_detection()` + `tools/export_standalone_inference.py` manifest check | Standalone Inference, Headless Workers, Edge Export | `tests/test_v2_9_68_17_cp0135_connectors_standalone_and_calc04.py::test_standalone_runner_is_asgi_free_and_executes_in_memory` | PASS |
| `CALC-04` | `build_inference_geojson()` omitted `area_m2` (`None`) on `EPSG:4326` geographic CRS rasters; `gsd.py` opened rasters without safe GDAL drivers | `EPSG:4326` at `45°N` GSD `cos(45°)` check + `polygon_area_m2_any_crs()` + `build_inference_geojson()` geodesic `area_m2` check | Geospatial GSD, GeoJSON Export, Geographic CRS Rasters | `tests/test_v2_9_68_17_cp0135_connectors_standalone_and_calc04.py::test_calc04_geographic_crs_gsd_cos_lat_and_geodesic_area_in_geojson` | PASS |

## v2.9.68.16 (cp0134) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `CP0134-YOLOE-PASS2` | Heuristic brightness scanners lacked visual-prompt recovery, allowed prompt-free weights, and lacked layout-agnostic FP Gates A–C | Mock `YOLOEPass2Connector` with 6 synthetic proposals (valid, Gate-A negative, Pass-1 dup, Gate-B 45° off-axis, Gate-C flat diffuse, degenerate 2-pt mask) + missing/prompt-free weight checks | Pass-2 Missed Defect Recovery, Orthomosaic Inference | `tests/test_v2_9_68_16_cp0134_yoloe_pass2_and_fp_gates.py::test_yoloe_pass2_full_sweep_gates_a_b_c_and_pass1_dedup` & `test_yoloe_weights_validation_rejects_prompt_free_and_gracefully_skips_missing` | PASS |
| `CP0134-HEURISTIC-RETIRE` & `TRIAGE-MAP` | Legacy brightness scanners fired even under YOLOE Pass-2; `_triage_map` from `run_pass2_and_triangulation()` was discarded in `inference.py:4289` | `InferencePipeline(..., enable_yoloe_pass2=True)` on bright synthetic frame + `inference.py` `triage_map` preservation check | Orthomosaic & Standalone Thermal Inference, Hybrid Triangulation | `tests/test_v2_9_68_16_cp0134_yoloe_pass2_and_fp_gates.py::test_enable_yoloe_pass2_disables_legacy_heuristic_brightness_scanners` | PASS |

## v2.9.68.15 (cp0133) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `VLM-02` / `VLM-03` | No automated `phase="vlm_review"` before export; reclassified detections overwrote baseline YOLO class; GeoJSON & CSV omitted VLM audit columns and exported rejected glare | Mock VLM verifier reclassifying `det-1` and rejecting `det-2` + GeoJSON export + SQLite `PRAGMA table_info(detections)` | Inference Pipeline, VLM Review, GeoJSON & CSV Export, SQLiteStore | `tests/test_v2_9_68_15_cp0133_vlm_geojson_calc_and_gdal.py::test_vlm02_vlm03_auto_vlm_review_preserves_original_class_and_exports_geojson` & `test_store_vlm_audit_columns_idempotent` | PASS |
| `CALC-02` / `CALC-03` / `RAD-02` / `SEC-03` | `+89°`/`-89°` angle wrap discontinuity; valid single-tile/edge polygons rejected; symlink/slash supervision lookup mismatch; unconstrained GDAL VRT/HTTP drivers | `circular_mean_axis_rad([+89°, -89°])`, `1.0 px` edge polygon on `512x512` tile, symlinked image `canonical_image_key`, dummy rasterio env/open check | Defect Stitching, Dataset Builder, Partial-Label Training, Raster Ingest Security | `tests/test_v2_9_68_15_cp0133_vlm_geojson_calc_and_gdal.py::test_calc02_calc03_rad02_and_sec03_guards` | PASS |

## v2.9.68.14 (cp0132) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `CP0132-SQLITE-POOL` | Every `store.connect()` opened a fresh SQLite handle, ran 5 PRAGMAs (`cache_size=-16384`, no `mmap_size`), and looped per-row `SELECT`/`UPDATE` | Thread-local connection reuse, `PRAGMA cache_size == -65536`, and `close_pooled_connections()` drain check | SQLiteStore, Backup/Restore, Bulk Review/Temperature Saves | `tests/test_v2_9_68_14_cp0132_perf_deepness_picker_and_proxy.py::test_sqlite_thread_local_pooling_pragmas_and_drain` | PASS |
| `CP0132-POLL-DEDUP` | `TrainingSchedulerService._run_loop()` invoked `get_live_metrics_fn()` twice per poll tick even while throttled | Mock training run with stable `live_metrics.json` mtime and 60s supervisor poll interval | Training Scheduler, Live Metrics Polling | `tests/test_v2_9_68_14_cp0132_perf_deepness_picker_and_proxy.py::test_scheduler_deduplicates_live_metrics_polling` | PASS |
| `CP0132-DEEPNESS-ONNX` | `/api/v1/model/export-onnx` lacked QGIS Deepness `YOLO_Ultralytics_obb` static `metadata_props` support | `ExportONNXRequest(qgis_deepness=True)` + `build_qgis_deepness_metadata_props()` 41-class check | ONNX Model Export, QGIS Deepness Integration | `tests/test_v2_9_68_14_cp0132_perf_deepness_picker_and_proxy.py::test_qgis_deepness_metadata_props_and_request_schema` | PASS |
| `WEB-02` & `AUD-09` | `index.html` never called `/api/v1/workspace/browse` or cached directory listings; Docker Caddy subnet ignored, 2h stop grace period, unbounded Uvicorn concurrency | Static wiring + CSS parity scan + `docker-compose*.yml` and `run_api.py` assertions | Remote Folder Picker, Hosted Docker Ingress, Uvicorn Server | `tests/test_v2_9_68_14_cp0132_perf_deepness_picker_and_proxy.py::test_web02_picker_wiring_zero_missing_css_and_aud09_docker_uvicorn` | PASS |

## v2.9.68.13 (cp0131) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `AUD-01` | `CopilotSequenceSupervisor` never invoked `ai_provider.chat()`, yet falsely burned RPD and logged `gemini-helium` on deterministic fallback; RPM/TPM untracked | `CopilotSequenceSupervisor` with `llm_advisor_fn=None` (0 burn) and mocked advisor (RPD + 60s RPM/TPM window expiry) | Autonomous Copilot Supervisor, Quota Ledger | `tests/test_v2_9_68_13_cp0131_copilot_llm_scheduler_and_ssrf.py::test_aud01_zero_quota_burn_without_llm_and_rolling_rpm_tpm_enforcement` | PASS |
| `HR-131-PLUMBING` & `RAD-03` | `val_class_counts`, `cls_pw`, and `consolidation_epochs` dropped by scheduler; Copilot abort recorded as `stuck_stopped`; `optimizer="auto"` caused Epoch-2 warm fine-tune shock | End-to-end scheduler run with `val_class_counts={"5": 0}`, `cls_pw=1.5`, `consolidation_epochs=4`, `optimizer="auto"`, and degrading metrics | Run Scheduler, Sequential Fine-Tuning, Training Worker | `tests/test_v2_9_68_13_cp0131_copilot_llm_scheduler_and_ssrf.py::test_scheduler_val_class_counts_cls_pw_consolidation_rad03_and_copilot_aborted` | PASS |
| `AUD-05` / `SEC-01` | `_validated_provider_base_url()` skipped DNS resolution for domain names, allowing `.nip.io`/private-IP/metadata SSRF | Mocked `socket.getaddrinfo` returning `169.254.169.254` and `10.0.0.5` plus `.nip.io`/`.sslip.io` hostnames | AI Provider, VLM Provider Outbound HTTP | `tests/test_v2_9_68_13_cp0131_copilot_llm_scheduler_and_ssrf.py::test_aud05_dns_rebinding_and_private_ip_ssrf_blocked` | PASS |

## v2.9.68.12 (cp0130) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `AUD-02` | `on_run_completed()` promoted candidates with `map50=None, map50_95=None`, overwriting `champion_best.pt` and resetting mAP to `0.0`; ignored strong-class regressions | `CopilotSequenceSupervisor.on_run_completed()` with null metrics and `-15%` hotspot regression | Autonomous Copilot Sequence Supervisor, Run Scheduler | `tests/test_v2_9_68_12_cp0130_audit_hardening.py::test_aud02_null_metrics_never_promote_and_classwise_regression_blocks_promotion` | PASS |
| `AUD-03` | Hosted `/api/v1/tests/run-all`, `/rerun-failed`, `/system/test-runner/start` bypassed `SOLARPV_ALLOW_HOSTED_TEST_RUNNER=1` when remote MCP auto-approve was enabled | Source & route guard check across all 3 test-runner start routes | Hosted Deployment Security, Test Runner | `tests/test_v2_9_68_12_cp0130_audit_hardening.py::test_aud03_aud04_hosted_test_runner_lock_and_workspace_browse_rbac` | PASS |
| `AUD-04` | `GET /api/v1/workspace/browse` fell through RBAC to `viewer`, leaked absolute server paths in hosted mode, and skipped root symlink check | `required_role_for_request("GET", "/api/v1/workspace/browse")` + route symlink/relative-path guard | Hosted RBAC, Workspace Directory Browsing | `tests/test_v2_9_68_12_cp0130_audit_hardening.py::test_aud03_aud04_hosted_test_runner_lock_and_workspace_browse_rbac` | PASS |
| `AUD-06` | `find_latest_completed_best_pt()` chained Poly `best.pt` into Thin-Film fine-tuning | Completed `crystalline_silicon` run followed by `thin_film` lookup | Sequential Training Scheduler, Multi-Tech Training | `tests/test_v2_9_68_12_cp0130_audit_hardening.py::test_aud06_aud07_tech_scoped_checkpoint_lookup_and_stop_releases_copilot` | PASS |
| `AUD-07` | Manual scheduler stop, job pause/cancel, and manual `/api/v1/train` left `copilot_control_active=True` | `TrainingSchedulerService.stop()` + `job_lifecycle` / `start_training` intervention callback | Human Takeover, Training Scheduler, Job Lifecycle | `tests/test_v2_9_68_12_cp0130_audit_hardening.py::test_aud06_aud07_tech_scoped_checkpoint_lookup_and_stop_releases_copilot` | PASS |
| `AUD-08` / `WEB-01` | 3 JSX CSS utility classes (`accent-[var(--accent)]`, `hover:border-cyan-500/50`, `hover:text-cyan-300`) absent from inline `<style>` | Full `index.html` JSX-to-CSS selector parity scan | Web UI Styling, Bundle CSS CI Gate | `tests/test_v2_9_68_12_cp0130_audit_hardening.py::test_vlm01_and_aud08_sticky_loopback_ignored_and_zero_missing_css` | PASS |
| `VLM-01` | Sticky Ollama loopback `VLM.BaseUrl` (`127.0.0.1:11434`) hijacked cloud VLM providers (`gemini`/`openai`/`anthropic`) causing `WinError 10061` | Mocked `VLM` settings with `provider="gemini"` and stale `http://127.0.0.1:11434/v1` | VLM Review, Cloud VLM Provider Routing | `tests/test_v2_9_68_12_cp0130_audit_hardening.py::test_vlm01_and_aud08_sticky_loopback_ignored_and_zero_missing_css` | PASS |
| `AUD-10` & Hygiene | Root tracking docs drifted at `v2.9.68.10`/`cp0126`; silent `except ...: pass` in `mcp_server.py:605` | Whole-tree AST silent-except gate + `test_v2_9_67_45` / `test_v2_9_67_94` doc-sync assertions | Release Hygiene, Packaging & Pre-flight | `tests/test_v2_9_67_45_doc_sync_and_root_subprocess_timeouts.py` + `tests/test_v2_9_67_94_audit_rag_tunnel_installer_and_records.py` | PASS |

## v2.9.68.10 (cp0114) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-114-TEST-ENV-ISOLATION` & `HR-114-PYCOLMAP-FALLBACK-TEST-ALIGN` | WS14 Run Tests inherited `SOLARPV_HOME` breaking `create_app(tmp_path / ...)`; PyCOLMAP fallback test caught by `SIFT (rot180)` mock | Dirty-env strip + summary-first extraction unit test + `tests/conftest.py` guard + 4-stage PyCOLMAP fallback test | Workstation Test Runner, Full Pytest Suite, Raw Frame Registration | `tests/test_v2_9_68_10_cp0114_ws14_pytest_env_isolation.py` | PASS |

## v2.9.68.10 (cp0113) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-113-MISSING-INLINE-CSS-UTILITIES` & `HR-113-TRAIN-SETUP-CONSOLE-LOG-BUTTONS` | 15 Tailwind utility classes missing from static inline CSS (`max-h-80`, `bg-black/50`, `text-rose-*`, `select-all`); Full Log button removed with Panel 0 | Inline `<style>` selector presence check + Run Console & TestRunnerWindow wiring guard + framework contract test | `TestRunnerWindow`, `TrainSchedulerView`, `Train → Setup & Run → 3. Run Console` | `tests/test_v2_9_68_10_cp0113_ui_css_and_framework_audit.py` | PASS |

## v2.9.68.10 (cp0112) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-111-BULLETPROOF-WINDOWS-CANCEL-AND-TERMINAL-NOTE` & `HR-111-TEST-RUNNER-AUTO-INSTALL-AND-SHIP-TESTS` | Cancel stuck on Windows (`GetExitCodeProcess` missing / broken `os.kill(pid,0)`); Test Runner failed with `No module named pytest` and excluded `tests/` | Stuck no-PID & dead-PID cancel test, `Install_Application_Source.ps1` `tests/` inclusion check, `TestRunnerService` auto-install & terminal note check | `Train → Setup & Run → 3. Run Console`, Workstation Test Runner, Windows Install | `tests/test_v2_9_68_10_cp0112_cancel_windows_and_test_runner.py` | PASS |

## v2.9.68.9 (cp0110) Security Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-110-SEC-JWT-ALG-CONFUSION`, `HR-110-SEC-RBAC-GET-LEAKS`, `HR-110-SEC-SSRF-CLOUD-METADATA`, `HR-110-SEC-HOSTED-DOCS-TUNNEL-AND-TEST-RUNNER-GUARD`, `HR-110-SEC-DOWNLOAD-TRAVERSAL-SYMLINK-AND-NOSNIFF` | JWT `alg=none`/HMAC confusion, 13 GET RBAC leaks, cloud metadata SSRF, exposed hosted Swagger/test-runner/tunnel gaps, VLM log `..` traversal & unvalidated QGIS download extensions | JWT alg-confusion tests, 13-route RBAC matrix, 6 SSRF metadata vectors, hosted/tunnel/download wiring guards | Auth/JWT, Hosted Mode, Local Tunnel, AI/VLM Provider, Exports, QGIS Plugin | `tests/test_v2_9_68_9_cp0110_security_audit_and_hardening.py` | PASS |

## v2.9.68.9 (cp0109) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-109-INAPP-TEST-RUNNER-WINDOW`, `HR-109-MCP-AFK-VLM-AND-DATA-ACCESS`, `HR-109-STARTUP-SPEED-AND-CHECKPOINT-MARKER` | No in-app Test Runner; MCP blocked AFK VLM training (`api_url` vs `base_url`) & lacked YOLO/VLM/parent-folder data access; launcher Fast Start reused stale checkpoint & spawned slow PowerShell/Python helpers | Subprocess fail/stop/injection test, YOLO+VLM+parent-folder discovery/browse/read/secret-block + loopback AFK policy test, launcher checkpoint marker & 0ms rotation check | Test Runner, MCP Server (Antigravity AFK), Settings -> Paths/AI, Windows Startup | `tests/test_v2_9_68_9_cp0109_test_runner_fast_cancel_and_mcp_data_access.py` | PASS |

## v2.9.68.9 (cp0108) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-108-FINAL-EVAL-DATALOADER-DEADLOCK-AND-WORKER-EXIT` & `HR-108-SUPERVISOR-TERMINAL-EXIT-AND-CANCEL-FORCE-STOP` | Training hung after Epoch 10/10 validation (`100.0%`) with stuck `Cancel Training` button for hours | Simulated worker committing `completed` then hanging in `wait()` + `final_eval()`/`os._exit()`/`Force Stop` wiring check | Training, Sequential Metrics, Cancel/Force Stop | `tests/test_v2_9_68_9_cp0108_training_hang_cancel_and_scheduler_layout.py::test_hr108_supervisor_reaps_worker_lingering_after_completed_in_sqlite` | PASS |
| `HR-108-RUN-SCHEDULER-LAYOUT-AND-BEST-PT-DISCOVERY` | Run Scheduler panels squished into 1/12 columns and `Latest completed best.pt` showed `(none found yet)` | Inline CSS `.lg:col-span-4/.lg:col-span-8` check + `Files/runs/obb/<run>/weights/best.pt` discovery test | `Train → Run Scheduler` | `tests/test_v2_9_68_9_cp0108_training_hang_cancel_and_scheduler_layout.py::test_hr108_final_eval_override_worker_exit_scheduler_css_and_best_pt` | PASS |

## v2.9.68.9 (cp0107) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-106-RATE-LIMITER-TRUE-LRU` | >4,096 unique keys within 60s evicted active rate-limited callers via FIFO slice | 4,200-key flood with active caller refreshed mid-flood | Hosted API rate limiting (`thermoai/auth.py`) | `tests/test_v2_9_68_9_cp0107_maintainability_and_audit_closure.py::test_hr106_rate_limiter_lru_preserves_active_caller_under_flood` | PASS |
| `HR-106-SHARED-HELPER-CONSOLIDATION` & `HR-106-CI-MYPY-RUFF-EXPANSION` | Duplicated `_sha256_file` & `_cached_transformer` helpers; narrow 17-file CI mypy/ruff gate | Hash parity check + transformer delegation + 26-module `pyproject.toml`/`ci.yml` check | Export, Preflight, Raw Registration, CI Static Gates | `tests/test_v2_9_68_9_cp0107_maintainability_and_audit_closure.py::test_hr106_shared_helpers_consolidated_and_ci_gates_expanded` | PASS |

## v2.9.68.9 (cp0105) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-105-SCHEDULER-UI-DIRTY-STATE-AND-CONFIG-PARITY` | Run Scheduler 3.5s poll wiped unsaved edits, dropped persisted setup params/imgsz, ignored stage LR0/freeze, and accepted missing `dataset_parent` | Missing dir `ValueError` check + `_build_train_request` stage LR0/freeze/consolidation assertion + `listsDirtyRef` & dead-state absence guard | `Train → Run Scheduler`, `Train → Setup & Run`, `/api/v1/train/scheduler/start` | `tests/test_v2_9_68_9_cp0105_recent_versions_audit_and_dedup_consolidation.py::test_hr105_scheduler_upfront_validation_and_stage_lr0_freeze_forwarding` | PASS |
| `HR-105-DEDUP-CONSOLIDATION-SPEED-AND-POST-HARVEST` | Duplicated dedup blocks in `api.py`, full-file SHA-256 on unique feedback PNGs, missing post-harvest dedup after batch compare | 4-folder reviewed feedback fixture (old dup, new dup, distinct box on same tile, unique tile) + wiring guards | Scan & Prepare, Preflight, Start Training, Run Batch & Add Missed | `tests/test_v2_9_68_9_cp0105_recent_versions_audit_and_dedup_consolidation.py::test_hr105_consolidated_fast_dedup_and_ui_wiring_guards` | PASS |

## v2.9.68.9 (cp0104) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-104-WHOLE-REPO-ZERO-UNDEFINED-NAMES` & `HR-104-MGI-PRESERVES-HOLES-AND-OS-WALK` | 9 latent `NameError` bugs (`_current_training_snapshot` in `api.py`, missing `os` in `missed_geojson_import.py`, missing `logging` in `job_lifecycle.py` & `qgis_plugin.py`) and dropped GeoJSON interior holes | Whole-repo AST lexical F821 scan across all production `.py` files + module import/source assertions | Run Scheduler Watchdog, Missed GeoJSON Import, Job Cancel, QGIS Plugin | `tests/test_v2_9_68_9_cp0104_whole_repo_nameerror_and_mgi_audit.py` | PASS |

## v2.9.68.9 (cp0103) Post-Change Regression Audit Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-103-EXIF-INTEROP-NESTING` | Compacting >64 KiB EXIF wrote `InteropIFD (40965)` at root IFD0 instead of inside `ExifIFD (34665)`, losing `interop_tags` on DJI/FLIR frames | 72 KiB MakerNote + `InteropIFD (40965)` + `GPSIFD (34853)` + 70 KiB XMP round-trip through `_render_annotated_image()` | Option 2/3 Image-Detection ZIP export | `tests/test_v2_9_68_9_cp0101_jpeg_metadata_and_issue_crop_exports.py::test_hr101_oversized_exif_and_xmp_jpeg_annotation_preserves_gps_and_interop_without_export_error` | PASS |
| `HR-103-BATCH-EXPORT-NO-FULL-ORTHO`, `HR-103-DEDUP-ALL-SCAN-AND-START-PATHS`, `HR-103-SCHEDULER-RBAC-VALIDATION-AND-UI` | Batch export still passed `include_overview=True`; scheduler GET status fell through to `viewer`; preflight/start skipped keep-latest feedback dedup | RBAC matrix + source/wiring guard | Batch Export, Train Scheduler, Scan/Preflight/Start | `tests/test_v2_9_68_9_cp0101_jpeg_metadata_and_issue_crop_exports.py::test_hr103_post_change_audit_guards_batch_export_rbac_and_dedup_coverage` | PASS |

## v2.9.68.9 (cp0102) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-101-JPEG-OVERSIZED-CAMERA-METADATA` & `HR-101-FAST-SMALL-IMAGE-ANNOTATE` | `ExportError: Camera metadata is too large for a standard JPEG metadata segment.` on >64 KiB DJI/FLIR EXIF/XMP + slow GeoTIFF->GDAL copy per raw frame | Synthetic 640×512 JPEG with 72 KiB MakerNote EXIF + GPSIFD + 70 KiB XMP | Option 2/3 Image-Detection ZIP & Marked Issue JPEGs | `tests/test_v2_9_68_9_cp0102_jpeg_metadata_and_issue_crop_exports.py::test_hr101_oversized_exif_and_xmp_jpeg_annotation_preserves_gps_without_export_error` | PASS |
| `HR-101-ISSUE-CROP-AND-NEAREST-RAW-MARKERS-NO-FULL-ORTHO` | Orthomosaic ZIP attached full orthomosaic overview (`overviews/`) and omitted marked nearest raw images | Orthomosaic asset with 2 nearest raw frames + marker coordinates -> ZIP inspection | Orthomosaic & Reviewed ZIP / GeoJSON Exports | `tests/test_v2_9_68_9_cp0102_jpeg_metadata_and_issue_crop_exports.py::test_hr101_ortho_zip_attaches_issue_crops_and_marked_nearest_raw_not_full_orthomosaic` | PASS |

## v2.9.68.8 (cp0100) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-99-TRAIN-RUN-SCHEDULER-SUBTAB` | Sequential curriculum cluttered `Setup & Run` and multi-run training required manual babysitting with no stuck-run auto-stop or automatic `best.pt` chaining | Live 3-run SQLite scheduler queue (Run 1 completes with `best.pt`, Run 2 hangs past watchdog timeout and is auto-cancelled, Run 3 chains Run 1 `best.pt` and completes) + UI/API wiring check | `Train → Setup & Run`, `Train → Run Scheduler`, `/api/v1/train/scheduler/*` | `tests/test_v2_9_68_8_cp0100_train_run_scheduler.py` | PASS |

## v2.9.68.8 (cp0099) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-98-DATASET-VALUE-RANGE-UNBOUND` | Multi-tile Make Dataset crashed with `UnboundLocalError: local variable 'value_range' referenced before assignment` on `S8-01..S8-05.tif` | `dataset_builder.py` multi-path `value_range` initialization & `written_tile_ids` guard | Make Dataset & Batch Make Data | `tests/test_v2_9_68_8_cp0099_value_range_and_dedup_keep_latest.py::test_hr98_dataset_builder_initializes_value_range_on_all_paths` | PASS |
| `HR-98-DEDUP-KEEP-LATEST` | Duplicate identical datasets/feedback exports kept arbitrary/older copy instead of keeping latest | `site_old` (`t=1.70e9`) vs `site_new` (`t=1.75e9`) + 3 reviewed feedback folders (old dup, new dup, distinct box on same tile) | Train `Scan & Prepare` & `Run Batch & Add Missed` | `tests/test_v2_9_68_8_cp0099_value_range_and_dedup_keep_latest.py::test_hr98_scan_prepare_and_feedback_dedup_keep_latest_only_when_same` | PASS |

## v2.9.68.8 (cp0097) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-97-SILENT-EXCEPT-AND-EXEC-REGRESSION` | 7 silent `except...pass` handlers reintroduced in `cp0090`–`cp0091` (`test_v2_9_67_94` failed) + `exec(compile(...))` in `cp0091` test (`test_v2_9_67_97` failed) | Whole-repo AST handler & dynamic-code scan across all 351 `.py` files | Training Worker, API, Job Lifecycle, Cancel Poller, CI Security Gates | `tests/test_v2_9_68_8_cp0097_consolidated_audit_and_fixes.py::test_hr97_whole_repo_zero_silent_excepts_and_zero_dynamic_exec` | PASS |
| `HR-97-GRAYSCALE-FALLBACK-RESET-AND-FAST-COLOR-CHECK` | `_paletted_hits_seen` leaked across warm-worker runs; hit batches wasted 20+ float32 grayscale conversions; full-image color scans | 4-tile batch with hit on tile #4 + counting conversion spy + single-pixel color edge case | Option 1/2/3 Inference Grayscale Fallback | `tests/test_v2_9_68_8_cp0097_consolidated_audit_and_fixes.py::test_hr97_grayscale_fallback_zero_alloc_on_hit_batch_and_warm_reset` | PASS |
| `HR-97-LIGHTGLUE-CACHE-ATOMIC-TUPLE-AND-INFLIGHT-BOUND` & `HR-97-YAML-FAST-PEEK-ESCAPED-QUOTE-AND-THREAD-INIT` | Non-atomic LightGlue `ortho_lg_cache` reads, unbounded 30s inflight retry loop, unlocked YAML loader init, and backslash-escaped YAML quote truncation | Stalled `threading.Event` inflight test + escaped double-quoted Windows path YAML scalar | Option 2 Parallel Registration & 8K-Dataset Scan | `tests/test_v2_9_68_8_cp0097_consolidated_audit_and_fixes.py::test_hr97_yaml_escaped_quote_fallback_and_inflight_timeout_bound` | PASS |

## v2.9.68.7 (cp0080) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-79-DEDUP-FEEDBACK-MERGE` | `_dedup_split_by_content` dropped 7/8 reviewed feedback labels & masks sharing `ICR_02_r0003_c0001.png` SHA-256; `update_replay_bank` skipped new boxes on banked tiles | 8 feedback mini-datasets sharing `ICR_02_r0003_c0001.png` across classes `(1, 2, 3, 5, 19)` | Train `Scan & Prepare` Virtual Merge & Replay Bank | `tests/test_v2_9_68_7_dedup_feedback_merge_and_blank_tile_audit.py` | PASS |
| `HR-79-BLANK-NODATA-SKIP` & `HR-79-MAKEDATA-SPARSE-COLLAR-AND-BLANK-TILE-GUARD` | Solid-black all-zero NoData edge tiles (`Brazoria_West`, `_gray`, `Atlas_6`) collided by SHA-256 across sites | 3 all-zero `(64,64,3)` edge tiles across `Brazoria_West`, `Brazoria_West_gray`, and `Atlas_6` | Make Dataset Tiling & Train `Scan & Prepare` | `tests/test_v2_9_68_7_dedup_feedback_merge_and_blank_tile_audit.py` | PASS |
| `HR-79-STORE-EMAIL-TEMP-PARITY` | `persist_inference_result` nested `extra_measurement` under `provenance`, leaving emailed GeoJSON `t_max_c`/`delta_t_c` `None` | Compacted SQLite run with `extra_measurement` temperatures | SQLite Persistence & Email GeoJSON Hydration | `tests/test_v2_9_68_6_uploads_email_and_labelinspector_audit.py` | PASS |

## v2.9.68.6 (cp0078) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-78-EMAIL-ZIP-JAIL-AND-TEMP-HYDRATION` | `result['image_zip_path']` outside `SOLARPV_HOME` accepted; emailed GeoJSON missed `extra_measurement` `t_max_c`/`delta_t_c`; `SOLARPV_EMAIL_MAX_MIB=''` raised `ValueError` | Outside-home `.zip` + compacted SQLite run with `extra_measurement` + blank `SOLARPV_EMAIL_MAX_MIB` | Email Outbox Enqueue & GeoJSON Hydration | `tests/test_v2_9_68_6_uploads_email_and_labelinspector_audit.py::test_email_delivery_blocks_outside_home_image_zip_and_hydrates_extra_measurement_temps` | PASS |
| `HR-78-LABELINSPECTOR-VLM-ISOLATION-AND-LINK-GUARDS` | `audit_dataset_labels_for_ground` leaked crops to `target='copilot'`, failed on `<think>Ellipsis</think>`, read `parent/data.yaml` outside jail, and followed linked label/dir paths | Outside `data.yaml` + symlinked image subdir & label `.txt` + `<think>` JSON VLM reply | Label Inspector Ground Audit, Open & Save | `tests/test_v2_9_68_6_uploads_email_and_labelinspector_audit.py::test_label_inspector_vlm_isolation_thinking_strip_and_symlink_jail` | PASS |
| `HR-78-UPLOAD-ZIP-SYMLINK-AND-PT-MAGIC` | `.zip` chunked upload finalizer omitted symlink (`0o120000`) & case-collision checks and accepted arbitrary non-ZIP `.pt` files | Finalizer validation contract check | Chunked Upload Completion (`/api/v1/uploads/chunked/<built-in function id>/complete`) | `tests/test_v2_9_68_6_uploads_email_and_labelinspector_audit.py::test_chunked_uploads_zip_symlink_case_collision_and_pt_archive_guards` | PASS |

## v2.9.68.5 (cp0077) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-77-VLM-MATH-IMPORT` | `NameError: name 'math' is not defined` in `_iec_severity_cue_label` on numeric `delta_t_c` | Finite (`5.0`, `22.4`, `41.0`) + `NaN`/`Inf` floats + live visual-cue JPEG crop render | VLM Review Visual-Cue Crop Preview | `tests/test_v2_9_68_4_*.py`, `tests/test_v2_9_68_5_*.py` | PASS |
| `HR-77-COPILOT-LEDGER-RELEASE-AND-PARENT-LINK` | Symlinked ledger parent unchecked; failed `execute_copilot_action` permanently destroyed single-use approval token | Symlinked parent dir + claim -> double-claim blocked -> release -> retry -> finalize | AI Co-Pilot Pending Action Approval Ledger | `tests/test_v2_9_68_5_vlm_math_copilot_rollback_qgis_and_mcp_audit.py::test_copilot_pending_action_ledger_parent_link_guard_and_failure_rollback` | PASS |
| `HR-77-QGIS-FEEDBACK-SYNC` & `HR-77-MCP-MULTI-TIF-AND-PAUSE-PHASE` | QGIS review actions missed `2.0x` hard-negative & `undo` pool sync; MCP `pause_job` stripped `phase`/`effective_status` and batch tools dropped `selected_tif_paths` | Mock MCP client (`pause_job` -> `effective_status=='paused'`, `selected_tif_paths` payload) + QGIS feedback sync audit | QGIS External Plugin & FastMCP Server Tools | `tests/test_v2_9_68_5_vlm_math_copilot_rollback_qgis_and_mcp_audit.py::test_mcp_pause_effective_status_multi_tif_forwarding_and_qgis_feedback_sync` | PASS |

## v2.9.68.4 (cp0076) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-76-CF-IPV6-DUAL-LOOPBACK` & `HR-76-CF-STARTUP-GATE-AND-HTTP2` | `cloudflared` dialing `localhost:<port>` hit IPv6 `[::1]` ECONNREFUSED; external/restarted tunnels got HTTP 400 from unhydrated `local_tunnel_gate`; QUIC UDP 7844 hung on firewalls; stale port persisted | Dual IPv4+IPv6 loopback socket bind + startup `local_tunnel_config.json` hydration + `--protocol http2` + `#access_token` hash login | Local Desktop & Hosted Docker Cloudflare Tunnels | `tests/test_v2_9_68_4_cloudflare_localhost_and_beginner_visual_vlm.py` | PASS |
| `HR-76-VLM-VISUAL-CUES-AND-BEGINNER-STEPPER` | VLM sidebar lacked annotated crop preview & step-by-step beginner guide, and `sendVlm()` hardcoded `mode='review'` (skipping `triage_queue` / `fix_label` / `audit_focused`) | `render_vlm_visual_cue_crop_jpeg()` single & multi-view strip + IEC Sev 1/2/3 cues + mode dispatch checks | VLM Review Sidebar & VLM Fine-Tuning Studio | `tests/test_v2_9_68_4_cloudflare_localhost_and_beginner_visual_vlm.py` | PASS |

## v2.9.68.3 (cp0075) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-74-VLM-TINY-EDGE-BBOX-COORD-PARITY` | `<32px` tiny/edge VLM crops expanded to `32×32` without updating `CropBounds`, shifting refined `bbox_2d` polygons by up to 14px and allowing negative border coords | `[[1,1],[5,1],[5,5],[1,5]]` corner hotspot on `100×100` image | VLM Review Crop Encoding & Qwen3-VL `bbox_2d` Refinement | `tests/test_v2_9_68_3_vlm_edge_bbox_ownership_sql_and_pipe_audit.py::test_vlm_tiny_edge_crop_bbox2d_roundtrip_and_inbounds_clamping` | PASS |
| `HR-74-VLM-OWNERSHIP-AND-FEEDBACK-SYNC` | Empty/unknown `job_id` bypassed VLM review ownership check; duplicate/`>250` IDs crashed `_lookup_detections_by_ids`; single VLM reclassify allowed Thin-Film classes on Poly runs; VLM reject/confirm missed hard-negative sync | Empty/bogus `job_id` + 302-ID duplicate query + `class_index=21` on `crystalline_silicon` + VLM reject->confirm hard-negative PNG lifecycle | Standalone VLM & Co-Pilot Approved Review Actions | `tests/test_v2_9_68_3_vlm_edge_bbox_ownership_sql_and_pipe_audit.py::test_vlm_fail_closed_job_ownership_duplicate_id_chunking_tech_exclusion_and_feedback_sync` | PASS |
| `HR-74-STORE-SQL-ALLOWLIST-CLOSURE` & `HR-74-TUNNEL-PIPE-DRAIN-AND-REAP` | `dataset_index.py` used f-string SQL predicates (`ISS-POT-02`); `cloudflared` reader threads exited before pipe EOF without reaping child (`ISS-POT-03`) | AST `JoinedStr` SQL scan + live `DatasetIndexService.list_files` + `proc.wait(timeout=2.0)` verification | Dataset Index SQLite Queries & Cloudflare Tunnel Lifecycle | `tests/test_v2_9_68_3_vlm_edge_bbox_ownership_sql_and_pipe_audit.py::test_dataset_index_zero_dynamic_sql_and_tunnel_pipe_reap` | PASS |

## v2.9.68.2 (cp0073) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-73-EXPORT-ORTHO-ZIP-MEASUREMENT-AND-LINKS` | Orthomosaic/batch ZIP GeoJSON & KML degraded calibrated `measurement_state` to `unavailable` and dropped `extra_measurement` °C; symlinked output ZIP was overwritten; CSV missed whitespace-tab/pipe DDE | Georeferenced calibrated asset + symlinked output ZIP + `_safe_csv_cell` vectors + `ExportService.export_kml` | Orthomosaic/Batch ZIP, GeoJSON, KML & CSV Exports | `tests/test_v2_9_68_2_export_backup_fence_and_vlm_persist_audit.py::test_safe_csv_cell_ortho_zip_measurement_state_and_symlink_rejection` | PASS |
| `HR-73-BACKUP-HEARTBEAT-FENCE`, `HR-73-MGI-BOUNDED-RAW-WALK` & `HR-73-VLM-INSTALL-PERSIST-AND-CANCEL` | `restore_backup_file()` missed real `cache/*_workers/` heartbeats; `missed_geojson_import` used unbounded `rglob`; `vlm_trainer` omitted `_persist_state()` on early `install_torch` failure | Live SQLite backup + `cache/inference_workers/worker_heartbeat.json` (`running` & `poll_queue`) + `cache/training_workers/training_worker_heartbeat.json` | Backup Restore Fencing, Missed GeoJSON Import & VLM LoRA Setup | `tests/test_v2_9_68_2_export_backup_fence_and_vlm_persist_audit.py::test_backup_restore_fences_real_cache_worker_heartbeats_and_vlm_persist_guard` | PASS |

## v2.9.68.1 (cp0072) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-71-MULTI-ORTHO-PAIRING-AND-SELECT` | Multi-ortho folders with `_orthomosaic`/`_ortho`/`_mosaic` + sibling `*_index_thermal.tif` failed pairing; UI queue removals & multi-`.tif` picks were ignored | 50 orthos + 50 GeoJSONs + 10 reflectance TIFFs + ambiguous folder guard + 7-ortho subset + child-process `askopenfilenames` | Make Dataset & Batch Folder Discovery/Multi-Select | `tests/test_v2_9_68_1_multi_ortho_selection_and_50_site_speed.py` | PASS |
| `HR-71-50-ORTHO-FAST-BATCH-AND-MAKEDATA` | 50-ortho runs stalled on per-feature Python Master GeoJSON loops, 8-site Make Data cap, sparse full-raster reads, and per-site batch GC | 5,000-feature Master GeoJSON × 50 site envelopes (`< 0.6s`) + `test_v2_9_67_60` & `test_v2_9_67_64` non-regression checks | 50-Site Make Dataset & Batch Folder Throughput | `tests/test_v2_9_68_1_multi_ortho_selection_and_50_site_speed.py`, `tests/test_v2_9_67_60_*.py`, `tests/test_v2_9_67_64_*.py` | PASS |

## v2.9.68.0 (cp0070) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-69-MAKEDATA-RAM-PRELOAD` & `HR-69-MAKEDATA-FAST-IO-GRAY` | Default Make Dataset runs (`contrast="none"`) skipped RAM preloading and thrashed 12 GDAL handles; Windows `_available_ram_bytes_safe()` returned `None`; workers capped at 12; grayscale mirror serially opened PIL headers | `_MakeDataMemoryBudget` concurrency cap + `_available_ram_bytes_safe()` + 32-core budget + OpenCV/IHDR grayscale mirror parity | Single & Folder Make Dataset + Grayscale Mirror | `tests/test_v2_9_68_0_make_dataset_parallel_and_ram_preload.py` | PASS |
| `HR-69-MAKEDATA-VEC-GRID` & `HR-69-MAKEDATA-GEOJSON-FAST` | Serial 50,000-window Python preflight loop & triple GeoJSON read / un-prefiltered Master GeoJSON projection | 400-feature Master GeoJSON + 16,000×16,000 grid (361 windows) vectorized vs. serial STRtree parity | Make Dataset Preflight & Master GeoJSON Batch | `tests/test_v2_9_68_0_make_dataset_parallel_and_ram_preload.py::test_master_geojson_single_read_bbox_cache_and_vectorized_strtree_parity` | PASS |

## v2.9.67.99 (cp0068) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-67-RAD-01` & `HR-67-RAD-02` | `reconcile_multiframe_glare_temperatures` compared `ordered[-1]` vs `ordered[0]`, falsely rejecting 3 consistent `58°C` views when 1 oblique view measured `46°C`; `int16` `dji_irp` lacked sentinel guard; `cv2.resize` bled `NaN` across reflectance borders | 4-view real fault (`[46.0, 57.8, 58.2, 58.5]°C`) vs 4-view single glare spike (`[42.0, 43.2, 43.6, 68.0]°C`) | Option 2/3 Multi-View Radiometry & Reflectance Map `ΔT` | `tests/test_v2_9_67_99_cp0068_radiometry_flir_and_vlm_guards.py::test_multiframe_glare_reconciliation_preserves_multi_view_hot_consensus_and_rejects_true_single_spike` | PASS |
| `HR-67-FLIR-01` | `split_flir_seq_frames` wrote unsanitized stems without checking symlinked output dirs or bounding `.seq` size | 2-frame synthetic `FFF\x00` `.seq` with special-char stem + symlinked `out_dir` | FLIR `.seq` / `.fff` Radiometric Ingestion | `tests/test_v2_9_67_99_cp0068_radiometry_flir_and_vlm_guards.py::test_flir_seq_splitter_stem_sanitization_and_symlink_rejection` | PASS |
| `HR-67-VLM-01` | Failed VLM action burned `vlm_pending_actions` token permanently; `review_detection` skipped run-ownership check; `batch_reclassify_detections` allowed cross-tech excluded classes & skipped Poly consolidation | Poly run (`crystalline_silicon`) tested with foreign detection ID, Thin-Film `cell_failure` (`21`), Poly `Suspected Crack` (`7 -> 1`), and token rollback | VLM Auditor Approval Actions & Batch Triage | `tests/test_v2_9_67_99_cp0068_radiometry_flir_and_vlm_guards.py::test_vlm_pending_token_release_and_run_ownership_and_batch_reclassify_tech_rules` | PASS |

## v2.9.67.99 (cp0066) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-99-INFER-PASS2-CLASS-FILTER` | Hybrid Pass-2 injected synthetic `hotspot`/`cell_failure`/`string_failure` boxes even when user explicitly restricted `model_classes` | `InferenceConfig(allowed_output_classes=(5,))` & `(1,)` across `_predict_raw_batch` & `run_full_image` | Option 1/2/3 Detect with `model_classes` filter | `tests/test_v2_9_67_99_inference_pass2_filter_opt3_homography_retention_and_tenant.py::test_pass2_synthetic_proposals_respect_allowed_output_classes` | PASS (sandbox live) |
| `HR-99-OPT3-MULTIVIEW-HOMOGRAPHY-GUARD` | Option-3 `_verify_standalone_raw_multiview` accepted mirror-flipped `det(H) < 0` and non-convex pairwise homographies | 2 raw frames with `det(H) = -1.0` mirror homography + sub-threshold candidate | Option 3 Raw-Frames Multi-View Consensus | `tests/test_v2_9_67_99_inference_pass2_filter_opt3_homography_retention_and_tenant.py::test_opt3_multiview_rejects_mirror_flipped_homography` | PASS (sandbox live) |
| `HR-99-RETENTION-FAST-JSON1` | Startup/periodic `cleanup_managed_artifacts()` ran `SELECT * FROM jobs` + `json.loads` across all multi-MB historical detection arrays | >40 KiB `result_json` job + referenced vs. orphaned `uploads/complete` files | Startup & Periodic Storage Retention Sweep | `tests/test_v2_9_67_99_inference_pass2_filter_opt3_homography_retention_and_tenant.py::test_list_jobs_for_retention_json1_projection_and_run_stop_and_tenant_fence` | PASS (sandbox live) |
| `HR-99-INFER-ZIP-WARN-AND-RUN-STOP-PARITY` & `HR-99-TENANT-ALLOWLIST-ISOLATION` | `image_zip_error` returned early before batch superseding/email; Make Data & Inference lacked `enqueue_run_stopped`; shared OIDC lacked `SOLARPV_ALLOWED_TENANT_ID` fence | `DatasetJobService._notify_run_stopped` + `tenant-alpha` vs `tenant-beta` JWTs | Batch Detect, Make Data Alerts, Remote MCP & Hosted OIDC Auth | `tests/test_v2_9_67_99_inference_pass2_filter_opt3_homography_retention_and_tenant.py::test_list_jobs_for_retention_json1_projection_and_run_stop_and_tenant_fence` | PASS (sandbox live) |

## v2.9.67.98 (cp0065) Regression Guards

| Defect / Feature ID | Original Symptom / Requirement | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-98-SUSPECTED-CRACK-THINFILM-ONLY-POLY-HOTSPOT` | Suspected Crack Module (`potential_induced_degradation`, index 7, PID) remained separate on Poly instead of consolidating to `hotspot` as a visual issue while staying standalone on Thin-Film | Poly & Thin-Film inference detections, GeoJSON imports (`suspected_crack`), manual annotation export (`class_id=107`), VLM class resolver, defect guidance, classwise roll-up (`poly`/`thin_film`/`all`), and UI `POLY_REMAP_NAMES` | Make Data, Training, Sequential Fine-Tune, Detect & Review, GeoJSON Import, VLM, Metrics & UI | `tests/test_v2_9_67_98_suspected_crack_thinfilm_only_poly_to_hotspot.py` | PASS (sandbox live) |

## v2.9.67.97 (cp0064 / cp0063 Audit Hardening) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-97-UNTRAINED-CLASS-ZERO-INIT` | Adding `all_classes_negative` / `hard_negative_2x` put all 41 classes into `ever_supervised`, skipping `w=0, b=-12.0` zero-init | 41-class manifest with `dataset_positive={1,2,3,4,5,10}` + global/class-only negatives + absent masks + orphan group | Fresh & Fine-Tune YOLO26-OBB Training | `tests/test_v2_9_67_97_untrained_class_zero_init_with_negatives.py::test_fresh_run_with_global_and_class_only_negatives_zero_inits_untrained_rows` | PASS (sandbox live) |
| `HR-97-ZERO-INIT-AUDIT-01` | `cp0063` stamped narrowed `heliorise_trained_classes` onto untagged legacy 41-class fine-tunes, silently suppressing prior learned classes in Detect | Untagged 41-class PyTorch 6-head model fine-tuned on 1-class `[1]` manifest | Legacy Checkpoint Fine-Tuning & Detect Untrained-Class Filter | `tests/test_v2_9_67_97_untrained_class_zero_init_with_negatives.py::test_legacy_finetune_without_trained_metadata_neither_zeros_weights_nor_narrows_trained_classes` | PASS (sandbox live) |
| `HR-97-ZERO-INIT-AUDIT-02/03` | Dormant `(w=0, b=-12)` rows starved on future fine-tunes; `run_metadata.json` lineage ignored | Clamped 6-head model fine-tuned with newly positive class `6` + `run_metadata.json` fallback fixture | Multi-Stage / Incremental Fine-Tuning | `tests/test_v2_9_67_97_untrained_class_zero_init_with_negatives.py::test_modern_finetune_preserves_base_trained_and_wakes_up_newly_positive_dormant_row` | PASS (sandbox live) |
| `HR-97-ZERO-INIT-AUDIT-04/05` | `cp0063` used `exec(compile(...))` in `test_v2_9_67_97` and left `checkpoint=62` in `PROJECT_STATE.json` (failing `test_v2_9_67_94`) | Full-repo AST `eval/exec/compile` scan + `test_v2_9_67_94` release sync check | Security Invariants & Release Traceability | `tests/test_v2_9_67_94_audit_rag_tunnel_installer_and_records.py`, `tests/test_v2_9_67_97_untrained_class_zero_init_with_negatives.py` | PASS (sandbox live) |

## v2.9.67.96 (cp0062) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-96-FAST-CACHE-CLEANUP` | Post-training `cleanup_virtual_dataset_cache()` hung running `SELECT * FROM jobs` and `json.loads(result_json)` across all historical jobs | 80 completed multi-detection jobs + 1 interrupted job referencing `virtual_merge_*` | YOLO26-OBB Training Completion / Cancel / Fail | `tests/test_v2_9_67_96_post_training_hang_fast_cleanup_and_dataloader_teardown.py::test_list_retryable_job_dataset_refs_skips_completed_result_blobs_fast` | PASS (sandbox live) |
| `HR-96-NONBLOCKING-DATALOADER-TEARDOWN` | Persistent PyTorch/Ultralytics DataLoader workers & `gc.collect()` `__del__` hung worker teardown after final epoch | Deadlocked `_HungLoader` (`Event.wait(15s)`) + live sleeping `multiprocessing.Process` child | YOLO26-OBB Training Teardown & Stage Retry | `tests/test_v2_9_67_96_post_training_hang_fast_cleanup_and_dataloader_teardown.py::test_nonblocking_dataloader_teardown_bounds_hung_close_and_kills_stuck_worker` | PASS (sandbox live) |
| `HR-96-SNAPSHOT-BEFORE-CLEANUP` | UI stayed stuck on `Running` during post-training cleanup and `TrainingWorkerServices` overwrote `"Training completed."` or structured `error` dicts | Execution-order verification across completed/cancelled/failed paths + `TrainingWorkerServices` live SQLite test | Train Live Console, Metrics & Run-Stop Alerts | `tests/test_v2_9_67_96_post_training_hang_fast_cleanup_and_dataloader_teardown.py::test_snapshot_completion_precedes_cleanup_and_preserves_terminal_message_and_error_dict` | PASS (sandbox live) |

## v2.9.67.95 (cp0061) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-95-P1-REGISTRATION-GATES` (`HR-P1`) | Ortho-space collinear inliers passed raw-only check; wide/refined crop stages bypassed GPS/POS pose-drift check on repetitive PV rows | 2-D raw points mapped to 1-D ortho line + crop shift > `max_pose_drift_px` | Option 2 Raw-to-Orthomosaic Registration | `tests/test_v2_9_67_95_hr_p1_pose_gates_p2_race_guards_and_admin_rbac.py::test_ortho_space_collinear_inliers_are_rejected`, `test_register_against_crop_enforces_pose_drift_and_ortho_overlap` | PASS (sandbox live) |
| `HR-95-P2-GEO-EXPORT-AND-REVIEW-GUARDS` (`HR-P2`) | `SOLARPV_PROJ_NETWORK` defaulted ON; `export.py` omitted interior-hole area subtraction & `ExportService.export_geojson` topology checks; rapid Review site switches lacked generation guards | `ensure_proj_datum_grids()` + UTM polygon with hole + 30° rotated affine + self-intersecting bowtie + UI source contracts | GIS/GeoJSON Export & Detect/Review Map Switching | `tests/test_v2_9_67_95_hr_p1_pose_gates_p2_race_guards_and_admin_rbac.py::test_offline_proj_default_hole_area_and_rotated_affine_export` | PASS (sandbox live) |
| `HR-95-HOST-ADMIN-RBAC-AND-TUNNEL-BOUNDARY` | `/api/v1/system/local-tunnel*` & `/preflight` mapped to viewer/operator; `via_local_tunnel` allowed `open-folder`/`folder-path`/`startup`/`mcp` | `auth.required_role_for_request` matrix & `api.py` tunnel block verification | Hosted RBAC & Local Desktop Cloudflare Tunnel | `tests/test_v2_9_67_95_hr_p1_pose_gates_p2_race_guards_and_admin_rbac.py::test_admin_rbac_for_local_tunnel_and_preflight_and_review_race_guards` | PASS (sandbox live) |

## v2.9.67.94 (cp0060) Regression Guards

| Defect ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `HR-94-TORCH-CLI-CONTRACT` (`HR-AUD-01`) | `/api/v1/system/install-torch` & UI Verify/Install PyTorch failed with argparse code 2 (`--channel`, `--verify` unrecognized) and lacked `cu128`/`cu132` parity | `install_torch.main(["--channel", "cu128", "--log", ..., "--verify"])` | Desktop PyTorch verification & installation | `tests/test_v2_9_67_94_audit_rag_tunnel_installer_and_records.py::test_install_torch_cli_accepts_channel_and_verify_and_keeps_auto_fail_closed` | PASS (sandbox live) |
| `HR-94-VLM-TORCH-RC` (`HR-AUD-05`) | VLM LoRA dependency setup discarded `t_proc.wait()` exit code and could report false `"completed"` after PyTorch failure | `thermoai/vlm_trainer.py` `torch_rc` gate inspection | Train -> VLM Fine-Tuning Studio | `tests/test_v2_9_67_94_audit_rag_tunnel_installer_and_records.py::test_zero_production_silent_excepts_untimed_subprocesses_and_release_sync` | PASS (sandbox live) |
| `HR-94-RAG-HARDENING` (`HR-AUD-02/03/04`) | Pre-planted `.json.tmp` symlink wrote outside `vlm_rag/`; `north/site` collided with `north_site`; corrupt RAG JSON was silently overwritten | Temp dir `.json.tmp` symlink + slash/underscore/case IDs + malformed bytes | VLM Auditor & Site SOP RAG rules | `tests/test_v2_9_67_94_audit_rag_tunnel_installer_and_records.py::test_rag_store_*` | PASS (sandbox live) |
| `HR-94-LOCAL-TUNNEL-SECURITY` & `HR-94-AUTH-IMG-RELOAD` | Remote Cloudflare tunnel callers could hit host-admin/token/GUI-browse/restore routes; `Cf-Visitor` / uppercase Host failed Origin check; `ProtectedImg` stayed blank after token login | `local_api_security` middleware boundary, Origin check & `solarpv:auth-changed` wiring | Settings -> Local Desktop Cloudflare Tunnel & Hosted/Tunnel Map Tiles | `tests/test_v2_9_67_94_audit_rag_tunnel_installer_and_records.py::test_zero_production_silent_excepts_untimed_subprocesses_and_release_sync` | PASS (sandbox live) |
| `HR-94-SILENT-EXCEPT-ZERO` | 13 silent `except ...: pass` blocks in `api.py`, `store.py`, `system_integrations.py`, `training.py` | Full-repo AST walker over all 131 non-test `.py` files | Startup, tunnel shutdown, dataset discovery | `tests/test_v2_9_67_94_audit_rag_tunnel_installer_and_records.py::test_zero_production_silent_excepts_untimed_subprocesses_and_release_sync` | PASS (0 remaining) |
| `HR-93-SQLITE-LOCK-FREE-INIT` | Startup hung 60s or crashed with `database is locked` when external worker held `BEGIN IMMEDIATE` | Concurrent `BEGIN IMMEDIATE` writer lock on `app.sqlite3` | App startup & job recovery | `tests/test_v2_9_67_93_sqlite_lock_free_startup.py` | PASS (sandbox live) |
| `HR-92-RUN-STOP-ALERTS` | No deduplicated email/UI feed for active + recently stopped runs | `SQLiteStore.list_recent_job_alerts` + `email_delivery.enqueue_run_stopped` | Global Run-Stop Alerts & Email Outbox | `tests/test_v2_9_67_92_local_tunnel_and_run_stop_alerts.py` | PASS (sandbox live) |

| ID | Original Symptom | Reproduction Fixture | Affected Workflows | Guard Test | Last Result |
|---|---|---|---|---|---|
| `HR-89-SCAN-SKIP-DUPLICATES` | Duplicate folders or duplicate SHA-256 images aborted the entire Scan & Prepare run | E2E `prepare_virtual_dataset` skips duplicate folders & cross/within-split duplicate content images and reports counts | Scan & Prepare | `thermoai/training.py`, `thermoai/web/index.html` | `PASS` (`2.9.67.89` `cp0055`) |
| `HR-89-HUMAN-JOB-LOGS` | Make Data Build Output & `/api/v1/jobs/{job_id}/log` displayed raw SSE event JSON without showing failed/skipped folder reasons | Verified `formatMakeDataLog` + auto-fetch full job on completion + human-readable `/jobs/{job_id}/log` | Make Data UI & Job Logs | `thermoai/web/index.html`, `thermoai/api.py` | `PASS` (`2.9.67.89` `cp0055`) |
| `HR-89-EDGE-CROP-PADDING` | Crops/boxes touching image or orthomosaic edges threw bounds/size errors or were skipped instead of zero-padding | E2E overhanging `clip_region`, corner `export_excluded_detection_crops`, corner `encode_crop_jpeg_bytes`, boundless `_open_asset_window_reader`, clamped manual OBBs | Edge Cropping & Tiling | `inference.py`, `negative_samples.py`, `dataset_builder.py`, `vlm_review.py`, `annotation.py` | `PASS` (`2.9.67.89` `cp0055`) |
| `HR-89-REVIEW-ZOOMOUT-HALO` | Cell-sized Hotspot boxes collapsed into tiny dashed specks at wide orthomosaic zoom (`z4/7`) with no visible-count badge | Verified `<10px` high-contrast halo rings, `<18px` solid strokes, and `Showing X/Y` status badge | Review Map View | `thermoai/web/index.html` | `PASS` (`2.9.67.89` `cp0055`) |
| `HR-88-HEAD-PARITY` | `train()` omitted `nms` (validating `one2many+NMS`) while `predict_batch()` ran `nms=False` (`one2one`), causing high val metrics with bad live detections | Unit tests: `train()` passes `nms=not config.nms_free`; legacy `train_args.nms=None`/`_end2end=False` checkpoints auto-align to `nms=True` unless `SOLARPV_FORCE_NMS_FREE=1` | Training Validation & Live Inference | `thermoai/yolo26_obb.py`, `tests/test_v2_9_67_88_head_parity_consolidation_and_val_mask_audit.py` | `PASS` (`2.9.67.88` `cp0054`) |
| `HR-88-CONSOLIDATION-BN` | `stage_final_consolidation` set `freeze=0` while leaving `freeze_bn_stats=True`, locking all 136 BN layers in `.eval()` | Consolidation override disables `freeze_bn_stats` during `stage_final_consolidation` and restores `adapter.config` in `finally:` | Sequential Consolidation Training | `thermoai/training_job_runner.py`, `tests/test_v2_9_67_88_head_parity_consolidation_and_val_mask_audit.py` | `PASS` (`2.9.67.88` `cp0054`) |
| `HR-88-CONSOLIDATION-WARMUP` | Explicit `incomplete_label_warmup_epochs` (e.g. 10) exceeded short consolidation/fine-tune epochs (e.g. 6), disabling ignore-mask entirely | Consolidation sets `incomplete_label_warmup_epochs=0`; `FolderMaskOBBTrainer.get_model()` clamps `explicit_wu >= total_epochs` to `0` on same-taxonomy fine-tunes | Partial-Label Training & Consolidation | `thermoai/folder_supervision.py`, `thermoai/training_job_runner.py` | `PASS` (`2.9.67.88` `cp0054`) |
| `HR-88-RESOLVED-CFG-NONE` | `int(eff_warmup)` raised `TypeError` when `incomplete_label_warmup_epochs` was `None`, skipping `resolved_run_config.json` | Guarded `(None if eff_warmup is None else int(eff_warmup))` | Training Run Config Metadata | `thermoai/training_job_runner.py` | `PASS` (`2.9.67.88` `cp0054`) |
| `HR-88-VAL-MASK-AUDIT` | `FolderMaskOBBValidator` silently dropped unknown-folder-class detections, hiding cross-class false positives during validation | Tracks `raw_predictions`, `filtered_unknown_class_predictions`, `filtered_ratio`, `top_filtered_classes` and logs summary in `finalize_metrics()` | Partial-Folder Validation Metrics | `thermoai/folder_supervision.py` | `PASS` (`2.9.67.88` `cp0054`) |
| `HR-87-SEQ-POLY-THINFILM` | No sequential Poly-first -> Thin-Film curriculum or configurable stage/consolidation epochs, LR0, and freeze | E2E `stage_technology_virtual_dataset()` Poly/Thin-Film/empty + schema + UI/MCP parity | Sequential Curriculum | `training_models.py`, `training.py`, `training_job_runner.py`, `mcp_server.py`, `web/index.html` | `PASS` (`2.9.67.87` `cp0053`) |
| `HR-87-FAST-SCAN-PREPARE-V2` | Scan & Prepare did triple stat/resolve, O(N^2) missing-label scans, serial negative hashing/copy2, and re-prepared on Start Training | E2E `prepare_virtual_dataset()` with `os.scandir` + verified hardlinks + fresh-scan reuse | Scan & Prepare Speed | `training.py`, `annotation.py`, `training_job_runner.py`, `web/index.html` | `PASS` (`2.9.67.87` `cp0053`) |
| `HR-87-OVERNIGHT-STABILITY` | Overnight runs risked Windows sleep, late-epoch OOM/DataLoader crashes, cross-stage VRAM leaks, and WinError 32 metric locks | E2E sleep guard, early CUDA alloc conf, OOM/worker recovery detectors, inter-stage memory cleanup, WinError 32 retries | Overnight Training Reliability | `run_training_worker.py`, `training_job_runner.py`, `training_live_metrics.py`, `yolo26_obb.py` | `PASS` (`2.9.67.87` `cp0053`) |
| `HR-86-BATCH-SKIP-DONE` | Re-running Batch Folder Detect re-processed already-completed orthomosaics even when GeoJSON issues were unchanged | E2E: skips same-issue & pre-cp0052 legacy-tag sites, queues changed-issue & brand-new sites, force-runs when toggle OFF | Batch Folder Detect Queue | `store.py`, `inference_job_runner.py`, `routes/detection_actions.py`, `mcp_server.py`, `web/index.html` | `PASS` (`2.9.67.86` `cp0052`) |
| `HR-85-MANUAL-ID-COLLISION` | Re-running Batch Detect or GeoJSON Import with Replace Existing reused `man-geo-*`/`man-det-*` IDs across runs, hitting SQLite `detections.id` PK collision | E2E two-run `SQLiteStore.record_reviewed_missed_issues_bulk()` with identical `id_scope`/ortho/poly succeeds cleanly | Missed GeoJSON Import & Store | `thermoai/missed_geojson_import.py` | `PASS` (`2.9.67.85` `cp0051`) |
| `HR-85-RASTER-MBTILES` | Raster `.mbtiles` orthomosaics were rejected by `.tif/.tiff/.btf` suffix filters across Make Data, Detect, Upload, and Preview | E2E `validate_raster_mbtiles()` (PNG pass, vector `.pbf` reject) + Make Data & Batch Detect auto-discovery with Master GeoJSON | Raster Ingestion & Discovery | `ingest.py`, `inference_paths.py`, `dataset_builder.py`, `batch_detect_compare.py`, `annotation.py`, `negative_samples.py`, `export.py`, `dataset_index.py`, `api.py`, `routes/chunked_uploads.py`, `routes/copilot_support.py`, `web/index.html` | `PASS` (`2.9.67.85` `cp0051`) |
| `HR-84-MCP-AUTO-APPROVE` | MCP hardcoded `ctx.elicit()` blocked unattended overnight local runs | E2E `resolve_mcp_auto_approve_policy` (off/scoped/full + remote HTTPS hard-block) | Local MCP Permissions | `thermoai/mcp_server.py` | `PASS` (`2.9.67.84` `cp0050`) |
| `HR-84-MCP-SAVED-FOLDERS` | MCP required manually repeating saved web-app dataset/detect folder paths | E2E `get_saved_workspace_status()` (0 raw path leaks) + `start_training` & `start_batch_folder_detection` fallback | MCP Workspace Integration | `thermoai/mcp_server.py` | `PASS` (`2.9.67.84` `cp0050`) |
| `HR-84-MCP-TRAIN-SPEED-FLAGS` | `cp0049` flags (`one_cycle_lr`, `val_period`, `cuda_fast_kernels`, `filter_untrained_classes`) missing from MCP tools | E2E POST payload checks in `start_training` & `start_batch_folder_detection` | MCP Training/Detect Parity | `thermoai/mcp_server.py` | `PASS` (`2.9.67.84` `cp0050`) |
| `HR-84-MCP-UI-AUTOCONFIG` | Auto-configure wrote legacy `~/.gemini/antigravity/mcp_config.json` without permission mode | Verified `~/.gemini/config/mcp_config.json` target + 0 missing CSS UI selector | MCP Host Auto-Configure | `thermoai/routes/system_integrations.py`, `thermoai/web/index.html` | `PASS` (`2.9.67.84` `cp0050`) |
| `HR-83-ONECYCLE-LR` | Ultralytics epoch-level `Cos_LR` lacked per-batch 1cycle super-convergence & raw PyTorch `OneCycleLR` breaks on Ultralytics epoch `step()`/`last_epoch`/warmup | Verified `<1e-12` LR & momentum parity vs `torch.optim.lr_scheduler.OneCycleLR` + epoch-shim non-overwrite + overstep clamp + resume fast-forward | Training LR Scheduler | `folder_supervision.py`, `yolo26_obb.py`, `training_models.py`, `training_job_runner.py`, `settings.py`, `web/index.html` | `PASS` (`2.9.67.83` `cp0049`) |
| `HR-83-ZERO-RISK-GPU-OPTIM` | `optimizer.zero_grad()` memset overhead and unfused AdamW steps on CUDA | `zero_grad(set_to_none=True)` + safe CUDA `fused=True` AdamW upgrade in `build_optimizer()` | Training Optimizer Throughput | `thermoai/folder_supervision.py` | `PASS` (`2.9.67.83` `cp0049`) |
| `HR-82-DETECTOR-VRAM-RELEASE` | Idle `thermoai.inference_worker` held ~5.3 GiB VRAM during training, causing Shared GPU spill | E2E `serve()` `__unload__` + `poll_persisted_jobs()` idle release (container stays healthy) + `api.py` pre-train stop | Inference Worker & Training Launch | `thermoai/inference_worker.py`, `thermoai/api.py`, `.env.example`, `docker-compose.multi.yml`, `docker-compose.inference-worker.yml` | `PASS` (`2.9.67.82` `cp0048`) |
| `HR-82-OPTIONAL-VAL-PERIOD` | Running full validation on every epoch slowed multi-stage runs with no optional skip control | `should_validate_epoch()` tests (`vp=1,3,5`, Epoch 1, final 2, stop flags) + `ValPeriod` setting + UI check | Training Validation Schedule | `thermoai/settings.py`, `thermoai/training_models.py`, `thermoai/training_job_runner.py`, `thermoai/yolo26_obb.py`, `thermoai/web/index.html` | `PASS` (`2.9.67.82` `cp0048`) |
| `HR-82-OPTIN-CUDA-FAST-KERNELS` | Needed opt-in cuDNN benchmark + TF32 speedup for fixed 1024px RTX 4090 tiles without mutating defaults | `TrainRequest` default `False` + `folder_supervision.py` HR-49 invariant intact + UI toggle check | Training Throughput (Opt-In) | `thermoai/training_models.py`, `thermoai/training_job_runner.py`, `thermoai/web/index.html` | `PASS` (`2.9.67.82` `cp0048`) |
| `HR-81-REVIEW-ASPECT-SYNC` | `objectFit: "fill"` against unpersisted `[1024, 1024]` fallback stretched PV tables and shifted SVG boxes | UI hooks + persisted `det.rasterDims`/`det.activeRunId` + `tileInfo`/`onNaturalSize`/`/annotation/inspect` sync | Review & Native Tile Modal | `thermoai/web/index.html` | `PASS` (`2.9.67.81` `cp0047`) |
| `HR-81-ZERO-MISSING-CSS` | 44 uncompiled Tailwind utility classes broke `cp0046` Classwise modal, active toggles, and rose/red badges | Full-bundle CSS scanner verifying `0` missing CSS classes + `121` JSX components | Web UI Styling & Layout | `thermoai/web/index.html` | `PASS` (`2.9.67.81` `cp0047`) |
| `HR-81-FAST-SCAN-PREPARE` | Full-IDAT `image.verify()` made Scan & Prepare read gigabytes on every restart | O(1) PNG IHDR+IEND & JPEG SOI+EOI validation + truncated PNG/JPEG rejection + 300-file speed test | Dataset Scan & Prepare | `thermoai/training.py`, `thermoai/annotation.py` | `PASS` (`2.9.67.81` `cp0047`) |
| `HR-81-UNTRAINED-CLASS-GUARD` | Frozen random 41-class rows fired 59%–88% false alarms on pretrained DOTA neck features | `resolve_trained_classes_for_checkpoint()` YAML/metadata/classwise tests + `DetectRequest` default + zero-init guard | Training Head Init & Detect Filtering | `folder_supervision.py`, `yolo26_obb.py`, `training_job_runner.py`, `inference_job_runner.py`, `schemas.py`, `routes/detection_actions.py`, `web/index.html` | `PASS` (`2.9.67.81` `cp0047`) |
| `HR-80-CLASSWISE-COMPARE-VER` | Added Classwise-First UI (Review/Batch/History/Feedback), direct Training & Detection Run Comparison, `app_version` run/export provenance, and eliminated 19 silent `except ...: pass` blocks | 126-file AST/symtable/undefined/silent-except/import audit (`0` hits), 121-component JSX check, E2E tests for Store, Batch, History, Feedback delete-class, Training & Detection Compare, GeoJSON `app_version`, 8/8 preflight gates | Full Stack (Store, API, Exports, Review/Detect/Train UI) | `store.py`, `training.py`, `training_job_runner.py`, `inference_job_runner.py`, `export.py`, `feedback_manager.py`, `routes/training_metrics.py`, `routes/detection_status.py`, `routes/detection_actions.py`, `routes/feedback.py`, `web/index.html`, + 6 silent-except modules | `PASS` (`2.9.67.80` `cp0046`) |
| `HR-79-OPT2-NCC-WARN` | Hard Sobel gradient NCC `< 0.18` gate rejected valid cross-palette raw frames that `v2.9.59` accepted | Default warn-only acceptance + `SOLARPV_STRICT_GRADIENT_NCC=1` strict rejection runtime tests | Option 2 Raw Registration | `thermoai/plugins/raw_frame_registration.py` | `PASS` (`2.9.67.79` `cp0045`) |
| `HR-79-OPT2-HULL-FALLBACK` | Edge orthomosaic boxes outside RANSAC hull lost raw frame projection even when an in-bounds registered frame existed | Hull-preferred vs. in-bounds fallback promotion unit tests | Option 2 Raw Projection | `thermoai/inference.py` | `PASS` (`2.9.67.79` `cp0045`) |
| `HR-79-OPT3-SAHI-CLAMP` | Option 3 tiled SAHI `stitch_tile_spanning_detections()` omitted `source_width`/`source_height`, risking border `ExportError` | Source-bound call verification + 126-file AST/symtable | Option 3 Standalone Tiled Batch | `thermoai/inference.py` | `PASS` (`2.9.67.79` `cp0045`) |
| `HR-79-RAW-OOM-CORE` | CUDA OOM split inside `_predict_raw_batch_core()` recursed into `_predict_raw_batch()`, running Pass-2 twice | Mock OOM-split call-count verification (`count == 1`) | Option 2 & 3 Raw Batching | `thermoai/inference.py` | `PASS` (`2.9.67.79` `cp0045`) |
| `HR-79-OPT23-RAW-BATCH-16` | Untouched `RawBatchSize` auto-scaled to 24 full raw frames under FP32 inference | `resolve_vram_aware_batch_size(..., max_batch=16)` matrix assertions | Option 2 & 3 VRAM Sizing | `thermoai/inference_job_runner.py` | `PASS` (`2.9.67.79` `cp0045`) |
| `HR-78-FP32-INFER-PARITY` | Forced CUDA FP16 (`half=True`/`quantize`) without FP32 Attention guard caused false-class explosions vs `SolarPV_v2_9_59.zip` | Mock CUDA `predict_batch()` default FP32 + opt-in `SOLARPV_INFERENCE_FP16=1` checks | YOLO26-OBB Inference | `thermoai/yolo26_obb.py` | `PASS` (`2.9.67.78` `cp0044`) |
| `HR-78-STITCH-BOUNDS-CLAMP` | Unclamped stitched/coalesced rotated OBBs triggered `ExportError: extends outside the orthomosaic bounds` | Border-tilted pair tests for `stitch_tile_spanning_detections()` & `coalesce_collinear_linear_anomalies()` | Cross-Tile Stitching & Export | `thermoai/defect_stitching.py`, `thermoai/hybrid_pipeline.py`, `thermoai/inference.py` | `PASS` (`2.9.67.78` `cp0044`) |
| `HR-78-NONFATAL-ZIP-EXPORT` | Auto-orthomosaic ZIP errors hard-failed completed inference jobs instead of matching `v2.9.59` graceful handling | Branch check + 126-file AST/symtable + 8/8 preflight gates | Inference Job Completion | `thermoai/inference_job_runner.py` | `PASS` (`2.9.67.78` `cp0044`) |
| `HR-77-FULL-AUDIT` | Full-site audit found 8 bugs/errors/partial implementations (`shutil` NameError, 2 broken relative imports, stale `training_snapshot`, 0-feature batch crash, 6 RBAC gaps, PROJ datum grid fallback, missing per-site feedback UI) | Full 126-file AST undefined-name scan (`0` hits), cross-module import scan (`0` hits), 121-component JSX scan (`0` undefined), RBAC & CLAHE runtime checks, `8/8` preflight gates | Full Stack (Backend + UI + Security + Geo) | `missed_geojson_import.py`, `annotation.py`, `system_integrations.py`, `api.py`, `auth.py`, `geo.py`, `batch_detect_compare.py`, `dataset_builder.py`, `feedback_manager.py`, `index.html` | `PASS` (`2.9.67.77` `cp0043`) |
| `HR-76-STORAGE-SQLITE-VACUUM-UI` | No UI visibility into SQLite/WAL/cache growth or one-click `VACUUM` compaction in Settings | Real SQLite + VLM DB freelist+WAL reclamation test, `GET /storage` & `POST /vacuum` route E2E, HTTP 409 active-job guard, admin RBAC, 8 preflight gates | Settings → Email & Backup Maintenance | `thermoai/store.py`, `thermoai/routes/system_integrations.py`, `thermoai/auth.py`, `thermoai/web/index.html` | `PASS` (`2.9.67.76` `cp0042`) |
| `HR-75-REVIEW-VECTOR-ASPECT-ALIGN` | Wide/tall orthomosaics stretched raster & XYZ tiles via `Math.max(200, ...)` while SVG stayed unstretched (`xMidYMid meet`), shifting vectors near top/bottom edges | Aspect-ratio math check + UI marker assertions (`preserveAspectRatio='none'`, no `Math.max(200, Math.round(...))`) + 8 preflight gates | Review Map & Native Tile Modal | `thermoai/web/index.html` | `PASS` (`2.9.67.75` `cp0041`) |
| `HR-74-MASTER-GEOJSON-CLIP-RETURN-FIX` | `_filter_geojson_to_raster_bounds()` returned `None` when Shapely STRtree was active, causing `[WinError 2] ... \None` in Batch Folder Master GeoJSON runs | Master GeoJSON clip return verification (`has_geo_deps=False`) + 124-file AST/symtable + 8 core preflight gates | Batch Folder Master GeoJSON Compare | `thermoai/batch_detect_compare.py`, `thermoai/inference_job_runner.py` | `PASS` (`2.9.67.74` `cp0040`) |
| `HR-73-TP-LINEAGE-ROLE-FIX` | Post-training commit crashed with `Unsupported run/dataset lineage role: reviewed_confirmed_positives` when Confirmed Positives (1.0x) were included | Fresh DB + legacy DB `run_datasets` CHECK constraint rebuild test preserving prior rows & FK integrity (`SCHEMA_VERSION == 13`) | Training Completion & Lineage Persistence | `thermoai/store.py` | `PASS` (`2.9.67.73` `cp0039`) |
| `HR-72-ATTN-HALF-DTYPE-FIX` | `_heliorise_attention_fp32_forward` cast inputs to FP32 with autocast off even on `.half()` Attention modules, causing `Input type (float) and bias type (struct c10::Half) should be the same` | PyTorch unit test covering FP32 & `.half()` Attention modules with both FP16 & FP32 inputs | AMP Training & Sequential Validation | `thermoai/folder_supervision.py` | `PASS` (`2.9.67.72` `cp0038`) |
| `HR-71-CLASS-ONLY-2X-NEG` | Needed class-only 2.0x negative feedback without penalizing real defects | E2E quicktest (`export_class_only_negative_tiles` + `NegativeSampleStore` + `validate_manifest_payload`) verifying `group_masks=[12,27]`, `weight=2.0`, real hotspot preserved | Review & Training Partial Supervision | `thermoai/negative_samples.py`, `thermoai/training.py`, `thermoai/routes/detection_actions.py`, `thermoai/web/index.html` | `PASS` (`2.9.67.71` `cp0037`) |
| `HR-71-V59-PARITY-AND-SPEED` | Regressed Review ZIP buttons & Show-all-41 toggle; per-step AMP `.item()` CUDA sync & Make Data full-file collar read | Static AST/symtable + UI marker & zero-CUDA-sync verification + 8 preflight gates | Training, Make Data, Review Exports & Focus Classes | `thermoai/folder_supervision.py`, `thermoai/dataset_builder.py`, `thermoai/web/index.html` | `PASS` (`2.9.67.71` `cp0037`) |
| `HR-70-METRICS-AND-REVIEW-BULK` | Metrics showed unused 41-class taxonomy rows; full-send Save All & Bulk Review ran per-ID SQLite loops; Review state bled across sites | 10,000-box `bulk_review_detections` (`1.480s`) + `count_active_detections` + UI marker & 8 preflight checks | Metrics, Review Save All & Bulk Review | `thermoai/store.py`, `thermoai/routes/detection_actions.py`, `thermoai/web/index.html` | `PASS` (`2.9.67.70` `cp0036`) |
| `HR-69-UI-QUEUE-SYNC` | Focus classes showed all taxonomy classes, Review Batch Sites showed site 1 for non-batch runs, and Clear Queue resurrected cleared manifests | Static AST/symtable + JS syntax (`node --check`=False) + 8 core preflight gates | Train Focus Classes, Review Header & Batch Queue | `thermoai/routes/detection_actions.py`, `thermoai/web/index.html` | `PASS` (`2.9.67.69` `cp0035`) |
| `HR-68-BULK-CLEAR-FIX` | Clear All & Import GeoJSON (`replace_existing=True`) hung on 17k-detection runs due to ~250k per-ID SQLite opens | 17,000-ID bulk clear quicktest (`0.100s`, exact TP/manual removal + preservation) | Review Clear All & Import GeoJSON | `thermoai/annotation.py` bulk quicktest (existing tests untouched) | `PASS` (`2.9.67.68` `cp0034`) |
| `HR-67-SQLITE-PURGE` | `purge_reviewed_exports_for_asset()` read every `export_manifest.json` on disk per site | Isolated quicktest with `Path.read_text` spy (0 JSON reads) + legacy backfill + issue-hash isolation | Batch & GeoJSON Compare Feedback Purge | `thermoai/annotation.py` quicktest (existing tests untouched) | `PASS` (`2.9.67.67` `cp0033`) |
| `HR-67-DIAG-STRTREE` | `diagnose_missed_issue()` linearly scanned all surviving model boxes per missed issue | 100 missed issues × 2,000 model boxes STRtree parity & timing quicktest (`0.301s`, 100/100 hits) | Batch & Single Missed-Issue Diagnostics | `thermoai/missed_diagnostics.py` quicktest (existing tests untouched) | `PASS` (`2.9.67.67` `cp0033`) |
| `HR-66-DEEP-PERF-AUDIT` | Post-tiling delays from peak-RAM underestimation, per-batch ThreadPoolExecutor oversubscription, O(N^2) reflectance neighbor masking, uncapped Pass-2 speckle (488k boxes), unindexed historical cleanup, and missing stage telemetry | Isolated quicktests (defaults, persistent pool reuse, Pass-2 cap <=24, STRtree + grid fallback, 10s heartbeat, v13 backup + 7 indexes) | Full-Site Batch & Single Detection | `docs/BATCH_PERF_AUDIT_cp0014_vs_cp0031.md` (existing test files unmodified per Rule 7) | `PASS` (`2.9.67.66` `cp0032`) |
| `HR-65-POST-TILE-HANG-FIX` | Single-ortho Option 1 at `conf=0.10` hung 30–50 min after `Processed 231 of 231` due to dropped `merging` phase update, $O(N^2)$ `coalesce_collinear_linear_anomalies`, and blocking 500-JPEG export | 1,502-fragment STRtree coalesce benchmark (`<1.5s`) + unthrottled `_job_update` phase transition test | Option 1, 2, 3 & Batch Post-Tile Merging/Export | `tests/test_v2_9_67_65_post_tile_hang_cancel_val_cleanup_and_issue_dup.py` | `PASS` (`2.9.67.65` `cp0031`) |
| `HR-65-FAST-CANCEL` | Stop/Cancel hung during post-tile merging/export and Run Setup hid Stop button | Cooperative `cancel_check` propagation across merging/stitching/geo-NMS + UI Stop button contract | Option 1, 2, 3 & Batch Stop/Cancel | `tests/test_v2_9_67_65_post_tile_hang_cancel_val_cleanup_and_issue_dup.py` | `PASS` (`2.9.67.65` `cp0031`) |
| `HR-65-VAL-SPEEDUP-AND-CLEANUP` | Training cleaned virtual dataset cache before lineage/bundle/job commit; per-image `.to(device)` slowed validation | Source ordering assertion (`cleanup_virtual_dataset_cache` strictly after terminal commit) + vectorized validator | Training Validation & Post-Use Cleanup | `tests/test_v2_9_67_65_post_tile_hang_cancel_val_cleanup_and_issue_dup.py` | `PASS` (`2.9.67.65` `cp0031`) |
| `HR-65-ISSUE-DUP-VALIDITY` | Re-running same ortho/site name with different issues purged/superseded earlier issues | Canonical `compute_geojson_issues_sha256` purge & batch supersede preservation vs duplicate replacement test | Batch & GeoJSON Compare Duplication | `tests/test_v2_9_67_65_post_tile_hang_cancel_val_cleanup_and_issue_dup.py` | `PASS` (`2.9.67.65` `cp0031`) |
| `HR-64-HYBRID-RAM-LOADER` | Windowed Rasterio re-decompressed strips per tile and re-read GeoTIFFs across downstream site phases | Optional Hybrid RAM preload + 1-site cache window/overview parity + automatic windowed fallback test | Option 1 & Option 2 Orthomosaic Inference & Batch | `tests/test_v2_9_67_64_hybrid_ram_loader_strtree_geonms_and_quantize.py` | `PASS` (`2.9.67.64` `cp0030`) |
| `HR-64-STRTREE-POST-QUANTIZE` | $O(N^2)$ `geospatial_nms`, sequential CPU Pass-2, 500-JPEG blocking batch ZIPs, and Ultralytics `half=` deprecation spam | 724-box `STRtree` Geo-NMS benchmark, parallel tile Pass-2, `quantize` resolution, & fast batch export test | Options 1, 2, 3 & Batch Post-Processing | `tests/test_v2_9_67_64_hybrid_ram_loader_strtree_geonms_and_quantize.py` | `PASS` (`2.9.67.64` `cp0030`) |
| `HR-63-BATCH-PERF` | Repeated GeoTIFF opens (~750/site in ZIP export + ~200/site in diagnostics), 500–1,200 SQLite commits/site, single-threaded 120MP Wallis pre-pass, and repeated Master GeoJSON re-projection slowed 100-site batches | Single-reader spy test (1 open for 60 windows) + 40-feature bulk SQLite compare/harvest benchmark | Batch Folder Inference, Compare & Export | `tests/test_v2_9_67_63_batch_speedups_and_scrollable_runs_window.py` | `PASS` (`2.9.67.63` `cp0029`) |
| `HR-63-RUNS-SCROLL-LIVE-TOP` | Unbounded runs table pushed `GPU Queue & Worker Logs` off-screen and sorted finished runs above queued runs | Scrollable `max-h-72` + sticky `thead` + `statusRank` live/queued-top & zero-missing-CSS audit | Detect -> Runs & Queue UI | `tests/test_v2_9_67_63_batch_speedups_and_scrollable_runs_window.py` | `PASS` (`2.9.67.63` `cp0029`) |
| `HR-62-BATCH-QUEUE-CLEAR` | Batch process lacked an action to drain queued jobs & clear the persistent queue view | SQLite `clear_queued_inference_jobs` + `clear-queue` route & UI contracts | Batch Folder & GPU Queue | `tests/test_v2_9_67_62_batch_queue_clear_persistence_and_qgis_zoom.py` | `PASS` (`2.9.67.62` `cp0028`) |
| `HR-62-QUEUE-PERSIST-REFRESH` | Hard refresh wiped scanned/queued batch window state or resurrected cleared manifests | Persisted `det.batchSites`/`det.queueWindowOpen`/`det.gpuQueueEntries` + string-safe `UIStateStore` cleared flag test | Detect & Batch Queue Persistence | `tests/test_v2_9_67_62_batch_queue_clear_persistence_and_qgis_zoom.py` | `PASS` (`2.9.67.62` `cp0028`) |
| `HR-62-QGIS-CANVAS-ZOOM` | Wheel zoom scaled around raster center (drifting off-center targets) and `Z` did not frame selected feature | Multi-step cursor-pixel stationarity (`<0.25 px` drift) + marquee box-zoom & zero-missing-CSS audit | Review, Annotate, NativeTile & Inspector Canvases | `tests/test_v2_9_67_62_batch_queue_clear_persistence_and_qgis_zoom.py` | `PASS` (`2.9.67.62` `cp0028`) |
| `HR-61-LIVE-DETECT-BATCH-LOG` | Run Setup & Batch Folder lacked an embedded live process/worker log window | Single-job & multi-site batch live-log aggregator + UI/route order test | Detect & Batch Process UI | `tests/test_v2_9_67_61_live_log_window_and_hr_p1_registration.py` | `PASS` (`2.9.67.61` `cp0027`) |
| `HR-61-P1-REG-IDENTITY` | Option 2 dynamic registrar import failure; perimeter nodata SIFT starvation; aliased homography reversibility gap; unvalidated multi-view hull | Nodata mask, structural gradient NCC (`>=0.18`), yaw-first 180°, support-hull & registrar test | Raw-Frame Registration (`HR-P1`) | `tests/test_v2_9_67_61_live_log_window_and_hr_p1_registration.py` | `PASS` (`2.9.67.61` `cp0027`) |
| `HR-60-E2E-VAL-TUPLE` | `FolderMaskedE2ELoss.__call__` raised `TypeError: tuple indices must be integers or slices, not str` when `OBB` head returned `(decoded, branch_dict)` in `eval()` validation | Train dict + eval 2-tuple loss parity test | YOLO26-OBB Epoch & Final Validation | `tests/test_v2_9_67_60_audit_fixes_rerun_vlm_and_exports.py` | `PASS` (`2.9.67.60` `cp0026`) |
| `HR-60-AUDIT-ROLLUP` | Detect/Feedback JSX crashes, batch re-run duplication, full-GeoTIFF strip decode, premature `resolved_run_config.json`, unscaled `TileBatchSize=32`, and VLM `bbox_2d` padding/tilt drift | 7-test behavioral suite + strict JS lexer | Detect, Batch Compare, Export, Train & VLM | `tests/test_v2_9_67_60_audit_fixes_rerun_vlm_and_exports.py` | `PASS` (`2.9.67.60` `cp0026`) |
| `HR-59-MAINT-QUICKWINS` | Per-batch branch telemetry overhead, scattered docs guidance, and missing resolved run config | Sampled telemetry, docs index & run-config test | Maintainability Quick Wins | `tests/test_v2_9_67_59_maintainability_quick_wins.py` | `PASS` (`2.9.67.59` `cp0025`) |
| `HR-58-ROLLUP-RAW-MISS` | Needed cumulative rollup and explicit Option 2 raw-miss routing ledger | Rollup & JSONL raw-miss ledger test | Feedback & Release Rollup | `tests/test_v2_9_67_58_rollup_and_option2_raw_miss_routing.py` | `PASS` (`2.9.67.58` `cp0024`) |
| `HR-57-DELTA-T-HOVER-I` | `Pass-2 min ΔT (°C)` lacked a compact hover info badge | Hover `i` tooltip assertion | Detection UI | `tests/test_v2_9_67_57_delta_t_hover_tooltip.py` | `PASS` (`2.9.67.57` `cp0023`) |
| `HR-56-SAFE-PURGE-ALL` | No receipt-backed purge-all action for reviewed feedback pools | Dry-run & receipt regression test | Feedback Lifecycle | `tests/test_v2_9_67_56_safe_purge_all_reviewed_data.py` | `PASS` (`2.9.67.56` `cp0022`) |
| `HR-54-FEEDBACK-ZOOM-MODAL` | Reviewed Feedback cards lacked click-to-zoom inspection | Zoom modal markup & state regression test | Reviewed Feedback UI | `tests/test_v2_9_67_54_feedback_zoom_modal.py` | `PASS` (`2.9.67.54` `cp0020`) |
| `HR-53-TILE-BATCH-32` | Default `TileBatchSize=8` underutilized GPU during orthomosaic batch inference | Default `TileBatchSize=32` & guard presence test | Inference Throughput & Audit | `tests/test_v2_9_67_53_tile_batch_32_and_audit_guards.py` | `PASS` (`2.9.67.53` `cp0019`) |
| `HR-52-ISSUE-CROP-512` | Option 1 single-issue exports rendered full orthomosaics with missing/off-center markers | 512x512 centered strip test on `render_single_issue_marked_jpeg` | Option 1 Export & Issue Framing | `tests/test_v2_9_67_52_issue_strip_512_center_marker.py` | `PASS` (`2.9.67.52` `cp0018`) |
| `HR-51-CKPT-DTYPE-BATCH` | Half-stripped checkpoints could retain float16 bias/buffer dtypes during final validation; multi-site batch jobs showed ambiguous transition into `geojson_compare` | Mixed Half bias/buffer normalization test + `geojson_compare` status check | Checkpoint Validation & Batch Telemetry | `tests/test_v2_9_67_51_ckpt_dtype_normalization_and_batch_heartbeat.py` | `PASS` (`2.9.67.51` `cp0017`) |
| `HR-50-PROBIOU-ACCUM-BRANCH` | Pure-`ProbIoU` lacked FP32 backward guard when NWD unchecked; `_step_epoch` reset wiped `_step_active_classes` across epoch accumulation boundaries; `E2ELoss` hid `one2many` telemetry; `thermal_aug` used `setdefault` | Live `_safe_probiou_fp32` + cross-epoch `_step_active_classes` + `FolderMaskedE2ELoss` telemetry checks | OBB Loss, Accumulation Masking & Telemetry | `tests/test_v2_9_67_50_safe_probiou_accum_boundary_and_branch_losses.py` | `PASS` (`2.9.67.50` `cp0016`) |
| `HR-49-PRE-BCE-MASK` & `TF32/CUDA-ORACLE` | Shared `.59`/`.45`–`.48` `_MaskAwareBCE` evaluated `F.binary_cross_entropy_with_logits` before masking (`NaN * 0.0 = NaN` and ATen `-inf - (-inf) = NaN` on ignored classes); preflight oracle only tested CPU; epoch-start telemetry read stale `tloss` | Live PyTorch autograd `NaN`/`+Inf`/`-Inf` ignored-class & incomplete-label-anchor pre-BCE masking test + dual CPU/CUDA preflight oracle + `found_inf_per_device` & TF32 metadata checks + `batch==0` zero-sync telemetry test | Masked OBB BCE Loss, GPU Backend Telemetry & Preflight Oracle | `tests/test_v2_9_67_49_pre_bce_mask_tf32_audit_and_cuda_oracle.py` | `PASS` (`2.9.67.49` `cp0015`) |
| `HR-48-ATTN-PICKLE` & `ZERO-SYNC/PNG/REPLAY` | End-of-Epoch-1 `save_model()` failed with `Can't pickle local object '_wrap_attention_modules_fp32.<locals>...'`; `loss()` had residual CUDA-to-CPU syncs; Windows `file_system` sharing strategy & full Pillow `image.verify()` PNG integrity check had been removed since `.59`; grayscale mirrors of validation tiles were omitted from replay leak prevention | Live `pickle.dumps` + `deepcopy(model).half()` + `torch.save`/`torch.load` test + zero-`.cpu()` loss AST check + truncated-PNG rejection test + RGB-vs-`_gray` validation replay leak test | YOLO26-OBB Checkpoint Saving, DataLoader IPC, Image Integrity & Replay Leak Guard | `tests/test_v2_9_67_48_pickle_attention_zero_sync_png_verify_and_gray_replay.py` | `PASS` (`2.9.67.48` `cp0014`) |
| `HR-47-OBB-AMP` & `UI-CANCEL/CLEAR` | `1024x1024` P3 (`128x128` grid) `FP16 probiou` overflowed `65504` (`NaN` at Epoch 7 in `Run_A-3-fresh`); `AdamW` presets had `Warmup_Bias_LR=0.1`; cancelling training lacked a completion popup modal; AI Assistant lacked a `Clear` conversation button & SQLite clear route | Live PyTorch `1024px` `FP16 probiou` + FP32 `_disable_amp_autocast` & `C2PSA` `Attention` test + `AdamW` `Warmup_Bias_LR=0.0` check + SQLite/Ledger AI conversation clear test + strict JS lexer & UI contract check | YOLO26-OBB AMP Stability, Presets, Training Cancel Popup & AI Assistant | `tests/test_v2_9_67_47_fp32_obb_loss_v2959_opt_cancel_popup_and_ai_clear.py` | `PASS` (`2.9.67.47` `cp0013`) |
| `HR-46-LNCH-01..03` | `--no-deps` in `Launch_Solar_PV_Thermography_Detection_App.bat` `[Fast Upgrade]` tripped `test_pip_consistency_and_vlm_isolation.py`; unquoted `%BUILT_EXE%` inside `if (...)` in `Build_Windows_EXE.bat` crashed `cmd.exe` on paths containing `)`; `'%INSTALL_DIR%'` single-quote interpolation risked apostrophe path failure; `Update_Hosted_Docker.bat` missed `.env` & `docker-compose.multi.yml` checks | 12-file `.bat` block-parentheses & `goto`-label static analyzer + `test_pip_consistency_and_vlm_isolation.py` (`6/6`) + `test_v2_9_57_2` (`3/3`) | All 12 `.bat` & 6 `.ps1` Windows/Docker Launchers & VLM SFT Export | `tests/test_v2_9_67_46_all_launchers_parentheses_and_nodeps_audit.py` | `PASS` (`2.9.67.46` `cp0012`) |
| `HR-45-DOC-SYNC` & `HR-45-TORCH-TIMEOUT` | `cp0010` root ledger headers lagged at `2.9.67.43` and `install_torch.py` had 2 untimed `pip install` `subprocess.run` calls | Whole-repo non-test `subprocess.run` timeout AST scan (including root `.py` entrypoints), `install_torch` `TimeoutExpired -> 124` + persistent cache mock test, and 7-document version sync assertion | Root Entrypoints, PyTorch Installer & Release Ledger Integrity | `tests/test_v2_9_67_45_doc_sync_and_root_subprocess_timeouts.py` | `PASS` (`2.9.67.45` `cp0011`) |
| `HR-44-NAN/AMP/SEC20` | `clip_grad_norm_` turned `Inf` grads into `NaN` (`inf*0=nan`) and `GradScaler(enabled=False)` poisoned model/EMA weights in `Run_1` Epoch 9 Batch 438; `PRESETS['ir_gpu']` lacked `AMP=True`; `vlm_trainer.py` used `zf.extractall`; `runtime_acceptance.py` had 3 untimed `subprocess.run` calls | Live PyTorch `Inf`-gradient `GradScaler(enabled=False)` 6-head dual-E2E simulation + `ir_gpu` preset check + 123-module `extractall`/`subprocess.run` AST gate + `HybridRAGStore` traversal check | YOLO26-OBB Numerical Stability, GPU Presets, VLM Workspace Extraction & Hosted Security | `tests/test_v2_9_67_44_nan_grad_immunity_ir_gpu_amp_and_sec20_closure.py` | `PASS` (`2.9.67.44` `cp0010`) |
| `TRN-SPEED-01..05` & `ISS-SEC/DEF/RUN/INT/PERF/REL/REG` | 108 per-batch CUDA boolean-mask D2H syncs + 2-worker Windows clamp slowed GPU training; unbounded `.json.gz` restore bomb; unfenced worker restore; `/api/v1/vlm/*` reviewer escalation; S3 `HEAD -> put_object` presign; plaintext `SettingsStore` secrets; queued training cancel deadlock; ONNX `:ort_rollback` self-corruption; 87 remaining non-test `except: pass` blocks | Live PyTorch AdamW `index_select`/`index_copy_` fixture, gzip-bomb + active-job restore fence fixtures, 106-char queued training cancel -> re-enqueue fixture, RBAC/JWKS/S3/SettingsStore negative security matrix, and whole-repo non-test AST scan | YOLO26-OBB GPU Training, Backup/Restore, Hosted Auth/RBAC, Object Storage, Job Lifecycle, Docker & Installers | `tests/test_v2_9_67_43_training_speed_and_complete_audit_report_closure.py` | `PASS` (`2.9.67.43` `cp0009`) |
| `HR-42-VLM/REG/LIKE` | VLM `batch_reclassify_detections` passed `notes=` instead of `rationale=` & omitted `class_name`; `embedded_photo_pose` failed on `b'S'`/`b'W'`, `(num,den)` rationals & DJI XMP; `180°` return-pass drone frames failed matching; `list_detections_page` left `_`/`%` unescaped in `LIKE` | End-to-end SQLite+VLM batch reclassification + `det_a1` vs `detXa1` search fixture, APP1 DJI XMP R-JPEG fixture, and `180°` southbound PV homography fixture | Standalone VLM Batch Reclassification, `HR-P1` Raw-Frame Registration & Detection Search | `tests/test_v2_9_67_42_vlm_batch_reclass_hr_p1_xmp_rot_and_like_escape.py` | `PASS` (`2.9.67.42` `cp0008`) |
| `HR-41-COORD/SPLIT/KML/TOK/SILENT` | `ReviewPage` sent `?x=&y=` to `/coordinates` (HTTP 422 vs `pixel_x`/`pixel_y`); `split_multi_module_footprint_detections` mutated/renamed detections when 2nd hit was degenerate 1D touch; KML dropped interior hole rings & `crs_wkt`-only multi-CRS assets; `ai_provider` dropped OpenAI/Anthropic/Ollama token usage; 61 remaining silent `except Exception: pass` blocks | Rotated-affine `EPSG:32643`+`EPSG:32644` hole GeoJSON/KML fixture, degenerate `LineString` vs 2-`Polygon` STRtree split fixture, 3-provider token normalization fixture, and 123-module AST scan | Review Map Coordinates, Module Footprint Association, Multi-CRS GeoJSON/KML Export, VLM Benchmarking & Diagnostics | `tests/test_v2_9_67_41_hr_p2_p4_coords_holes_multisplit_and_tokens.py` | `PASS` (`2.9.67.41` `cp0007`) |
| `FE-03..08`, `API-01..05`, `TRN-03`, `GIS-01..02`, `PKG-01` | Desktop `*_onnx_package.zip` suffix bypass; 48 silent `except Exception: pass` route/VLM blocks; unshuffled `train.txt` under `Rect=True`; collinear/anisotropic homographies & `<16` 0.72-SIFT matches; `api()` masking `AbortError`; duplicate MCP copy button & unwired `/api/v1/system/integrations` panel | AST zero-silent-except scan across 6 modules, `onnx_export`/`dataset_build` confinement checks, `raw_frame_registration` anisotropy/PCA/0.78-SIFT checks, and frontend contract assertions | Full Webapp, FastAPI Security, YOLO26-OBB Training, Raw-Frame Registration & Windows Preflight | `tests/test_v2_9_67_40_full_audit_remediation_closure.py` | `PASS` (`2.9.67.40` `cp0006`) |
| `HR-39-AMP-01..03` | `TrainingExecutionError: Input type (struct c10::Half) and bias type (float) should be the same` when FP32 `SEChannelAttention` received FP16 (`c10::Half`) input without `autocast` in `training_preflight.py` (plus missing `import numpy as np` on line 88) or during mixed-dtype validation | Strict ATen-faithful `_StrictATenConv2d` harness reproducing `c10::Half` vs `float` bias error and testing `SEChannelAttention.forward` across FP32/FP16/`.half()` | YOLO26-OBB `AMP=True` Preflight, Training, Validation & Inference | `tests/test_v2_9_67_39_amp_half_bias_dtype_and_se_oracle.py` | `PASS` (`2.9.67.39` `cp0005`) |
| `HR-38-NWD/SE/SUP` & `VLM-BUG-01..07` | `_NWDProbIoUBboxLoss` used `0.25` instead of `0.0625` (`1/16`) determinant constant (clamping shape/angle $W_2^2$ to `0`) and risked `fp16` overflow on `>32px` boxes; `SEChannelAttention` had step-0 `alpha=0` saddle-point & `fp32` promotion; `freeze_bn_stats` only checked once per epoch; `vlm_trainer` missed isolated `venv_vlm_lora` packages | Analytic Bures-Wasserstein equality/rotation/scale/600px fixtures, DDP env/YAML option propagation, cross-platform `venv_vlm_lora` + Full-SFT + Confirm/FP SQLite fixtures | YOLO26-OBB Training (SE, NWD+ProbIoU, IgnoreMask, FreezeBN, Preflight Oracle) & Train VLM Studio | `tests/test_v2_9_67_38_se_nwd_ignoremask_freezebn_and_vlm_audit.py` | `PASS` (`2.9.67.38` `cp0004`) |
| `HR-37-UI/MET/TRN` | Minimized older server on port `8765` served old `v2.9.67.30` UI; Ultralytics `8.4.231` omitted `trainer.batch_i`/`nb` leaving Epoch-1 table/chart blank until validation; Windows `cache=disk` crashed with `[WinError 5]` on `2x` oversampled tiles; pre-train `update_replay_bank` evicted active `train.txt` files | Stale vs matching `appVersion` opener fixture, `label_loss_items` + `train_loader` live telemetry fixture, and `ir_gpu_fast_2h` preset coercion check | Windows Launcher/Startup, Live Metrics UI, RTX 4090 Training | `tests/test_v2_9_67_37_live_metrics_fast_preset_and_win_cache_guards.py` | `PASS` (`2.9.67.37`) |
| `HR-36-REM-01..07` | Pass-2 hotspot proposals emitted Poly index `1` on Thin-Film; Canvas/Folder exports & consolidated grayscale mirrors drifted between `.txt` labels and `data.yaml` `remapped_absent_classes`; Review `export-yolo-dataset` emitted invalid `module_type: mixed`; global registration fallback ignored camera GPS prior | Poly & Thin-Film OBB consolidation, single/folder annotation export + supervision manifest validation, consolidated grayscale mirror, and JS/CSS bundle fixtures | Make Dataset, Grayscale Mirror, Annotate, Train/Supervision/Replay, Single & Batch Detect, Review Export | `tests/test_v2_9_67_36_masks_and_remapping_e2e.py` | `PASS` (`2.9.67.36`) |
| `HR-35-LNCH/BAT/TRN/APP` | `pip check` stderr warnings tripped `[4/6]` on external conflicts; `[Fast Upgrade]` skipped preflight; YAML-init `YOLO.train` dropped pretrained backbone when `self.ckpt=None`; batch scan walked `exports/images/runs` & reused stale UI cards; 21 non-Metrics CSS utilities missing | Synthetic pip-warning + external conflict fixture, nested `exports/images/runs` batch tree, full-bundle CSS & JS lexer scan | Windows Launcher, Train Setup/Worker, Batch Detect/Make Dataset, Review Map | `tests/test_v2_9_67_35_launcher_batch_training_and_full_audit.py` | `PASS` (`2.9.67.35`) |
| `HR-34-MV-01..02` | Metrics Loss & Quality charts were cramped 50/50 side-by-side at fixed 640px width and 11 CSS classes (`bg-slate-800`, `text-cyan-400`, etc.) were missing from `<style>`, hiding bar tracks & bold cyan KPIs | `test_v2_9_67_34_metrics_full_width_hidpi_charts_and_zero_missing_metrics_css` | Standard & Sequential Metrics | `tests/test_v2_9_67_33_audit_bug01_to_bug13_and_ui_contracts.py::test_v2_9_67_34_metrics_full_width_hidpi_charts_and_zero_missing_metrics_css` | `PASS` (`2.9.67.34`) |
| `BUG-01..BUG-13` | `tp_root` lineage mismatch, hardcoded CUDA NMS check, cold scratch init without pretrained backbone, missing `technology_filter` in `YOLO26OBBConfig`, unconsolidated/duplicate classwise logs, 2D `(B,A)` NWD stride IndexError, thread-local DDP option loss, unnormalized replay `tech_filter`, silent replay hash skip, in-place settings mutation, broken FP16 device check, POSIX case-sensitive YAML/labels, unguarded torch import & per-batch BN walk | `tests/test_v2_9_67_33_audit_bug01_to_bug13_and_ui_contracts.py` | Training, Folder Supervision, Replay Mixing, Inference FP16, Metrics, MCP | `tests/test_v2_9_67_33_audit_bug01_to_bug13_and_ui_contracts.py` (`7/7`) | `PASS` (`2.9.67.33`) |
| `HR-32-MV-01` | `Compare completed AI experiments` called nonexistent `GET /api/v1/jobs?kind=training` (`404`); disabling `Follow live` stopped Live Hero banner updates | Full UI-to-backend route audit + `test_no_nonexistent_jobs_list_route_and_live_hero_decoupled_from_follow_live` | Standard & Sequential Metrics, AI Advisor Compare Runs | `tests/test_v2_9_67_31_strict_js_syntax_and_metrics_wiring.py::test_no_nonexistent_jobs_list_route_and_live_hero_decoupled_from_follow_live` | `PASS` (`2.9.67.32`) |
| `HR-31-HOTFIX-01` | Blank dark page on `v2.9.67.30` due to 3 unescaped newlines inside `.join("\n")` JS string literals | Strict full-bundle JS lexer scanning every `<script>` block in `thermoai/web/index.html` | Entire web application bootstrap | `tests/test_v2_9_67_31_strict_js_syntax_and_metrics_wiring.py::test_zero_js_syntax_and_unescaped_newline_bugs_across_entire_bundle` | `PASS` (`2.9.67.31`) |
| `HR-31-MV-01` | `TrainingWorkerServices` skipped `paused` in `status_map`; `MetricsView` missed `sequential_class_finetuning` during preparing phase & lacked v2.9.59 Live Hero/switcher/auto-prune/compare controls | `training_worker_services.py` & `MetricsView` wiring test | Standard & Sequential Metrics | `tests/test_v2_9_67_31_strict_js_syntax_and_metrics_wiring.py::test_metrics_hero_mode_switcher_autoprune_and_paused_backend_wiring` | `PASS` (`2.9.67.31`) |
| `HR-30-MAP/TRN/PAR` | `v2.9.59` -> React UI regressions: missing Review Map `Issues: On/Off`, map CRS coordinates, `+ Missed Training`, `Server Undo`, `VLM Patterns`, broken Pause/Resume phase check, missing `LIVE` Metrics badges / `Epoch CSV` / `Copy Link` / `Clear All` / `Compare Selected Runs` / persistent chat history / `Use in Train` / `Hosted Files` | Full `SolarPV_v2_9_59.zip` vs `HelioRise_v2.9.67.29.zip` endpoint & button parity audit | Review Map, Train Setup/Metrics, AI Advisor/VLM Sidebar, Make Dataset, Runtime Settings | `tests/test_v2_9_67_30_v2959_parity_and_mapping_metrics.py::test_v2959_additive_ui_parity_mapping_and_metrics_wiring` | `PASS` (`2.9.67.30`) |
| `HR-29-MV-01..02` | Standard & Sequential Metrics shared one `selectedRunName` state/live-poller, lacked an epoch-wise table, omitted 3 loss series + `recall` + endpoint values on charts, and lacked interactive classwise checkboxes/KPIs/bars | Static wiring & layout audit of `MetricsView` & `drawLineChart` in `thermoai/web/index.html` | Train → Standard Metrics & Sequential Metrics | `tests/test_v2_9_67_29_metrics_standard_and_sequential_ui.py::test_metrics_view_standard_and_sequential_wiring_and_bold_elements` | `PASS` (`2.9.67.29`) |
| `HR-28-UI-01` | `TrainSetupView` referenced `techFilter` in `useEffect` deps before `const [techFilter]` declaration (TDZ `ReferenceError`) | Static TDZ scan across all React component bodies in `thermoai/web/index.html` | Train → Setup & all React components | `tests/test_v2_9_67_28_persistence_sync_perf_and_hr_p1.py::test_zero_temporal_dead_zone_bugs_across_all_react_components` | `PASS` (`2.9.67.28`) |
| `HR-28-SYNC-01` | 75+ workspace settings reset on browser reload and `TrainingParamsView` saves did not broadcast to other pages | `thermoai/web/index.html` persistence & `publishServerSettings` audit | All 8 workspace tabs & sidebar across reloads/tabs | `tests/test_v2_9_67_28_persistence_sync_perf_and_hr_p1.py::test_universal_settings_persistence_and_sync_across_all_pages` | `PASS` (`2.9.67.28`) |
| `HR-28-P1-01` | Rejected raw frames emitted an opaque quality-check string without naming which geometric gate failed | Synthetic valid, 1D-collinear, and tiny-corner OpenCV homography fixtures | Raw-frame registration (HR-P1 M1 audit) | `tests/test_v2_9_67_28_persistence_sync_perf_and_hr_p1.py::test_hr_p1_homography_gates_reject_weak_edge_and_collinear_matches_with_granular_reasons` | `PASS` (`2.9.67.28`) |
| `HR-27-UI-01` | Log/JSON `<pre>` windows (e.g. `scanData`, VLM logs, Docker output) grew unboundedly and clipped without scrollbars because `max-h-44/56/64` & `h-[460px]` were absent from static `<style>` | Full JS->CSS utility class cross-check on `thermoai/web/index.html` | All log/console/JSON panels and modals | `tests/test_v2_9_67_27_scrollable_grayscale_and_speed.py::test_all_used_height_and_max_height_classes_exist_in_css_and_pre_scrollbars_enabled` | `PASS` (`2.9.67.27`) |
| `HR-27-GS-01` | No Train UI switch existed to include `gray scale/` mirrors alongside color training datasets safely without validation leakage | `PrepareDatasetRequest`/`TrainRequest` + `_discover_grayscale_mirror_yamls` fixture | Train → Setup (`Scan & Prepare`, `Preflight Gate`, `Start Training`) | `tests/test_v2_9_67_27_scrollable_grayscale_and_speed.py::test_include_grayscale_mirrors_schema_and_discovery` | `PASS` (`2.9.67.27`) |
| `HR-27-PERF-01` | Local scanning & UI lagged due to unconditional single-threaded val SHA-256 hashing, sequential PIL mode opens, full-file Master GeoJSON parsing, unmemoized `scanData` stringify, and hidden-tab polling | Minimal PNG IHDR mode test & 400-feature Master GeoJSON peek benchmark | Train Scan/Preflight, Make Dataset discovery, local browser UI | `tests/test_v2_9_67_27_scrollable_grayscale_and_speed.py::test_fast_png_ihdr_mode_detection_and_fast_geojson_peek` | `PASS` (`2.9.67.27`) |
| `HR-26-MD-01` | Same-named orthomosaics (`Orthomosaic.tif`) with different GeoJSONs triggered `FileExistsError` duplicate collision; Master GeoJSON blocks with 0 in-bounds issues threw `DatasetBuildError` | `_compute_in_bounds_geojson_sha256` & `_build_unique_dataset_name` fixture | Make Dataset (Single & Batch Folder modes, Master GeoJSON) | `tests/test_geojson_dedup_master_and_grayscale_guards.py::test_in_bounds_geojson_hash_distinguishes_different_defects_and_catches_duplicates` & `test_same_named_orthomosaic_with_different_geojson_disambiguates_output_dir` | `PASS` (`2.9.67.26`) |
| `HR-26-UI-01` | Batch Folder mode lacked a Master GeoJSON picker (`folderMasterGeojson` existed in state only), and changing Tile profile threw `ReferenceError: setUserTouchedTrainTile` | `thermoai/web/index.html` static UI & lexical setter audit | Annotate → Make Dataset → Batch Folder | `tests/test_geojson_dedup_master_and_grayscale_guards.py::test_make_dataset_ui_exposes_master_geojson_and_fixes_tile_setter_bug` | `PASS` (`2.9.67.26`) |
| `HR-26-GS-01` | Co-located `_gray` mirror placed beside color dataset lacked mirror metadata and risked double-counting or byte-identical SHA-256 train/val leak | `_rewrite_yaml`, `_rewrite_manifest`, `discover_dataset_yamls` fixture | Grayscale mirror creation & Training discovery | `tests/test_geojson_dedup_master_and_grayscale_guards.py::test_grayscale_mirror_metadata_and_colocated_discovery_guard` | `PASS` (`2.9.67.26`) |
| `HR-25-UI-01..03` | Uncaught render exceptions in tabs/modals, raw `localStorage.getItem("solarpv.*")` prefix/SecurityError calls, `(x || []).map` non-array crashes, numeric-ID `.toLowerCase`/`.startsWith` crashes, null-`activeJobId` crop fetches, hardcoded `:8000` cURL port, bare `e.message`, or structured error dicts rendered as JSX children | Line-by-line static audit of all `14,800+` JS lines (`110` functions) in `thermoai/web/index.html` | All 8 workspace tabs, 6 modals, sidebar, toasts, and persisted UI state | `tests/test_ui_hooks_and_makedata_parallel.py::test_ui_line_by_line_crash_guards_across_all_110_functions` | `PASS` (`2.9.67.25`) |
| `HR-24-UI-01` | Clicking top-bar **AI / VLM** button unmounted `#root` to a blank dark screen because `useActionJobs` & `useRef` ran after `if (!open) return null;` in `AiVlmSidebar` | Full `thermoai/web/index.html` function/hook-order scan (`open=false` -> `open=true`) | Top-bar **AI / VLM** sidebar toggle across all tabs | `tests/test_ui_hooks_and_makedata_parallel.py::test_no_react_component_or_hook_calls_hooks_after_early_return` | `PASS` (`2.9.67.24`) |
| `HR-24-MD-01` | Starting Training while Make Data was active (or vice versa) failed with `HTTP 409` busy lock | Active `running` training job in SQLite + `DatasetJobService.start()` | Parallel Make Dataset & GPU Training | `tests/test_ui_hooks_and_makedata_parallel.py::test_make_data_runs_in_parallel_while_training_is_active_and_skips_local_desktop_zip` | `PASS` (`2.9.67.24`) |
| `HR-24-MD-02` | 58–80 item Make Data runs stayed on `'Submitting…'` for minutes due to local desktop post-build `.zip` packaging, multi-GB `sha256_file`, 3-pass collar scans, and single `read_lock` | Local desktop `DatasetJobService` + `96 MiB` raster digest benchmark + cached Master GeoJSON | Make Dataset (Single & Batch Folder modes) | `tests/test_ui_hooks_and_makedata_parallel.py::test_fast_orthomosaic_digest_and_geojson_cache` | `PASS` (`2.9.67.24`) |
| `HR-23-DEP-01` | `mcp 1.30.0 has requirement pydantic<3.0.0,>=2.11.0; python_version < "3.14", but you have pydantic 2.10.6` aborted startup at `:installfail` | WS14 console output on `2.9.67.22` (`pydantic 2.10.6` retained under `pydantic>=2.6,<3` + prior `--no-deps` MCP install) | Windows `.bat` startup, `Install_MCP_Components.bat`, `pyproject.toml` upgrades | `tests/test_pip_consistency_and_vlm_isolation.py::test_pyproject_enforces_mcp_compatible_floors_and_no_mcp_no_deps_poison_pill` & `test_ws14_mcp_pydantic_2_10_6_conflict_remediation_and_scoped_extras` | `PASS` (`2.9.67.23`) |
| `HR-23-DEP-02` | Unscoped `--pip-check-only` checked unupgraded optional extras before `:auto_*` steps ran and lacked self-healing for stale transitive pins | Simulated stale optional extra pins during step `[4/6]` | `Launch_Solar_PV_Thermography_Detection_App.bat`, `Install_*.bat`, `thermoai/deployment.py` | `tests/test_pip_consistency_and_vlm_isolation.py::test_ws14_mcp_pydantic_2_10_6_conflict_remediation_and_scoped_extras` | `PASS` (`2.9.67.23`) |
| `HR-22-DEP-01` | Global `pip check` aborted on unrelated `llamafactory 0.9.3` (`numpy<2.0.0`) and `gradio 5.31.0` (`pillow<12.0`) in shared `venv` | WS14 `runtime_dependencies_install.log` lines 22–23 | Windows `.bat` startup & preflight | `tests/test_pip_consistency_and_vlm_isolation.py::test_pip_consistency_ignores_llamafactory_and_gradio_conflicts_from_ws14_log` | `PASS` (`2.9.67.23`) |
| `HR-22-DEP-02` | Installing LLaMA-Factory into primary `%INSTALL_DIR%\venv` downgraded `numpy`/`Pillow` | `Install_VLM_LoRA_Components.bat` & `vlm_trainer.py` | Stage-2 Qwen3-VL LoRA fine-tuning | `tests/test_pip_consistency_and_vlm_isolation.py::test_launchers_use_scoped_pip_check_and_vlm_lora_uses_isolated_venv` | `PASS` (`2.9.67.23`) |
| `HR-SRC-INSTALL` | Running from temporary ZIP folder risked stale/partial files or reparse traversal | `Install_Application_Source.ps1` staging contract | All Windows `.bat` entrypoints | `tests/test_permanent_application_source_install.py` & `tests/test_install_application_source_windows.py` | `PASS` (`2.9.67.23`) |
| `HR-GEO-MULTIVIEW` | Single-frame glare or off-nadir boxes could leak low-confidence consensus floor without registration | Multi-view & pose-weighted GeoNMS fixtures | Hybrid orthomosaic + raw-frame inference | `tests/test_multiview_consensus.py` & `tests/test_pose_weighted_geonms.py` | `PASS` (`2.9.67.23`) |

## Regressions / Open Risks Still Lacking Full Guard Coverage
- `HR-P1`: M1 raw-frame registration rejected indices (`0, 799, 899, 1099`) and repetitive-panel identity ambiguity under weak texture.
- `HR-P3`: Windows Rasterio native initialization diagnostic message on WS14.

### v2.9.67.90 (`cp0056`) — Make Dataset Log/Panel, Hotspot Mining Default OFF, Grayscale Mirror Discovery & Batch Detect Perf
- `HR-90-MAKEDATA-LOG-PANEL`: Make Dataset Build Output + Download Job Log stay visible while starting and on errors; `formatMakeDataLog()` and `/api/v1/jobs/{job_id}/log` read `tiles_written` / `label_instances_written` and separate `completed` / `skipped` / `failed` items; `_MAX_DISCOVERY_GEOJSON_BYTES = 1 GiB`.
- `HR-90-HOTSPOT-MINING-OFF`: Hotspot mining defaults to `False` across `TrainRequest`, `YOLO26OBBConfig`, `active_training_model_options`, `training_job_runner`, and `index.html`.
- `HR-90-GRAYSCALE-MIRROR-DISCOVERY`: `_discover_grayscale_mirror_yamls()` discovers direct, sibling (`../gray scale/<tech>`), nested `gray scale/`, and co-located `_gray` mirrors without `EXCLUDED_DIRS` pruning nested mirror folders.
- `HR-90-BATCH-SUBMIT-FAST-REUSE`: `POST /api/v1/detect/batch-folder-job` checks `batch_reuse_key` before synchronously clipping/hashing GeoJSONs on the HTTP thread.
- `HR-90-GDAL-CACHE-BUDGET`: `_fast_gdal_env()` caps per-handle GDAL cache to 128 MiB (256 MiB for single-read RAM preload).

### v2.9.67.91 (`cp0057`) — Full Webapp Responsiveness, Fast-Start Training, Fast Scan v3 & Live Console
- `HR-91-BATCH-HYDRATE-N1`: `SQLiteStore.get_jobs_batch_summary()` replaces N+1 `get_job()` + detection polygon rehydration in `_hydrate_batch_status()`.
- `HR-91-WEBAPP-RESPONSIVENESS`: In-flight guards on all 7 UI `setInterval` pollers, inactive-tab pause, `MakeDatasetView` SSE cleanup ref, dirty-key-only `ui-state` sync, 96-thread AnyIO pool, SSE-safe GZip, 15s SQLite `busy_timeout`, single-query `get_latest_active_job_status()`, mtime-cached `read_run_metrics()`, and `train.hotspotMining.v2` localStorage reset.
- `HR-91-TRAIN-FAST-START`: Fresh scan reuse supports registered negative samples via `negative_inventory_sha256`; TF32 stays ON while `cudnn.benchmark` defaults OFF unless `SOLARPV_CUDNN_BENCHMARK=1`.
- `HR-91-FAST-SCAN-V3`: 3-stage dedup cascade (`st_size` → 8 KiB fingerprint → full SHA-256), single-pass `os.scandir` `DirEntry.stat()` + `train==val` dedup, single `os.stat()` per label, cached `classes_v1.json`, single-pass parallel normal+mirror discovery, `O(1)` val-stem lookup, and `os.scandir` negative iteration.
- `HR-91-LIVE-SCAN-CONSOLE`: `GET /api/v1/train/prepare/status` live ring buffer streamed into auto-scrolling **3. Run Console** with inline red error callout and Batch Detect live log error capture.

### v2.9.68.7 (`cp0081`) — Increment 1: Defer VLM Macro Scanner (`HR-98`)
- `HR-98-DEFER-VLM-MACRO-SCANNER`: Symptom: prior `cp0080` handover queued `vlm_macro_scan.py` as Priority 0 next build step despite user deferral. Guard: `tests/test_v2_9_68_7_cp0081_hr98_defer_vlm_macro_scanner.py` (`3/3` PASS) verifying `PENDING_TASKS.md` deferral, zero macro-scanner tokens/files in runtime code, and `cp0082` (`HR-89`) queued next.
- `HR-79-BLANK-NODATA-SKIP` (Baseline re-check on unmodified `cp0080` training code): `tests/test_v2_9_68_7_dedup_feedback_merge_and_blank_tile_audit.py` -> `FAIL (reproduced on unmodified cp0080; queued for Increment 2 cp0082 HR-89)`.

### v2.9.68.7 (`cp0082`) — Increment 2: Audit & Resolve Duplicate Handling (`HR-89`)
- `HR-89-AUDIT-DUPLICATE-HANDLING`:
  - *Original symptoms:* (1) Blank NoData exclusion ran after split assignment and grayscale-mirror validation-skip, leaving grayscale-mirror blanks uncounted (`blank_nodata_images_skipped == 2` instead of `3` in `test_v2_9_68_7_dedup_feedback_merge_and_blank_tile_audit.py`), inflating `source_summaries` counts, and allowing image-level split to place blank tiles into val; (2) blank negative samples incremented `duplicate_negative_images_skipped`; (3) uncompressed >96 KiB blank TIFFs bypassed `_cached_is_all_zero_blank_image`; (4) `_dedup_or_merge_split_by_content` ignored `known_absent_classes` differences when comparing masks; (5) `_read_split_image_paths()` used raw `import yaml` instead of `_safe_yaml_load()`; (6) `update_replay_bank()` did not skip blank tiles or merge wider `known_active_classes` when box counts matched.
  - *Guards & results:* `tests/test_v2_9_68_7_dedup_feedback_merge_and_blank_tile_audit.py` (`1/1` PASS — fixed from FAIL in `cp0081`), `tests/test_v2_9_68_7_cp0082_hr89_duplicate_and_blank_nodata_audit.py` (`3/3` PASS), `tests/test_v2_9_68_7_cp0081_hr98_defer_vlm_macro_scanner.py` (`3/3` PASS), `tests/test_geojson_dedup_master_and_grayscale_guards.py` (`4/4` PASS).

### v2.9.68.7 (`cp0083`) — Increment 3: Auto-Run Scan & Preflight on Start Training (`HR-83`)
- `HR-83-AUTORUN-SCAN-AND-PREFLIGHT-ON-START`:
  - *Original symptom:* Clicking Start Training (or calling `POST /api/v1/train` directly) spawned the worker immediately without auto-running Scan & Prepare when missing/stale or running inline preflight validation, and UI scan invalidation omitted `valFraction` and freshness TTL.
  - *Guards & results:* `tests/test_v2_9_68_7_cp0083_hr83_autorun_scan_and_preflight.py` (`3/3` PASS), plus re-run of `cp0082` (`3/3` PASS), `cp0080` (`1/1` PASS), `cp0081` (`3/3` PASS), and `test_geojson_dedup_master_and_grayscale_guards.py` (`4/4` PASS).

### v2.9.68.7 (`cp0084`) — Increment 4: Display Train & Val Instance Counts in Sequential Picker (`HR-84`)
- `HR-84-SEQUENTIAL-PICKER-TRAIN-VAL-COUNTS`:
  - *Original symptom:* Focus Classes picker in `Train -> Setup & Run` rendered bare class names with no train/val instance counts, hiding 0-val or sparse classes until after training launched.
  - *Guards & results:* `tests/test_v2_9_68_7_cp0084_hr84_sequential_picker_counts.py` (`2/2` PASS), plus re-run of `cp0083` (`3/3`), `cp0082` (`3/3`), `cp0080` (`1/1`), `cp0081` (`3/3`), and `test_geojson_dedup_master_and_grayscale_guards.py` (`4/4`).

### v2.9.68.7 (`cp0085`) — Increment 5: Enforce Strict Focus-Class Selection (`HR-85`)
- `HR-85-STRICT-FOCUS-CLASS-SELECTION`:
  - *Original symptoms:* (1) Enabling `sequential_class_finetuning` with empty/`None` `focus_classes` auto-scheduled every class present in the dataset; (2) leaving `sequential_consolidation_epochs` blank auto-scheduled an all-class `stage_final_consolidation` pass across unselected classes; (3) UI displayed `Focus classes (All)` when nothing was selected.
  - *Guards & results:* `tests/test_v2_9_68_7_cp0085_hr85_strict_focus_class_selection.py` (`2/2` PASS), `test_v2_9_67_98_suspected_crack_thinfilm_only_poly_to_hotspot.py` (`2/2` PASS), plus `cp0084`/`cp0083`/`cp0082`/`cp0080`/`cp0081`/GeoJSON-dedup guards (`20/20` live test functions PASS).

### v2.9.68.7 (`cp0086`) — Increment 6: Skip 0-Val Focus Classes (`HR-86`) & `cp0081`–`cp0085` Audit Fixes
- `HR-86-SKIP-ZERO-VAL-FOCUS-CLASSES`:
  - *Original symptom:* Selected focus classes with `>0` train instances and `0` validation instances were staged for sequential training without warning, causing blind validation/best-checkpoint selection (`val_mAP=0` on the focus class).
  - *Guards & results:* `tests/test_v2_9_68_7_cp0086_hr86_skip_zero_val_and_audit.py` (`2/2` PASS) verifying partial skip, all-0-val fail-closed error, and UI/API/worker warning & log contracts.
- `HR-86-AUDIT-CP81-CP85-FIXES`:
  - *Original symptoms:* (1) Hosted-mode `/api/v1/train/preflight` rejected cached `app_home/cache/datasets/*/data.yaml` with HTTP 403 (`AUDIT-BUG-01`); (2) `ResumeFromLast` with sequential flag failed 422 (`AUDIT-BUG-02`); (3) silent `except Exception:` in `_is_prepared_scan_cache_fresh` (`AUDIT-BUG-03`); (4) stale React `focusClassIds` closure after inline auto-scan (`AUDIT-BUG-04`); (5) `initial_metadata["focus_classes"]` sorted away user order (`AUDIT-BUG-05`).
  - *Guards & results:* Verified in `tests/test_v2_9_68_7_cp0086_hr86_skip_zero_val_and_audit.py` + zero undefined symbols across all 5 modified modules + all prior `cp0081`–`cp0085` suites (`22/22` live test functions PASS).

### v2.9.68.7 (`cp0087`) — Increment 7: Isolate Stage Focus Data & Block Cross-Class Leakage (`HR-87`)
- `HR-87-STAGE-FOCUS-ISOLATION-AND-LOSS-MASK`:
  - *Original symptom:* `stage_class_virtual_dataset()` and `stage_technology_virtual_dataset()` copied the full multi-class `supervision_manifest.json` verbatim and kept co-occurring non-target labels on focus tiles, causing unselected classes to receive positive/negative BCE gradients and weight drift on another class's focus tiles (and defeating inactive-row optimizer protection).
  - *Guards & results:* `tests/test_v2_9_68_7_cp0087_hr87_stage_focus_isolation_and_loss_mask.py` (`2/2` PASS — real staging + live PyTorch autograd + AdamW `weight_decay` zero-drift verification), zero-init guards (`test_v2_9_67_97_untrained_class_zero_init_with_negatives.py`), plus all `cp0081`–`cp0086` regression suites (`21/21` live test functions PASS).

### v2.9.68.7 (`cp0088`) — Increment 8: Hide Absent Untrained Layout Classes & Block Untrained Detection Firing (`HR-88`)
- `HR-88-UNTRAINED-LAYOUT-CLASSES-UI-AND-INFERENCE-GUARD`:
  - *Original symptoms:* (1) Focus Classes picker displayed non-defect component/layout classes (`Modules`, `Strings`, `Combiner Boxes`, `Inverters`, `Table`, `Homerun`, `Train Boundary`) before scanning even when absent from user datasets; (2) ONNX export omitted `trained_classes` from `.onnx.metadata.json` and `resolve_trained_classes_for_checkpoint()` did not read ONNX sidecars or detect HR-97 zero-initialized dormant head rows on copied `.pt` checkpoints; (3) `inference_job_runner.py` left `allowed_output_cls=None` when `request.model_classes` was `None`, allowing Pass-2 to emit untrained classes; (4) sequential focus runs falsely wrote all dataset classes into `run_metadata.json["trained_classes"]`; (5) `thermoai/inference.py:_verify_standalone_raw_multiview` referenced undefined `math`.
  - *Guards & results:* `tests/test_v2_9_68_7_cp0088_hr88_untrained_layout_classes_and_firing_guard.py` (`3/3` PASS), `test_v2_9_67_97_untrained_class_zero_init_with_negatives.py` (`3/3` PASS), `test_v2_9_67_99_inference_pass2_filter_opt3_homography_retention_and_tenant.py` (`6/6` PASS), plus all `cp0081`–`cp0087` suites (`24/24` live test functions PASS).

### v2.9.68.7 (`cp0089`) — Increment 9: Grayscale Validation & Robust Grayscale Detection Fallback (`HR-89`)
- `HR-89-GRAYSCALE-VALIDATION-AND-FALLBACK-PARITY`:
  - *Original symptoms:* (1) `prepare_virtual_dataset()` dropped validation grayscale mirrors across all 3 split strategies (`skipped (validation mirror)` in `source_folder`, `continue` in `image`, skipped/undiscovered in `testing_dataset`), so validation never evaluated on grayscale data; (2) `force_grayscale=True` was skipped in windowed GeoTIFF, normalized ortho, RAM+contrast, and `run_full_image` inference paths; (3) paletted tiles/frames yielding 0 detections had no automatic grayscale fallback pass.
  - *Guards & results:* `tests/test_v2_9_68_7_cp0089_hr89_grayscale_val_and_fallback.py` (`2/2` PASS) verifying all 3 split strategies with zero train/val stem leakage, `force_grayscale` parity, single & multi-image batched automatic grayscale fallback, and zero overhead on native grayscale raw frames; plus all `cp0081`–`cp0088` & adjacent guards (`32/32` live test functions PASS).

### v2.9.68.7 (`cp0090`) — Fix Training Cancellation Backend Hang (`HR-90-TRAINING-CANCEL-UNSTUCK`)
- `HR-90-TRAINING-CANCEL-UNSTUCK`:
  - *Original symptoms:* Clicking Cancel during training left the UI and backend stuck in `Cancelling` and held `training_run_lock` indefinitely because (1) setting `trainer.stop = True` did not break Ultralytics out of the inner batch loop and actually triggered `validate()` + `final_eval()`; (2) `supervise_training_worker()` blocked forever on `process.wait()` with no cancellation watchdog or `terminate_process_tree()` escalation and never updated `training_snapshot`; (3) pre-training setup, preflight, sequential staging, and `update_replay_bank()` had no cancel checks; (4) cancelling before `data_yaml`/`initial_metadata` existed fell into failure instead of clean cancellation; (5) dead/orphaned worker PIDs stayed stuck in `cancelling`; (6) lingering non-daemon PyTorch threads hung Windows interpreter exit; (7) UI omitted `"cancelling"` when re-attaching on tab switch/reload.
  - *Guards & results:* `tests/test_v2_9_68_7_cp0090_hr90_training_cancel_unstuck.py` (`5/5` PASS — including live hung subprocess watchdog kill, cooperative exit, `TrainingCancelled` batch-loop break, and dead-PID orphan recovery), plus all `cp0081`–`cp0089` suites (`28/28` live checks PASS).

### v2.9.68.7 (`cp0091`) — Live Logs/Clear, Map Canvas Refresh, Batch-vs-Detection Isolation & Option 2/3 Speed Parity (`HR-91`)
- `HR-91-DETECT-BATCH-LOGS-CLEAR-MAP-REFRESH-ISOLATION-AND-OPT23`:
  - *Original symptoms:* (1) Worker Console showed "(No persistent inference worker console log file written yet)" while Option 2 was actively running due to buffered worker stdout and silent `report_progress()`; (2) Clear button only wiped React state and snapped old logs back on the next 2s poll; (3) Map Canvas showed stale cached orthomosaic/tiles/vectors after new scans because `ProtectedImg` lacked `cache: "no-store"`/reset/key and `useNativeXyzTiles` kept stale `tileInfo`; (4) Fresh Detection runs leaked review edits/manual boxes into training feedback pools (`reviewed_confirmed_positives`, `reviewed_missed_issues`, `hard_negatives`) and Batch Folder auto-hijacked `reopenJob()`; (5) Option 2/3 lagged behind Option 1 due to sequential CPU prefetch, `raw_batch_size` cap 16, single-threaded SIFT multiview, per-frame DB commit spam, redundant Option 2 radiometry, and 2× grayscale passes on healthy tiles.
  - *Guards & results:* `tests/test_v2_9_68_7_cp0091_hr91_detect_batch_logs_clear_and_opt23_parity.py` (`4/4` PASS — including real SQLite fresh-site manual box persistence without training dataset linkage, Option 3 live logs + overlapped prefetch + adaptive grayscale parity, Clear cursor watermark, and Batch/Detect isolation), plus all `cp0081`–`cp0090` suites (`31/31` live checks PASS).

### v2.9.68.7 (`cp0092`) — Fix PyCOLMAP `CAMERA_SINGLE_DIM_ERROR`, 32-Thread Stall & Option 2 Registration Cancel (`HR-92`)
- `HR-92-PYCOLMAP-PER-IMAGE-AND-OPT2-CANCEL-SPEED`:
  - *Original symptoms (reproduced in `heliorise_d9e7a172c0a94b51b7df994c_all.log`):* Option 2 registration ran at 10s/frame (2 frames / 20s -> 4.6h for 1,653 frames) because `pycolmap.extract_features(..., camera_mode=CameraMode.SINGLE)` rejected every raw frame (`raw_frame.png` + `support_01..06.png`) with `CAMERA_SINGLE_DIM_ERROR: Single camera specified, but images have different dimensions` while burning 32 CPU threads extracting 20,339 SIFT features from `orthomosaic_window.png` for 0 matches, ran PyCOLMAP BEFORE fast `CardinalRot` and again on wide/overview fallbacks, and Option 2's registration `ThreadPoolExecutor` had no cancellation checks.
  - *Guards & results:* `tests/test_v2_9_68_7_cp0092_hr92_detection_registration_pycolmap_and_cancel.py` (`2/2` PASS), plus all `cp0081`–`cp0091` suites (`33/33` live checks PASS).

### v2.9.68.7 (`cp0093`) — Option 2 Fast Registration: Ortho SIFT/LightGlue Reuse & Spatial Crop Cache (`HR-93`)
- `HR-93-OPT2-FAST-REGISTRATION-CACHE`:
  - *Original symptoms:* Option 2 registration took 45 minutes on 1,653 frames (~7–11s per frame) because `_match_homography` re-extracted SIFT and ALIKED/LightGlue 4–5× on the exact same orthomosaic crop across cardinal rotations, ALIKED ran at full 1800px/2400px/4096px with 4096 keypoints serialized under `_LIGHTGLUE_LOCK`, overlapping consecutive frames re-read and re-extracted the same orthomosaic regions from scratch, and frames with valid inside-bounds GPS still ran a 4096px whole-site overview fallback after local+wide failed.
  - *Guards & results:* `tests/test_v2_9_68_7_cp0093_hr93_opt2_fast_registration_cache.py` (`2/2` PASS) + live 180° return-pass homography & nodata-cutline SIFT tests (`3/3` PASS) + all `cp0081`–`cp0092` suites (`38/38` live checks PASS).

### v2.9.68.7 (`cp0094`) — True Parallel Option 2 Registration (`HR-94`)
- `HR-94-TRUE-PARALLEL-REGISTRATION`:
  - *Original symptoms:* Under concurrent Option 2 registration threads, (1) `_get_cached_crop_and_features()` allowed a 6-thread thundering herd on identical 512px snapped crops; (2) `_LIGHTGLUE_LOCK` serialized CPU image resize and numpy post-processing; (3) wave barriers stalled worker threads on per-wave stragglers while `registration_worker_count` defaulted to `cpu_count // 4`.
  - *Guards & results:* `tests/test_v2_9_68_7_cp0094_hr94_parallel_registration_single_flight.py` (`2/2` PASS — live 6-thread barrier test proving `read_calls == 1`), plus all `cp0081`–`cp0093` suites (`37/37` live checks PASS).

### v2.9.68.7 (`cp0095`) — Fix `[FILTER_TECH]` Hang & 71s `[DISCOVER]` Stall on 8,505 Datasets (`HR-95`)
- `HR-95-FAST-8K-DATASET-DISCOVER-FILTER-TECH`:
  - *Original symptoms:* On 8,248 training + 115 validation + 142 grayscale mirror datasets (8,505 total), `[DISCOVER]` took 71.77s (3× sequential file reads per YAML in `_discover_dataset_and_mirror_yamls`) and `[FILTER_TECH]` appeared completely stuck (8,505 pure-Python `yaml.safe_load()` calls contending on the GIL + 8,505 `Path.resolve()` syscalls + zero progress output).
  - *Guards & results:* `tests/test_v2_9_68_7_cp0095_hr95_fast_discover_filter_tech_8k.py` (`2/2` PASS — live 250-dataset discover + filter_tech + live progress + co-located mirror + `training_only` error guard), plus all `cp0081`–`cp0094` suites (`39/39` live checks PASS).

### v2.9.68.7 (`cp0096`) — Single-Open Raw Decode, Parallel Anomaly Copy & Yaw-Aware LightGlue Pruning (`HR-96`)
- `HR-96-SINGLE-OPEN-RAW-DECODE-AND-FAST-CARDINAL-ROT`:
  - *Original symptoms:* `_prepare_full_image()` decoded every raw JPEG/FLIR frame twice (`inspect_asset` + `_open_asset_window_reader`), `run_standalone_batch()` ran `Path.resolve()` + serial `_copy_anomaly_image()` over 1,653+ frames, and `_match_homography()` ran GPU-locked LightGlue on 90°/270° orthogonal rotations even when explicit drone `yaw_hint_deg` was known.
  - *Guards & results:* `tests/test_v2_9_68_7_cp0096_hr96_single_open_decode_and_fast_rot.py` (`2/2` PASS — proves `open_calls == 1`, corrupt-JPEG negative handling, `lg_calls_with_yaw == 2` vs `lg_calls_no_yaw == 4`, deterministic byte-identical parallel anomaly copy over 18 files, and unapproved-root rejection), plus live 180° return-pass & nodata-cutline homography tests (`3/3` PASS) and all `cp0081`–`cp0095` suites (`44/44` live checks PASS).

### v2.9.68.10 (`cp0116`) — Complete Part 1 WS14 Pytest Closure (`HR-116`)
- `HR-116`:
  - *Original symptoms:* (1) `build_dataset_from_geojson` dropped valid tiles on `np.zeros((3, 512, 640))` test fixtures (`No usable training tiles were produced`); (2) 5 symlink security tests raised `WinError 1314` on unprivileged Windows; (3) `Install_Application_Source.ps1` excluded `'docs'`, causing `test_v2_9_57_5` and `test_v2_9_67_59` to fail inside `%SOLARPV_HOME%\app\<version>\`; (4) `Run_Installer_Locked.ps1` collided with the running app's `Global\SolarPV.Runtime.<SID>` mutex during in-app pytest.
  - *Guards & results:* `tests/test_v2_9_68_10_cp0116_part1_complete_closure.py` (`2/2` PASS) + `test_v2_9_67_59` + `test_v2_9_67_99` + all `v2_9_68_*` offline suites (`81/81` live checks PASS across `37` modules, `0` failed).

### v2.9.68.10 (`cp0117`) — One-Click Run All Tests & Report Bundle (`HR-117`)
- `HR-117`:
  - *Original symptoms:* (1) `test_v2_9_68_10_cp0116_part1_complete_closure.py` failed offline when `rasterio`/`PyYAML` were absent; (2) Test Runner lacked one-click `POST /api/v1/tests/run-all`, direct **"Re-Run Last Failed Tests Only"** button, `JSON`+`CSV`+`.log` report bundle export, CLI runner, and `SOLARPV_MUTEX_NAMESPACE` isolation.
  - *Guards & results:* `tests/test_v2_9_68_10_cp0116_part1_complete_closure.py` (`2/2` PASS) + `tests/test_v2_9_68_10_cp0117_run_all_tests_and_bundle.py` (`2/2` PASS) + `84/84` live checks PASS across `38` modules (`0` failed).

### v2.9.68.10 (`cp0118`) — Autonomous Copilot Sequence Supervisor (`HR-118`)
- `HR-118`:
  - *Original requirement:* Sequence-tab training required full zero-click Autonomous Copilot takeover persisted server-side (`run_ledger.json`) with schema-validated lifecycle actions across `poly -> thin_film`, `<= 2` polls/min, Gemini Helium / Flash Lite RPD quotas, live banner, and explicit **Human Intervention** handoff; plus preserving `best.pt` chaining when an earlier seed weight had no recorded metrics (`cp0100` regression guard).
  - *Guards & results:* `tests/test_v2_9_68_10_cp0118_autonomous_copilot_sequence.py` (`2/2` PASS) + `tests/test_v2_9_68_8_cp0100_train_run_scheduler.py` (`2/2` PASS) + `86/86` live checks PASS across `39` modules (`0` failed).

### v2.9.68.10 (`cp0119`) — Complete 13/13 Executable MCP VLM/YOLO Training & Evaluation Suite (`HR-119`)
- `HR-119`:
  - *Original gaps:* In `cp0118`, MCP lacked executable `get_gpu_status`, `inspect_dataset`, YOLO-OBB->VLM `prepare_vlm_dataset`, checkpoint `resume_training`, `test_model` (precision/recall/F1/confusion/hallucination/latency), `compare_models`, `export_model`, `register_model`, and `solarpv_start_vlm_training` passed integer `quantization_bit` against `Literal["none", "4", "8"]` while omitting `lora_rank`/`freeze_vision_tower`/`image_max_pixels`/`resume_from_checkpoint`.
  - *Guards & results:* `tests/test_v2_9_68_10_cp0119_mcp_vlm_autonomous_suite.py` (`2/2` PASS) + `tests/test_mcp_server.py` (64-tool allowlist synced) + `88/88` live checks PASS across `40` modules (`0` failed).

### v2.9.68.10 (`cp0120`) — Dynamic Sequential Run Addition & ChatGPT MCP Support (`HR-120`)
- `HR-120`:
  - *Original gaps:* (1) `TrainingSchedulerService._run_loop()` iterated a static `range(total_runs)` snapshot and lacked `add_run()` / `POST /api/v1/train/scheduler/add-run` and MCP scheduler start/add/stop/skip tools; (2) `mcp_server.py` hardcoded `transport="stdio"` (blocking ChatGPT Web Developer Mode Streamable HTTP `/mcp` connectors) and lacked graceful error handling when an MCP client omits interactive `ctx.elicit()`.
  - *Guards & results:* `tests/test_v2_9_68_10_cp0120_mcp_scheduler_and_chatgpt_transport.py` (`2/2` PASS) + `tests/test_mcp_server.py` (68-tool allowlist synced) + `90/90` live checks PASS across `41` modules (`0` failed).

### v2.9.68.10 (`cp0121`) — Fix `Lr0` Crash, Server-Locked Remote MCP Auto-Approve & 84 Full-App MCP Tools (`HR-121`)
- `HR-121`:
  - *Original symptoms:* (1) Sequential Train crashed in `training_job_runner.py:692` with `TrainingExecutionError: Unknown training setting: Lr0` because `training_scheduler.py` emitted `"Lr0"` instead of canonical `"LR0"`; (2) Remote systems could not start runs because MCP auto-approve had no Save/Lock button (browser localStorage only) and hardcoded a non-loopback block even when the owner wanted remote control; (3) MCP lacked direct edit/control tools for Settings, UI State, Projects, Models, Scheduler Lists, VLM RAG rules, Feedback Pools, and Test Runner.
  - *Guards & results:* `tests/test_v2_9_68_10_cp0121_fix_lr0_remote_mcp_lock_and_full_control.py` (`2/2` PASS) + `tests/test_mcp_server.py` (84-tool allowlist synced) + `92/92` live checks PASS across `42` modules (`0` failed).

### v2.9.68.10 (`cp0122`) — Zero-Intervention Full Edit/Write MCP Control & `PUT`/`query_params` Fix (`HR-122`)
- `HR-122`:
  - *Original symptoms:* (1) `SolarPVApiClient.request()` rejected `PUT`/`PATCH` and `?` query strings, breaking `solarpv_update_settings`, `solarpv_update_ui_state`, and `project_id`-filtered RAG/feedback calls; (2) `_sanitize_run_item()` silently mapped `"poly"`/`"thinfilm"` to `"all"`; (3) Antigravity & Codex lacked full-mode-only universal API/data/source edit tools and Codex `~/.codex/config.toml` auto-configuration.
  - *Guards & results:* `tests/test_v2_9_68_10_cp0122_full_edit_write_mcp_and_codex_autonomy.py` (`2/2` PASS) + `tests/test_mcp_server.py` (90-tool allowlist synced) + `94/94` live checks PASS across `43` modules (`0` failed).

### v2.9.68.10 (`cp0123`) — Complete Parent-Folder Data Access & Error Self-Healing MCP Loop (`HR-123`)
- `HR-123`:
  - *Original gaps:* (1) Parent-folder MCP access omitted `.geojson`/`.kml`/`.xml`/`.tsv` and file deletion; (2) Agents could read/edit a known source path but had no `solarpv_list_source_files`, `solarpv_search_source`, or log-reader MCP tools (`system`/`worker`/`training` logs) to diagnose errors independently; (3) `/api/v1/tests/*` remained tunnel-blocked even when `full + allow_remote` was locked.
  - *Guards & results:* `tests/test_v2_9_68_10_cp0123_parent_folder_and_self_heal_mcp.py` (`2/2` PASS) + `tests/test_mcp_server.py` (96-tool allowlist synced) + `96/96` live checks PASS across `44` modules (`0` failed).

### v2.9.68.10 (`cp0124`) — Whole-Codebase Cross-Layer Contract Audit (`HR-124`)
- `HR-124`:
  - *Original symptoms:* 8 live contract/crash defects in `api.py`, `routes/feedback.py`, and `mcp_server.py` (0-arg `resolve_configured_runs_dir()`, wrong Ollama keys, non-existent `export_model_to_onnx`, invalid `INFERENCE` settings section, `weights_path` vs `model_path` HTTP 422, feedback `pools[]` silently clearing `"all"`, `get_worker_logs` `lines=` vs `tail=`, and `get_training_log` JSON-decode crash on `text/plain`).
  - *Guards & results:* `tests/test_v2_9_68_10_cp0124_full_cross_layer_contract_audit.py` (`2/2` PASS) + automated AST MCP->API link gate (`92/92` valid) + AST `settings.update` section/key gate (`0` invalid) + `98/98` live checks PASS across `45` modules (`0` failed).

### v2.9.68.10 (`cp0125`) — Full-Mode MCP Source Lifecycle & Audit Pass #2 (`HR-125`)
- `HR-125`:
  - *Original symptoms:* (1) `_is_sensitive_filename()` falsely blocked `thermoai/secret_store.py`, `tests/test_*_tokens.py`, and `.env.example` during full-mode MCP source reads/edits; (2) 2 MiB caps left narrow headroom for `1.63 MiB` `thermoai/web/index.html`, and source editing lacked `replace_all`, `delete_source_file`, and `reload_workers`; (3) `SolarPVApiClient` 8s timeout aborted heavy dataset/VLM/ONNX export calls; (4) hosted `/api/v1/system/mcp-source/*` & `/api/v1/tests/*` ignored server-locked `full + allow_remote` policy; (5) `vlm_trainer.py` used `assert *.stdout is not None` (stripped under `python -O`).
  - *Guards & results:* `tests/test_v2_9_68_10_cp0125_full_mcp_source_lifecycle_and_audit_pass2.py` (`2/2` PASS) + `tests/test_mcp_server.py` (98-tool allowlist synced) + `94/94` AST MCP->API link gate + `100/100` live checks PASS across `46` modules (`0` failed).

### v2.9.68.10 (`cp0126`) — Strict MCP Parent-Folder Localization & Self-Escalation Lock (`HR-126`)
- `HR-126`:
  - *Original gap:* In desktop mode (`hosted_data_root is None`), `full`-mode MCP clients were jailed on `mcp-data/*` and `mcp-source/*`, but could pass arbitrary outside filesystem paths to `/api/v1/dataset/inspect`, `/api/v1/train`, `/api/v1/detect`, `/api/v1/browse`, or repoint `PATHS.DataParentFolder` via `PUT /api/v1/settings`.
  - *Guards & results:* `tests/test_v2_9_68_10_cp0126_mcp_parent_folder_jail.py` (`2/2` PASS) + `102/102` live checks PASS across `47` modules (`0` failed).
