## v2.13.0.30 cp0292

Managed local Qwen LoRA held-out evaluation: confirmation-gated MCP and API, private loopback BF16 runtime, durable accelerator reservation, live progress, cancellation and cleanup without replacing production VLM settings.

Live GPU acceptance and full backend restart remain pending.

## v2.13.0.29 cp0291

v2.13.0.29 cp0291: synchronized release markers, corrected shared-installer regression assertions, scanner lint/type coverage, QGIS cache error logging, and security-test ASGI lifecycle cleanup. Pillow upstream CVE-2026-137940 remains disclosed; no affected ImageMath call sites found in application source; no vulnerability suppression applied.

## [2.13.0.20] — 2026-12-29 (`cp0280`) — Complete 16-Doc CP255 Parity & Two Consecutive Clean Audit Sweeps
- **Clean Sweep 1 (Targeted Functional, `test_cp0280_cp255_spec_parity.py`, `test_cp0279_audit_resolutions.py`, `HR-98`, UI crash-guards, doc-sync, launchers, security, and all 6 whole-repo static/mypy/docstring/interprocedural/symtable gates):** PASS (`0` failures).
- **Clean Sweep 2 (Independent Whole-Repo AST, `symtable`, undefined globals, `0` AST duplicates across 167 production modules, `0` invalid `SQLiteStore` calls, `0` missing CSS classes, `7/7` CI CC ceilings, `run_preflight(skip_pip_check=True)`, ZIP CRC & 913/913 manifest SHA-256 verification):** PASS (`0` findings).
- **Not run in Linux cloud sandbox:** tests requiring absent optional runtime packages (`fastapi`, `rasterio`, `pyyaml`, `affine`, `torch`, `ultralytics`, `onnxruntime`, `pyjwt`), live 24 GB CUDA GPU inference/training, GitHub Windows CI, and external QGIS Desktop client (`qgis_plugin_v2.8.6.zip`).

## [2.13.0.19] — 2026-12-29 (`cp0279`) — Full Pure-Python Repo Sweep & Static Gate Verification
- **Full Pure-Python Repository Test Sweep (580+ tests across all sandbox-runnable suites including parametrized cases + `test_cp0279_audit_resolutions.py` + `test_v2_9_67_38` + `test_v2_9_57_4` + `test_ai_training_experiments` + `test_storage_guard` + `test_ai_provider_security`):** PASS (`0` failures).
- **Whole-Repo Static, Security, Store, Route, RBAC, CSS, Launcher, Docker, Workflow & Manifest Gates:** PASS (`0` AST/symtable/undefined errors across 452 `.py` files, `0` AST duplicates across 167 production modules, `0` invalid `SQLiteStore` calls, `0` missing CSS classes, `7/7` CI CC ceilings, `run_preflight(skip_pip_check=True)` PASS).
- **Not run in Linux cloud sandbox:** tests requiring absent optional packages (`fastapi`, `rasterio`, `pyyaml`, `affine`, `ultralytics`, `onnxruntime`, `pyjwt`), live 24 GB CUDA GPU inference/training, GitHub Windows CI, and external QGIS Desktop client (`qgis_plugin_v2.8.6.zip`).

## [2.13.0.18] — 2026-12-29 (`cp0278`) — `HR-98` / `HR-130` VLM Macro Scanner Verification
- **Sweep 1 (Targeted Functional, `HR-98`/`HR-130` End-to-End, UI/CSS & Security Regression Suites):** PASS (`0` failures).
- **Sweep 2 (Whole-Repo AST, `symtable`, undefined globals, `0` AST duplicates across 166 production modules, `0` invalid `SQLiteStore` calls, `7/7` CI CC ceilings, `12/12` `.bat` & `7/7` `.ps1` checks, YAML tab checks, `run_preflight(skip_pip_check=True)`, ZIP CRC & manifest SHA-256 verification):** PASS.
- **Not run in Linux cloud sandbox:** tests requiring absent optional runtime packages (`fastapi`, `rasterio`, `pyyaml`, `affine`, `torch`, `ultralytics`, `onnxruntime`, `pyjwt`), live 24 GB CUDA GPU inference/training, GitHub Windows CI, and live QGIS Desktop client.

