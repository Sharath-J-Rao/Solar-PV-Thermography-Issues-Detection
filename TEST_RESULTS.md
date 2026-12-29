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
