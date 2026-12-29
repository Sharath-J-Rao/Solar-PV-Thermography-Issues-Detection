# PENDING_TASKS.md — HelioRise (`v2.11.1.1` / `cp0257`)

## Active Sequential Implementation Queue - CP255 Master (`v2.12.0.0`)

> **Completed in `cp0256`–`cp0257` (`v2.11.1.1`):**
> - **`cp0256`:** Bundled CP255 revalidation & Plug-and-Play maps; fixed `AUD-06` (VLM hierarchy whitelist), `AUD-07` (strict VLM tech normalization), and `AUD-12` (Ollama Modelfile 41-class taxonomy prompt).
> - **`cp0257` (`v2.11.1.1` + `CP255-P1-U2`):** Bumped version to `v2.11.1.1` across all 17 versioned files; implemented `thermoai/vlm_corpus_collector.py` (stable site/scan UUID resolver, multi-site dataset discovery, idempotent strictly positive-only incremental Batch-to-VLM collector, unlimited cursor-paged SQLite ingestion, leakage-free site-level splits), registered `site_vlm_collector` in `ConnectorRegistry`, and wired a non-blocking capture stage into `inference_job_runner.py`.

---

### Priority 0 — User Decision Still Open (`tests/` Frozen Per Section 19)

1. **`DECISION-03` (`AUD-01` vs Frozen `tests/test_v2_9_67_38:171`) | Legacy `VLMTrainingManager` Positive-Only Scope**
   - **Status:** New `SiteVLMCorpusCollector` (`cp0257`) is strictly `positive_only=True` by default while legacy `VLMTrainingManager.prepare_workspace()` remains backward-compatible with frozen `test_v2_9_67_38:171`. Confirm keeping this split (recommended) or explicitly authorize updating `test_v2_9_67_38`.

---

### Priority 1 — Next Autonomous CP255 Implementation Units (Phase 1 -> Phase 2)

2. **`CP255-P1-U3` (`cp0258` — `AUD-05`, `AUD-08`, `AUD-09`, `AUD-10`, `AUD-26`) | Pre-Consolidation Raw Class Capture, Automatic Local Site Memory & Shared Accelerator Queue for VLM Training**
   - **First action to resume:** Resume cp0259: trusted site-memory retrieval against current authoritative review state, queued VLM dispatch, live backend validation, then remaining CI failures. cp0258 lineage and reservation admission are implemented; partial units stay open.
3. **`CP255-P2` (`AUD-19`, Option 2 Nearest-Image/Raw-Pixel Markers/Radiometry, QGIS GeoJSON Quality Engine)**

---

### Priority 2 — Verification Sweeps & Target-Host Gates

4. **`PEND-09` | Two Consecutive Post-Edit Independent Clean Verification Sweeps (`0/2` — Reset After `cp0258`)**
5. **`PEND-08` (`HR-WS14-BOOT`, `HR-P1`–`HR-P4`, `M-04`, `M-12`) | Windows WS14 Full Pytest (`271` Suites), Live Browser 1700% Canvas Check, 24 GB CUDA GPU/YOLOE Recovery Recall & Official Linters**
6. **`REV33-CANVAS-01` (Node/npm split frontend) & `REM-01a` (thin `.bat` wrappers).**

---

## Deferred Future-Version Tasks (Explicitly Excluded From This Build)

- **`HR-98` (`HR-98-DEFER-VLM-MACRO-SCANNER`, alias `HR-130-DEFER-VLM-MACRO-SCANNER`) | String / Tracker / Combiner-Box Offline VLM Macro Scanner — `DEFERRED (Future Version — Keep Out of This Build)`**