## [2.13.0.17] — 2026-12-29 (`cp0277`) — Production-Readiness Verification (Clean Sweeps 1 & 2)
- **Sweep 1 (34 Comprehensive Test Suites — All New, Hardened, Installer, VLM, Security, UI & Whole-Repo Gate Suites):** PASS (`0` failures).
- **Sweep 2 (Independent Whole-Repo Static, Security, Store, Route, RBAC, CSS, Launcher, Docker, Workflow & Manifest Audit):** PASS (`0` AST/symtable/undefined errors across 449 `.py` files, `0` AST duplicates across 165 production modules, `0` invalid `SQLiteStore` methods/kwargs, `0` missing CSS classes, `0` `(x || [])` hazards, `7/7` CI CC ceilings, `12/12` balanced `.bat` scripts, `7/7` balanced `.ps1` scripts, `0` YAML tabs or missing workflow test refs, `run_preflight(skip_pip_check=True)` PASS).
- **Not run in Linux cloud sandbox:** tests requiring absent optional runtime packages (`fastapi`, `rasterio`, `pyyaml`, `affine`, `torch`, `ultralytics`, `onnxruntime`, `pyjwt`), live 24 GB CUDA GPU inference/training, GitHub Windows CI, and live QGIS Desktop client.

## [2.13.0.16] — 2026-12-29 (`cp0276`) — Full-ZIP Verification & Regression Matrix
- **All 14 whole-repo static, security, lint, doc-sync, CSS, UI crash-guard, launcher, and interprocedural gates:** PASS (`0` errors, `0` AST duplicates across 165 production modules, `0` missing CSS classes, `0` `(x || [])` hazards, `0` invalid `store.*` kwargs/methods, `7/7` CI CC ceilings met).
- **Pure-Python test execution (including all 5 new suites + 490+ existing pure-Python tests):** PASS (`0` unexpected failures).
- **Not run in cloud sandbox:** tests requiring packages absent from the Linux sandbox (`fastapi`, `rasterio`, `pyyaml`, `affine`, `torch`, `ultralytics`, `onnxruntime`, `pyjwt`), live 24 GB CUDA GPU inference/training, and live QGIS Desktop client.

## [2.13.0.15] — 2026-12-29 (`cp0275`) — Permitted Verification Matrix (`tests/` Frozen)
- **Python 3.10 AST + `symtable` + undefined-symbol check:** PASS across all 444 `.py` files.
- **AST structural duplicate scan (>=6 lines across all 165 production `.py` files):** PASS (`0` duplicates).
- **Interprocedural call-signature verification:** PASS (`0` mismatches).
- **CI Release Doc-Sync Gate, CI Cyclomatic Complexity Gate (7/7 hotspots), Zero-Omission Route/MCP Contract Parity, `HR-98` Deferral Guard, and `index.html` CSS Class-Token Gate:** PASS.
- **Isolated non-suite synthetic quicktests:** PASS — verified `AUD-16` `discover_missing_module_gaps()` on a synthetic 6-module georeferenced GeoTIFF (detects the 1 dark/empty missing module with `class_index=19`, `review_status='needs_review'`, `detection_source='layout_gap_discovery'`, skips healthy modules and already-detected modules), `AUD-27` `get_deployment_profile_matrix()` across all 4 profiles (`files_present=True` on all Compose profiles), RBAC on all new routes, and `run_preflight(skip_pip_check=True)`.
- **Not run:** repository `pytest` suite (`277` files untouched), live 24 GB CUDA GPU training/inference, live QGIS Desktop client, and GitHub Windows CI.

