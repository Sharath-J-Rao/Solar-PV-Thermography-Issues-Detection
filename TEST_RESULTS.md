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
