# CP0258 revalidation update - HelioRise v2.12.0.0 / cp0258 (2026-12-29)

12 completed local implementation/fix units: raw YOLO provenance; positive corpus trust/correction withdrawal; per-asset corpus attribution; shared durable VLM accelerator admission; LoRA parameter fidelity; restrictive symlink diagnostics; Pillow constraint; Callable import; pending queue heading; disk preflight ordering; NoData validity; durable job-event ordering and terminal handshake. Trusted site-memory snapshot foundation also verified; actual retrieval, full GPU queue dispatch, live backend validation and Phase 2 remain open.

Latest batch: 45 passed (job event, inference worker runtime, worker control). Local site-memory revision/withdrawal and equal-timestamp SQLite event ordering independent probes passed. Prior targeted batches: 35, 47 (2 skipped), 8 and 10 tests passed (overlapping suites). Full local collection blocked by absent defusedxml; rasterio DLL warning observed. Baseline GitHub Security failed and CI reported Ubuntu 15 / Windows 23 failures; residual issues and fresh CI remain open. No GPU training initiated; tests/ unchanged.

Earlier checkpoint records follow.

# CP0252 Historical Audit -> CP255/CP256 Source Revalidation Register

**Revalidation Date:** 2026-12-29  
**Source Baseline:** `HelioRise_v2.11.0.0_cp0255.zip` (SHA-256 `4aad4e019e4a0cab3464d525791a1e7e83a451ea6160b0fbe21b9a8f476b18da`) -> `HelioRise_v2.11.0.0_cp0256.zip`  
**Reference Document Set:** `HelioRise_Complete_CP255_Gemini_Implementation_Document_Set_v3.zip` (SHA-256 `c12bd77813b36cccf91ebea4f00b80afe3bc81a88e25616f84232013891e046f`)

Every historical `AUD-01..29` item from `10_HelioRise_CP0252_Historical_Audit_CP255_Revalidation_Register_v2.md` was verified against live `cp0255` source files (no CP0252 line numbers copied blindly):