## [2.13.0.14] — 2026-12-29 (`cp0274`) — Permitted Verification Matrix (`tests/` Frozen)
- **Python 3.10 AST + `symtable` + undefined-symbol check:** PASS across all 444 `.py` files.
- **AST structural duplicate scan (>=6 lines across all 165 production `.py` files):** PASS (`0` duplicates).
- **Interprocedural call-signature verification:** PASS (`0` mismatches).
- **CI Release Doc-Sync Gate, CI Cyclomatic Complexity Gate (7/7 hotspots), Zero-Omission Route/MCP Contract Parity, and `index.html` CSS Class-Token Gate:** PASS.
- **Isolated non-suite synthetic quicktests:** PASS — verified `get_batch_feedback_snapshot`/`reset_batch_feedback`, `CompanyWebsiteExportSink` healthcheck + SSRF rejection + secret-redacted `dry_run` + HMAC-SHA256 signing, `ConnectorRegistry` `company_website_sink` default-OFF toggle, RBAC on new routes (`review-batch` -> `reviewer`, `batch-feedback/reset` -> `operator`), and `run_preflight(skip_pip_check=True)`.
- **Not run:** repository `pytest` suite (`277` files untouched), live 24 GB CUDA GPU training/inference, live QGIS Desktop client, and GitHub Windows CI.

## [2.13.0.13] — 2026-12-29 (`cp0273`) — Permitted Verification Matrix (`tests/` Frozen)
- **Python 3.10 AST + `symtable` + undefined-symbol check:** PASS across all 443 `.py` files.
- **AST structural duplicate scan (>=6 lines across all 164 production `.py` files):** PASS (`0` duplicates — resolved `batch_feedback._counts` vs `detection_metrics.detection_counts`).
- **Interprocedural call-signature check:** PASS (`0` mismatches).
- **CI Release Doc-Sync Gate (`test_v2_9_67_45` / `test_v2_9_67_94` / `ci.yml`):** PASS.
- **CI Cyclomatic Complexity Gate across all 7 tracked hotspots:** PASS (`execute_training_job=555/556`, `prepare_virtual_dataset=405/407`, `run_detection_job=324/328`).
- **Zero-omission route/MCP parity & CSS class-token gate (`index.html`):** PASS (`0` dropped routes/tools, `0` missing CSS tokens).
- **Isolated non-suite synthetic quicktests:** PASS — verified `batch_feedback` exact `0.0` calibrated probability ECE calculation (no `0.0 or c` fallback!), NaN/Inf filtering, atomic symlink-safe persistence, idempotent site deduplication, `_record_batch_feedback_stage` worker persistence, `_load_batch_feedback_class_repeat_extra` env toggle, `_append_reviewed_missed_repeats`, compact GeoJSON calibration metadata stripping, and `run_preflight(skip_pip_check=True)`.
- **Not run:** repository `pytest` suite (`277` files untouched), live CUDA GPU training/inference, and GitHub Windows CI.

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

## [2.13.0.7] — 2026-12-29 (`cp0267`) — Permitted Verification Matrix (`tests/` Frozen)
- **Python 3.10 AST + `symtable` + undefined-symbol check:** PASS across all 436 `.py` files.
- **AST structural duplicate scan (>=6 lines across all 162 production `.py` files):** PASS (`0` duplicates).
- **CI Release Doc-Sync, Cyclomatic Complexity ceilings (7/7 hotspots), CSS token gate & `run_preflight(skip_pip_check=True)`:** PASS.
- **Isolated synthetic quicktests (outside `tests/`):** PASS — verified GeoJSON Quality Engine (rotated/skewed affine transform, same-class duplicate suppression, cross-class overlap preservation + QC flagging, signed-URL & Bearer-token redaction, self-intersection rejection, Draft 2020-12 schema structural compliance), source-ZIP Sentera 16-bit Centi-Kelvin vs colorized RGB JPEG radiometric traceability (zero fabricated Celsius), known-site temporal evaluation across repeated dated scans, and optional multi-scan previous-vector reconciliation across all 3 inference modes (`orthomosaic_only`, `orthomosaic_with_raw_fallback`, `standalone_thermal_batch`) and all 3 policy modes (`conservative_retain`, `annotate_only`, `verified_only_retain`) + single-scan no-op safety.
- **Not run:** repository `pytest` suite (`274` files untouched), live 24 GB CUDA GPU inference, and live QGIS `v2.8.6` Desktop client round-trip (`qgis_plugin_v2.8.6.zip` not yet attached in chat).

