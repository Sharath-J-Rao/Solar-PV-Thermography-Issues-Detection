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
