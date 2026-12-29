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