## [2.13.0.6] — 2026-12-29 (`cp0266`) — Permitted Verification Matrix (`tests/` Frozen)
- **Python 3.10 AST + `symtable` + undefined-symbol check:** PASS across all 434 `.py` files.
- **AST structural duplicate scan (>=6 lines across all 160 production `.py` files):** PASS (`0` duplicates).
- **Frozen CSS class-token parity gate (`index.html` `<style>` vs JS `className`):** PASS (`0` missing CSS tokens).
- **Isolated synthetic quicktests:** PASS — verified RBAC (`viewer`/`reviewer` denied, `operator`/`admin` allowed on `/api/v1/workspace/browse` & `/api/v1/hosted/files`) and `run_preflight(skip_pip_check=True)`.
- **Not run:** repository `pytest` suite (`274` files untouched) and live Windows multi-drive GUI click-through.

## [2.13.0.5] — 2026-12-29 (`cp0265`) — Permitted Verification Matrix (`tests/` Frozen)
- **Python 3.10 AST + `symtable` + undefined-symbol check:** PASS across all 434 `.py` files.
- **AST structural duplicate scan (>=6 lines across all 160 production `.py` files):** PASS (`0` duplicates).
- **Zero-omission contract parity, CI Doc-Sync, CI CC ceilings & `run_preflight(skip_pip_check=True)`:** PASS.
- **Isolated non-suite synthetic quicktests (outside `tests/`):** PASS — verified shoelace `polygon_geometric_centroid` vs skewed/trapezoid vertex mean at UTM scale, perspective `H^-1` independent anchor vs polygon projection, UTM metric & WGS84 geodesic GPS-nearest ranking matching manual `numpy.linalg.norm` nearest-frame order (even when a farther frame is in `preferred_image_names`), invalid/unanchored homography rejection despite closer GPS, out-of-bounds anchor rejection, missing/partial GPS & local-CRS deterministic `registration_fallback`, `HR-79` edge-of-frame fallback honesty (`inside_support_hull=False`), and full-frame `render_single_issue_marked_jpeg(crop_to_strip=False)` exact pixel dimension & marker alignment.
- **Not run:** repository `pytest` suite (`274` files untouched), live CUDA GPU inference, and live QGIS Desktop client acceptance.

## [2.13.0.4] — 2026-12-29 (`cp0264`) — Permitted Verification Matrix (`tests/` Frozen)
- **Python 3.10 AST + `symtable` + undefined-symbol check:** PASS across all 434 `.py` files.
- **AST structural duplicate scan (>=6 lines across all 160 production `.py` files):** PASS (`0` duplicates).
- **Zero-omission contract parity, CI Doc-Sync, CI CC ceilings & `run_preflight(skip_pip_check=True)`:** PASS.
- **Not run:** repository `pytest` suite (`274` files untouched), live CUDA training, and live Cloudflare internet edge probe.

## [2.13.0.3] — 2026-12-29 (`cp0263`) — Permitted Verification Matrix (`tests/` Frozen)
- **Python 3.10 AST + `symtable` compilation:** PASS across all 434 `.py` files.
- **AST structural duplicate scan (>=6 lines across all 160 production `.py` files):** PASS (`0` duplicates).
- **Zero-omission contract check (routes, MCP tools, settings keys, 41-class taxonomy):** PASS.
- **CI Release Doc-Sync & Cyclomatic Complexity Gates:** PASS across all 7 tracked hotspots.
- **Isolated non-suite synthetic quicktests (outside `tests/`):** PASS — verified deduplicated `parse_dataset_yaml_text` / `_parse_minimal_dataset_yaml`, `optional_finite_float`, `training_live_metrics._atomic_write_json`, `resolve_jailed_worker_database_paths`, held-out unseen-site VLM evaluation gate (pass & fail), prompt-only wrapper promotion refusal, fine-tuned VLM promotion with real multimodal image smoke-test pass & failure rollback isolation, 1-click `rollback_previous_model()`, zero YOLO weight interference, and `run_preflight(skip_pip_check=True)`.
- **Not run:** repository `pytest` suite (`274` files untouched), live 24 GB CUDA LoRA fine-tuning, live `ollama` CLI binary execution, and live QGIS desktop client round-trip.