| ID | CP255/CP256 Revalidation Status | Verified Source Evidence & Next Action |
| :--- | :--- | :--- |
| `AUD-01` | **Decision Needed (Frozen-Test Conflict)** | `thermoai/vlm_trainer.py:239-258, 974` includes `rejected` crops in legacy `VLMTrainingManager`, asserted by frozen `tests/test_v2_9_67_38_se_nwd_ignoremask_freezebn_and_vlm_audit.py:171`. **Recommended:** keep legacy path compatible while building the new incremental multi-site VLM collector strictly positive-only (or authorize updating `test_v2_9_67_38`). |
| `AUD-02` | Still present in CP255 (Phase 1) | `thermoai/vlm_trainer.py:228` (`limit=50`), `L246` (`limit=10000`). Replace with cursor-paged cumulative ingestion in Phase 1 (`cp0257`). |
| `AUD-03` | Still present in CP255 (Phase 1) | Separate YOLO-to-VLM converter caps need streaming indexed ingestion with explicit skip counts in Phase 1 (`cp0257`). |
| `AUD-04` | Still present in CP255 (Phase 1) | Sample metadata needs `site_id`, `scan_id`, `technology`, `source_annotation_id`, and original OBB provenance in Phase 1 (`cp0257`). |
| `AUD-05` | **Partially Fixed in `cp0256`** | `thermoai/auto_vlm_review.py` now stamps `raw_yolo_class_index`/`raw_yolo_class_name`/`module_technology`; upstream pre-consolidation capture in `inference.py` scheduled for Phase 1 (`cp0257`). |
| `AUD-06` | **Fixed in `cp0256`** | Added `_VLM_HIERARCHY_ALLOWED_TARGETS` & `allowed_vlm_reclassification_targets()` in `thermoai/auto_vlm_review.py`; out-of-hierarchy jumps route safely to `uncertain`/`needs_review`. |
| `AUD-07` | **Fixed in `cp0256`** | Added `normalize_vlm_technology_context()` in `thermoai/auto_vlm_review.py`; distinguishes `thin_film`, `crystalline_silicon`, `mixed`, and `unknown` without guessing. |
| `AUD-08` | Still present in CP255 (Phase 1) | Visual pattern memory (`thermoai/vlm_review.py`) is project-scoped; automatic local site UUID memory scheduled for Phase 1. |
| `AUD-09` | Still present in CP255 (Phase 1) | `thermoai/vlm_trainer.py` still runs its own background thread/subprocess; migrate onto shared accelerator reservation in Phase 1. |
| `AUD-10` | Still present in CP255 (Phase 1) | Vision tower freeze default in `thermoai/vlm_trainer.py` YAML staging; audit trainable parameter config in Phase 1. |
| `AUD-11` | Still present in CP255 (Phase 1) | `Modelfile.ollama` (`thermoai/vlm_trainer.py:1000-1013`) wraps base model + prompt; keep prompt-build distinct from merged fine-tuned weight deployment. |
| `AUD-12` | **Fixed in `cp0256`** | Replaced conflicting `"Poly -> Hotspot vs Thin-Film -> Cell Failure consolidation"` wording at `thermoai/vlm_trainer.py:1011` with detailed technology-aware 41-class taxonomy guidance. |
| `AUD-13` | Superseded / External Package | Server API exists in `thermoai/routes/qgis_plugin.py`; separate `qgis_plugin_v2.8.6.zip` package not uploaded in this sandbox (Phase 2). |
| `AUD-14` | **Preserved / Guarded** | `HR-98` macro scanner remains explicitly deferred & test-guarded (`PENDING_TASKS.md`). |
| `AUD-15` | Preserved in CP255 | Existing `string_failure` recovery in `thermoai/hybrid_pipeline.py` preserved without mislabeling as `HR-98`. |
| `AUD-16` | Still present in CP255 (Phase 2) | Footprint association exists (`thermoai/module_association.py`); layout-gap missing-module discovery gated on prior footprint availability. |
| `AUD-17` | **Improved in `cp0255`** | `thermoai/yoloe_pass2.py` & `thermoai/inference_job_runner.py` emit explicit raw/dedup/gate/recovered telemetry; live GPU profiling pending WS14 (`PEND-08`). |
| `AUD-18` | **Fixed in `cp0255`** | `thermoai/yoloe_pass2.py` (`YOLOE-REC-04`) now runs global confidence-sorted cross-tile deduplication (`pass1_dedup_rejected`, `cross_tile_dedup_rejected`, `dedup_rejected`). |
| `AUD-19` | Still present in CP255 (Phase 2) | GeoJSON export exists (`thermoai/export.py`); formal GeoJSON Quality Engine acceptance gate scheduled in Phase 2. |
| `AUD-20` | Preserved in CP255 | Single shared accelerator lock retained safely until WS14 profiling (`PEND-08`). |
| `AUD-21` | Still present in CP255 (Phase 2) | Explicit idempotent operator resume for interrupted stages scheduled in Phase 2. |
| `AUD-22` | Still present in CP255 (Phase 4) | `docker-compose.multi.yml` GPU training-worker overlay scheduled for Phase 4. |
| `AUD-23` | Deferred (Phase 4) | Cross-host Postgres/broker deferred until measured single-host need. |
| `AUD-24` | Deferred (Phase 3) | Company website connector deferred until local training + QGIS acceptance. |
| `AUD-25` | Still present in CP255 (Phase 1) | Automatic idempotent positive-only Batch-to-VLM collector scheduled next (`cp0257`). |
| `AUD-26` | Still present in CP255 (Phase 1) | Shared GPU accelerator reservation for VLM training scheduled in Phase 1. |
| `AUD-27` | Deferred (Phase 3/4) | Local-host vs cloud-host inference deployment profiles scheduled after local acceptance. |
| `AUD-28` | Pending Target-Host (`PEND-08`) | Live GPU/RAM/VRAM/latency benchmarks require WS14 24 GB CUDA hardware. |
| `AUD-29` | Still present in CP255 (Phase 1) | Automatic local multi-site / scan UUID resolver scheduled next (`cp0257`). |