## [2.13.0.2] — 2026-12-29 (`cp0262`) — Permitted Verification Matrix (`tests/` Frozen)
- **Python 3.10 AST + `symtable` compilation:** PASS across all 435 Python modules.
- **Inline JS syntax/delimiter balance (`thermoai/web/index.html`):** PASS.
- **CI Release Doc-Sync & Cyclomatic Complexity Gates:** PASS across all 7 tracked hotspots.
- **Isolated non-suite synthetic quicktests (outside `tests/`):** PASS — verified 10-case `tenant_allows_storage_uri` matrix, unified 3-site (4-scan) VLM workspace merge, zero cross-source site split leakage, pre-consolidation `raw_yolo_class_index` preservation, `consolidated_corpus_report.json` Section 7.2 totals, legacy `positive_only=False` compatibility, `run_preflight(skip_pip_check=True)`, and unlimited cursor-paged readiness scan.
- **Not run (prohibited by Section 19 freeze or target-host hardware unavailable):** repository `pytest` suite (`274` files untouched), live 24 GB CUDA LoRA fine-tuning, Ollama binary execution, and live QGIS desktop client round-trip.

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

# Targeted verification - HelioRise v2.12.0.0 / cp0258 (2026-12-29)

12 completed local implementation/fix units: raw YOLO provenance; positive corpus trust/correction withdrawal; per-asset corpus attribution; shared durable VLM accelerator admission; LoRA parameter fidelity; restrictive symlink diagnostics; Pillow constraint; Callable import; pending queue heading; disk preflight ordering; NoData validity; durable job-event ordering and terminal handshake. Trusted site-memory snapshot foundation also verified; actual retrieval, full GPU queue dispatch, live backend validation and Phase 2 remain open.

Latest batch: 45 passed (job event, inference worker runtime, worker control). Local site-memory revision/withdrawal and equal-timestamp SQLite event ordering independent probes passed. Prior targeted batches: 35, 47 (2 skipped), 8 and 10 tests passed (overlapping suites). Full local collection blocked by absent defusedxml; rasterio DLL warning observed. Baseline GitHub Security failed and CI reported Ubuntu 15 / Windows 23 failures; residual issues and fresh CI remain open. No GPU training initiated; tests/ unchanged.

Earlier checkpoint records follow.

# TEST_RESULTS.md — HelioRise v2.11.1.1 (cp0257)

- **Tested revision:** `HelioRise_v2.11.1.1_cp0257.zip` (parent `HelioRise_v2.11.0.0_cp0256.zip`, SHA-256 `95970188f2af5d70697431f475b2334ad1174134d7675dd295b9843a35916797`)
- **Environment:** Sandboxed Linux x86_64, Python 3.10.16, CPU-only (no browser/Playwright, no `pytest`, `fastapi`, `mcp`, `torch+cuda`, `ultralytics`, `rasterio`, QGIS Desktop, or official linters). Per Section 19, all `271` existing `tests/test_*.py` suites were NOT edited or executed.
- **Newly executed permitted sandbox checks (`v2.11.1.1` / `cp0257`):** `3` Passed | `0` Failed | `3` Unrun / Pending Target-Host | `0` Skipped
  - `1_multisite_collector_pnp_and_version_runtime_verification` — PASS (v2.11.1.1 + site/scan UUID stability + multi-site discovery + positive-only idempotent collector + site-level splits + Plug-and-Play toggle + cursor-paged SQLite ingestion PASS)
  - `2_ci_ceilings_interprocedural_contracts_preflight_section19` — PASS (7/7 CI ceilings + 0 interprocedural bugs (161 prod) + 589/589 static contracts + 17/17 files v2.11.1.1 + Preflight + 274 tests/ untouched)
  - `3_zip_crc_extraction_startup_import_and_manifest_sha256` — PASS (100% file & SHA-256 parity + 0 `.pyc` leaks + clean-extraction import smoke across `worker_runtime`, `vlm_corpus_collector`, `connectors.registry`, and `inference_job_runner`)
- **Not run / pending target-host checks (`3`):** (1) Full `271`-suite pytest & browser 1700% Review visual check on Windows WS14 (`PEND-08`); (2) Live 24 GB CUDA GPU/YOLOE-26 Recovery Recall & VLM provider calls (`PEND-08`); (3) Official `ruff`/`bandit`/`radon`/`vulture`/`mypy`/`node --check` & QGIS Desktop plugin run on WS14.
