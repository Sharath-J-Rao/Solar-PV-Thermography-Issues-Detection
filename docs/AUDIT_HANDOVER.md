## Handover (`v2.9.68.10` / `cp0126`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.10_cp0126.zip` (parent `HelioRise_v2.9.68.10_cp0125.zip`, SHA-256 `a0e2661f72257636dc2b0164dfc1e92d732ff39e149bd84c4fc0998be010e305`)
- **Completed (`HR-126`):** Audited parent-folder boundary isolation for `full` MCP mode and closed a desktop-mode escape vector where `solarpv_api_request`, `solarpv_update_settings` (`PATHS.*`), or path-accepting routes (`/api/v1/dataset/inspect`, `/api/v1/train`, `/api/v1/detect`, `/api/v1/browse`) could previously reach outside `DataParentFolder`. Added `X-SolarPV-MCP-Client: 1` + `validate_mcp_request_parent_folder_jail()` across all `/api/v1/*` routes (`111/111` checks PASS, `0` failed).
- **Next resume target:** Reply `continue` for Consecutive Clean Audit Pass #1 (`HR-127`) or extract `HelioRise_v2.9.68.10_cp0126.zip` on WS14 and run **Run Tests → Run All Tests**.

## Handover (`v2.9.68.10` / `cp0125`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.10_cp0125.zip` (parent `HelioRise_v2.9.68.10_cp0124.zip`, SHA-256 `6adea7ad733f517fb49d3c6a4d76982ed3a5a1b4f105f339e6683361e2cac159`)
- **Completed (`HR-125`):** Verified all dynamic SQL clauses (`store.py`, `dataset_index.py`, `backup.py`, `annotation.py`) and `Popen` pipe lifecycles (`vlm_trainer.py` `-O`-safe stdout guard), and closed 5 subtle full-mode MCP gaps (`_is_sensitive_source_path` unblocking `thermoai/secret_store.py` & `.env.example`, 8 MiB `index.html` edit/search cap + `replace_all`, `solarpv_delete_source_file`, `solarpv_reload_workers` hot worker recycle, 300s long-op MCP timeouts, and hosted `full + allow_remote` unlock -> `98` total MCP tools, `94/94` valid MCP->API links, `110/110` checks PASS, `0` failed).
- **Next resume target:** Reply `continue` for Consecutive Clean Audit Pass #1 (`HR-126`: full sweep across remaining installers/Docker/routes/training/inference/exports/UI) or run **Run Tests → Run All Tests** on Windows WS14.

## Handover (`v2.9.68.10` / `cp0124`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.10_cp0124.zip` (parent `HelioRise_v2.9.68.10_cp0123.zip`, SHA-256 `ffe667dcf5fbd1cebeffe3a7aefc068847dc0b77bc76965c84dd849af6957771`)
- **Completed (`HR-124`):** Whole-codebase cross-layer contract audit across all 136 prod Python modules, 290 routes, 96 MCP tools, and `SETTINGS` schemas. Caught & fixed 8 live runtime bugs (`resolve_configured_runs_dir`, Ollama export keys, `export_model_to_onnx` `ImportError`, invalid `INFERENCE` settings section, `set_active_model` `weights_path` mismatch, feedback `pools[]` silent `"all"` clear, `get_worker_logs` `tail=`, and `get_training_log` `text/plain` crash). Verified `107/107` checks PASS (`0` failed, `0` broken MCP->API links).
- **Next resume target:** Reply `continue` for consecutive clean audit pass #2 (`HR-125`: `store.py` & `dataset_index.py` dynamic SQL verification + remaining module sweep), or run **Run Tests → Run All Tests** on Windows WS14.

## Handover (`v2.9.68.10` / `cp0123`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.10_cp0123.zip` (parent `HelioRise_v2.9.68.10_cp0122.zip`, SHA-256 `24a1b677567623edf868fae1583b2aee52b1162865cb9719a17abe6297b58cdb`)
- **Completed (`HR-123`):** Closed the final gaps for autonomous parent-folder data access and error self-healing by ChatGPT / Antigravity / Codex: added `.geojson`/`.kml`/`.xml`/`.tsv`/`.py` data access + `solarpv_delete_data_file`, added `solarpv_list_source_files` + `solarpv_search_source` + `solarpv_get_system_logs` + `solarpv_get_worker_logs` + `solarpv_get_training_log` (`96` total MCP tools), unlocked `/api/v1/tests/*` over authenticated tunnels when `full + allow_remote` is server-locked, and added Antigravity `"serverUrl"` remote config metadata. Verified `102/102` sandbox checks PASS (`0` failed).
- **Next resume target:** Extract `HelioRise_v2.9.68.10_cp0123.zip` on WS14, configure `DataParentFolder`, lock `Auto-approve all tools (full)` (+ `Allow remote systems` for ChatGPT HTTPS `/mcp`), and click **Run Tests → Run All Tests**.

## Handover (`v2.9.68.10` / `cp0122`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.10_cp0122.zip` (parent `HelioRise_v2.9.68.10_cp0121.zip`, SHA-256 `9a80276f52ae5d591adeb5fecf42872ca8283fd9a8fc642b96b6119208a1f714`)
- **Completed (`HR-122`):** Fixed critical `SolarPVApiClient.request()` `PUT`/`PATCH` and `?` query-param bugs plus `_sanitize_run_item()` `poly`/`thinfilm` alias normalization; added full-mode-only (`_require_full_connector_mode()`) zero-intervention edit/write MCP tools (`solarpv_api_request`, `solarpv_write_data_file`, `solarpv_read_source_file`, `solarpv_edit_source_file` with Python `ast.parse()` guard, `solarpv_apply_settings_preset`, `solarpv_delete_training_run` -> `90` total MCP tools); added Codex `~/.codex/config.toml` auto-configuration + **Copy Codex TOML** UI button; verified `100/100` sandbox checks PASS (`0` failed).
- **Next resume target:** Extract `HelioRise_v2.9.68.10_cp0122.zip` on WS14, select **Auto-approve all tools (full)** -> **Save & Lock Policy** -> **Auto-configure local hosts** (Antigravity + Codex), and click **Run Tests → Run All Tests**.

## Handover (`v2.9.68.10` / `cp0121`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.10_cp0121.zip` (parent `HelioRise_v2.9.68.10_cp0120.zip`, SHA-256 `f9a180a37139b4dcc1853143ea95049e0c1fba58f2495961902dc06fa6c3b008`)
- **Completed (`HR-121`):** Fixed `TrainingExecutionError: Unknown training setting: Lr0` (`training_scheduler.py` + `training_job_runner.py` case/arg canonicalization + tech alias normalization), added server-locked **Save & Lock Policy** (`POST /api/v1/system/mcp/policy`) + **Allow remote systems (LAN / Tunnel / ChatGPT)** toggle so remote MCP clients can execute tools without local-only Accept buttons, and exposed 16 new full-webapp control/edit MCP tools (`84` total). Verified `98/98` sandbox checks PASS (`0` failed).
- **Next resume target:** Test on WS14 (click **Save & Lock Policy** with **Auto-approve all tools (full)** + **Allow remote systems**, start Sequential Train, and run **Run All Tests**) or reply `continue` for `HR-122` deep Train/Sequential UI control audit.

## Handover (`v2.9.68.10` / `cp0120`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.10_cp0120.zip` (parent `HelioRise_v2.9.68.10_cp0119.zip`, SHA-256 `04fe3024e1b3795e092e0c51879424af36dfc40a66fe4f7820c56e0b64008bb1`)
- **Completed (`HR-120`):** Implemented dynamic sequential queue run addition (`TrainingSchedulerService.add_run()` + dynamic `_run_loop()` + `POST /api/v1/train/scheduler/add-run`), exposed all 4 sequential scheduler MCP tools (`solarpv_add_scheduler_run`, `solarpv_start_training_scheduler`, `solarpv_stop_training_scheduler`, `solarpv_skip_scheduler_run` -> `68` total MCP tools), added ChatGPT Developer Mode / Codex Streamable HTTP (`/mcp`, `--stateless-http`) and SSE transports with fail-closed remote-bind protection and graceful non-elicitation error guidance, updated `docs/MCP_COPILOT.md` and `tests/test_mcp_server.py`, and verified `96/96` sandbox checks PASS (`0` failed).
- **Next resume target:** Extract `HelioRise_v2.9.68.10_cp0120.zip` on Windows WS14 (`HR-WS14-BOOT` + `HR-P1`–`HR-P4`), click **Run Tests → Run All Tests**, and connect ChatGPT / Claude / Cursor via MCP.

## Handover (`v2.9.68.10` / `cp0119`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.10_cp0119.zip` (parent `HelioRise_v2.9.68.10_cp0118.zip`, SHA-256 `11c28e254d7cbfd55a496c0ee857ea2fecd454c79c85085c16c000d9c8cd139e`)
- **Completed (`HR-119`):** Audited all 13 requested executable MCP tools against `cp0118` (5 exposed, 8 missing/partial), created `thermoai/mcp_vlm_eval.py` + 7 REST endpoints (`/api/v1/system/gpu-status`, `/api/v1/dataset/inspect`, `/api/v1/train/vlm/prepare-from-yolo`, `/api/v1/train/vlm/evaluate`, `/api/v1/models/compare`, `/api/v1/models/export`, `/api/v1/models/register`), exposed all 12 new MCP tools (`64` total) in `thermoai/mcp_server.py`, added `resume_from_checkpoint` + full LoRA hyperparameters to `solarpv_start_vlm_training`, synced `tests/test_mcp_server.py`, and verified `94/94` sandbox checks PASS (`0` failed).
- **Next resume target:** Extract `HelioRise_v2.9.68.10_cp0119.zip` on Windows WS14 (`HR-WS14-BOOT` + `HR-P1`–`HR-P4`), click **Run Tests → Run All Tests**, and verify live GPU/MCP/Sequence execution.

## Handover (`v2.9.68.10` / `cp0118`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.10_cp0118.zip` (parent `HelioRise_v2.9.68.10_cp0117.zip`, SHA-256 `5fc7a13440abffdee0f15347861565fd6138f868bbfc454ed0d6cf214d20ed18`)
- **Completed (`HR-118`):** Completed Part 3 (`thermoai/copilot_sequence_supervisor.py` + `training_scheduler.py` + `api.py` + `index.html` + `SolarPV.spec`): automatic zero-click Copilot takeover on Sequence-tab start, persistent `run_ledger.json`, schema-validated bounded lifecycle actions across `poly -> thin_film`, `<= 2` polls/min + daily Gemini Helium / Flash Lite RPD quotas, live banner, and explicit **Human Intervention — Take Manual Control** button. All 3 Parts of `gemini-code-1798083422023.md` are now complete offline (`92/92` checks PASS, `0` failed).
- **Next resume target:** Run **Run Tests → Run All Tests** on Windows WS14 target workstation (`HR-WS14-BOOT` + `HR-P1`–`HR-P4`) to verify 0 failed / 0 errors across the full wheelhouse & 24 GB CUDA GPU suite.

## Handover (`v2.9.68.10` / `cp0117`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.10_cp0117.zip` (parent `HelioRise_v2.9.68.10_cp0116.zip`, SHA-256 `9fd5d5b823a3612e6db90bd0356939dd10c0a1fd986e01f88591c5f590b3cf21`)
- **Completed (`HR-117`):** Fixed `cp0116`'s offline affine/YAML/AssetInspection test fixture (`0` failed) and completed Part 2: one-click **"Run All Tests"** UI button + `POST /api/v1/tests/run-all`, `POST /api/v1/tests/rerun-failed`, `GET /api/v1/tests/status`, `POST /api/v1/tests/stop`, `GET /api/v1/tests/report-bundle` (`JSON`+`CSV`+`.log` timestamped ZIP), unified CLI `python -m thermoai.test_runner --run-all`, and `SOLARPV_MUTEX_NAMESPACE` isolation. Verified `90/90` sandbox checks PASS (`0` failed).
- **Next resume target:** `HR-118` — Implement Part 3: Full Autonomous Copilot Supervisor takeover on Sequence-tab training start across `poly` -> `thin_film` (persisted in SQLite / `run_ledger.json`, `<= 2` polls/min, Gemini Helium / Flash Lite RPD budget tracking, live banner, and explicit **Human Intervention** handoff button).

## Handover (`v2.9.68.10` / `cp0116`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.10_cp0116.zip` (parent `HelioRise_v2.9.68.10_cp0115.zip`, SHA-256 `a3d99340bd28b66e6d2e98479f9212f223c7c9de257c7106c2894cb4ba1e5003`)
- **Completed (`HR-116`):** Closed the remaining 4 Windows-specific Part 1 pytest failure groups (`dataset_builder.py` zero-filled synthetic GeoTIFF tiles vs black NoData collar, `WinError 1314` NTFS junction fallback in 5 security tests, `Install_Application_Source.ps1` top-level `docs/` publishing, and `Run_Installer_Locked.ps1` `SOLARPV_MUTEX_NAMESPACE` test isolation). All 15/15 root causes of the 116 WS14 pytest failures are now closed! Verified `87/87` sandbox checks PASS (`0` failed).
- **Next resume target:** `HR-117` — Implement Part 2 (`POST /api/v1/tests/run-all` + one-click **"Run All Tests"** UI/CLI bundle export) and Part 3 (Autonomous Copilot takeover on Sequence-tab start across `poly` -> `thin_film` with `<= 2` polls/min and explicit **Human Intervention** button).

## Cycle 167 Handover (`v2.9.68.10` / `cp0114`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.10_cp0114.zip` (parent `HelioRise_v2.9.68.10_cp0113.zip`, SHA-256 `e52c0a775f4e149db6d5cea5dbcfcd877a82fa9e2a6745f95261ed4602b0b45b`)
- **Completed:** Fixed WS14 pytest `SOLARPV_HOME` inheritance leak (`thermoai/test_runner.py` + `tests/conftest.py`), put `short test summary info` first in `extract_error_summary()`, and aligned `test_pycolmap_is_last_fallback_and_cannot_bypass_quality_gate` with HR-92 `CardinalRot` (`182/182` green, `0` failed).
- **Next resume target:** Extract `HelioRise_v2.9.68.10_cp0114.zip` on WS14, click **Run Tests → Full Pytest Suite**, and paste any remaining failures from **Copy Errors Only**.

## Cycle 166 Handover (`v2.9.68.10` / `cp0113`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.10_cp0113.zip` (parent `HelioRise_v2.9.68.10_cp0112.zip`, SHA-256 `f0256a16d868d7c5c6f08169708576a80ba11942d5c66f1a612483bfde81faaa`)
- **Completed:** Audited recent changes (`cp0105`–`cp0112`), fixed 15 missing inline CSS utilities (`HR-113-MISSING-INLINE-CSS-UTILITIES`), restored 1-click Full Log download in `3. Run Console` + `Escape`-close/Refresh in `TestRunnerWindow` (`HR-113-TRAIN-SETUP-CONSOLE-LOG-BUTTONS`), and documented exact framework footprint (`Pydantic`=YES, `Unsloth`=YES optional VLM LoRA, `LangChain`/`LlamaIndex`/`Pydantic AI`=NO) — **`181/181` green, `0` failed**.
- **Next resume target:** Extract `HelioRise_v2.9.68.10_cp0113.zip` on WS14, click **Run Tests** in the top bar, and paste any failures from **Copy Errors Only**.

## Cycle 164 Handover (`v2.9.68.10` / `cp0111`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.10_cp0111.zip` (parent `HelioRise_v2.9.68.9_cp0110.zip`, SHA-256 `aae20e0d3255d874501c898ae4e5ce31cce97d50ec46c8186187eb0f6c575a4d`)
- **Completed:** Incremented version to `2.9.68.10`, fixed Windows zombie-PID & Cancel/Force-Stop bug (`store.py`, `process_tree.py`, `job_lifecycle.py`), added copyable terminal force-close command note below Cancel in `3. Run Console`, included `tests/` in `Install_Application_Source.ps1`, and added auto-install of `pytest`/`httpx`/`ruff`/`mypy` in `TestRunnerService` (`179/179` green, `0` failed).
- **Next resume target:** Extract `HelioRise_v2.9.68.10_cp0111.zip` on WS14, click **Run Tests** in the top bar, and paste any failures from **Copy Errors Only**.

## Cycle 163 Handover (`v2.9.68.9` / `cp0110`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.9_cp0110.zip` (parent `HelioRise_v2.9.68.9_cp0109.zip`, SHA-256 `0b7070127cabd11c63bd047c7885ae137bf26495c96ae3e7c4e2ca073d924457`)
- **Completed:** Full security audit & hardening across auth/JWT (`alg=none`/HMAC confusion), RBAC (13 GET leaks), hosted docs/test-runner/tunnel/path-jail boundaries, AI provider cloud-metadata SSRF, VLM log `..` traversal, desktop export symlink check, and QGIS image-only + `nosniff` downloads (`177/177` green, `0` failed across all `57` suites).
- **Next resume target:** Extract `HelioRise_v2.9.68.9_cp0110.zip` on WS14, run **Run Tests** (Full Pytest, GPU/CUDA, Ruff/Mypy), and paste any failures from **Copy Errors Only**.

## Cycle 162 Handover (`v2.9.68.9` / `cp0109`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.9_cp0109.zip` (parent `HelioRise_v2.9.68.9_cp0108.zip`, SHA-256 `f8a936947a1090e7c25e5d6ccada62518007fc16cedacd2ee654d5cd00e0b1c3`)
- **Completed:** Closed `cp0108` `post_terminal_cleanup`, tightened cancel grace (`5.0s`/`15s`), removed panel 0 from Setup & Run, added **Run Tests** window (`TestRunnerService` + `?window=test_runner` pop-out + **Copy Errors Only**), exposed `DataParentFolder`, `VlmTrainingDataFolder` & loopback AFK `McpUnattendedLocalAutoApprove` in Settings + 9 MCP tools (data inspection + AFK VLM training), accelerated Windows launcher startup & fixed checkpoint marker, and expanded mypy/ruff to 28 modules (`174/174` green, `0` failed).
- **Next resume target:** Extract `HelioRise_v2.9.68.9_cp0109.zip` on WS14, set **Parent data folder** & **AFK MCP mode** in Settings, click **Run Tests**, and paste any copied errors from **Copy Errors Only**.

## Cycle 161 Handover (`v2.9.68.9` / `cp0108`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.9_cp0108.zip` (parent `HelioRise_v2.9.68.9_cp0107.zip`, SHA-256 `9ed0cc803184192f0fb7e5846e8a83f57ccd0b9a55ebfeb1d3a4d989eb182a57`)
- **Completed:** Fixed P0 post-epoch PyTorch/Ultralytics Windows hang (`final_eval` non-blocking DataLoader teardown, `MPLBACKEND=Agg`, `os._exit(rc)`), supervisor post-terminal reaping & repeat-click Force Stop, and Run Scheduler CSS `.lg:col-span-4/.lg:col-span-8` + `runs/obb` `best.pt` discovery (`171/171` green, `0` failed).
- **Next resume target:** Extract `HelioRise_v2.9.68.9_cp0108.zip` on WS14 Windows GPU workstation to verify clean 10-epoch training completion, Cancel clearance, Run Scheduler layout, and `pytest -q`.

## Cycle 159 Handover (`v2.9.68.9` / `cp0106`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.9_cp0106.zip` (parent `HelioRise_v2.9.68.9_cp0105.zip`, SHA-256 `e1a1699cc0eefcef3415f9d60f369fe6127e3d287c100d697009de63428ef214`)
- **Completed:** Full audit closure + maintainability quick wins (`HR-106-RATE-LIMITER-TRUE-LRU`, `HR-106-SHARED-HELPER-CONSOLIDATION`, `HR-106-CI-MYPY-RUFF-EXPANSION`) — **`169/169` green, `0` failed** across all `54` suites.
- **Next resume target:** Windows WS14 GPU workstation acceptance (`pytest -q`, live Option 2/3 export, `Edsan 2A2B-S08` Make Data, `Train → Run Scheduler`), or optional `M-03`/`M-01` structural extraction.

## Cycle 158 Handover (`v2.9.68.9` / `cp0105`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.9_cp0105.zip` (parent `HelioRise_v2.9.68.9_cp0104.zip`, SHA-256 `d0cb08913b79f6bb40b5fbc3677e3cbeaf798e6a6c9b7aeeef7e7c35832ed921`)
- **Completed:** Audited recent 8 checkpoints (`cp0096`–`cp0104`) for duplications, under-implementations, missing wiring, and regressions; resolved `HR-105-SCHEDULER-UI-DIRTY-STATE-AND-CONFIG-PARITY`, `HR-105-DEDUP-CONSOLIDATION-SPEED-AND-POST-HARVEST`, and `HR-105-EXPORT-HANDLE-SAFETY-AND-INFRAME-MARKERS` (`167/167` green, `0` failed).
- **Next resume target:** Windows WS14 GPU workstation acceptance (`pytest -q`, Option 2/3 export, `Edsan 2A2B-S08` Make Data, `Train → Run Scheduler`).

## Cycle 157 Handover (`v2.9.68.9` / `cp0104`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.9_cp0104.zip` (parent `HelioRise_v2.9.68.9_cp0103.zip`, SHA-256 `674cb03d16515890f029706677af79d44353200571fbcc070e9f45023bfd650c`)
- **Completed:** Whole-repo zero-F821 audit (fixed 9 production `NameError` bugs across `api.py`, `job_lifecycle.py`, `missed_geojson_import.py`, `routes/qgis_plugin.py`), GeoJSON hole preservation, and verification of all historical PDF audit items (`165/165` green, `0` failed).
- **Next resume target:** Windows WS14 GPU workstation acceptance (`pytest -q`, Option 2/3 export, `Edsan 2A2B-S08` Make Data, `Train → Run Scheduler`).

## Cycle 156 Handover (`v2.9.68.9` / `cp0103`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.9_cp0103.zip` (parent `HelioRise_v2.9.68.9_cp0102.zip`, SHA-256 `067b8e9b14b3d38fbed04c28ed48b9a320a0fe01a60f208b5e845842929f6d4c`)
- **Completed:** Post-change regression audit of `cp0098`–`cp0102` (`HR-103-EXIF-INTEROP-NESTING`, `HR-103-BATCH-EXPORT-NO-FULL-ORTHO`, `HR-103-DEDUP-ALL-SCAN-AND-START-PATHS`, `HR-103-SCHEDULER-RBAC-VALIDATION-AND-UI`) — **`164/164` green, `0` failed**.
- **Next resume target (`cp0104`):** Deep audit of `thermoai/missed_geojson_import.py` edge cases, plus WS14 GPU hardware acceptance.

## Cycle 154 Handover (`v2.9.68.9` / `cp0101`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.9_cp0101.zip` (parent `HelioRise_v2.9.68.8_cp0100.zip`, SHA-256 `0db91a06c4fc30f607ab895666db62c1d9da6c00e0da38fe83c6989a73c59caa`)
- **Completed:** `HR-101-JPEG-OVERSIZED-CAMERA-METADATA`, `HR-101-FAST-SMALL-IMAGE-ANNOTATE`, `HR-101-ISSUE-CROP-AND-NEAREST-RAW-MARKERS-NO-FULL-ORTHO`, and consolidated version bump `2.9.68.8` → `2.9.68.9` (`163/163` green, `0` failed).
- **Next resume target (`cp0102`):** Deep audit of `thermoai/missed_geojson_import.py` edge cases, plus WS14 GPU hardware acceptance.

## Cycle 153 Handover (`v2.9.68.8` / `cp0100`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.8_cp0100.zip` (parent `HelioRise_v2.9.68.8_cp0099.zip`, SHA-256 `309776eea9305d5c85b2a04421691e60a89b435741d013c0869117568e68cdd5`)
- **Completed:** `HR-99-TRAIN-RUN-SCHEDULER-SUBTAB` — removed `Sequential technology curriculum (Poly → Thin-Film)` from `Setup & Run` and added `Train → Run Scheduler` subtab + `TrainingSchedulerService` (`161/161` green, `0` failed).
- **Next resume target (`cp0101`):** Deep line-by-line audit of `thermoai/routes/detection_exports.py` & `thermoai/missed_geojson_import.py`, plus WS14 GPU hardware acceptance.

## Cycle 151 Handover (`v2.9.68.8` / `cp0098`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.8_cp0098.zip` (parent `HelioRise_v2.9.68.8_cp0097.zip`, SHA-256 `aaf74b205c5c8d29fc2c2823ca78108bd0dfe746c628eca88c25ac94b322f53f`)
- **Completed:** `HR-98-DATASET-VALUE-RANGE-UNBOUND` (fixes `value_range` `UnboundLocalError`), `HR-98-DEDUP-KEEP-LATEST` (keep-latest dedup attached to Scan & Prepare + Run Batch & Add Missed), and `HR-98-CP0097-TEST-CLOSURE` (`159/159` green, `0` failed).
- **Next resume target (`cp0099`):** Implement `HR-99-TRAIN-RUN-SCHEDULER-SUBTAB` (remove `Sequential technology curriculum` from `Setup & Run` and add dedicated `Train -> Run Scheduler` subtab with per-issue run lists, automatic `best.pt` chaining, and stuck-run auto-stop & advance).

## Cycle 150 Handover (`v2.9.68.8` / `cp0097`) — 2026-12-24
- **Archive:** `HelioRise_v2.9.68.8_cp0097.zip` (parent `HelioRise_v2.9.68.7_cp0096.zip`, SHA-256 `f3c310b36201700bcdf399da58852eda0836345a8d3ec6ef9d51a7434f64348f`)
- **Completed:** Validated all 16 `cp0081`–`cp0096` checkpoints + 31 earlier suites, resolved 4 audit findings (`HR-97-SILENT-EXCEPT-AND-EXEC-REGRESSION`, `HR-97-GRAYSCALE-FALLBACK-RESET-AND-FAST-COLOR-CHECK`, `HR-97-LIGHTGLUE-CACHE-ATOMIC-TUPLE-AND-INFLIGHT-BOUND`, `HR-97-YAML-FAST-PEEK-ESCAPED-QUOTE-AND-THREAD-INIT`), and incremented version `2.9.68.7` → `2.9.68.8`.
- **Next resume target:** Run WS14 GPU workstation `pytest -q` & 2,121-image live timing, or audit `thermoai/routes/detection_exports.py` & `thermoai/missed_geojson_import.py` (`cp0098`).

## Cycle 149 Handover (`v2.9.68.7` / `cp0096`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.7_cp0096.zip` (parent `HelioRise_v2.9.68.7_cp0095.zip`, SHA-256 `0c9268c88cd7793aa7e2fc94a1a35ab2487d3670f10eaf2491b8c2354d3d1378`)
- **Completed (`HR-96-SINGLE-OPEN-RAW-DECODE-AND-FAST-CARDINAL-ROT`):** Audited full end-to-end parallelism across Option 2, Option 3, and Training Scan & Prepare; removed remaining serial/duplicate raw decode overhead (single-open `_prepare_full_image()`, zero per-frame `Path.resolve()`, parallel anomaly copy, `max_dim=1280`, and yaw-aware orthogonal LightGlue pruning) (`50/50` checks PASS, `0` failed, including corrupt-JPEG & unapproved-root negative cases plus 180° homography guards).
- **Next resume target:** Extract `HelioRise_v2.9.68.7_cp0096.zip` on WS14 GPU workstation, run `pytest -q`, and measure live 2,121-image Option 2/3 & 8,505-dataset Scan & Prepare wall-clock timings (or reply `continue` for `detection_exports.py` & `missed_geojson_import.py` deep audit).

## Cycle 148 Handover (`v2.9.68.7` / `cp0095`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.7_cp0095.zip` (parent `HelioRise_v2.9.68.7_cp0094.zip`, SHA-256 `80c03c99c0e14d5a5b6e3af2ffd8b62e722023f27e0e371fa8c6600bd3bebdad`)
- **Completed (`HR-95-FAST-8K-DATASET-DISCOVER-FILTER-TECH`):** Fixed both the 71.77s `[DISCOVER]` stall (3× sequential YAML reads -> 1× parallel `_inspect_grayscale_mirror_once`) and the silent `[FILTER_TECH]` hang on 8,505 datasets (pure-Python PyYAML GIL contention + zero progress -> cached `_fast_peek_yaml_metadata`, `CSafeLoader`, chunked parallel filter with 0.45s live progress, and parallel blank-NoData screening) (`45/45` checks PASS, `0` failed).
- **Next resume target:** Extract `HelioRise_v2.9.68.7_cp0095.zip` on WS14 GPU workstation, run `pytest -q`, and re-test Scan & Prepare on the 8,505-dataset folder (or reply `continue` for `detection_exports.py` & `missed_geojson_import.py` deep audit).

## Cycle 147 Handover (`v2.9.68.7` / `cp0094`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.7_cp0094.zip` (parent `HelioRise_v2.9.68.7_cp0093.zip`, SHA-256 `4d97ba059ee63b4df366f25c8c83ad32377194f4aa0f8a8be224c7b93e7bafb1`)
- **Completed (`HR-94-TRUE-PARALLEL-REGISTRATION`):** Eliminated the 3 remaining parallelization bottlenecks in Option 2 registration: single-flight crop cache deduplication (verified with 6-thread barrier test), LightGlue CPU prep/postprocess moved outside `_LIGHTGLUE_LOCK`, and continuous `FIRST_COMPLETED` sliding-window scheduling across up to 8 workers (`43/43` checks PASS, `0` failed).
- **Next resume target:** Extract `HelioRise_v2.9.68.7_cp0094.zip` on WS14 GPU workstation, run `pytest -q`, and benchmark Option 2 parallel registration (or reply `continue` for `detection_exports.py` & `missed_geojson_import.py` deep audit).

## Cycle 146 Handover (`v2.9.68.7` / `cp0093`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.7_cp0093.zip` (parent `HelioRise_v2.9.68.7_cp0092.zip`, SHA-256 `7600ebca6f6b501fee1a7c76e7a89a371fbc091f6e83c8b23cd7c01623cb1304`)
- **Completed (`HR-93-OPT2-FAST-REGISTRATION-CACHE`):** Resolved the 45-minute Option 2 registration bottleneck: 1× ortho SIFT + shared `ortho_lg_cache` across rotations, 1280px/2048-kp ALIKED with exact coordinate rescaling, 512px snapped spatial crop+feature cache across overlapping frames, pose-bounded overview skip, and smart PyCOLMAP gating when LightGlue is present (`44/44` checks PASS, `0` failed, including 180° return-pass homography accuracy tests).
- **Next resume target:** Extract `HelioRise_v2.9.68.7_cp0093.zip` on WS14 GPU workstation, run `pytest -q`, and benchmark Option 2 on the 2,121-frame site (or reply `continue` for `detection_exports.py` & `missed_geojson_import.py` deep audit).

## Cycle 145 Handover (`v2.9.68.7` / `cp0092`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.7_cp0092.zip` (parent `HelioRise_v2.9.68.7_cp0091.zip`, SHA-256 `a9799ee5a8fe384df0ff69d8a543f14aebac5afc10b7baddd322c2fa3b82ed6d`)
- **Completed (`HR-92-PYCOLMAP-PER-IMAGE-AND-OPT2-CANCEL-SPEED`):** Fixed root cause of 10s/frame (4.6h on 1,653 frames) Option 2 registration stall in `heliorise_d9e7a172c0a94b51b7df994c_all.log`: `CameraMode.PER_IMAGE` (eliminating `CAMERA_SINGLE_DIM_ERROR`), bounded COLMAP threads/features, skipped unused support images when SfM is off, `CardinalRot` before PyCOLMAP, `allow_pycolmap=False` on wide/overview fallbacks, EXIF pose cache, and Option 2 wave-based cancellation (`39/39` checks PASS, `0` failed).
- **Next resume target:** Extract `HelioRise_v2.9.68.7_cp0092.zip` on WS14 GPU workstation, run `pytest -q`, and re-run Option 2 on the 2,121-frame site (or reply `continue` for `detection_exports.py` & `missed_geojson_import.py` deep audit).

## Cycle 144 Handover (`v2.9.68.7` / `cp0091`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.7_cp0091.zip` (parent `HelioRise_v2.9.68.7_cp0090.zip`, SHA-256 `5f8b25dadf1dbe71ad49947549d62f46f5a49fc4d07928fabd4ead00efd17c36`)
- **Completed (`HR-91-DETECT-BATCH-LOGS-CLEAR-MAP-REFRESH-ISOLATION-AND-OPT23`):** Fixed Detection/Batch live logs & empty Worker Console, durable Clear cursor watermark, Map Canvas stale orthomosaic & vector refresh, strict Batch-vs-Detection training-feedback isolation (`is_batch_training_feedback_job()`, nullable `dataset_id` for fresh-site manual boxes, no Batch auto-hijack), and Option 2/3 speed parity (`38/38` checks PASS, `0` failed).
- **Next resume target:** Extract `HelioRise_v2.9.68.7_cp0091.zip` on WS14 GPU workstation, run `pytest -q`, and verify live logs/Clear, Map Canvas refresh, Batch vs Detection isolation, and Option 1/2/3 timing.

## Cycle 143 Handover (`v2.9.68.7` / `cp0090`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.7_cp0090.zip` (parent `HelioRise_v2.9.68.7_cp0089.zip`, SHA-256 `712f00003a7525dc5280db5953015ae13a9caef0f4ae249a996d1d19959cb57b`)
- **Completed (`HR-90-TRAINING-CANCEL-UNSTUCK`):** Fixed all 6 root causes of training cancellation hanging the backend: immediate `TrainingCancelled(BaseException)` abort out of Ultralytics batch/val loops, bounded supervisor watchdog with `terminate_process_tree()` escalation and lock/snapshot release, pre-training/pre-replay-bank cancel checks, dead-worker orphan cancel recovery, Windows exit-thread hang guard, and UI `"cancelling"` re-attach/retry (`35/35` checks PASS, `0` failed).
- **Next resume target:** Extract `HelioRise_v2.9.68.7_cp0090.zip` on WS14 GPU workstation, run `pytest -q`, and smoke-test live training Start -> Cancel (or reply `continue` for `HR-P2-DETECTION-ROUTES-AUDIT`).

## Cycle 142 Handover (`v2.9.68.7` / `cp0089`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.7_cp0089.zip` (parent `HelioRise_v2.9.68.7_cp0088.zip`, SHA-256 `181ff18841809e4c0e5c15b17960829fb31553fb7fd130f6b43d5c395b39f82d`)
- **Completed (Increment 9 / Final User Increment — Grayscale Validation & Robust Grayscale Detection Fallback `HR-89`):** `HR-89-GRAYSCALE-VALIDATION-AND-FALLBACK-PARITY` — Leak-free grayscale validation across all 3 split strategies (`source_folder`, `image`, `testing_dataset`), full `force_grayscale=True` parity across all 5 inference paths, and automatic `grayscale_fallback=True` when paletted detection yields 0 hits (`39/39` checks PASS, `0` failed across all 9 increments `cp0081`–`cp0089`).
- **Next resume target (WS14 Hardware Acceptance):** Extract `HelioRise_v2.9.68.7_cp0089.zip` on WS14 GPU workstation, run `pytest -q`, and launch training/detection with grayscale validation enabled.

## Cycle 141 Handover (`v2.9.68.7` / `cp0088`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.7_cp0088.zip` (parent `HelioRise_v2.9.68.7_cp0087.zip`, SHA-256 `a627e48a9ebdc9da73e73ed0aef35a753ea047d2a1e7743d02e79cf349effa9f`)
- **Completed (Increment 8 — Hide Absent Layout Classes & Block Untrained Firing `HR-88`):** `HR-88-UNTRAINED-LAYOUT-CLASSES-UI-AND-INFERENCE-GUARD` — Hidden non-defect layout/component classes (`Modules`, `Strings`, `Combiner Boxes`, `Inverters`, `Table`, `Homerun`, `Train Boundary`) in default Focus Classes picker; closed ONNX metadata sidecar, standalone dormant-row detection, Pass-2 `allowed_output_classes`, sequential `run_metadata.json` trained-class accuracy, and missing `import math` in `thermoai/inference.py` (`31/31` checks PASS, `0` failed).
- **Next resume target (Increment 9 — `cp0089` Final User Increment):** `HR-89-GRAYSCALE-VALIDATION-AND-FALLBACK-PARITY` — Enable validation on grayscale data alongside paletted data (zero train/val leakage) and ensure robust grayscale detection fallback for raw grayscale imagery.

## Cycle 140 Handover (`v2.9.68.7` / `cp0087`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.7_cp0087.zip` (parent `HelioRise_v2.9.68.7_cp0086.zip`, SHA-256 `3ed00abbc7ecb5285e84012e881f013ed35874c9b988607a54c23545d17c0cfc`)
- **Completed (Increment 7 — Isolate Stage Focus Data & Block Cross-Class Leakage `HR-87`):** `HR-87-STAGE-FOCUS-ISOLATION-AND-LOSS-MASK` — Focus-tile label isolation + dedicated `[target_class_index]` supervision groups + distinct replay groups + pre-BCE stage-focus loss masking in `thermoai/folder_supervision.py` + `validate_manifest_payload()` enforcement (`27/27` checks PASS, `0` failed).
- **Next resume target (Increment 8 — `cp0088`):** `HR-88-UNTRAINED-LAYOUT-CLASSES-UI-AND-INFERENCE-GUARD` — Remove absent layout/equipment classes (`Modules`, `Strings`, `Combiner Boxes`, `Inverters`, `Table`, `Homerun`) from default Focus Classes picker and harden untrained-class suppression during detection so untrained classes never fire.

## Cycle 139 Handover (`v2.9.68.7` / `cp0086`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.7_cp0086.zip` (parent `HelioRise_v2.9.68.7_cp0085.zip`, SHA-256 `93e510291de3afa5210ee72370a4a79b8adc225f8a2b1e5a659553259235d3ea`)
- **Completed (Increment 6 — Skip 0-Val Focus Classes `HR-86` + Audit of `cp0081`–`cp0085`):** `HR-86-SKIP-ZERO-VAL-FOCUS-CLASSES`, `HR-86-AUDIT-CP81-CP85-FIXES` — Pre-staging 0-val focus-class verification/skipping with clear UI amber banner/toast/Run Console warning + API & worker log entries, plus 5 confirmed audit bug fixes across `cp0081`–`cp0085` (`29/29` checks PASS, `0` failed).
- **Next resume target (Increment 7 — `cp0087`):** `HR-87-STAGE-FOCUS-ISOLATION-AND-LOSS-MASK` — Isolate stage focus data (target-class images + configured replay subset for recall retention) and verify/mask classification loss in `thermoai/folder_supervision.py` so unselected classes do not train or drift on another class's focus tiles.

## Cycle 138 Handover (`v2.9.68.7` / `cp0085`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.7_cp0085.zip` (parent `HelioRise_v2.9.68.7_cp0084.zip`, SHA-256 `920c1904c4385646e7ff09eae1a395de1a46385707e22eebc65259655222d481`)
- **Completed (Increment 5 — Strict Focus-Class Selection `HR-85`):** `HR-85-STRICT-FOCUS-CLASS-SELECTION` — Implemented `plan_sequential_focus_stages()` strictly honoring user-selected `focus_classes` (zero auto-scheduling of unselected classes, `consolidation_epochs=0` default on focus runs, HTTP 422 / UI guard when empty) (`26/26` checks PASS, `0` failed).
- **Next resume target (Increment 6 — `cp0086`):** `HR-86-SKIP-ZERO-VAL-FOCUS-CLASSES` — Before staging, verify validation instance counts for every selected focus class; skip any class with `0` validation instances and surface a clear UI warning and log entry naming the skipped class(es).

## Cycle 137 Handover (`v2.9.68.7` / `cp0084`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.7_cp0084.zip` (parent `HelioRise_v2.9.68.7_cp0083.zip`, SHA-256 `268e9acec378b55c1de4d60120d6b8eb753938a815a1c69c43d6937a0774cc7b`)
- **Completed (Increment 4 — Sequential Picker Train & Val Counts `HR-84`):** `HR-84-SEQUENTIAL-PICKER-TRAIN-VAL-COUNTS` — Exposed exact per-class train/val instance counts by name & ID in `dataset_manifest.json` + `/api/v1/train/prepare` + cache reuse, and rendered exact `(X train, Y val)` counts beside each class button in `Train -> Setup & Run` Focus Classes picker (`22/22` checks PASS, `0` failed).
- **Next resume target (Increment 5 — `cp0085`):** `HR-85-STRICT-FOCUS-CLASS-SELECTION` — Restrict sequential stage generation exclusively to the exact focus class(es) selected by the user; never auto-schedule unselected classes.

## Cycle 136 Handover (`v2.9.68.7` / `cp0083`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.7_cp0083.zip` (parent `HelioRise_v2.9.68.7_cp0082.zip`, SHA-256 `f9b7b05909244415ec3e680e48c2dae6475b4f81c83cf3a3625dfc5749e194be`)
- **Completed (Increment 3 — Auto-Run Scan & Preflight on Start Training `HR-83`):** `HR-83-AUTORUN-SCAN-AND-PREFLIGHT-ON-START` — Implemented `auto_prepare_and_preflight_training()` with exact cache-freshness matching, explicit `blockers` vs non-blocking notices, inline wiring in `POST /api/v1/train` (with 409 lock precedence) and `TrainSetupView.handleStart()` (`20/20` checks PASS, `0` failed).
- **Next resume target (Increment 4 — `cp0084`):** `HR-84-SEQUENTIAL-PICKER-TRAIN-VAL-COUNTS` — Render exact `train` and `val` instance counts beside each class in `Train -> Setup & Run` Focus Classes picker from the scan manifest (e.g., `Hotspot (1,913 train, 741 val)`).

## Cycle 135 Handover (`v2.9.68.7` / `cp0082`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.7_cp0082.zip` (parent `HelioRise_v2.9.68.7_cp0081.zip`, SHA-256 `9b5a4b7e632596483274800d7e9055ee77b4fef27c95afb2685004996fa02511`)
- **Completed (Increment 2 — Audit & Resolve Duplicate Handling `HR-89`):** `HR-89-AUDIT-DUPLICATE-HANDLING` — Pre-split blank NoData exclusion (fixing the `cp0080` 2-vs-3 blank-tile test failure), separated `cross_split_leakage_skipped` vs `blank_nodata_images_skipped` metrics across manifest/API/UI, hardened multi-box `.txt` + `known_active_classes`/`known_absent_classes` consolidation, fixed `_read_split_image_paths()` YAML loader parity, and hardened `update_replay_bank()` (`16/16` checks PASS, `0` failed).
- **Next resume target (Increment 3 — `cp0083`):** `HR-83-AUTORUN-SCAN-AND-PREFLIGHT-ON-START` — Update Start Training (UI + backend training launch) to automatically run Scan & Prepare when missing/stale and preflight validation inline before launching the training worker, halting only on actual blockers.

## Cycle 134 Handover (`v2.9.68.7` / `cp0081`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.7_cp0081.zip` (parent `HelioRise_v2.9.68.7_cp0080.zip`, SHA-256 `cfda3d16c8cd9c78f514b178eb22f46487c8a5a8e539a80c34b489402c961abe`)
- **Completed (Increment 1 — Defer VLM Macro Scanner `HR-98`):** `HR-98-DEFER-VLM-MACRO-SCANNER` — Moved the 5-class string/tracker/combiner-box VLM Macro Scanner into Deferred Future-Version Tasks in `PENDING_TASKS.md`, verified zero macro-scanner code/routes/UI controls exist in the codebase (`3/3` guard tests PASS), and did not touch Increment 2 (`thermoai/training.py`).
- **Baseline probe note for Increment 2:** Re-running `test_v2_9_68_7_dedup_feedback_merge_and_blank_tile_audit.py` on unmodified `cp0080` code returned `FAIL` (`only 2 of 3 blank tiles excluded before assertion — exact target to audit & fix in cp0082 HR-89`).
- **Next resume target (Increment 2 — `cp0082`):** `HR-89-AUDIT-DUPLICATE-HANDLING` — Audit & fix Scan & Prepare duplicate handling (`.txt` + `known_active_classes` multi-box merge and all-black NoData tile exclusion including `_gray` mirrors from cross-site/cross-split leakage counts).

## Cycle 132 Handover (`v2.9.68.7` / `cp0079`) — 2026-12-22
- **Archive:** `HelioRise_v2.9.68.7_cp0079.zip` (parent `HelioRise_v2.9.68.6_cp0078.zip`, SHA-256 `ad6c745c4b32ba87c5ac2bdc58fc66e37d4a6f5405d90e63eab6b2914a9df452`)
- **Completed (Increment 1 — Bug Fixes First):** `HR-79-DEDUP-FEEDBACK-MERGE`, `HR-79-BLANK-NODATA-SKIP`, `HR-79-MAKEDATA-SPARSE-COLLAR-AND-BLANK-TILE-GUARD`, `HR-79-STORE-EMAIL-TEMP-PARITY`
- **Next resume target (Increment 2 — Feature Addition `cp0080`):** Implement `thermoai/vlm_macro_scan.py` (5-class String/Tracker/Combiner Box Offline VLM Macro Scanner with `run_assets JOIN assets` fallback in `_resolve_target_asset_for_job()`), `ai_provider.chat(..., json_mode=True)`, `store.record_vlm_macro_detections()`, `/api/v1/vlm/scan-macro`, and UI `Scan Macro` button + `preview_data_url` approval card.

## Cycle 131 Handover (`v2.9.68.6` / `cp0078`) — 2026-12-23
- **Archive:** `HelioRise_v2.9.68.6_cp0078.zip` (parent `HelioRise_v2.9.68.5_cp0077.zip`, SHA-256 `457700bfb5e6b975ded8ee51ae5034b18fb410a7b8b4a9bcfb64acfe9c94c20f`)
- **Completed:** `HR-78-UPLOAD-ZIP-SYMLINK-AND-PT-MAGIC`, `HR-78-EMAIL-ZIP-JAIL-AND-TEMP-HYDRATION`, `HR-78-LABELINSPECTOR-VLM-ISOLATION-AND-LINK-GUARDS`
- **Next resume target:** Line-by-line walkthrough of `thermoai/routes/detection_actions.py`, `thermoai/routes/detection_exports.py`, and `thermoai/missed_geojson_import.py`, plus WS14 hardware acceptance (`pytest -q`).

## Cycle 130 Handover (`v2.9.68.5` / `cp0077`) — 2026-12-22
- **Archive:** `HelioRise_v2.9.68.5_cp0077.zip` (parent `HelioRise_v2.9.68.4_cp0076.zip`, SHA-256 `49816b5d2d23572ded8b6a572fbb09efea32e6b6e814469ba03fbca344b7c862`)
- **Completed:** `HR-77-VLM-MATH-IMPORT`, `HR-77-COPILOT-LEDGER-RELEASE-AND-PARENT-LINK`, `HR-77-QGIS-FEEDBACK-SYNC`, `HR-77-MCP-MULTI-TIF-AND-PAUSE-PHASE`
- **Next resume target:** Line-by-line audit of `thermoai/routes/chunked_uploads.py`, `thermoai/email_delivery.py`, and `thermoai/labelinspector.py`, plus WS14 hardware acceptance (`pytest -q`).

## Cycle 122 Handover (`v2.9.68.0` / `cp0069`) — 2026-12-22
- **Archive:** `HelioRise_v2.9.68.0_cp0069.zip` (parent `HelioRise_v2.9.67.99_cp0068.zip`, SHA-256 `a59aa24c13325ef0c5239f748cd40442bdf98f91d576b3ee261c9580825cff59`)
- **Completed:** `HR-69-MAKEDATA-RAM-PRELOAD`, `HR-69-MAKEDATA-VEC-GRID`, `HR-69-MAKEDATA-GEOJSON-FAST`, `HR-69-MAKEDATA-FAST-IO-GRAY`
- **Next resume target:** WS14 multi-GB Make Dataset + GPU training + `pytest -q` verification, and line-by-line walkthrough of `thermoai/export.py` and `thermoai/missed_geojson_import.py`.

## Cycle 120 Handover (`v2.9.67.99` / `cp0067`) — 2026-12-22
- **Archive:** `HelioRise_v2.9.67.99_cp0067.zip` (parent `HelioRise_v2.9.67.99_cp0066.zip`, SHA-256 `8ea57ebb43a13fc7ff0ccccb1222319b34ce83d0bcc8b6ef91fa07fb1dbd3b4e`)
- **Completed:** `HR-67-RAD-01`, `HR-67-RAD-02`, `HR-67-FLIR-01`, `HR-67-VLM-01`
- **Next resume target:** Line-by-line walkthrough of `thermoai/export.py`, `thermoai/missed_geojson_import.py`, and `thermoai/vlm_review.py`.

## Cycle 119 Handover (`v2.9.67.99` / `cp0066`) — 2026-12-22
- **Archive:** `HelioRise_v2.9.67.99_cp0066.zip` (parent `HelioRise_v2.9.67.98_cp0065.zip`, SHA-256 `08d4d8cc3e27c59d0dabba4663e3bc6e6ee7e27bb299f2d7f4dcbe24c114eb4b`)
- **Completed:** `HR-99-INFER-PASS2-CLASS-FILTER`, `HR-99-OPT3-MULTIVIEW-HOMOGRAPHY-GUARD`, `HR-99-RETENTION-FAST-JSON1`, `HR-99-INFER-ZIP-WARN-AND-RUN-STOP-PARITY`, `HR-99-TENANT-ALLOWLIST-ISOLATION`
- **Next resume target:** Line-by-line walkthrough of `thermoai/radiometry.py`, `thermoai/flir_radiometry.py`, and `thermoai/vlm_service.py`.

## Cycle 115 Handover (`v2.9.67.96` / `cp0062`) — 2026-12-22
- **Archive:** `HelioRise_v2.9.67.96_cp0062.zip` (parent `HelioRise_v2.9.67.95_cp0061.zip`, SHA-256 `951c9f2be73c6619a5ae0b9e03e5aacedc5d57c158a41f5b386b6c4d71618768`)
- **Completed:** `HR-96-FAST-CACHE-CLEANUP`, `HR-96-NONBLOCKING-DATALOADER-TEARDOWN`, `HR-96-SNAPSHOT-BEFORE-CLEANUP`
- **Next resume target:** Line-by-line walkthrough of `thermoai/inference.py` and `thermoai/missed_geojson_import.py`, plus WS14 GPU training & `pytest -q` verification.

## Cycle 114 Handover (`v2.9.67.95` / `cp0061`) — 2026-12-22
- **Archive:** `HelioRise_v2.9.67.95_cp0061.zip` (parent `HelioRise_v2.9.67.94_cp0060.zip`, SHA-256 `7d46a0da553c8b7e2fc4dea1bf5001579ee388ea6bf7b2fe3cb153585ecb0d1c`)
- **Completed:** `HR-95-P1-REGISTRATION-GATES`, `HR-95-P2-GEO-EXPORT-AND-REVIEW-GUARDS`, `HR-95-HOST-ADMIN-RBAC-AND-TUNNEL-BOUNDARY`
- **Next resume target:** Line-by-line walkthrough of `thermoai/inference.py`, `thermoai/missed_geojson_import.py`, and `thermoai/folder_supervision.py`.

## Cycle 113 Handover (`v2.9.67.94` / `cp0060`) — 2026-12-22
- **Archive:** `HelioRise_v2.9.67.94_cp0060.zip` (parent `HelioRise_v2.9.67.93_cp0059.zip`, SHA-256 `b8a10d1bedf29d47b16653a622d0cae61a176a598be9a1d1003def3ef96ba30f`)
- **Completed:** `HR-94-TORCH-CLI-CONTRACT`, `HR-94-VLM-TORCH-RC`, `HR-94-RAG-HARDENING`, `HR-94-LOCAL-TUNNEL-SECURITY`, `HR-94-AUTH-IMG-RELOAD`, `HR-94-SILENT-EXCEPT-ZERO`, `HR-94-RELEASE-RECORDS-SYNC`
- **Next resume target:** `thermoai/plugins/raw_frame_registration.py` (`HR-P1`) and `thermoai/inference.py` / `thermoai/export.py` (`HR-P2`).

# HelioRise 2.9.67.22 · Cycle 41

Audit in progress on codex/solar-pv-2.9.67.22. Local 2.9.67.21 superseded GitHub 8198e6a. Sync commit 1ba6c92 preserved the repository README structure and GitHub-only checks. Corrections 1496543 and 8e91d57. [CI](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/runs/50568946645) and [security](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/runs/50568946692) passed.

Windows Python 3.10 CPU suite passed 728 with 24 skipped, zero failed, 406 warnings. Rasterio emitted a Windows native diagnostic during initialization although raster checks and pytest finished successfully. Investigate that environment before deployment. Ruff and scoped mypy passed. Review displayed actual raster pixels in headless Chrome. High zoom and rapid site switching need separate verification.

Two real surveys produced 58 valid polygons, 63 tiles and 105 overlapping OBB labels. Training preparation split 50/13 with no shared file hashes. This does not measure spatial independence or accuracy. Known crops from three mosaics registered with SIFT within 0.012 px forward and rounded to zero reverse error. Eight of 12 original drone frames registered and returned within 0.776 px. Four were rejected. Absolute alignment needs independent checks. The mixed-folder regression passed for Make Data and batch. See the [field supplement](HelioRise_changes_2.9.67.22.md#field-verification-supplement--20-december-2026).

Local median timings on equal outputs were 884.4 to 2.526 ms for a 1024-square collar mask (five runs), 300.28 to 2.46 ms for 600 exact pairs (three runs, sequential lookup comparison). No GPU benchmark.

Next inspect thermoai/plugins/raw_frame_registration.py and the Review tile lifecycle in thermoai/web/index.html. Verify camera-frame registration, manual edits, zoom and reload on matching surveys. CUDA training, real inference, external delivery and two clean whole-application passes remain pending. Automated checks do not establish line-by-line coverage.

## Latest Checkpoint — 2026-12-19 (SolarPV v2.9.59)
- **Application version:** `2.9.59` (`BUILD_INFO_v2.9.59.json`).
- **Current audit cycle:** Cycle 26 (Helium Enterprise Engineering UI/UX implementation with 100% component preservation + Cycle 25–26 security, training data-integrity, hosted thumbnail auth, and cache retention fixes completed, followed by two consecutive clean whole-codebase static/symtable/security/integration audit passes across all 264 Python files, JSON schemas, PowerShell/Batch scripts, Docker configs, and UI HTML/JS).
- **Completed in v2.9.59:**
  1. **Helium Enterprise Engineering UI/UX (`thermoai/web/index.html`)**: Neutral Slate/Graphite dark & architectural light palette, `Run History` & `Exports` progressive-disclosure toolbar popovers in Detect & Review, drag-resizable docks & VLM sidebar (`initResizableWorkspaceDocks()`), instant Global Settings search & category jump bar (`filterGlobalSettings()`), table density toggle (`toggleTableDensity()`), `#i-send` SVG icon fix, hosted bearer-authenticated feedback thumbnails (`loadProtectedImage()`), and 6-subtab Train `Alt+.`/`Alt+,` cycling — preserving every existing tab, subtab, control, ID, and workflow.
  2. **`man-det-*` (`1.0×` TP) Save-All Pool Isolation & Human-Rejected `2.0×` Hard-Negative Sync (`thermoai/annotation.py`, `thermoai/routes/detection_actions.py`, `thermoai/negative_samples.py`)**: Kept `man-det-*` strictly in `reviewed_confirmed_positives` (`1.0×`) during `Save all`, purged on Delete/Reject/Exclude/Clear-All, and harvested `2.0×` hard negatives when human-rejected/excluded.
  3. **Feedback Manager Path-Jail Security & Cache Retention (`thermoai/feedback_manager.py`, `thermoai/routes/feedback.py`, `thermoai/retention.py`, `thermoai/folder_map.py`, `.env.example`)**: Blocked `project_id`/`item_id` traversal and symlinks across list/preview/delete/clear, swept aged `replay_*`/`mix_*` dataset cache folders, and added `reviewed_confirmed_positives`, `hard_negatives_2x`, and `vlm_lora_models` to Settings Folder Map.
- **Verification summary:** Source-code verified & automated-test verified across 264 Python files (0 `symtable` undefined symbols; 462 runnable tests passed, 0 failed; 100% of `<use href="#i-...">` SVG icons verified against `<symbol>` defs; two consecutive clean audit passes completed; clean-extract `deployment_preflight` passed). Target-host runtime verification (`C15`) remains pending on Windows/CUDA workstation for the 141 environment-dependent tests (`FastAPI/Starlette` live `TestClient`, `Rasterio/GDAL` BigTIFF/COG, `PyYAML/Ultralytics`, `uvicorn`, `onnxruntime`, and GPU/Ollama runtime).
- **Next exact audit resumption point:** Execute C15 Windows/CUDA workstation runtime verification (`Launch_Solar_PV_Thermography_Detection_App.bat`, `pytest`, and live GPU inference/training acceptance).

## Latest Checkpoint — 2026-12-19 (SolarPV v2.9.58.1)
- **Application version:** `2.9.58.1` (`BUILD_INFO_v2.9.58.1.json`).
- **Current audit cycle:** Cycle 24 (Windows host startup traceback resolved + whole-codebase `symtable` lexical-scope verification + live `create_app()` desktop & hosted execution guard).
- **Completed in v2.9.58.1:**
  1. **`create_app()` Startup Hotfix (`thermoai/api.py`)**: Replaced `settings_store=settings_store` and `hosted_mode=bool(hosted_mode)` with `settings_store=settings` and `hosted_mode=(deploy_mode == 'hosted')`.
  2. **Whole-Codebase Lexical-Scope Fixes (`thermoai/inference.py`, `thermoai/routes/detection_actions.py`, `thermoai/routes/system_integrations.py`)**: Resolved undefined `mode`/`unmapped`/`item` references in `run_orthomosaic_with_raw_fallback`, added `import json` in `detection_actions.py`, and added `is_link_or_reparse_point` + `subprocess` imports in `system_integrations.py`.
  3. **Permanent `symtable` + Live `create_app()` Regression Test (`tests/test_v2_9_58_1_startup_and_symtable_scope_guard.py`)**: Verified 0 undefined free/global symbols across all 263 Python files and executed `create_app()` end-to-end in both desktop and hosted modes.
- **Verification summary:** 263 Python files passed AST + `symtable` lexical-scope verification (0 undefined symbols); 458 runnable tests passed (0 failed); clean-extract `deployment_preflight` passed.
- **Next exact audit resumption point:** Launch `SolarPV_v2_9_58_1.zip` on Windows workstation (`Launch_Solar_PV_Thermography_Detection_App.bat`) to continue C15 runtime verification.

## Latest Checkpoint — 2026-12-19 (SolarPV v2.9.58)
- **Application version:** `2.9.58` (`BUILD_INFO_v2.9.58.json`).
- **Current audit cycle:** Cycle 23 (Final A–Z end-to-end audit from Windows/Docker Launchers through Hosting, Option 1/2/3 RGB/Palette/Grayscale Inference, Auto-Batch GeoJSON-Only Review, Human-Only 2.0× Hard-Negative Harvesting, In-UI Reviewed Feedback Manager, VLM vs. Co-Pilot Isolation, OpenAPI Catalog, and Live Save-All GeoJSON Export/Email).
- **Completed in v2.9.58:**
  1. **Auto-Batch GeoJSON-Only Review & Human-Only `2.0×` Hard-Negative Harvesting (`thermoai/missed_geojson_import.py`, `thermoai/negative_samples.py`, `thermoai/routes/detection_actions.py`, `thermoai/web/index.html`)**: Added `review_geojson_only` (default ON in Batch Folder) so only imported GeoJSON features enter Review with `Detected ✓` (`1.0×` TP) vs `Missed !` (`2.0×` Missed) telemetry and filters; disabled automatic unmatched-FP penalties and wired `sync_reviewer_hard_negative_crop()` / `remove_reviewer_hard_negative_crop()` strictly to human Reject/Exclude/Save-All/Undo actions.
  2. **In-UI Reviewed Feedback & Hard-Negative Manager (`thermoai/feedback_manager.py`, `thermoai/routes/feedback.py`, `thermoai/web/index.html`)**: Added `/api/v1/train/feedback` (list, crop preview, single-item delete, pool/all clear) and the `Reviewed Feedback & Clear` subtab in Train.
  3. **Strict VLM/Co-Pilot Zero-Fallback Isolation, Option 1/2/3 Grayscale Toggle, Live Post-Review GeoJSON Export/Email & OpenAPI Catalog (`thermoai/ai_provider.py`, `thermoai/api.py`, `thermoai/email_delivery.py`, `thermoai/inference.py`, `thermoai/routes/system_integrations.py`, `thermoai/web/index.html`)**: Blocked `target='vlm'` from ever falling back to `AI_COPILOT`, added `POST /api/v1/vlm/test`, added `force_grayscale` across Option 1/2/3, forced `email_delivery` to read live SQLite `Save all` detections even on uncompacted runs, and auto-saved pending edits before GeoJSON/KML download & email.
- **Verification summary:** Source-code verified & automated-test verified across 262 Python files (456 runnable tests passed, 0 failed; clean-extract `deployment_preflight` passed). Target-host runtime verification (`C15`) remains pending on Windows/CUDA workstation for the 141 environment-dependent tests.
- **Next exact audit resumption point:** Execute C15 Windows/CUDA runtime acceptance on workstation.

## Latest Checkpoint — 2026-12-19 (SolarPV v2.9.57.5)
- **Application version:** `2.9.57.5` (`BUILD_INFO_v2.9.57.5.json`).
- **Current audit cycle:** Cycle 22 (inspected real `MAVIC2-ENTERPRISE-ADVANCED` R-JPEGs from `Test.zip`, upgraded Pass-2 hotspot proposals to site-adaptive 16-bit calibrated Celsius + MAD gating, added DJI microbolometer EXIF GSD fallback, implemented complete in-app VLM Fine-Tuning & Ollama Domain-Model Studio UI, fixed `--template qwen2_vl` + `qwen-vl-utils`, and verified across all 259 Python files).
- **Completed in v2.9.57.5:**
  1. **Site-Adaptive Calibrated-Celsius Hotspot Proposals & DJI Thermal GSD Estimation (`thermoai/hybrid_pipeline.py`, `thermoai/inference.py`)**: Enabled `detect_thermal_hotspot_proposals()` to use calibrated `°C` (`extract_celsius_map()`) with per-frame `GaussianBlur` + MAD local `ΔT` gating (recovering real `+10°C..+24.6°C` hotspots that 8-bit AGC visual tone-mapping hid on `Test.zip`) and added physical focal-length/sensor-width GSD estimation for `MAVIC2-ENTERPRISE-ADVANCED` / `M3T` / `M30T` / `H20T` R-JPEGs.
  2. **Complete In-App VLM Fine-Tuning & Ollama Domain-Model Studio (`thermoai/vlm_trainer.py`, `thermoai/routes/vlm_training.py`, `thermoai/schemas.py`, `thermoai/api.py`, `thermoai/web/index.html`)**: Added `#vlmTrainSubTab` / `#vlmTrainView` in the Train workspace with all 25+ LoRA/QLoRA/vision-freeze/optimizer/pixel-cap/Ollama controls, operator-guarded `/api/v1/train/vlm/{status,prepare,start,build-ollama,cancel}` routes, active-GPU collision guard, and live console log streaming.
  3. **LLaMA-Factory `--template qwen2_vl` Fix & Multi-Site Task 3 Blueprint (`thermoai/hybrid_pipeline.py`, `docs/TASK3_RAW_PANEL_GRID_PLAN.md`)**: Normalized Qwen2.5-VL template aliases to `qwen2_vl` with `qwen-vl-utils` preflight checks and documented the site-adaptive, confidence-gated Task 3 raw-panel-grid plan.
- **Deferred / On-Hold Items (By User Direction):**
  - Task 3 site-adaptive raw-frame panel-grid detector (`thermoai/panel_grid.py`) — blueprint in `docs/TASK3_RAW_PANEL_GRID_PLAN.md`, on hold until requested.
  - Phase 2 Co-Registered RGB + VLM visual reclassification (`docs/RGB_VLM_VISUAL_RECLASSIFICATION_PLAN.md`) — architecture outline saved for post-RGB phase.
- **Verification summary:** Source-code verified & automated-test verified across 259 Python files (453 runnable tests passed, 0 failed; real `Test.zip` R-JPEG radiometry + GSD + hotspot proposal verification passed; clean-extract `deployment_preflight` passed). Target-host runtime verification (`C15`) remains pending on Windows/CUDA workstation for the 141 environment-dependent tests.
- **Next exact audit resumption point:** Execute C15 Windows/CUDA runtime acceptance, or implement `thermoai/panel_grid.py` (`v2.9.57.6`) per `docs/TASK3_RAW_PANEL_GRID_PLAN.md` when approved.

## Latest Checkpoint — 2026-12-19 (SolarPV v2.9.57.4)
- **Application version:** `2.9.57.4` (`BUILD_INFO_v2.9.57.4.json`).
- **Current audit cycle:** Cycle 21 (Cycle 20 findings across direct REST/Co-Pilot positive-feedback purge, PID undo/batch display aliasing, Co-Pilot/MCP reviewed-feedback & Hybrid Pass-2 forwarding, and Train scan readiness badges implemented and followed by two consecutive clean whole-codebase static/security/integration audit sweeps across all 256 Python files, JSON schemas, PowerShell/Batch installers, Docker configs, and UI HTML/JS with zero additional actionable source defects found).
- **Completed in v2.9.57.4:**
  1. **Direct REST & Co-Pilot Positive-Sample Purge + PID Alias Parity (`thermoai/routes/detection_actions.py`, `thermoai/api.py`)**: Purged `tp-geo-*` samples from `reviewed_confirmed_positives` on `/api/v1/detections/{id}/{review,exclude}` and Co-Pilot `{remove_detection,review_detection,batch_review_detections}`, and formatted `undo` + `batch_reclassify_detections` display names via `inference_display_name()` (`Suspected Crack Module`).
  2. **Co-Pilot & MCP Reviewed-Feedback / Technology-Filter / Hybrid Pass-2 Parity (`thermoai/ai_copilot.py`, `thermoai/api.py`, `thermoai/mcp_server.py`, `thermoai/web/index.html`)**: Forwarded and UI-context-inherited `include_reviewed_missed_issues`, `technology_filter`, and `hybrid_missed_defect_pipeline` across Co-Pilot and MCP training/inference tools.
  3. **Train `#datasetScan` Feedback Readiness Badges (`thermoai/web/index.html`)**: Added `TP Feedback (1.0×)`, `Missed Feedback (2.0×)`, and `Hard Negatives (2.0× BCE)` chips and counts to `Scan & prepare`.
- **Deferred / On-Hold Items (By User Direction):**
  - Raw-frame individual PV panel-grid detector (`panel_grid.py`) — on hold.
  - Phase 2 Co-Registered RGB + VLM visual reclassification (`docs/RGB_VLM_VISUAL_RECLASSIFICATION_PLAN.md`) — architecture outline saved for post-RGB phase.
- **Verification summary:** Source-code verified & automated-test verified across 256 Python files (449 runnable tests passed, 0 failed; two consecutive whole-codebase clean audit passes completed; clean-extract `deployment_preflight` tree/version/SQLite/taxonomy smoke check passed). Target-host runtime verification (`C15`) remains pending on Windows/CUDA workstation for the 141 environment-dependent tests (`FastAPI/Starlette` live `TestClient`, `Rasterio/GDAL` BigTIFF/COG, `PyYAML/Ultralytics`, `uvicorn`, `onnxruntime`, and GPU/Ollama runtime).
- **Next exact audit resumption point:** Execute C15 Windows/CUDA target-host runtime acceptance (`Launch_Solar_PV_Thermography_Detection_App.bat`, Batch Folder feedback harvest, YOLO26-OBB training, and Qwen2.5-VL LoRA/Ollama triage), or resume optional raw-frame panel-grid work if requested.

## Latest Checkpoint — 2026-12-19 (SolarPV v2.9.57.3)
- **Application version:** `2.9.57.3` (`BUILD_INFO_v2.9.57.3.json`).
- **Current audit cycle:** Cycle 19 (Cycle 19 training-worker, positive-feedback data-integrity, supervision-manifest, and backup/restore audit fixes implemented and followed by two consecutive clean whole-codebase static/security/integration verification sweeps across all 255 Python files, JSON schemas, PowerShell/Batch installers, Docker configs, and UI HTML/JS).
- **Completed in v2.9.57.3:**
  1. **Training Worker Confirmed-Positive Inclusion & Manifest Validation (`thermoai/training_job_runner.py`, `thermoai/training.py`, `thermoai/supervision.py`)**: Fixed `TrainingJobRunner` to load `reviewed_confirmed_positives/<project_id>` (`1.0×`) alongside `reviewed_missed_issues/<project_id>` (`2.0×`), added `confirmed_positive_feedback_images` to `prepare_virtual_dataset()`, and validated `group_negative_weights` in `validate_manifest_payload()`.
  2. **Confirmed-Positive Sample Purge on Reject / Exclude / Delete / Clear (`thermoai/annotation.py`, `thermoai/routes/detection_actions.py`, `thermoai/routes/qgis_plugin.py`, `thermoai/missed_geojson_import.py`, `thermoai/vlm_service.py`)**: Updated `delete_reviewed_missed_issue()` to support `tp-*` IDs and added `remove_confirmed_positive_feedback_for_detection()` so rejecting, excluding, deleting, or clearing a previously auto-confirmed detection removes its `tp-geo-*` sample from `reviewed_confirmed_positives`.
  3. **Per-Project VLM RAG Custom Rules Backup & Restore (`thermoai/backup.py`)**: Included `vlm_rag/*_rules.json` (when present) in checksummed application backup ZIPs and restored them atomically with rollback copies.
- **Deferred / On-Hold Items (By User Direction):**
  - Raw-frame individual PV panel-grid detector (`panel_grid.py`) — on hold.
  - Phase 2 Co-Registered RGB + VLM visual reclassification (`docs/RGB_VLM_VISUAL_RECLASSIFICATION_PLAN.md`) — architecture outline saved for post-RGB phase.
- **Verification summary:** Source-code verified & automated-test verified across 255 Python files (447 runnable tests passed, 0 failed; clean-extract `deployment_preflight` tree/version/SQLite/taxonomy smoke check passed). Target-host runtime verification (`C15`) remains pending on Windows/CUDA workstation for the 141 environment-dependent tests (`FastAPI/Starlette` live `TestClient`, `Rasterio/GDAL` BigTIFF/COG, `PyYAML/Ultralytics`, `uvicorn`, `onnxruntime`, and GPU/Ollama runtime).
- **Next exact audit resumption point:** Execute Cycle 20 audit sweep across MCP/Co-Pilot tool parity (`mcp_server.py`, `ai_copilot.py`) and email/export edge cases (`2.9.57.4`), or execute C15 Windows/GPU runtime acceptance.

## Latest Checkpoint — 2026-12-19 (SolarPV v2.9.57.2)
- **Application version:** `2.9.57.2` (`BUILD_INFO_v2.9.57.2.json`).
- **Current audit cycle:** Cycle 18 (Cycle 18 connected-component audit fixes verified followed by two consecutive clean whole-codebase static/security/integration sweeps across all 254 Python files, JSON schemas, PowerShell/Batch installers, Docker configs, and UI HTML/JS).
- **Completed in v2.9.57.2:**
  1. **Georeferenced PNG/JPEG & Rasterio-Optional GeoTIFF Hard-Negative Mining (`thermoai/negative_samples.py`)**: Enabled `export_excluded_detection_crops()` on `georeferenced` PNG/JPEG orthomosaics and added `tifffile` crop fallback on `.tif/.tiff/.btf` so `penalize_unmatched_false_positives=True` writes physical `2.0×` hard-negative PNG crops across all supported asset formats.
  2. **Qwen2.5-VL LoRA `qwen2_5_vl` Template, PID SFT Alias & `Modelfile.ollama` (`thermoai/hybrid_pipeline.py`)**: Updated `train_vlm_lora.py` to `--template qwen2_5_vl`, formatted SFT `display_name` via `inference_display_name()` (`Suspected Crack Module`), and added `Modelfile.ollama` (`FROM qwen2.5vl:7b`) with embedded IEC TS 62446-3 & Site RAG rules.
  3. **Programmatic Batch Hybrid Pass-2 Forwarding & Single-Site GeoJSON Harvest Handoff (`thermoai/batch_detect_compare.py`, `thermoai/web/index.html`)**: Forwarded `hybrid_missed_defect_pipeline`, `pass2_conf_floor`, and `pass2_min_delta_t_c` in `run_batch_folder_detect_and_compare()`, updated `#detectHybridPipeline` label, and added harvest metrics + 1-click `Send Harvested Feedback to Train →` to single-site GeoJSON Import.
- **Deferred / On-Hold Items (By User Direction):**
  - Raw-frame individual PV panel-grid detector (`panel_grid.py`) — on hold.
  - Phase 2 Co-Registered RGB + VLM visual reclassification (`docs/RGB_VLM_VISUAL_RECLASSIFICATION_PLAN.md`) — architecture outline saved for post-RGB phase.
- **Verification summary:** Source-code verified & automated-test verified across 254 Python files (444 runnable tests passed, 0 failed; clean-extract `deployment_preflight` tree/version/SQLite/taxonomy smoke check passed). Target-host runtime verification (`C15`) remains pending on Windows/CUDA workstation for the 141 environment-dependent tests (`FastAPI/Starlette` live `TestClient`, `Rasterio/GDAL` BigTIFF/COG, `PyYAML/Ultralytics`, `uvicorn`, `onnxruntime`, and GPU/Ollama runtime).
- **Next exact audit resumption point:** Execute C15 Windows/GPU runtime acceptance (`Launch_Solar_PV_Thermography_Detection_App.bat`, Batch Folder feedback harvest, YOLO26-OBB training, and Qwen2.5-VL LoRA/Ollama triage) or continue incremental `2.9.57.x` audit/refinement passes.

## Latest Checkpoint — 2026-12-19 (SolarPV v2.9.57.1)
- **Application version:** `2.9.57.1` (`BUILD_INFO_v2.9.57.1.json`).
- **Current audit cycle:** Cycle 17 (all queued weekend YOLO + VLM workflow items wired and verified across two consecutive clean whole-codebase static/security/integration sweeps; raw-frame individual panel-grid subdivision explicitly kept on hold per user direction).
- **Completed in v2.9.57.1:**
  1. **Live `inference.py` Pass-2 Thermal Hotspot Proposal Wiring (`thermoai/inference.py`)**: Connected `detect_thermal_hotspot_proposals()` across Option 1 orthomosaic tiles, Option 2 batched raw frames (validated through `run_pass2_and_triangulation()` calibrated `ΔT` + 4–6 view consensus + 1-frame sun-glare suppression), and Option 3 standalone raw frames when `hybrid_missed_defect_pipeline=True`.
  2. **VLM Queue Triage Parameter Fix & 3-Panel `[ORTHO | RAW #1 | RAW #2]` Strip Parity (`thermoai/vlm_service.py`, `thermoai/vlm_review.py`, `thermoai/hybrid_pipeline.py`)**: Fixed `provider`/`pattern_memory` kwargs in `handle_standalone_vlm_chat(mode='triage_queue')` and applied `build_multiview_vlm_composite_jpeg()` in both `analyze_detection_patterns()` and `export_vlm_sft_and_rag_package()`.
  3. **Weekend Harvest-to-Train Handoff & Queue `Open on Canvas` (`thermoai/web/index.html`)**: Displayed `TP (1.0×)`, `Missed (2.0×)`, `FP Hard Neg (2.0× BCE)`, and `In-String Ignored` metrics across Batch Folder, added 1-click `sendHarvestedFeedbackToTrain()`, and added `Open on Canvas` buttons in `#gpuQueueJobs`.
- **Deferred / On-Hold Items (By User Direction):**
  - Raw-frame individual PV panel-grid detector (`panel_grid.py`) — on hold.
  - Phase 2 Co-Registered RGB + VLM visual reclassification (`docs/RGB_VLM_VISUAL_RECLASSIFICATION_PLAN.md`) — architecture outline saved for post-RGB phase.
- **Verification summary:** Source-code verified & automated-test verified across 253 Python files (441 runnable tests passed, 0 failed; clean-extract `deployment_preflight` tree/version/SQLite/taxonomy smoke check passed). Target-host runtime verification (`C15`) remains pending on Windows/CUDA workstation for the 141 environment-dependent tests (`FastAPI/Starlette` live `TestClient`, `Rasterio/GDAL` BigTIFF/COG, `PyYAML/Ultralytics`, `uvicorn`, `onnxruntime`, and GPU/Ollama runtime).
- **Next exact audit resumption point:** Execute C15 Windows/GPU runtime acceptance (`Launch_Solar_PV_Thermography_Detection_App.bat`, Batch Folder feedback harvest, YOLO26-OBB training, and Qwen2.5-VL LoRA fine-tuning/triage) or resume optional raw-panel grid work if requested.

## Latest Checkpoint — 2026-12-19 (SolarPV v2.9.57)
- **Application version:** `2.9.57` (`BUILD_INFO_v2.9.57.json`).
- **Current audit cycle:** Cycle 16 (two consecutive clean whole-codebase static/security/integration verification sweeps completed across all 252 Python files, JSON schemas, PowerShell/Batch installers, Docker configs, and UI HTML/JS).
- **Completed in v2.9.57:**
  1. **Hierarchical `Module Hot`-in-`String Hot` Suppression (`thermoai/obb.py`, `thermoai/geo_nms.py`, `thermoai/missed_geojson_import.py`)**: Suppressed redundant sub-string thermal boxes (`Module Hot`, `Hotspot`, `Bypass Diode`, `Cell Failure`) `>=65%` contained inside `String Hot` (5), `String Short Circuit` (6), or `Combiner Box Offline` (33) across tile NMS, Geo-NMS, and GeoJSON diffing without penalizing them as false positives.
  2. **GeoJSON Auto-Grading: `1.0×` Confirmed Positives + `2.0×` Hard-Negative BCE Penalty (`thermoai/missed_geojson_import.py`, `thermoai/batch_detect_compare.py`, `thermoai/annotation.py`, `thermoai/negative_samples.py`, `thermoai/training.py`, `thermoai/folder_supervision.py`, `thermoai/web/index.html`)**: Confirmed matched YOLO detections (`1.0×` `confirmed_positives/` training feedback), kept missed GeoJSON defects at `2.0×` oversampling, harvested unmatched false positives into `negative_samples/hard_negatives/`, and multiplied negative-target BCE loss by `2.0×` for `hard_negative_2x` samples in `FolderMaskedOBBLoss`.
  3. **4–6 Frame Thermal/Glare Consensus, 3-Panel VLM Composite Strip, Live `ΔT` Filter & Phase 2 RGB+VLM Plan (`thermoai/hybrid_pipeline.py`, `thermoai/vlm_service.py`, `thermoai/routes/projects.py`, `thermoai/web/index.html`, `docs/RGB_VLM_VISUAL_RECLASSIFICATION_PLAN.md`)**: Added `detect_thermal_hotspot_proposals()`, 4+ view single-frame sun-glare suppression, `[ORTHO | RAW #1 | RAW #2]` multi-view VLM strips, live `Min ΔT°` filter/sort, 1-click Projects `Open on Canvas`, and the Phase 2 RGB+VLM visual reclassification outline.
- **Verification summary:** Source-code verified & automated-test verified across 252 Python files (438 runnable tests passed, 0 failed; clean-extract `deployment_preflight` tree/version/SQLite/taxonomy smoke check passed). Production-environment runtime verification remains pending on target Windows/GPU host for the 141 environment-dependent tests (C15: FastAPI/Starlette live ASGI `TestClient`, Rasterio/GDAL multi-GB BigTIFF/COG, PyYAML/Ultralytics CUDA/DirectML hardware, `uvicorn`, `onnxruntime`, and Windows CMD/PowerShell installer execution).
- **Next exact audit resumption point:** Execute C15 target-host runtime acceptance (`python deployment_preflight.py`, weekend Batch Folder harvesting + YOLO26-OBB & Qwen2.5-VL LoRA training, and live GPU inference) on Windows/CUDA workstation.

## Latest Checkpoint — 2026-12-19 (SolarPV v2.9.56)
- **Application version:** `2.9.56` (`BUILD_INFO_v2.9.56.json`).
- **Current audit cycle:** Cycle 15 (Cycle 14 findings across KML geospatial export, hosted standalone VLM attachments, `SOLARPV_DATA_ROOT` upload retention, reviewer RBAC, and UI state persistence implemented and followed by two consecutive clean whole-codebase static/security/integration audit sweeps across all 251 Python files, JSON schemas, PowerShell/Batch scripts, Docker configs, and UI HTML/JS).
- **Completed in v2.9.56:**
  1. **OGC KML 2.2 Geospatial Export (`thermoai/export.py`, `thermoai/routes/detection_exports.py`, `thermoai/routes/qgis_plugin.py`, `thermoai/web/index.html`)**: Added `build_inference_kml()`, `ExportService.export_kml()`, `POST /api/v1/detect/{job_id}/export-kml`, `GET /api/v1/plugin/jobs/{job_id}/kml`, and the Detect & Review `KML` toolbar export button, sharing `_prepare_reviewed_georeferenced_export()` with `export-geojson`.
  2. **Standalone VLM Attachments & Co-Pilot-Disabled Hosted Cleanliness (`thermoai/routes/copilot_support.py`, `thermoai/api.py`, `thermoai/ui.py`, `thermoai/web/index.html`)**: Added `POST /api/v1/vlm/attachments` and `DELETE /api/v1/vlm/attachments/{attachment_id}` (included in `raw_body_route`), aligned initial `sidebarMode = 'vlm'`, cleared `aiAttachments` after `sendSideAIChat()`, hid `#sideTabCopilot` when `ai_copilot_enabled=False`, and bounded `Alt/Ctrl+1..8` to `TABS.length`.
  3. **Hosted Upload Retention, Reviewer RBAC & Path Input Persistence (`thermoai/retention.py`, `thermoai/auth.py`, `thermoai/web/index.html`)**: Swept `SOLARPV_DATA_ROOT/uploads/{complete,plugin}` in `cleanup_managed_artifacts()`, granted `reviewer` RBAC to `/check-issue-in-raw-images` and `/export-kml`, and persisted all 23 workspace path inputs across restarts.
- **Verification summary:** Source-code verified & automated-test verified across 251 Python files (435 runnable tests passed, 0 failed; clean-extract `deployment_preflight` tree/version/SQLite/taxonomy smoke check passed). Production-environment runtime verification remains pending on target Windows/GPU host for the 141 environment-dependent tests (C15: FastAPI/Starlette live ASGI `TestClient`, Rasterio/GDAL multi-GB BigTIFF/COG, PyYAML/Ultralytics CUDA/DirectML hardware, `uvicorn`, `onnxruntime`, and Windows CMD/PowerShell installer execution).
- **Next exact audit resumption point:** Execute C15 target-host runtime acceptance (`python deployment_preflight.py`, live GPU inference, and multi-GB BigTIFF acceptance) on Windows/CUDA workstation or staging host.

## Latest Checkpoint — 2026-12-18 (SolarPV v2.9.55)
- **Application version:** `2.9.55` (`BUILD_INFO_v2.9.55.json`).
- **Current audit cycle:** Cycle 13 (two consecutive clean whole-codebase static/security/integration verification sweeps completed across all 250 Python files, JSON schemas, PowerShell/Batch installers, Docker configs, and UI HTML/JS).
- **Completed in v2.9.55:**
  1. **Universal Image & Folder Upload Support (`thermoai/vlm_service.py`, `thermoai/schemas.py`, `thermoai/routes/chunked_uploads.py`, `thermoai/web/index.html`)**: Added browser image upload, drag-and-drop, and `Ctrl+V` clipboard paste across VLM Review (`image_data_urls` / `attachment_ids` normalized to `<=1024 px` JPEG), Sidebar AI Co-Pilot, Annotate, Make Dataset, Train, Negative Samples, Detect Batch Folder, and Label Inspector; allowed `.yaml/.yml/.pgw/.prj/.tfw/.jgw/.wld` in `chunked_uploads.py`.
  2. **Workspace & Subtab Keyboard Shortcut Suite (`thermoai/web/index.html`)**: Added `Ctrl+Tab` / `Ctrl+Shift+Tab` (plus `Alt+[/]`, `Ctrl+PgUp/PgDn`, `Alt+1..8`, `Ctrl+1..8`), `Alt+,/.` subtab cycling, `Alt+/` Detect right-dock toggle, `Alt+V`/`Alt+M` sidebar shortcuts, `Ctrl+U` active-tab upload, `Ctrl+O` open, `Ctrl+Enter` primary run, deduplicated Detect keydown branches, fixed Inspector `R -> V` tool switching, and updated `#help`.
  3. **Cycle 12–13 Audit Fixes (`thermoai/routes/detection_exports.py`, `thermoai/export.py`, `thermoai/routes/qgis_plugin.py`, `thermoai/labelinspector.py`, `thermoai/diagnostics.py`)**: Preserved `missed_diagnosis` and `raw_image_check` across GeoJSON/CSV/JSON exports, enforced Draft 2020-12 `measurement_state` enum (`mechanical_zero`), fixed QGIS plugin compacted `detection_count` + `detail_only` skip + PID `Suspected Crack Module` undo alias, added PyYAML-optional `data.yaml` reader in Label Inspector, and included redacted missed/worker log tails in support bundles.
- **Verification summary:** Source-code verified & automated-test verified across 250 Python files (431 runnable tests passed, 0 failed; clean-extract `deployment_preflight` tree/version/SQLite/taxonomy smoke check passed). Production-environment runtime verification remains pending on target Windows/GPU host for the 142 environment-dependent tests (C15: FastAPI/Starlette live ASGI `TestClient`, Rasterio/GDAL multi-GB BigTIFF/COG, PyYAML/Ultralytics CUDA/DirectML hardware, `uvicorn`, `onnxruntime`, and Windows CMD/PowerShell installer execution).
- **Next exact audit resumption point:** Execute C15 target-host runtime acceptance (`python deployment_preflight.py`, live GPU inference, and multi-GB BigTIFF acceptance) on Windows/CUDA workstation or staging host.

## Latest Checkpoint — 2026-12-18 (SolarPV v2.9.54)
- **Application version:** `2.9.54` (`BUILD_INFO_v2.9.54.json`).
- **Current audit cycle:** Cycle 11 (two consecutive clean whole-codebase static/security/integration verification sweeps completed after Cycle 10 fixes across all 249 Python files, JSON schemas, PowerShell/Batch installers, Docker configs, and 10,600+ lines of UI HTML/JS).
- **Completed in v2.9.54:**
  1. **Thin-Film Positional Cell-Hot Consolidation & Suspected Crack (PID) Guard (`thermoai/module_types.py`, `thermoai/dataset_builder.py`, `thermoai/missed_geojson_import.py`, `thermoai/vlm_service.py`, `thermoai/defect_reference.py`, `thermoai/web/index.html`)**: Added `full_interior_cell_hot` (36), `partial_interior_cell_hot` (37), `full_edge_cell_hot` (38), and `partial_edge_cell_hot` (39) to `THIN_FILM_CONSOLIDATED_SOURCE_CLASSES` -> `cell_failure` (21), and explicitly excluded `potential_induced_degradation` (`Suspected Crack Module`, index 7) from consolidation in both Thin-Film and Poly.
  2. **Cycle 10–11 Audit Hardening (`thermoai/backup.py`, `thermoai/routes/detection_exports.py`, `thermoai/routes/system_integrations.py`, `Ensure_Application_Directories.ps1`)**: Purged unconsumed `vlm_pending_actions` tokens on backup restore, added `known_absent_classes` + `remapped_absent_classes` to `export-yolo-dataset` `data.yaml`, separated `VLM Auditor, SFT & RAG` vs `AI Co-Pilot` in the API catalog, and added `vlm_sft_packages` / `vlm_rag` to Windows directory provisioning.
- **Verification summary:**Source-code verified & automated-test verified across 249 Python files (428 runnable tests passed, 0 failed, `deployment_preflight` clean). Runtime/production-environment verification pending on target Windows/GPU host for the 142 environment-dependent tests (C15: FastAPI/Starlette live ASGI `TestClient`, Rasterio/GDAL multi-GB BigTIFF/COG, PyYAML/Ultralytics CUDA/DirectML hardware, and Windows CMD/PowerShell installer execution).
- **Next exact audit resumption point:** Execute C15 workstation/staging runtime acceptance (`python deployment_preflight.py`, live GPU inference, and multi-GB BigTIFF acceptance) on target Windows/CUDA host.

## Latest Checkpoint — 2026-12-18 (SolarPV v2.9.53)
- **Application version:** `2.9.53` (`BUILD_INFO_v2.9.53.json`).
- **Completed in v2.9.53:**
  1. **Multi-Module Physical Size Filter Exemptions (`thermoai/inference.py`)**: Moved `string_failure` (5), `string_reverse_polarity` (6), `tracker_malfunction` (10), and `table_disorientation` (20) into `_NON_MODULE_SIZED_CLASS_INDICES` alongside `combiner_boxes` (14) and `combiner_box_offline` (33), while keeping `module_reverse_polarity` (4) checked as a single-module defect.
  2. **Persistent `VLM SFT + RAG` Package Directory (`thermoai/hybrid_pipeline.py`, `thermoai/routes/detection_exports.py`, `thermoai/folder_map.py`, `thermoai/vlm_review.py`)**: Saved VLM SFT + RAG ZIP exports permanently under `<SOLARPV_HOME>/vlm_sft_packages/<project_id>/`, added `GET /api/v1/vlm/sft-packages`, added `tifffile` crop fallback when `rasterio` is absent, and exposed `vlm_sft_packages` in Settings → Application Data & Storage Folder Map.
  3. **Standalone Vision-First VLM Service & Local Ollama `qwen2.5vl:7b` Fix (`thermoai/vlm_service.py`, `thermoai/ai_provider.py`, `thermoai/api.py`, `thermoai/web/index.html`)**: Decoupled VLM Review from AI Co-Pilot (`/api/v1/vlm/chat`, `/api/v1/vlm/conversation/{id}`, `/api/v1/vlm/actions/{execute,decline}`, `configured_vlm_only_providers`), attached 20%-padded JPEG crops directly with `tools=None`, added automatic toolless retry + native Ollama `/api/chat` (`images: [base64]`) fallback + real HTTP 400 error details, fixed `#vlmFocusedCard` layout truncation and `/clear`, and wired operator teaching (`this is a tracker malfunction, save it to your memory`) to 1-click reclassify + visual pattern & RAG memory saving.
- **Environment-dependent verification pending (C15):** Live FastAPI/Starlette ASGI HTTP `TestClient` suite, Rasterio/GDAL multi-GB BigTIFF & COG runtime tests, Windows CMD/PowerShell installer execution, Docker Compose container health checks, and CUDA/DirectML GPU hardware runtime acceptance.
- **Next exact audit resumption point:** Perform final consecutive clean-pass confirmation audit across `thermoai/` or execute C15 workstation/staging acceptance (`deployment_preflight.py --runtime`, live GPU inference, and multi-GB BigTIFF acceptance).

## Latest Checkpoint — 2026-12-18 (SolarPV v2.9.52)
- **Application version:** `2.9.52` (`BUILD_INFO_v2.9.52.json`).
- **Completed in v2.9.52 (resumed from v2.9.51 handover + Cycle 9 audit pass):**
  1. **Detect & Review `Batch Folder` Tab (`thermoai/batch_detect_compare.py`, `thermoai/routes/detection_actions.py`, `thermoai/web/index.html`)**: Added recursive orthomosaic + GeoJSON folder pairing (`POST /api/v1/detect/discover-batch-pairs`), automated batch detection + GeoJSON comparison (`runBatchFolderDetectAndCompare` / `run_batch_folder_detect_and_compare`), automatic missed-issue insertion into each run and `Reviewed Missed Issues` (with `[Why missed: ...]` root-cause diagnostics), and 1-click **Open on Map** per site.
  2. **Settings Extended Path Inputs & Complete Storage Folder Map (`thermoai/folder_map.py`, `thermoai/routes/system_integrations.py`, `thermoai/auth.py`, `thermoai/web/index.html`)**: Extended `.prm.prm-path` inputs to full card width so paths are never clipped to 220 px, and added the live 35-location **Application Data & Storage Folder Map** directly below **Folder Paths** in Settings (`GET /api/v1/system/folder-map` + desktop `POST /api/v1/system/open-folder`) showing complete untruncated paths, status/item counts, free disk space, filter search, and Copy/Open buttons.
  3. **Cycle 9 Audit & Hosted Path Guard Hardening (`thermoai/tiling.py`, `thermoai/api.py`, `thermoai/auth.py`)**: Closed the last hard `from affine import Affine` failure in `thermoai/tiling.py` (`tile_affine`), added `source_root` and `out_dir` to hosted path-jail middleware keys, and restricted `/api/v1/system/folder-map` and `/api/v1/system/open-folder` to `admin` RBAC in hosted mode.
- **Environment-dependent verification pending (C15):** Live FastAPI/Starlette ASGI HTTP `TestClient` suite, Rasterio/GDAL multi-GB BigTIFF & COG runtime tests, Windows CMD/PowerShell installer execution, Docker Compose container health checks, and CUDA/DirectML GPU hardware runtime acceptance.
- **Next exact audit resumption point:** Perform final consecutive clean-pass confirmation audit across `thermoai/` or execute C15 workstation/staging acceptance (`deployment_preflight.py --runtime`, live GPU inference, and multi-GB BigTIFF acceptance).

## Latest Checkpoint — 2026-12-18 (SolarPV v2.9.51)
- **Application version:** `2.9.51` (`BUILD_INFO_v2.9.51.json`).
- **Completed in v2.9.51:**
  1. **Detect & Review `P` / `H` Shortcuts (`thermoai/web/index.html`)**: Added 4-corner polygon drawing tool (`P` -> `poly4` with live rubber-band preview) and clean mutual-exclusion switching with Map Pan (`H` -> `toggleHand('D')`).
  2. **Check Orthomosaic Missed Issue in Raw Images (`thermoai/missed_diagnostics.py`, `thermoai/routes/detection_actions.py`, `thermoai/inference.py`, `thermoai/flir_radiometry.py`, `thermoai/web/index.html`)**: Added `check_issue_in_raw_images()` and `/api/v1/detect/{job_id}/check-issue-in-raw-images` (supporting cached Option-2 homographies and on-demand Option-1 raw-folder registration, radiometric ΔT + local SNR + low-conf detector probe, Pillow `int32` 16-bit TIFF normalization, and pinning matched frames into **Nearest 2 raw images**).
  3. **Automatic Why-Missed Attribution, Seam-Spanning Export Fix & Diagnostic Logs (`thermoai/missed_diagnostics.py`, `thermoai/annotation.py`, `thermoai/store.py`, `thermoai/missed_geojson_import.py`, `thermoai/routes/system_integrations.py`, `thermoai/export.py`)**: Fixed centered `TileWindow` export for manual boxes crossing 1024×1024 tile seams, automatically attached `missed_diagnosis` + `[Why missed: ...]` to every user-added and GeoJSON-imported missed defect, exposed `#detMissedDiagCard` and the **Missed-issue log** viewer in Detect & Review, and persisted logs under `<SOLARPV_HOME>/logs/missed_detections_diagnostics.{log,jsonl}`.
- **Environment-dependent verification pending (C15):** Live FastAPI/Starlette ASGI HTTP `TestClient` suite, Rasterio/GDAL multi-GB BigTIFF & COG runtime tests, Windows CMD/PowerShell installer execution, Docker Compose container health checks, and CUDA/DirectML GPU hardware runtime acceptance.
- **Next exact audit resumption point:** Execute C15 workstation/staging acceptance (`deployment_preflight.py --runtime`, live GPU inference, and multi-GB BigTIFF acceptance) or final consecutive clean-pass confirmation sweep.

## Latest Checkpoint — 2026-12-18 (SolarPV v2.9.50)
- **Application version:** `2.9.50` (`BUILD_INFO_v2.9.50.json`).
- **Completed in v2.9.50:**
  1. **Default-ON Poly → `hotspot` & Thin-Film → `cell_failure` Consolidation**: Enabled `map_selected_classes_to_hotspot=True` by default in Data Maker UI/API/builder (`Poly`: `vegetation`, `dirt`, `shadow`, `cracked_modules`, `suspected_soiling`, `single_cell_hotspot`, `multicell_hotspot`, `suspected_hotspot`, `shade_induced_module_short_circuit`, `junction_box_hot` -> `hotspot` [1], with all 5 cell classes [21, 36..39] excluded; `Thin-film`: `vegetation`, `dirt`, `shadow`, `cracked_modules`, `suspected_hotspot` -> `cell_failure` [21, name unchanged], `suspected_soiling` excluded as Poly-only, and positional cell-hot classes [36..39] kept separate); wired `remapped_absent_classes` into training supervision and `consolidate_detections_for_module_type()` into detection and GeoJSON import.
  2. **Multi-Module & Multi-Issue Vector Resolution**: Added pre-NMS umbrella suppression in `deduplicate_detections()`, Option-2 post-fusion deduplication, oriented inter-module dark-gap OBB splitting/trimming (`split_or_trim_multi_module_boxes`), and real module-footprint multi-module OBB splitting (`split_multi_module_footprint_detections`).
  3. **Connected-Component Audit**: Replaced remaining raw `from affine import Affine` imports in `dataset_builder.py` and `missed_geojson_import.py` with `coerce_affine()`, and added thin-film `cell_failure` advisory guidance.
- **Environment-dependent verification pending (C15):** Live FastAPI/Starlette ASGI HTTP `TestClient` suite, Rasterio/GDAL multi-GB BigTIFF & COG runtime tests, Windows CMD/PowerShell installer execution, Docker Compose container health checks, and CUDA/DirectML GPU hardware runtime acceptance.
- **Next exact audit resumption point:** Execute C15 workstation/staging acceptance (`deployment_preflight.py --runtime`, Make Dataset Poly/Thin-Film verification, and live GPU inference).

## Latest Checkpoint — 2026-12-18 (SolarPV v2.9.49)
- **Application version:** `2.9.49` (`BUILD_INFO_v2.9.49.json`).
- **Completed in v2.9.49 (Detect & Review field-screenshot bug resolution):**
  1. **Radiometry Fix (`thermoai/flir_radiometry.py`, `thermoai/radiometry.py`, `thermoai/web/index.html`)**: Added pure-Python XMP/EXIF Planck tag decoding and guarded untagged `0.04K`/`0.01K` TLinear heuristics against raw 14/16-bit Planck ADU sensor counts (`~6,200..6,600` or `~24,800..26,300` ADU) that previously produced `-10.4°C / -25.2°C`; flagged stale persisted negative ADU values in UI.
  2. **Option 2 Layer De-bloat (`thermoai/inference.py`)**: Marked 0-detection raw frames as `detail_only=True` in Option 2 so `359` empty raw images no longer bloat `result['assets']` into `370 result layer(s)`.
  3. **Detect & Review UI Layout (`thermoai/web/index.html`)**: Fixed `<main>`/`.ws` `min-height:0; overflow:hidden` viewport clipping, made `#detQuickReviewHud` single-row `nowrap` so `✕ Reject` and `Next →` never wrap/clip, collapsed `#defectGuidance` into `<details>` so **Nearest 2 raw images** is visible without scrolling past legal disclaimers, and added dark contrast backdrops behind canvas box labels.
- **Environment-dependent verification pending (C15):** Live FastAPI/Starlette ASGI HTTP `TestClient` suite, Rasterio/GDAL multi-GB BigTIFF & COG runtime tests, Windows CMD/PowerShell installer execution, Docker Compose container health checks, and CUDA/DirectML GPU hardware runtime acceptance.
- **Next exact audit resumption point:** Execute C15 live workstation/staging acceptance (`deployment_preflight.py --runtime` and Option 2 live re-run verification).

## Latest Checkpoint — 2026-12-18 (SolarPV v2.9.48)
- **Application version:** `2.9.48` (`BUILD_INFO_v2.9.48.json`).
- **Completed in v2.9.48 (Fast GUI Startup Overhaul + Cycle 8 Audit Closure):**
  1. **Launcher Fast-Upgrade & Single-Pass Preflight (`Launch_Solar_PV_Thermography_Detection_App.bat`, `thermoai/deployment.py`)**: Version updates on existing `runtime_dependencies_v8.txt` installations now jump directly to `:fast_launch_server` instead of re-running 3x `pip check`, cold CUDA/PyTorch imports, and multi-minute optional `pip install` retries.
  2. **Backend Startup & Retention Optimization (`run_api.py`, `thermoai/api.py`, `thermoai/routes/chunked_uploads.py`, `thermoai/retention.py`)**: Deferred retention/attachment/upload sweeps off the synchronous `create_app()` path into background daemon threads, avoided non-path `Path.resolve()` calls in `_collect_referenced_top_entries()`, bound `127.0.0.1:8765` before HTTP probing, and polled `/api/v1/healthz` at 40 ms.
  3. **Frontend Instant First Paint (`thermoai/web/index.html`)**: Rendered GUI immediately from `seedLocalUIStateSync()` without waiting on `/api/v1/ui-state`, reconciled server state asynchronously, and prioritized active-tab requests ahead of staggered background tabs.
  4. **Cycle 8 Schema, CI, Affine & Email Hardening**: Aligned `schemas/*.json` and `ExportService.export_geojson()` with `jsonschema` Draft 2020-12, added pure-Python `_SimpleAffine` + PNG sidecar GSD support, fixed `.github/workflows/security.yml` `@v4`/`@v5` tags & `Start_Hosted_Docker.bat` `DisableDelayedExpansion`, and hardened `email_outbox.sqlite3`.
- **Environment-dependent verification pending (C15):** Live FastAPI/Starlette ASGI HTTP `TestClient` suite, Rasterio/GDAL multi-GB BigTIFF & COG runtime tests, Windows CMD/PowerShell installer execution, Docker Compose container health checks, and CUDA/DirectML GPU hardware runtime acceptance.
- **Next exact audit resumption point:** Execute C15 live workstation/staging acceptance (`deployment_preflight.py --runtime` and Windows clean/upgrade launch timing check) or final consecutive clean-pass confirmation.

## Latest Checkpoint — 2026-12-18 (SolarPV v2.9.47)
- **Application version:** `2.9.47` (`BUILD_INFO_v2.9.47.json`).
- **Completed in v2.9.47 (resumed from v2.9.46 handover + full repository regression sweep):**
  1. **Regression & Lifecycle Fixes (`thermoai/inference.py`, `thermoai/diagnostics.py`, `run_training_worker.py`, `thermoai/training_job_runner.py`)**: Fixed `registration_worker_count()` regression (`default=2, max=4`), closed/removed stale `_solarpv_log_path` `RotatingFileHandler`s on `app_home` changes, restored `SOLARPV_HOME` on `_poll_training_queue` exit, and added a fallback parser in `_checkpoint_deterministic_setting()`.
  2. **Utility & Persistence Closure (`thermoai/cog.py`, `thermoai/gsd.py`, `thermoai/ui_state.py`, `thermoai/manifest.py`)**: Added `.btf` BigTIFF support to `create_cloud_optimized_geotiff()`, 6-tuple sequence & `inspect_asset` sidecar support to `thermoai/gsd.py`, and symlink refusal + `os.fsync()` durability to `UIStateStore` and `write_manifest()`.
  3. **Test & UI Regression Verification**: Cross-checked 100% of `thermoai/web/index.html` inline handlers, DOM IDs, and 105 `/api/v1/*` endpoints against backend routes; fixed `APIRouter.routes` list lookup in `test_v2_9_44` and UUID fixture in `test_audit_hotfixes`; executed all runnable tests across the repository (~386 tests) with 0 failures.
- **Environment-dependent verification pending (C15):** Live FastAPI/Starlette ASGI HTTP `TestClient` suite, Rasterio/GDAL multi-GB BigTIFF & COG runtime tests, Windows CMD/PowerShell installer execution, Docker Compose container health checks, and CUDA/DirectML GPU hardware runtime acceptance.
- **Next exact audit resumption point:** Perform final consecutive clean-pass confirmation audit across `thermoai/` or execute C15 live ASGI/Rasterio/GPU acceptance in a full dependency environment.

## Latest Checkpoint — 2026-12-18 (SolarPV v2.9.46)
- **Application version:** `2.9.46` (`BUILD_INFO_v2.9.46.json`).
- **Completed in v2.9.46 (resumed from v2.9.45 handover C01–C02 & C07–C08):**
  1. Forwarded `SOLARPV_DATA_ROOT` and S3/GCS object-storage env vars in `docker-compose.inference-worker.yml` and exposed `SOLARPV_ENABLE_EXTERNAL_CLIENT_API` in `docker-compose.yml`, `docker-compose.multi.yml`, and `.env.example`.
  2. Eliminated redundant PyTorch/training reinstall loops on CPU-only/DirectML machines and aligned Ultralytics `>=8.4.231,<8.5.0` validation in `Launch_Solar_PV_Thermography_Detection_App.bat` and `Install_Training_Components.bat`.
  3. Added symlink/reparse rejection and `os.fsync()` durability to `SettingsStore` (`thermoai/settings.py`).
- **Environment-dependent verification pending (C15):** Full FastAPI/Starlette ASGI HTTP server suite, Windows PowerShell/BAT execution, Docker Compose container health checks, Rasterio/GDAL multi-GB BigTIFF & CUDA/DirectML hardware runtime acceptance.
- **Next exact audit resumption point:** Perform final Cycle 7 second consecutive whole-codebase clean-pass re-audit across remaining utility modules (`thermoai/gsd.py`, `thermoai/georeference.py`, `thermoai/sharpness.py`, `thermoai/cog.py`, `thermoai/manifest.py`) under `docs/MASTER_IMPLEMENTATION_REGISTER.md`.

## Latest Checkpoint — 2026-12-18 (SolarPV v2.9.45)
- **Application version:** `2.9.45` (`BUILD_INFO_v2.9.45.json`).
- **Completed in v2.9.45 (resumed from v2.9.44 handover C11–C14 + C03–C04):**
  1. **Co-Pilot & System Integrations (`thermoai/api.py`, `thermoai/routes/system_integrations.py`)**: Forwarded `reflectance_map_path` in Co-Pilot `start_detection`, stripped internal path/owner fields from `get_job` progress telemetry, switched `list_visual_patterns` to `get_job_status()`, and aligned `/api/v1/system/integrations` `ai_max_rpm` default (`0`).
  2. **VLM Ledger & Pattern Management (`thermoai/vlm_review.py`, `thermoai/routes/detection_status.py`, `thermoai/auth.py`, `thermoai/mcp_server.py`)**: Enabled `PRAGMA foreign_keys=ON`, canonicalized proposal `conversation_id` UUIDs, aligned `/api/v1/train/ai/review/batch` limit to `250`, and implemented `delete_pattern()` + `DELETE /api/v1/detect/{job_id}/vlm-patterns/{pattern_id}` + `solarpv_delete_visual_pattern`.
  3. **MCP, Chunked Uploads & Object Storage (`thermoai/mcp_server.py`, `thermoai/routes/chunked_uploads.py`, `thermoai/object_storage.py`)**: Added `*_file`/`*_yaml`/`*_log`/`dispatch_owner` redaction in `_sanitize_mcp_value()`, rejected dotfile upload names and deferred folder creation until post-validation in `chunked_uploads.py`, and added atomic sibling-temp-file `os.replace()` writes in `LocalObjectStorage`.
  4. **Training Worker & Backup/Restore (`thermoai/training_worker_service.py`, `run_training_worker.py`, `thermoai/routes/maintenance.py`, `thermoai/backup.py`)**: Brought `TrainingWorkerService.run()` into full terminal-state & `O_NOFOLLOW` timeout parity with `inference_worker.py`, blocked backup restore during `paused`/`preparing` jobs, and cleared stale `ai_pending_actions.sqlite3` tokens on restore.
- **Environment-dependent verification pending (C15):** Full FastAPI/Starlette ASGI HTTP server suite, Rasterio/GDAL multi-GB BigTIFF & CUDA/DirectML GPU runtime acceptance.
- **Next exact audit resumption point:** Perform Cycle 7 clean-pass verification across installer/launcher scripts (`Launch_Solar_PV_Thermography_Detection_App.bat`, PowerShell helpers, `Dockerfile`, `docker-compose*.yml`), `thermoai/settings.py`, and `thermoai/ai_training.py` under `docs/MASTER_IMPLEMENTATION_REGISTER.md` C01–C02 & C07–C08.

## Latest Checkpoint — 2026-12-18 (SolarPV v2.9.44)
- **Application version:** `2.9.44` (`BUILD_INFO_v2.9.44.json`).
- **Completed in v2.9.44:** Full Detect & Review workflow audit pass — fixed VLM/Co-Pilot action approval live canvas refresh (`refreshDetectionPage`), added Thermal Reflectance Map re-measurement fallback to live single-issue projection (`/project-single-issue`) and `/export-geojson`, applied `inference_display_name` to reviewed Images ZIP rebuilds, and synchronized `weightsPath` / `p.weightsPath` active model persistence.
- **Next exact audit resumption point:** Continue Cycle 3/4 Co-Pilot/MCP orchestration, Worker supervision/lifecycle, and Backup/Restore audit under `docs/MASTER_IMPLEMENTATION_REGISTER.md` C11–C14, plus C15 hardware/ASGI runtime acceptance.

## Latest Checkpoint — 2026-12-18 (SolarPV v2.9.43)
- **Application version:** `2.9.43` (`BUILD_INFO_v2.9.43.json`).
- **Architectural scope:** Isolated SolarPV WebApp (`SOLARPV_ENABLE_EXTERNAL_CLIENT_API` gates optional `/api/v1/plugin/*` client adapter; RGB-to-Thermal and external vendor push excluded from WebApp).
- **Completed in v2.9.43 (resumed from v2.9.42 handover C05–C06 + connected exports/inspector/retention):**
  1. **Make Data (`thermoai/dataset_builder.py`, `thermoai/routes/detection_exports.py`)**: Added `.btf` BigTIFF batch discovery, strict FeatureCollection JSON pairing (preventing JSON-list false matches), `source_height` on seam-recovery `TileWindow`s, and sparse-tile memory gating on full-orthomosaic contrast normalization.
  2. **Training (`thermoai/training.py`, `thermoai/training_job_runner.py`)**: Eliminated 4–5× repeated `.txt` label scans and per-row GEOS `Polygon` overhead via stat-keyed `@lru_cache` single-pass OBB validation/counting and stat-cached image-mode inspection, and gated pre-run source SHA-256 scans when replay bank/mix is inactive.
  3. **Email Delivery (`thermoai/email_delivery.py`)**: Excluded `review_status == 'rejected'` false positives alongside `excluded` detections from emailed GeoJSON attachments.
  4. **Label Inspector (`thermoai/labelinspector.py`, `thermoai/web/index.html`)**: Added self-intersecting (bowtie) quad rejection in backend & UI parsers, `.webp`/`.btf` support, and single-pass `_read_class_labels` loading.
  5. **Retention & Registration (`thermoai/retention.py`, `thermoai/plugins/raw_frame_registration.py`)**: Deduplicated recursive upload reference walkers into `_collect_referenced_top_entries()`, closed `OrthomosaicRegistrar.ds` on constructor errors, and added `.fff`/`.seq` decoding to `_read_raw()`.
- **Update v2.9.42 regression test version check & add v2.9.43 suite:** Verified across 234 Python modules and 25 executed functional/regression tests.
- **Environment-dependent verification pending (C15):** Live FastAPI/Starlette ASGI server tests, Rasterio/GDAL multi-GB BigTIFF & CUDA/DirectML GPU runtime acceptance.
- **Next exact audit resumption point:** Continue Cycle 3/4 Co-Pilot/MCP orchestration, Worker supervision/lifecycle, and Backup/Restore audit under `docs/MASTER_IMPLEMENTATION_REGISTER.md` C11–C14.

## Latest Checkpoint — 2026-12-18 (SolarPV v2.9.42)
- **Application version:** `2.9.42` (`BUILD_INFO_v2.9.42.json`).
- **Architectural scope:** Isolated SolarPV WebApp (`SOLARPV_ENABLE_EXTERNAL_CLIENT_API` gates optional `/api/v1/plugin/*` client adapter; RGB-to-Thermal and external vendor push excluded from WebApp).
- **Completed in v2.9.42:** Resolved 18 backend + frontend Detection & Review defects (DR-42-01 through DR-42-06): reclassification/edit thermal re-measurement & `mechanical_zero` sync, `edited=True` SQLite flag persistence, Undo support for 3–16 vertex Option-2 clipped polygons + pre-edit thermal restoration, O(1) `refresh_detection_module_association`, multi-page `filtered_count`, hosted negative-sample clip root parity, Option-2 Pass-2 floor preservation, multiview error-status preservation, stitched-defect `t_max_c`/`t_min_c`/`delta_t_c` consistency, AABB-accelerated `geospatial_nms`, sub-millipixel export boundary jitter guard, `Ctrl+Z` pending-queue sync, filtered Quick-HUD Confirm/Reject advance, live top stats counters, persistent left class cards, cross-job `reopenDetection` state reset, Native Tile Viewer >4-vertex OBB fitting, and calibrated thermal columns in CSV/JSON review exports.
- **Environment-dependent verification pending (C15):** Full FastAPI/Starlette HTTP ASGI server suite, Rasterio/GDAL multi-GB BigTIFF & CUDA/DirectML hardware runtime acceptance (validated via Python AST across 100% of modules + direct SQLite/Shapely/PyProj/Pillow/OpenCV unit & integration suite in build environment).
- **Next exact audit resumption point:** Continue Cycle 2/3 Make Data (`thermoai/dataset_builder.py`) and Training (`thermoai/training.py`, `thermoai/yolo26_obb.py`) memory/throughput audit under `docs/MASTER_IMPLEMENTATION_REGISTER.md` C05–C06.

> **Active execution queue:** [MASTER_IMPLEMENTATION_REGISTER.md](MASTER_IMPLEMENTATION_REGISTER.md). This supersedes overlapping historical task lists below; retain them as evidence.

# SolarPV audit implementation handover

Baseline commit: `e211854c50aef4cc5b32b833e9360cb01cc47dcc` (main, 2026-12-13).
Latest reconciled commit: `412b116` + follow-up gap closure (2026-12-14).
Audit: `SolarPV_Complete_Code_Audit_v2.1.10.69.4.pdf` (37 findings; user ChatGPT Library).

## Commit `412b116`+ Reconciliation (2026-12-14)

- **Hosted Auth & RBAC (`thermoai/auth.py`)**: JWT + OIDC JWKS (`SOLARPV_JWT_JWKS_URL`), `viewer`/`reviewer`/`operator`/`admin` RBAC, sliding-window rate limiting, audit logging, `GET /api/v1/auth/me`, static `SOLARPV_API_TOKEN` compatibility.
- **Cloud Object Storage (`thermoai/object_storage.py`, `thermoai/routes/storage.py`)**: `s3://`, `gs://`, and path-jailed local storage; `POST /api/v1/storage/head` & `/presign`; remote input staging in `/api/v1/detect`.
- **Geo-NMS (`thermoai/geo_nms.py`)**: Wired into georeferenced orthomosaic inference in `thermoai/inference.py`.
- **Linked VLM Detection UI (`thermoai/web/index.html`, `thermoai/routes/detection_status.py`)**: Docked VLM panel inside Detection Review with live 20%-padded crop preview (`/detections/{id}/crop`) and focused-issue prompt context.
- **Encrypted Email & Gmail OAuth2 (`thermoai/email_delivery.py`, `thermoai/routes/system_integrations.py`)**: Fernet-encrypted `SecretStore` credential persistence, `GET/POST /api/v1/system/email/config`, and `POST /api/v1/system/email/gmail/auth-url` + `/exchange`.
- **Windows Mutex Separation (`Run_Installer_Locked.ps1`)**: Separate `Global\SolarPV.Runtime.<SID>` and `Global\SolarPV.Install.<SID>` mutexes.
- **Multi-Service Docker & Docs (`docker-compose.multi.yml`, `docker-compose.dev.yml`, `HOSTED_DEPLOYMENT.md`, `docs/DETACHED_INFERENCE_DEPLOYMENT.md`)**: `api`, `inference-worker`, and `training-worker --poll-queue` services plus cross-host object-storage/database boundary documentation.

## ACTIVE PRIORITY — Section 7 first (user-directed, 2026-12-14)

This checkpoint takes precedence over historical implementation ordering below. Finish Section 7 (Bloated Implementations, Over-Engineering & Dead Code to Cut) before autonomous workflow or other roadmap implementations. Reconcile pages 10–11 of the original deep audit against current main and the updated audit PDF; manually inspect source line by line and connected callers before changing anything. Do not repeat completed fixes or treat candidate audit areas as confirmed defects.

### 1. Cleanup already implemented

| Component | Status |
|---|---|
| Redundant evidence-root validation | Resolved |
| Unused ONNX adapter cache assignment | Resolved |
| Fake HTTP worker decorators | Removed |
| Redundant worker API initialization | Removed |
| Unused raster helper | Removed |
| Duplicate imports | Partially resolved |
| Unnecessary Co-Pilot second-pass AI calls | Removed |
| Unnecessary SQLite dependency injection | Removed |
| Default grayscale dataset duplication | Disabled |
| Duplicate Windows Python discovery | Removed |
| Historical PDFs bloating active source tree | Archived |
| API modularization — 10 extraction stages | Implemented |
| Extracted router regressions | Several corrected |

Latest source reconciliation: duplicate DETECTION.TileOverlap removed; retention unreachable block already corrected; actual ONNX detector output cache is active; TRAINING.Device and TrainDevice have active override semantics; retain TestingDataFolder for planned independent evaluation. Backup managed-file enumeration deduplicated in 4ed9f1e (13 targeted tests passed). These are source-level findings, not blanket runtime acceptance.

### 2. Remaining cleanup

| Component | Pending work | Priority |
|---|---|---|
| api.py | Remaining oversized functions and duplicated orchestration | High |
| store.py | Database operations and ledger consolidation | High |
| Training | Redundant dataset scans, validation, caching and memory allocations | Critical |
| Make Data | Repeated image decoding, tile generation and unnecessary disk operations | Critical |
| Inference | Redundant preprocessing, array copies and intermediate allocations | Critical |
| Detect & Review | Duplicate processing, result serialization and frontend rendering | High |
| Co-Pilot | Unused tools, repeated context processing and unnecessary AI calls | High |
| Frontend | Unused JavaScript functions, event handlers and settings | High |
| Settings | Obsolete configuration options and unused file paths | High |
| Dependencies | Unnecessary imports and optional dependency isolation | High |
| Worker architecture | Shared functionality and redundant initialization | High |
| Repository-wide dead code | Complete caller and dependency verification | High |

These are remaining audit areas, not individually confirmed defects. Explicit PDF findings still open include Windows launcher boilerplate, historical Markdown bloat, safe SQLite ledger consolidation and hosted Co-Pilot production gating. Preserve historical records and backup compatibility; do not remove active code solely because it looks redundant. P12/P13 and M-01/M-02 remain excluded; Supabase is not required.

### 3. Mandatory implementation sequence

1. Make Data — CPU, RAM and disk efficiency.
2. Training — VRAM, throughput and dataset handling.
3. Inference — GPU memory and detection efficiency.
4. Detect & Review — result handling and exports.
5. Global Settings — unused options and paths.
6. Co-Pilot — simplify tools and orchestration.
7. Shared workers, database and API architecture; close remaining Section 7 findings, including launcher and repository cleanup.
8. Autonomous workflow implementation — only after Section 7 cleanup is complete.
9. Final connected-component and regression audit.

The autonomous workflow must reuse existing Make Data, Training and Inference engines rather than introduce duplicate implementations for Co-Pilot.

### Preservation requirements

- Existing 41-class taxonomy.
- Folder-aware mask and all three spatial-aware masks.
- Existing supervision and loss algorithms.
- Thermal preprocessing defaults.
- Desktop and hosted compatibility.
- Live metrics and CSV downloads.
- Existing GeoJSON export.
- Manual operation alongside automated operation.

**Resume next:** Step 1, Make Data manual line-by-line audit. Verify existing implementations and connected components, implement confirmed improvements, commit and log actual changes, and continue in order. Check regressions, duplication, errors and runtime risks; distinguish actual tests from static inspection. Section 7 remains open. This priority update itself changes documentation only.

## Rules
- Automatically proceed through all applicable audit and roadmap implementations in sequence without waiting for user responses or per-item approval. Commit and log each item, then immediately start the next within the available execution session. If execution must stop, persist the exact checkpoint; resume from it in the next session without repeating work. Do not claim unattended execution when no execution session is active.
- One applicable finding per implementation; commit to GitHub after each.
- Do not run tests or modify the test suite until 50 completed implementations from the F-04 history-selector checkpoint; current count is 12/50.
- Keep this handover and `docs/IMPLEMENTATION_LOG_v2.1.10.70.md` current, avoid redoing commits.
- Do not confuse static verification with executed tests.

## Current checkpoint — 2026-12-14
- Current implementation counter: **12/50** since the F-04 history-selector checkpoint. Tests run: **0**; test-suite modifications: **0**. Do not test or edit tests before 50.
- B-01 through B-15 are recorded as implemented or already present; B-16 has source fixes for JPEG dimensions and estimated peak memory, but tiled JPEG export and BigTIFF embedded-camera-metadata verification remain open.
- F-01, F-03, F-05 and F-06 have source implementations; F-02 now supports resumable image/vector/model and calibration-sidecar uploads plus fresh-session hosted picker authentication. Raw-folder browser upload/grouping remains open. F-04 has Label Inspector rotation/history and Detect & Review ±5° rotation controls.
- H-01 through H-05 have source-level implementation and connected-caller review. Do not mark them runtime-accepted until Windows/POSIX locking, ASGI replay/disconnect, Linux cgroup and Docker/volume/concurrency checks are actually executed.
- Current run committed B-16 memory admission, F-02 calibration sidecars and first-session picker correction, F-04 Detect & Review rotation, F-05 Co-Pilot detection monitoring, and F-06 malformed-polygon guards. M-01/M-02 remain excluded; preserve the canonical 41-class taxonomy and thermal preprocessing defaults.

## Completed
1. B-01: hosted path containment in `thermoai/api.py`. Absolute paths must remain within SOLARPV_DATA_ROOT using existing `resolve_within_root`; reject relative paths in hosted requests; desktop unchanged.

2. B-04: raw internal job result accessor used for all four reviewed ZIP reads; removes 409 rejection and preserves source-root/evidence metadata.

3. B-05: compacted inference results no longer embed a partial manual detection list; count derives from authoritative detections table.

4. B-06: apply raster scale/offset to preview, XYZ tiles and annotation overview; preserve palette indices.

5. B-07: correct pixel-space hard-negative crop coordinates, validate raster bounds, expose selected excluded detection export in review UI.

6. B-08 follow-up: reject non-finite confidence consistently in raw fallback and image evidence export.

7. B-09 follow-up: keep canonical four-corner mapped OBBs within raster bounds; use clipped axis-aligned envelope only when rotated envelope crosses boundary.

8. B-11: pass resolved training device into adapter for fresh and resumed runs; preserve initial hardware and GSD metadata on completion.

9. B-12: omitted training dimensions resolve from configured width×height tile profile; explicit dimensions remain authoritative.

10. B-13: read-only label inspector open; invalid labels reported without deleting files; normalize high-bit-depth grayscale previews.

11. B-14: per-detection batch reclassification undo, raster asset kind correction on registration, cancelling-phase backup guard.

12. B-15: thin-film soiling enabled; annotation known_active_classes consumed; training telemetry callbacks always registered and removed after each invocation. Raster channel-first and untrained inference guards already present.

13. B-16 partial: TIFF storage-tag comparison and raster channel order, provider provenance, eager LightGlue lock, hosted native-dialog restrictions, manifest compatibility. BigTIFF metadata fallback added using Rasterio metadata domains; embedded camera metadata verification unavailable on fallback.

14. PID inference presentation alias: Suspected Crack Module in worker payloads, review UI, store reads/edits and exports. Canonical model name, IDs and taxonomy hash unchanged. Historical exported files unchanged.

## Historical baseline counts
The initial audit checkpoint recorded 12 new implementations and B-01 through B-15 addressed/already fixed. The current implementation counter and open scope are maintained in the Current checkpoint section above.

## Baseline already fixed (do not redo)
- B-02: raster reader handles are closed after the executor exits in `inference.py`. Cancellation's 0.5s join needs separate consideration.
- B-03: cross-track collinearity threshold already implemented in `defect_stitching.py`.

## Additional verified baseline fixes
- B-10: existing worker_progress preserves worker PID, process identity, start time and module metadata during model initialization; no duplicate code change required.

## Next
Continue B/F/H connected-consumer source audit and implement remaining safe partial items. Prioritize B-16 tiled/large-image export limitations and F-02 raw-folder upload/grouping. Keep H-01–H-05 marked acceptance-pending until the required OS/container runtime checks can be executed. Testing remains deferred until 50/50.

### Updated audit PDF checkpoint
Solar PV Codebase Deep Audit Report (1).pdf, audited v2.1.10.69.4, pages 6–7: next findings are F-01 to F-06, not B-17. F-01 authenticated image fetch and download handling implemented; hosted downloads buffer blobs, and runtime validation remains pending. Next F-02 chunked upload UI. Preserve desktop behavior and 640x512 user-selected default. No tests executed in this change.

F-02 partial implementation: hosted root-confined server picker and resumable GeoTIFF upload UI committed. Browser SHA-256 currently limited to 256 MiB to avoid unbounded memory; large-file incremental hashing, raw folders and non-TIFF upload support remain pending. No tests run. Next finish F-02 before F-03.

F-02 follow-up: removed browser 256 MiB cap using incremental SHA-256 in 4 MiB slices; server quotas still apply. No new dependency. Hash correctness and large-file throughput not runtime-tested. Non-TIFF and raw-folder uploads remain pending.

F-02 follow-up: chunked upload supports JPEG/PNG, GeoJSON and ONNX with format-specific completion checks; TIFF-only COG conversion retained. PT uploads deliberately not enabled because untrusted PyTorch checkpoints can execute code when loaded; ONNX validation requires installed onnx package. Folder grouping and calibration sidecars remain pending. No runtime tests executed.

F-03 implemented: native tile viewer 384-entry LRU cache, stale callback identity guards, cache release on modal close. Runtime tests not run. F-02 and B-16 remain partial; next easy item F-06.

F-06 partial: restored missing layers/lock SVG symbols and responsive grid/check CSS. Remaining stale copy and polygon guards require targeted inspection. Retain 640x512 default. No runtime tests run.

F-06 follow-up: corrected dataset and annotation UI defaults/copy to 640x512, guarded empty polygon label and selected overlay rendering. Runtime tests pending; other malformed polygon paths not verified.

S-01 implemented: all seven Windows BAT launchers/installers use %LOCALAPPDATA%\SolarPV_Thermography_AI instead of a personal D: path. Existing saved-folder precedence and ZIP-adjacent fallback unchanged. No runtime tests run. Next S-02.

Launcher consolidation: main BAT automatically checks/installs pinned training stack via install_torch.py, MCP, Fiona, PyCOLMAP and LightGlue if Git is available; optional failures warn and final pip check protects runtime. Existing ONNX provider unchanged; no TensorRT installation. Separate installers retained for recovery. LightGlue upstream pin and safe automatic ONNX provider selection remain pending; Windows runtime validation not run.

Standing requirement: all future changes must preserve hosted Linux/headless operation, authenticated browser workflows, root-confined storage and desktop compatibility. H-04 partial: Docker healthcheck uses configured PORT, default hosted build includes MCP and vector extras, Docker context excludes environment secrets and logs. Linux preflight and container runtime validation remain pending. No tests run.

Simultaneous local/hosted requirement: one backend, shared jobs/database/GPU, authenticated local and remote clients. Hosted startup supports SOLARPV_OPEN_LOCAL_UI=1; loopback host headers accepted while bearer authentication and hosted path confinement remain mandatory. No separate desktop process required. Live hosting toggle and unified desktop/hosted data migration remain pending. No runtime tests run.

Hosted/desktop data continuity: hosted run_api now prioritizes DRONETHERMO_DATA just as desktop startup does, avoiding a second database at SOLARPV_HOME when both variables are set by the Windows launcher. Existing Docker default /data remains unchanged. Existing divergent databases are not automatically merged; live hosting toggle and runtime validation pending.

S-02: Windows directory and source-copy checks now permit documented Cloud Files reparse tags only, reject other reparse tags, and apply consistent checks to saved/preferred/fallback directories. Source marker reuse remains conservative. Windows runtime validation pending; hosted root restrictions unchanged. Next S-03.

S-03 partial: saved Python executable path now UTF-8 without BOM, Program Files discovery includes Python 3.12/3.13, launcher rotates application.log at startup above 10 MiB retaining one backup. CMD Unicode decoding and continuous log rotation remain unverified; ONNX transactional switching and LightGlue pin pending. No tests run.

S-03 follow-up: CUDA and DirectML switchers pre-download target wheel before uninstalling existing providers, then install from staged wheel directory. Download failure preserves existing environment. Post-uninstall installation failure rollback remains pending; no runtime tests.

S-03 follow-up: ONNX switchers stage exact installed provider versions before uninstall, and attempt restoration if replacement installation, pip check or provider verification fails. Rollback is best effort; Windows runtime tests pending.

S-03 follow-up: pin LightGlue upstream commit 5a650c444718caffc2669dc0094cde908f42dd73 (verified upstream main SHA at selection), align localization PyTorch requirement with training 2.9.1 and use existing hardware-aware installer for missing/incompatible torch in recovery script. Hosted localization extra shares the same torch pin. Compatibility not runtime-tested. Shared bootstrap remains pending.

H-01 partial: upload chunk spools now use root/.spool on persistent upload storage instead of system /tmp; validate directory and free space; batch writes at 1 MiB to reduce threadpool hops. Existing chunk hash/size checks and session locks preserved. Atomic promotion, lock eviction and retention policy remain pending. No runtime tests.

H-01 follow-up: in-memory upload locks now reference-count holders and waiters and evict only after the final reference exits, preserving cross-process file locking. On-disk lock files deliberately retained to avoid inode races. Atomic spool promotion and source retention remain pending. No runtime tests.

H-01 follow-up: named spool file is flushed/fsynced and closed before atomic promotion into chunk target (Windows-compatible close-before-rename); duplicate and failure paths remove spool file. No second chunk copy. Crash-orphan spool cleanup and cross-device mount handling remain pending; raw TIFF retained. No runtime tests.

H-01 follow-up: new spool names include creator PID; startup cleanup removes expired regular spool files on POSIX only when creator PID no longer exists. Windows and legacy anonymous spool files retained conservatively. Original TIFFs retained intentionally; automatic deletion not authorized. No runtime tests. Next H-02.

H-02: automatic CUDA/DirectML/CPU selection already exists in ONNX detector; added Linux affinity and common cgroup v1/v2 quota-aware default intra-op thread count. Explicit thread settings and Windows defaults unchanged. Nested nonstandard cgroup mount layouts and runtime benchmarks remain unverified. No tests run.

H-03 partial: all synchronous SQLite reads in async SSE route offloaded to Starlette worker pool; synchronous status/event routes unchanged. JSON body cap pending. No runtime tests.

H-03 follow-up: hosted JSON POST/PUT/PATCH path validation now caps declared and actual streamed bodies at 16 MiB, returning 413 before unbounded buffering; malformed lengths return 400. Binary chunk uploads and desktop behavior unchanged. Starlette replay compatibility and large legitimate JSON requests require runtime validation. No tests run.

H-04 follow-up: deployment preflight no longer requires Windows BAT/PS1 files or duplicate launcher checks on Linux; uses DRONETHERMO_DATA precedence consistent with hosted startup; report publication uses unique temporary files. Windows checks retained. Docker build/runtime validation pending. No tests run. Next H-05.

H-05 partial: standalone raw-image anomaly copies and manifest now live in a unique run directory beneath the existing sibling anomaly folder; no previous-run deletion. Existing per-image output paths preserved in results. Retention of these user-adjacent copies intentionally conservative; managed temporary artifact TTL review pending. No runtime tests.

H-05 retention follow-up: existing TTL sweep already covers managed datasets, reviewed ZIPs, evidence and Co-Pilot inputs. Hardened direct-child and evidence directory checks against linked path components, removed duplicate evidence root check. User-adjacent anomaly copies are not automatically deleted. Runtime validation pending; next M-01.

M-01 partial: introduced explicit model-specific taxonomy loader with variable positive class count, unique stable IDs/names and contiguous model indices; canonical 41-class loader and training validation unchanged. No runtime callers switched yet; model/run persistence, database migration, decoder/UI/export integration remain pending. No tests run.

M-01 partial: model registry accepts explicit taxonomy_path, validates profile/hash and stores ordered taxonomy snapshot in existing metadata_json; reserved snapshot cannot be injected through generic metadata. Existing callers unchanged. No schema migration yet; noncanonical inference remains disabled pending decoder, detection storage and UI integration. No tests run.

M-01 user-directed taxonomy change: v2 reserves index 33 for class ID 112 combiner_box_offline; other 40 indices unchanged. Archived exact v1 taxonomy in config/classes_v1.json. Make Data excludes legacy 318 clip_boundary from trainable features. IMPORTANT: legacy checkpoint compatibility, profile defaults in store and other consumers, dataset preparation marker geometry handling, fine-tune migration and inference gates still require integration; do not deploy v2 with old weights until verified. No tests run.

M-01 compatibility partial: registry defaults to thermal v2; exact archived v1 checksum selects v1 profile for legacy registrations. Existing rows unchanged. Legacy checkpoints without taxonomy checksum, dataset migration and inference dispatch remain pending. No tests run.

M-01 legacy dataset compatibility: exact v1 ordered names accepted in virtual training preparation if no index-33 rows exist. Legacy index-33 supervision removed; in-memory names upgraded to v2, original YAML/labels unchanged. Legacy datasets containing index-33 labels fail explicitly rather than silently relabel. Other training/API validation paths and checkpoint migration remain pending. No tests run.

M-01 checkpoint compatibility: training job runner accepts exact archived v1 checkpoint names for fine-tuning against exact current v2 dataset names. Rejects cross-taxonomy optimizer resume and all other mismatches. User confirmed index 33 was unused placeholder, not an actual defect. Adapter-level validation and inference gates still need inspection; runtime untested.

M-01 adapter compatibility: explicit allow_legacy_finetune keyword permits exact v1 checkpoint mapping only against canonical v2; training runner enables it only for FineTune, never ResumeFromLast or inference. Existing strict default retained. No tests run; next inspect inference/export and API validation.

M-01 ONNX safety: sidecar presence alone no longer authorizes inference without embedded names; requires validated sidecar class map or matching taxonomy checksum. Prevents unknown legacy index 33 from being interpreted as CB Offline. Legacy inference dispatch remains pending. No tests run.

M-01 legacy PT inference partial: exact v1 checkpoint names accepted against canonical v2 only; suppress unused index 33 in predict_batch; other indices unchanged. Direct adapter training rejects legacy optimizer resume. Existing runner fine-tune check retained. Export and model registry callers must still preserve actual checkpoint taxonomy; ONNX compatibility pending. No tests run.

M-01 ONNX legacy inference: recognize exact archived names/hash, reject conflicting embedded/sidecar taxonomy, suppress legacy index 33 before returning detections. Current models unchanged. Export metadata and registry lineage remain pending. No tests run.

M-01 export adapter: release metadata checksum/count follows actual checkpoint names, including exact archived v1, rather than active canonical v2. Caller-side sidecar class map and registry profile still need verification. No tests run.

M-01 export API: sidecar class entries and registry profile/hash now use release checksum-selected taxonomy (v1 or v2), not unconditional current mapping. Unknown checksum rejected. No tests run. Remaining: inference registration lineage, packaging archived config, other consumers and general dynamic taxonomy.

M-01 inference registration: API no longer asserts current taxonomy before model validation; new artifacts register unverified, existing exact artifact registrations retain their profile/hash. Worker promotion to verified taxonomy still pending, including transition of unverified rows to verified on export. No tests run.

M-01 registry promotion: allow existing unverified artifact with no class hash to acquire explicit verified profile/hash on subsequent registration; preserve conflict checks for established profiles. Worker invocation still pending. No tests run.

M-01 worker integration: after adapter load/cache retrieval, register verified v1/v2 taxonomy and link run to verified artifact before detections. Existing profile/hash conflicts fail safely. Additional model checksum read per job; packaging and stale historical registry conflicts still need attention. No tests run.

M-01 deployment preflight: require archived config/classes_v1.json and verify 41-class maps differ only at index 33 (318 to 112). Docker source-copy already includes both files. Standalone wheel config packaging remains a separate limitation. No tests run.

M-01 canonical safeguard: v2 loader checks archived v1 profile and exact equality of all 40 unaffected entries, plus approved ID/name at index 33. Explicit model-specific loader remains independent. Archive must accompany canonical v2 config; cached v2 map refresh follows current file stat, not archive stat. No tests run.

M-02 partial: shared raster display profile honors explicit unique GDAL red/green/blue roles, then exact band descriptions, instead of unconditional first-three order. Existing single-band/palette and unlabelled legacy behavior retained. Wavelength metadata, explicit modality, fixed physical scaling and per-band normalization pending. No tests run.

M-03: replace perimeter window sampling with bounded 1024x1024 decimated full-footprint sampling, retaining scale/offset, band masks and dataset mask. Existing range estimator retained. Actual I/O speed depends on source overviews; no benchmarks or tests run. M-02 normalization remains pending.

M-02 partial: explicitly tagged reflectance bands (GDAL units reflectance/unitless reflectance) use fixed physical [0,1] display range after existing scale/offset conversion, avoiding scene-dependent stretching. Explicit ranges now honored even for uint8. No guessed calibration for untagged rasters. Wavelength metadata, per-band profiles and model-specific preprocessing still pending; no tests run.

M-02 wavelength fallback: when explicit RGB roles and descriptions are absent, recognize unique visible-band centre wavelengths with explicit nm or micrometre units from per-band tags. Ambiguous or unlabelled data retains legacy order; no inferred calibration. Per-band normalization and model modality contract remain pending. No tests run.

M-02 opt-in per-band normalization: high-bit-depth three-band rasters tagged SOLARPV_NORMALIZATION=per_band use independent asset-wide ranges; shared thermal stretch and fixed reflectance range remain defaults. Invalid bands render black. UI/model preprocessing contract and external callers of display profile still need verification. No tests run.

M-04 partial: wire existing InferenceConfig.class_agnostic_nms into orthomosaic deduplication. Default remains class-aware; opt-in cross-class suppression uses IoU only and never merges cross-class evidence. Raw-frame consensus unchanged. API/UI exposure and remaining M-04 channel/grayscale work pending. No tests run.

M-04 grayscale duplication: single and folder Make Dataset requests now default create_grayscale_mirror=false; explicit API opt-in preserves prior mirror generation. Existing datasets untouched. UI opt-in and disk budgeting for explicitly requested mirrors pending. No tests run.

M-04 ONNX safety: RGB letterbox accepts actual HWC single-channel grayscale, rejects empty images and extra channels rather than silently discarding spectral data. Existing RGB model contract unchanged. Direct RGBA callers must explicitly convert to RGB. Full multispectral tensor preprocessing and modality-aware model support pending; no tests run.

M-05 partial: added transactional SQLite claim_queued_worker_job for independent worker ownership, preserving the shared accelerator slot and skipping cancelling jobs. Not wired into dispatch yet; existing desktop and hosted behavior unchanged. Lease renewal, fenced completion, restart recovery and independent worker integration remain pending. No tests run or edited.

M-05 follow-up: added ownership-checked heartbeat_worker_claim with transactional progress merge and no phase/status changes. Heartbeats are diagnostic only; automatic expiry/reassignment deliberately disabled until fenced writes and recovery are implemented. No runtime caller switched, no tests run or edited. Next preserve claim fields in update_job and integrate fenced execution/recovery.

M-05 follow-up: update_job preserves authoritative dispatch ownership, claim timestamp and heartbeat across progress replacements for claimed jobs. Legacy unclaimed jobs unchanged. Fenced execution and recovery remain pending; no tests run or edited.

M-05 follow-up: update_job accepts optional dispatch_owner and verifies active ownership within the same write transaction before any status/progress/result mutation. Legacy administrative callers unchanged; independent worker callers and detection-table writes are not yet fenced, so automatic reassignment remains disabled. No tests run or edited.

M-05 follow-up: inference detection snapshot persistence now supports transactional dispatch-owner fencing before asset/detection writes. Legacy callers unchanged; independent worker integration and recovery still pending. No tests run or edited.

M-05 follow-up: added interrupt_worker_claim for supervisor-confirmed worker termination, with atomic owner verification, terminal job/run transitions and lifecycle event. No automatic timeout-based retry or reassignment; supervisor integration remains pending. No tests run or edited.

M-05 follow-up: API restart recovery no longer interrupts independently claimed jobs based on local PID visibility. Independent supervisors must confirm termination and retire claims; abandoned claims remain reserved until that integration exists. Legacy child-process recovery unchanged. No tests run or edited.

M-05 follow-up: exclude independently claimed jobs from the legacy API PID reaper's active-worker listing, preventing cross-container PID checks or cancellation termination from affecting external workers. Independent supervisor still pending; no tests run or edited.

Section 7.1: removed redundant second evidence-root validation in retention sweep; retained first guard, linked-component checks and missing-root behavior. Desktop and hosted paths unchanged. No tests run or edited. M-05 remains paused at .8 per user priority.


M-05.9.1 partial: legacy inference service and stdin worker reject independently claimed jobs; exception handler avoids updating claimed jobs. Commits 9df92deb5eee47ee4fc6d6bdae1494ab0854a29f and ecb85bb87588b55c2c2206b219f88c9d2b27c1bf. These checks are not transactional fencing; independent dispatch remains disabled. Next propagate explicit owner through service, runner and worker writes. No tests run or edited; scheduled test run remains overdue.


M-05.9.2 partial: InferenceExecutionService now accepts an explicit dispatch_owner, verifies it against the persisted claim, and passes it into InferenceJobRunner. Runner verifies the owner before entering execution, fences job progress/status writes through SQLiteStore.update_job(dispatch_owner=...), and fences final detection persistence through persist_inference_result(dispatch_owner=...). Persistent inference worker supports an owner token for single-job and newline-delimited serve commands; legacy unowned commands remain compatible and cannot run claimed jobs. Commits: 23c2f224b43e338d6fbc63cd1d33bda69cc982d3, 6d16f02583c1af04ba3f4339ccb06fd14090b8a0, 872f9ecf73f0b9fad9afe142ac3970b052735384, 257f2a5b76206bbaddf89ec6eb4626f3e3057942. Not yet wired to an independent supervisor/claim loop; lease heartbeat, fenced worker terminal handling and restart recovery remain. No tests run or edited.


M-05.9.3 partial: added SQLiteStore.claim_worker_job(job_id, owner) to atomically claim the specific inference request without consuming an older queued job; it preserves the global inference/training accelerator reservation and records claim event/progress. PersistentWorkerChannel.dispatch now transmits the owner token. API inference submission creates an owner token, claims the exact job before dispatch, sends it to the worker, heartbeats the claim every 3 seconds, and fences supervisor failure/exit writes with dispatch_owner. If heartbeat ownership is lost, supervisor stops writing rather than touching another owner's job. Commits: 475d8ebd5773a20767822c5087d3724b1b4d3552, 40e477b6d8957173dc1546cda23872db01a512d2, 31d709a7af856c6b6d6c31d004396d3e6df46bc9. Still pending: runtime validation of startup/claim/heartbeat and failure paths; explicit cancellation confirmation integration and safe restart recovery; no tests run or edited.


M-05.9.3 follow-up: API claim conflict now returns HTTP 409 without attempting a fenced write under an owner that was never acquired. The supervisor's unexpected-exception failure transition now also supplies dispatch_owner, closing an unfenced terminal-write path. Commit: 6d13416e5285bd0e2b505d23437bc72426165d3b. No tests run or edited.


M-05.9 restart recovery/cancellation follow-up: retained-worker reaper now retires an inference dispatch claim only after the persisted worker PID identity no longer matches, using interrupt_worker_claim(job_id, owner); heartbeat age alone never triggers reassignment. Cancellation grace enforcement now covers inference as well as training and writes terminal cancellation with dispatch_owner fencing only after process-tree termination reports verified+terminated. Commits: 4d2a59fecb7cd571c875c8bfb745de59fda032e2, 6c9d6df7fbf1f067242c8c9bf750a6aaf7830920. No tests run or edited.


M-05.9 restart-recovery correction: list_active_worker_jobs previously filtered out every job with dispatch_owner, which meant the API restart reaper could never observe independently claimed inference workers despite the reaper's owner-aware retirement branch. It now includes claimed workers and exposes dispatch_owner in the lightweight record; the reaper can therefore retain a matching live process or call interrupt_worker_claim only after process identity loss. Commit: 9b5401c41901d2998ede56ce0215d3f63b958b2e. No tests run or edited.


M-05.9 correction: fixed a malformed literal backslash-n sequence in the owner-aware _job_update callback in inference_job_runner.py; it is now a valid multiline Python lambda expression. Also exposed claimed inference jobs in list_active_worker_jobs so the API restart reaper can observe and retire them after process identity loss. Commits: 9b5401c41901d2998ede56ce0215d3f63b958b2e and d0b275b01092ac91d32a218b4afa1765fd7c691e. Tests remain unexecuted and unmodified.


M-05.9 follow-up: worker-process attachment is now transactionally owner-fenced. SQLiteStore.attach_worker_process rejects a mismatched/missing owner for claimed jobs, rejects an owner when the claim has changed, and requires claimed jobs to remain running before attaching PID/process identity metadata. The inference API passes its exact dispatch_owner into attachment. Commits: 15f1d7694ec3e66aaad3a54257227a0dfd1ab461 and c8b077446a8ab63332a3528252ee5ba3f42af126. No tests run or edited.


M-05.9 dispatch-start failure correction: PersistentWorkerChannel wraps child startup/pipe failures in WorkerDispatchError (a WorkerDispatchError is not an OSError), but the API only caught OSError/BrokenPipeError. It now catches WorkerDispatchError too and records the owner-fenced worker_start_failed terminal state instead of leaving a running claim with no attached PID for the restart reaper to recover. Commit: decb38849d771313c9b7f1145d268933e865e174. No tests run or edited.


M-05.9 fast-worker race correction: owner-fenced attach_worker_process no longer rejects a matching claim solely because the worker already reached a terminal state before the API parent persisted its PID metadata. It still rejects missing/mismatched owners and only merges process metadata, never changing a terminal status back to running. This preserves the documented fast-worker race behavior while retaining ownership fencing. Commit: 05aa28c45b95c3da0b4092f171280de1b7aea30f. No tests run or edited.


M-05.9 API response consistency: inference submission now reads the durable job record after worker attachment/supervisor startup and returns the actual status and phase, rather than always reporting 'queued' after the job has already been atomically claimed as running (or potentially completed by a fast worker). Commit: d8fee49b134676baecd99260249d2b6376c60d1. No tests run or edited.


M-05.9 restart crash-window closure: PersistentWorkerChannel.dispatch accepts a before_send callback and fails closed if PID/identity persistence fails; API inference submission now transactionally attaches a verified PID + process identity before writing the executable job command to the warm worker. The API restart reaper can now safely interrupt an inference claim with no persisted PID, because the command is not sent until after attachment; it still requires exact process identity loss before retiring claims with a PID. This closes the previously unsafe claim→spawn→send→attach window without age-based recovery. Commits: 308b703e71fa5b150fdbd8c64637407a8f701f13, c84a82b1942af42a67ef94a8b951ad7736e3929b, abfb68e10d491eb4f8fb95f1939f0d692d789a61, 7b664650df950572f179a811803401622e01787. No tests run or edited.


Connected-component geometry audit (M-05 continuation): reviewed thermoai/defect_stitching.py union-find grouping. Pairwise _can_stitch() checks alone allowed transitive A-B and B-C matches to accumulate lateral drift across a component, potentially bridging neighbouring PV rows even though no individual edge exceeded the 0.35×short-side gate. Union now validates the entire proposed component against a stable reference major axis: every member must remain within the class angle tolerance and the 0.35×minimum-short-side cross-track corridor; source-tile uniqueness remains enforced. This preserves long along-axis multi-tile defects while rejecting sideways chain drift. Commit: c8d697c4775807329432c8b4a021755ab000f830. No tests run or edited.


Updated PDF audit continuation (Phase 1 / F-03): verified the native XYZ viewer already uses a bounded 384-entry LRU tile cache (within the audit's 300–512 target), but closing the dialog did not release decoded image objects or cancel in-flight tile loads. Added ntClearTileCache() to detach load/error callbacks, clear image src references, null image handles, and clear the Map; invoke it before replacing viewer content, on load failure, and when closing the viewer; close also clears NT.info and pointer state. This closes the viewer-lifecycle leak without changing tile rendering or cache capacity. Commit: fd853a1a0480a7434a21f54cb40df376a1be53e6. No tests run or edited.


F-01 hosted image authentication follow-up: source inspection confirmed all five protected image call sites (annotation overview, annotation tiles, Detect & Review preview, native XYZ tiles, and Label Inspector images) route through loadProtectedImage(), but that helper bypassed fetchWithHostedAuth() whenever no token was already cached and assigned the protected API URL directly to img.src. A fresh hosted browser session therefore received HTTP 401 without opening the token prompt. The helper now always uses fetchWithHostedAuth(), which prompts and retries on the first 401; it then loads a Blob URL and revokes it on image load/error. Desktop mode remains compatible because the same fetch path works without bearer auth there. Connected call sites were checked; no separate unauthenticated image loader remains among these five paths. Commit: c417d4794dbf3eb630b4d28b314dc154c789dd49. No tests run or edited.


Release v2.1.10.70: version rollover; original audit baseline remains unchanged.


v2.1.10.70 — F-02 source reconciliation: hosted browser already hashes files incrementally, persists session ID, pages received chunk status and uploads missing chunks. No duplicate implementation. F-05: removed unconditional browser-side VLM followup and its unused candidate sampler. First response and pending actions remain visible; operator can explicitly request further comparison in the same conversation. This intentionally removes automatic second-pass sampling; server-side tool orchestration is unchanged. Commit 08bdafbc06f96e7da7331758a4c424fad7e5ae87. No tests run or edited.


v2.1.10.70 — H-01 reconciliation: current chunk receiver already spools to the upload volume and atomically renames into staging, avoiding a second chunk copy. F-02 adjacent fix: closing hosted picker now aborts active chunk fetch and prevents subsequent chunks/completion from starting; staged chunks remain resumable. Hashing or completion already underway may finish. Commit 7ecaeafc04b8c3a5b61a443d2ec51906d4fdb77a. No tests run or edited.


v2.1.10.70 — F-03 follow-up: native tile entries now own AbortControllers; LRU eviction and viewer cleanup abort pending authenticated fetches and revoke pending Blob URLs, while normal image loads remain unchanged. Server work already started may finish. Commit 64a6d33f803a02a47ed442f064714d89c5f22811. Existing GitHub CI runs independently; no test files modified.


F-03 closure follow-up: native dialog close event (including Escape) now invokes ntClearTileCache instead of directly clearing the Map, ensuring pending fetch cancellation and Blob cleanup on implicit closure. Commit d4502d22121906be0a2d981132f8e7a23db4ec46. CI validation pending; no test files modified.


F-01 download follow-up: remove direct unauthenticated anchor fallback from downloadProtected so fresh hosted sessions prompt/retry via fetchWithHostedAuth. Desktop downloads now also buffer the response as a Blob, which increases memory use for large ZIPs; streaming download design remains pending. Commit d549ff0db3963a0d96514df354bc01622d35a56c. CI validation pending; no test files modified.


F-01/F-02/F-03 adjacent verification: authenticated fetch previously converted AbortError to server connectivity failure and could retry after cancellation during token entry. Preserve cancellation errors and check signal before authentication retry. Shared token prompt itself is not cancelled. Commit 08a981df8dec1b0279849ebbb796b7808413bb67. CI pending; no test files modified.


F-02 follow-up: verified chunk cancellation already exists but incremental SHA-256 hashing continued after picker closure. Pass existing AbortSignal into hashing and check before/after each 4 MiB read and before padding; suppress detached dialog error updates. Current read/block may finish; server finalization unchanged. Commit fcb8dede83b3dc677162b627a9d6329835598b2a. CI pending; no test files modified.


F-02 connected-component review: inspected browser resume flow and chunked_uploads.py status/manifest/finalization contract. Resume key previously used only content digest, permitting identical content with different filenames to reuse the wrong destination. Key now includes filename, validates status filename/size, checks cancellation before session creation and tolerates blocked localStorage writes. Old digest-only resume keys are not migrated; abandoned staging follows existing retention. Commit 48de3cbe7cf7a0a7e753276f3f141dd62c3f9640. CI pending; no test files modified.


F-04 partial: Label Inspector frontend now validates dataset-specific nonnegative integer class indices and matching display-name coverage rather than requiring exactly 41 classes. Existing canonical datasets remain supported; training/inference taxonomy restrictions unchanged. OBB rotation and historical run reopening remain separate. Commit: fa5df188660a885e6d2ed46b1c0fe3ffb5132ed3. Runtime tests pending.


F-04 OBB rotation: added undoable ±5 degree toolbar controls in Label Inspector, rotating about centroid in pixel coordinates and rejecting out-of-bounds results without clipping. Existing label serialization and save API reused. Commit e0da4ce3b451c5f0640363662473d64d050b3774. Runtime tests not executed; historical run reopening remains pending. Scheduled test run overdue.


F-04 historical reopening: added Open previous run by completed inference job ID, using shared result bootstrap and existing authenticated paginated review endpoints. Pending edits block reopening. Commit 189a36c3f13bbaef5ddedaa6a547e50ce95968b8. Job ID entry is manual; history selector and runtime validation remain pending. No tests executed; scheduled tests overdue.


F-04 history selector: completed default-project inference jobs can be selected and refreshed, replacing manual ID entry (eb45b5870a70e4adff480b5cc19c9733c70c9da5). User revised testing schedule: defer tests and test-suite updates until 50 completed implementations from the history-selector checkpoint; count 1/50. Runtime validation pending.


F-01: authenticated ZIP downloads stream response.body directly into a user-selected file via File System Access API where supported; unsupported/permission-restricted browsers retain authenticated Blob fallback. Picker cancellation stops before network request; writable creation failure cancels response body. Commit b0b3d0f9d110143b3fb37bb8f9c9b885d30e41b5. Testing deferred, count 2/50. Runtime validation pending.


M-04 (3/50): expose opt-in class-agnostic orthomosaic deduplication through DetectRequest, worker configuration and Detect & Review checkbox. Default remains class-aware; raw-frame consensus and AI action defaults unchanged. No tests run or edited.


M-04 (4/50): Make Dataset UI now exposes optional grayscale mirror for single and folder builds; only show grayscale training shortcut when mirror exists. Default off; disk budgeting remains pending. No tests run or edited.


M-04 (5/50): grayscale mirror checks destination volume capacity before staging, estimates re-encoded image size from dimensions, includes overhead and 64 MiB reserve, rechecks free space per file. Existing unchanged mirrors skip budgeting; staging cleanup retained. Estimate conservative, not a disk reservation; existing dataset builder rolls back newly created original if requested mirror fails. No tests run or edited.


B-16 (6/50): annotated JPEG renderer now rejects dimensions above libjpeg's 65,500-pixel per-axis limit before full raster read and embedded metadata extraction. No resizing or coordinate changes; oversized source export fails explicitly. Large pixel-count memory budgeting and tiled JPEG export remain separate. No tests run or edited.


Regression reconciliation (user authorized test updates): addressed all 17 reported Ubuntu Python 3.12 failures by source inspection and committed corrections. Taxonomy test ordering 4035bc5/cad4094; grayscale opt-in 8e434e8; config fixtures ef0e1f9; worker ownership fixtures 417ed0d; persisted pixel crop fixture 6a74ced; transactional installer assertions c72f4c8; single-pass VLM assertions 186c2ba. Actual release marker mismatch fixed in dataset_builder.py 6874b43 and seven Windows launchers/installers ccb5c9d, d3cf95d, 62468af, b498b73, 5da630b, 03befd2, 5d30a0e. No independent runtime execution performed; passing status not established. Full source audit, dedicated YOLO runtime and dependency vulnerability remediation remain pending. M-02 deferred; taxonomy unchanged. User requested independent source audit rather than reliance on CI.


H-01 follow-up: cross-filesystem upload storage rejected at router startup (4163311). Windows orphan cleanup already exists in current source; do not duplicate. Runtime validation pending. Original uploads retained. Next H-02 cgroup inspection.


**User decision (2026-12-14): M-01 is not required.** Skip remaining M-01 work; retain existing implementations and the canonical 41-class taxonomy unchanged. Continue H-series fixes.


**User decision (2026-12-14): M-02 is not required.** Skip all remaining M-02 preprocessing/modality enhancements; retain existing implementations and thermal preprocessing defaults. M-01 also remains not required. Continue applicable H-series work.


H-series follow-up: H-01 same-filesystem startup guard (4163311), existing Windows orphan cleanup verified; H-02 nested CPU quotas (c89bbae) and custom mount discovery (ffeb3f5); H-03 cached JSON replay/disconnect handling (0599fb7); H-04 root-owned container source (a812c0e). Runtime tests and Docker build remain unverified. Next H-05 retention inspection. M-01/M-02 not required per user.


H-05 follow-up: reject linked ancestors for dataset, Co-Pilot, evidence and reviewed ZIP retention roots (35d0157). No original imagery deletion authorized. H-01–H-05 source follow-ups committed; runtime validation remains pending. M-01 and M-02 excluded by user.


### Manual PDF re-audit follow-up
B-02 reader cleanup verified after executor shutdown; bounded producer join still needs lifecycle review. B-03 cross-track and component guards present. B-04 four raw-result accessor calls present; B-05 authoritative detection rehydration present, export trace pending. H-03 malformed JSON handling f7304d4 and regression tests 5649dfc; B-01/H-03 headerless JSON guard 427149c and regression c5faa95 preserve explicit raw streaming routes. Runtime results pending. Relative path consumers still require inspection. M-01/M-02 enhancements remain excluded by user direction.


Section 7 cleanup: removed unused ONNXRuntimeOBBAdapter.close output-name cache assignment; actual detector-owned cache initialization, reads and cleanup remain intact. Commit 011aeeba19395287d147a9d23dd4e283b0f76769. Static inspection only; tests not executed. Remaining Section 7 items pending reconciliation.


Section 7.2: legacy create_app(worker_mode=True) now delegates directly to create_inference_runtime; removed mock HTTP classes and redundant conditional API/router construction. Existing worker runtime and desktop/hosted API paths retained. Commit d88d02f7efe9738ec0d8e8fc80719839d0c0235d. Fake host decorators remain pending caller verification; runtime tests not executed.


Section 7.2 follow-up: removed fake HTTP decorators and include_router from HeadlessWorkerHost (7d754cb); updated connected worker runtime regression test (49244ec) to assert state/version and absence of HTTP methods. Inspected inference and training worker entry points; runtime tests and exhaustive repository caller scan remain unverified. Next: Section 7.3 API modularization.


Section 7.3.1: extracted backup/restore/support endpoints into routes/maintenance.py (e0f8381, fe55b97). Manually verified route URLs, request annotation, lock identity, streaming limits, error handling and cleanup. Existing backup integration tests use unchanged HTTP endpoints; no test changes required for those inspected. Runtime execution and broader caller inspection pending. Next: further independent API router extraction.


Section 7.3.2: extracted ONNX provider, AI integration and MCP status endpoints into routes/system_integrations.py (df3a96b, 8548958). Adjusted package-root depth for installer discovery; retained desktop restrictions and request typing. Inspected MCP, ONNX provider, AI provider security and API workflow tests; no affected patch targets found in those files. Runtime tests and exhaustive caller inspection pending. Next: additional API extraction.


Section 7.3.3: extracted five negative-sample management endpoints (cc6d75c, 043c23d). Verified shared store factory remains available to four training/dataset consumers; inspected hard-negative mining, normalization and API workflow tests, with no affected references found. Runtime tests and exhaustive caller inspection pending. Next: further API modularization.


### Mandatory implementation workflow
For every remaining audit implementation, inspect connected backend/frontend consumers, imports, shared state, security boundaries and affected tests before and after editing. Resolve discovered regressions and update affected components in the same implementation cycle; do not defer known issues. Preserve desktop/hosted compatibility and existing taxonomy. Record actual validation results and any unresolved limitations; never equate source inspection with passing runtime tests.


Section 7.3.4: extracted canonical class metadata and defect guidance endpoints into routes/detection_metadata.py (c6a5be5, a859118). Preserved query constraints, class map, response fields and errors; no taxonomy changes. Inspected related defect reference/taxonomy tests and API workflow/UI entry files. Runtime tests and exhaustive frontend caller inspection pending.


Section 7.3.5: extracted dataset make/make-folder endpoints into routes/dataset_build.py (1dbe218, 59afd6b); preserved all builder arguments, technology folder and optional grayscale mirror behavior. Removed unused exception imports. Inspected batch dataset, grayscale and API workflow tests. Runtime and exhaustive frontend verification pending.


Section 7.3.6: extracted ONNX export endpoint into routes/onnx_export.py (6435e43, 9facf72). Injected existing app state, store, settings, app home and training snapshot; preserved shared locks, model registry, taxonomy and rollback behavior. Inspected ONNX provider and API workflow test references. Runtime tests and exhaustive consumer verification pending.


Section 7.3.7: extracted live training metrics, training-run listing and historical run metrics endpoints into routes/training_metrics.py (a011952, d384511). Injected existing settings, training snapshot and configured-runs resolver; retained path containment checks and existing response/error contracts. Inspected training live-metrics, installation persistence, API modularization and request-injection tests. Runtime tests and exhaustive frontend caller verification pending.


Section 7.3.8: extracted image preview and native-pixel raster tile endpoints into routes/raster_preview.py (57795a8, 111cbd8). Preserved run-linked asset checks, symlink rejection, raster cache ownership, palette nearest-neighbor resampling, tile bounds, response headers and existing route URLs. Inspected API workflow native-tile tests and palette/display parity tests; runtime tests and exhaustive frontend caller verification pending.


Section 7.3.9: extracted detection review, exclude, undo, geometry/class editing, run lineage and manually reviewed missed-issue dataset endpoints into routes/detection_actions.py (782b8d1, 88a3ef0). Connected-component inspection found an existing routes/detection_review.py module with a different build_router signature; avoided collision by using a distinct actions module and corrected API registration before proceeding. Existing review endpoint workflow tests remain on unchanged URLs. Runtime tests and exhaustive frontend caller checks pending.


Section 7.3.9 duplicate/regression audit follow-up: confirmed detection_actions.py owns mutation endpoints while the pre-existing detection_review.py owns GET listing/summary/page endpoints; no overlapping path+HTTP-method registrations were found in these two modules. Removed the now-unused list_review_dataset_yamls import and orphaned api.py _borrow_raster helper (4469851). Found and fixed a real extraction regression: AI Co-Pilot add_detection still called the removed endpoint-local add_reviewed_missed_issue function. Shared its implementation as save_reviewed_missed_issue in detection_actions.py (a846a7f) and updated the Co-Pilot caller (3455d79). API no longer defines the extracted action endpoints. Test files were inspected but left unchanged; runtime tests were not run. Further full-app route collision and desktop/hosted integration validation remain pending.


Section 7.3.10: extracted Co-Pilot attachment upload and delete endpoints into routes/copilot_support.py (85e147c, 04b5fe1). Injected app_home, shared attachment-sweep callback and store; retained extension allowlist, 512 MiB streaming cap, empty-file rejection, symlink/path-boundary checks, cleanup on failure, retention sweep and existing URL contracts. Verified the old upload/delete handlers were removed from api.py and route paths are unique within the extracted module. Conversation retrieval remains in api.py (not part of this extraction). Frontend code search returned no indexed matches, so frontend callers were not exhaustively verified. Tests were not modified or run per standing instruction. Desktop/hosted integration runtime validation remains pending.


### Cross-audit regression sweep after Section 7.3.10
Manually revisited prior extracted routers and the connected API wiring rather than proceeding directly to another extraction. Found and fixed a runtime NameError in routes/raster_preview.py: Path was used by preview/tile handlers but not imported (47a42b0). Found an unnecessary injected SQLite store parameter in routes/copilot_support.py; removed it and its API registration argument (9e1fa97, ed9c4fa), since the attachment routes use app_home and the sweep callback only. Rechecked the extracted route definitions, builder signatures, imports and shared dependencies for dataset_build, detection_metadata, negative_samples, onnx_export, training_metrics, raster_preview, detection_actions, detection_review, system_integrations and copilot_support. No runtime tests were run and the full application route table was not instantiated; duplicate-path checks remain source-level only. Frontend search is not authoritative because GitHub code search returned no indexed matches. Next: complete cross-router route-collision audit and continue Section 7 only where extraction/removal materially reduces complexity.


### Section 7.3.11 — Cross-extraction cleanup and regression review
Reviewed the prior extracted route modules and API registrations, focusing on import ownership, builder signatures, shared state and duplicate work. Confirmed raster_preview._borrow_raster is intentionally used to borrow the thread-local cached GDAL handle without closing it; it is not dead code. Removed the redundant inner BytesIO import in raster_preview.py (5a2af6b). Corrected stale copilot_support.py module and builder docstrings after confirming that this module owns attachment upload/deletion only, not conversation retrieval (e6737bf). The previous raster Path import regression (47a42b0), Co-Pilot store injection cleanup (9e1fa97, ed9c4fa), and AI add_detection shared-helper correction (a846a7f, 3455d79) remain present in the inspected source. No new route extraction was justified by this pass. Static source review only: a live FastAPI application route-table collision audit, runtime tests, desktop/hosted startup checks and complete frontend caller verification have not been performed. Existing tests were not edited or run.


### H-series cross-audit continuation (2026-12-14)
Manually rechecked H-01 through H-05 implementation paths and connected modules. H-01: confirmed persistent-volume .spool, fsync + atomic os.replace into staging, same-filesystem startup guard, per-session cross-process lock, creator-PID orphan cleanup and TTL cleanup. Removed unused _publish_spooled_chunk helper; live path uses os.replace directly (commit ff292b7). H-02: rechecked Linux affinity and cgroup v1/v2 quota traversal plus mountinfo discovery; explicit thread settings remain authoritative. H-03: rechecked bounded JSON request streaming, declared/actual 16 MiB caps, headerless raw-body exceptions and Starlette receive replay comments; runtime behavior remains unverified. H-04: rechecked Linux preflight file filtering, DRONETHERMO_DATA precedence, root-owned Docker source, non-root runtime and /data volume; Docker build/startup not run. H-05: found that cleanup_managed_artifacts resolved app_home before checking whether the supplied root itself was a symlink/reparse point. Added a real-directory/non-linked-root guard before resolving or reading store references (commit f62e612); inspected tests/test_managed_retention.py call patterns for compatibility. No tests were run or modified. H-01/H-05 source corrections are committed; H-02/H-03/H-04 source review completed but platform/runtime acceptance remains pending. Do not mark H-01–H-05 fully verified until tests, Windows checks and Linux/Docker checks are executed.


### H-series acceptance audit — H-04 Compose volume correction (2026-12-14)
Independent deployment review found that Dockerfile provisions `/data` for UID/GID 10001 and runs the application non-root, but the default Compose bind mount `./solarpv-data:/data` can overlay that ownership with a root-owned host directory. Fresh deployments could therefore fail when SQLite/log/cache directories are created. Replaced the default bind mount with a named Docker volume (`solarpv_data`, optionally renamed with `SOLARPV_DATA_VOLUME`) so Docker initializes it from the image's correctly owned `/data` directory. Added an explicit, backup-first migration procedure for existing bind-mounted data; no existing data is automatically deleted or migrated. Commits: `32bfb82d8e3dab0f65244865bbc607dd9d0c0f47` (Compose) and `42f0237843de9215ed80a8fb6f1724870c9bd393` (deployment documentation). Static configuration review only; Docker build/startup and volume write validation have not been run. H-04 remains acceptance-pending until container runtime validation. H-01/H-02/H-03/H-05 runtime and platform checks also remain pending. Tests remain deferred under the 50-implementation checkpoint.


### H-series acceptance continuation — route and retention cross-check (2026-12-14)
Re-read current H-01/H-02/H-03/H-05 implementation modules and connected callers. Static route-decorator scan covered all 19 `thermoai/routes/*.py` modules: 69 declared route decorators, no duplicate HTTP-method/path pairs within those extracted routers. This is source-level evidence only; it does not instantiate FastAPI or include every `app`-decorated handler, so it is not a substitute for the live route-table check. Reconfirmed the Co-Pilot attachment sweep caller rejects linked `cache` and attachment roots before calling `sweep_attachments`; upload/delete route builders also reject linked cache/attachment directories. Re-read `cleanup_managed_artifacts` reference collection and deletion guards; no additional source correction justified by this pass. Rechecked deployment preflight's real-directory write probes, SQLite create/insert/integrity/close path, taxonomy compatibility checks and optional provider reporting. Runtime/OS checks remain outstanding. No tests were run or edited, consistent with the current testing deferral. H-01–H-05 remain acceptance-pending.


### H-series acceptance continuation — upload lock and middleware lifecycle review (2026-12-14)
Inspected the current chunk-upload cross-process lock implementation and its start/chunk/status/complete/cleanup callers. Confirmed thread-lock reference counts are released in `finally`; POSIX `flock` and Windows `msvcrt` paths release descriptors in `finally`; lock files are opened with no-follow where supported and checked for regular-file identity; chunk handlers re-read the manifest after acquiring the session lock; cleanup rechecks expiry while holding the same lock; spool writes are bounded to 1 MiB batches, disk-backed, flushed/fsynced, and promoted only after same-filesystem validation. Rechecked hosted middleware's raw-body exemptions against the exact upload and attachment route shapes, JSON declared/streamed size caps and body replay contract. No additional source change justified by this pass. Static inspection cannot prove Windows locking semantics or ASGI disconnect/replay behaviour; do not treat this as runtime acceptance. Existing test deferral remains in force; tests were neither edited nor executed. H-01–H-05 remain acceptance-pending.


### 2026-12-14 — B/F/H manual source and connected-component audit continuation
B-16 follow-up: annotated JPEG full-frame export now estimates source decode, per-band masks, conversion intermediates, RGB and Pillow canvas working memory before metadata/pixel allocation; rejects estimates above 512 MiB without resizing or changing OBB coordinates. Commits 7200631cc02113700a8670adafac1acab6a41351 and a97c493d76d0fc3aafbcbf43b0556b13549b0389. BigTIFF metadata fallback still cannot verify embedded camera metadata; tiled JPEG export and runtime memory profiling remain open.

F-02 follow-up: hosted chunked uploads accept CSV/TXT/XML/XMP calibration/POS sidecars with 64 MiB, UTF-8, non-empty and NUL-byte checks; hosted file picker exposes those types. Commits 8e2212d56f4df6eb89b3575fb1fd5621b331ee2f, 85c6497fd919896539e806617c842141ce8dc527 and 34a1019b7bf4dcc73cdfcc9a5587185ad92135b5. Raw-folder browser upload/grouping is still pending; already-hosted folders remain selectable. Existing semantic calibration parsers remain authoritative.

Manual connected-component review: re-read defect stitching, OBB geometry, inference tile-reader lifecycle, raster preview, detection actions, Co-Pilot support, negative-sample routes, chunk-upload lifecycle, retention and SSE/middleware. Component-wide cross-track checks and unique source-tile constraints remain present; no duplicate review mutation route found in the extracted route modules inspected. B-02 GDAL reader handles are closed by their producer after executor shutdown; the 0.5-second join only bounds the caller's wait and does not close those handles. No further safe code correction identified in these inspected components. This is static review, not a live FastAPI route-table or runtime test.

H-01–H-05 source-level recheck: spool/atomic promotion/lock lifecycle, cgroup quota-aware ONNX defaults, JSON body caps/replay, Linux deployment preflight and named-volume non-root Docker setup, and managed retention guards remain present. H findings remain acceptance-pending until Windows/POSIX locking, ASGI disconnect/replay, Linux cgroup, Docker build/startup/volume write and concurrent cleanup are executed. Tests were not run or edited.

Testing checkpoint: 8/50 since the F-04 history-selector baseline (was 6/50). Do not run or modify tests before 50. Remaining B/F/H work is explicitly separated into source implementation gaps and platform/runtime acceptance; do not mark B/F/H fully closed while raw-folder uploads, tiled JPEG, BigTIFF camera metadata verification or runtime acceptance remain open. M-01/M-02 remain not required; preserve the canonical 41-class taxonomy and thermal preprocessing defaults.


### 2026-12-14 — F-series connected-consumer regression fixes
F-02 fresh-session regression fixed: choosePath() previously chose the hosted picker only when a bearer token was already cached; a first-time hosted session could attempt the forbidden desktop tkinter browse endpoint. It now probes the hosted file endpoint through fetchWithHostedAuth(), prompting/retrying before opening the hosted picker, and falls back to native browse only for the explicit desktop-mode 404. Commit 927e40bdb41f6db16cdc35d22f55e12afeb62e3e.

F-04 Detect & Review OBB rotation added: ±5° controls rotate model detections in source-pixel coordinates, reject out-of-bounds geometry, and use the existing edit persistence path. Manual missed-issue drawings are excluded. Commit a89a4009e9d023edac1103a7410e591a480f1876. Browser runtime validation pending.

F-06 connected geometry guards: review canvas skips malformed polygons, OBB handles render only for four-corner geometry, invalid selection/initial zoom is guarded, and visible-page snapshots no longer throw while copying malformed polygon records. Commits 9d40e74e8a924dec0c8e7c1b9bdd80a0c34592ea, 8875a068a0736d2a390cbe04dfab725f43cfcdf6 and e745553572349f297ee75cd3735fbc31ce04d4eb. No tests or browser runtime executed.

Testing checkpoint: 11/50 since the F-04 history-selector baseline (was 8/50). Do not run or modify tests before 50. F-02 raw-folder browser upload/grouping remains pending; CSV/TXT/XML/XMP calibration sidecar upload is implemented. Runtime acceptance remains distinct from source implementation.


F-05 Co-Pilot start_detection approval now switches to Detect & Review, monitors durable SSE events on desktop with authenticated status-poll fallback for hosted/disconnected sessions, then reopens the completed result through the existing historical-run selector workflow. Non-completed terminal states are reported; no existing unsaved review is overwritten. Commit 8563c3edeb420997bdf35dc6f7663910df4723ae. No browser runtime or tests executed. Testing checkpoint: 12/50.


F-05 cancellation follow-up: Co-Pilot monitoring now sets the active inference job ID and enables the existing safe-cancel control while the job is running; the button is disabled/reset when monitoring exits. Commit 4079551ee423b0f793cf66af254862a3b8d0b6f1. No browser runtime or tests executed; checkpoint remains 12/50.

### 2026-12-14 — B-16 / F-02 implementation and H-series live acceptance harness

**B-16 — tiled annotated JPEG export:** replaced the full-frame Pillow canvas path with 1,024-pixel raster windows written to a temporary tiled GeoTIFF, then streamed through GDAL's JPEG CreateCopy path. OBB records are indexed only into intersecting tiles, avoiding a full detection scan for every tile. JPEG APP metadata is copied as bounded segments; EXIF, ICC and XMP are kept in their proper APP segments, and JFIF DPI is preserved when available. Source pixel coordinates are not rescaled. This removes the prior full-frame RGB/Pillow canvas allocation, although GDAL may still use internal codec buffers and peak memory has not yet been profiled. BigTIFF parsing now reads nested EXIF/GPS/Interop IFDs via tifffile and serializes them into JPEG EXIF; the nested pointer reader was corrected to use decoded IFD offsets, not TiffTag.valueoffset. BigTIFF metadata verification is now fail-closed rather than silently reporting success when parsing fails. Commits include tiled export [7062769](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/7062769b92f45cd92658be3ff24d80ce5ba9ab45), BigTIFF IFD handling [b4586bc](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/b4586bcbc4a78f7b9d3cedbcaf575df463733460), plus intermediate metadata/rational/APP marker corrections. BigTIFF fixture-based metadata round-trip verification and actual large-image export profiling remain acceptance tasks; do not call B-16 fully verified yet.

**F-02 — browser raw-folder upload and grouping:** hosted picker now accepts a local directory selection using webkitdirectory, preserves relative paths and original basenames, uploads files sequentially through the existing resumable chunk protocol, SHA-256 verification, status paging and cancellation signal. Added .pos sidecars to the existing calibration text allowlist and browser file filter. The server creates safe relative directories under the managed completion root, rejects traversal/reserved names/symlink and non-directory collisions, publishes files atomically without overwriting different content, and allows idempotent same-content retries. Completion responses include the top-level uploaded folder path so the hosted picker can continue from the grouped directory. COG output recovery after an interrupted completion is guarded. Commits: [folder upload UI](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/113b8a026ecb2ab71eb3ebe1bc12f58af9017531), [atomic no-overwrite publication](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/238af19171325b53906e10eee390e3c857d77578), [POS server support](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/b7ff03f60edff4a95609f8d8dc9e45a50533adab), [POS picker support](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/fa2a5daccf0db6bb38b35b1ed0ed163e5e300030). Browser interaction and multi-file resume/cancel remain subject to runtime execution.

**H-series and full application acceptance:** added thermoai/runtime_acceptance.py and deployment_preflight.py --runtime/--docker. The hosted ASGI harness constructs the real FastAPI app, enumerates live method/path registrations, generates OpenAPI, checks middleware JSON body replay and outside-root rejection, runs POSIX/Windows native session locking, exercises cgroup CPU budget discovery on Linux, uploads POS/folder files through real chunk routes, checks grouping/basename preservation, traversal rejection, idempotent retry/no-overwrite behavior, and verifies hosted picker listing. Docker mode builds the production image, starts it with a named /data volume, verifies health, non-root UID 10001 writes, restart and volume persistence. Added CI runtime execution on Windows and Linux plus a dedicated Docker runtime job. Commits: [live acceptance harness](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/d972fa45e219c5d936ac32fe05e1302fb56eb860), [CLI integration](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/7b116b65b0a0e347a0f91417e0ed592930800058), [Windows/POSIX/Docker CI jobs](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/6cb6590f1ee609f42c8b1da96fef8bf46e9e5691). The push workflow was observed queued/in progress, but no completed job results have been inspected yet. H-01–H-05 remain acceptance-pending until Windows, Linux and Docker job results pass; Docker/cgroup behavior is not claimed verified based on source code alone.

**Regression corrections during this pass:** corrected a BigTIFF nested IFD pointer mistake (TiffTag.valueoffset is the field location, not the pointed IFD address); fixed upload path handling to retain source basenames and prevent overwrite; made Windows lock contention return retryable HTTP 503 instead of an unhandled OS error; and handled ASGI ClientDisconnect explicitly. The folder-upload JavaScript skipped-file counter was corrected from const to let. No test files were modified. The existing test suite was not manually invoked; push-triggered GitHub Actions status is tracked separately. Existing implementation checkpoint remains 12/50 unless the project register defines these as separately counted implementations.

**Still open after this pass:** (1) inspect Windows/Linux/Docker CI job logs and resolve any runtime failures; (2) create or use real BigTIFF fixtures with EXIF/GPS/Interop/XMP/ICC tags and verify exact metadata inventory/round-trip; (3) run large raster export under measured memory limits and inspect JPEG validity, dimensions, overlays and metadata; (4) verify multi-file browser folder upload/resume/cancel in an actual browser; (5) exercise concurrent upload completion/retention cleanup and POSIX/Windows lock contention. Do not mark the audit closed until these checks are complete.


### Demo installer correction
Same-version source refresh now stages and replaces the versioned application source instead of trusting the version marker alone (commit 1116c03d902c51a1d802df318b559bb37ef4f1f8). Persistent data and dependency installation behavior are unchanged. Windows execution remains to be verified.


### Connected-component regression follow-up
Windows restore: maintenance route connections now explicitly close (06fbfef); WAL checkpoint precedes rollback snapshot (83bd771). Docker acceptance rediscovers the published port after restart (22fece6). Cryptography constraint updated (94a04a2). Latest full run before these fixes still failed Windows restore, Docker acceptance and dependency audits. New run unverified. Remaining Section 7 consolidation and Torch/Pillow/filelock compatibility are open.


### 2026-12-14 — v2.1.10.71 security and Windows runtime continuation
- Reviewed commit eeeda621 CI and security jobs: Linux Python 3.10/3.12, Docker, static quality, YOLO26 and live hosted route/ASGI/upload checks passed. Windows live runtime failed when an application JSONL log handle outlived the TemporaryDirectory used for acceptance. The acceptance harness now unregisters/closes its own per-process temporary log handlers before directory removal (59c55ae). A fresh Windows CI pass is required.
- Dependency audit found PyTorch 2.9.1, Pillow 12.3.0 and filelock 4.1.0 advisories. Application requirements updated to PyTorch 2.14.1, Pillow >=13,<14 and filelock >=4.3,<5. Python >=3.11 is now required because the patched Pillow and filelock lines do not support Python 3.10. Windows discovery, launcher dependency revision, training/localization scripts, security and CI Python versions were updated together. Torch still uses CPU or NVIDIA cu126/cu130; cu128 wheel selection removed. No TensorRT installation was introduced.
- v2.1.10.71 package workflow now writes the requested versioned source archive only after Windows/Linux, Docker, YOLO and static checks pass. Runtime verification on the newly modified build, hardware CUDA/DirectML, Python 3.10 migration and installer execution on a real Windows desktop remain open until verified. No scanner finding was hidden, ignored or treated as passed.
- Section 7 complete line-by-line optimization/dead-code and full connected-component audit still requires additional review. Do not label all Section 7 defects closed from these dependency patches. Historical release audit files are unchanged.


### Section 7 review checkpoint — v2.1.10.71
- Removed four unused, UI-only settings schema entries: DETECTION.TileOverlap, DETECTION.UseCache, DETECTION.SaveDetectionInput and PATHS.ReviewExportFolder. GENERAL.TileOverlapPct remains the authoritative active overlap control. Old saved JSON keys are ignored when loading the current schema, not deleted from user files. Added regression assertions in tests/test_settings_labels.py (d5c0fdc, eaf60e7).
- Re-examined earlier PDF Section 7 candidates against current implementation: worker_host.py is a real headless service-state holder, not fake route decorators; api.py worker_mode dispatch still supports backward-compatible headless runtime. onnx_detector._output_names_cache remains read by inference and must not be deleted. retention.py prior claimed unreachable lines now contain active Co-Pilot cleanup; TRAINING.TrainDevice remains used to override Device. Those claims are superseded by the current source; no corresponding destructive removal.
- Windows Python discovery had redundant Python311 entries after raising the minimum supported interpreter; duplicate entries removed without eliminating 3.12/3.13 discovery (90d807f).
- Remaining Section 7 design decisions requiring migration and broader runtime acceptance: consolidation of independent SQLite ledgers and backup scope, redesign of disk-local AI secret encryption, AI Co-Pilot production feature gating, large historical repository asset archiving, and further extracted-router analysis. These are NOT marked completed. New CI/security validation is required; repeated pushes cancel previous runs.


### Continued manual audit — 2026-12-14
- 97504ae: fresh-process Torch verification after reinstall/fallback.
- 8d8a9e5, 6746e38, 1aa1f75: junction-aware discovery, worker database boundary validation before mkdir, reuse filesystem stat identity.
- 4ca05b1: verified credential reads and exclusive temporary files.
- 71ca1bd: raster cache identity and shared cleanup; 53bf058: reject non-regular training signals.
- These are source-reviewed fixes, not runtime acceptance claims. Full repository duplication review and runtime verification remain open; CI runs independently.


### Latest continuation checkpoint — v2.1.10.71 (2026-12-14)

Resume on main. Latest code checkpoint 19665f5477443b4ad85ed018cbd2575ec7df29a5. The user requests continuous manual line-by-line audit of all components and connected callers, fixing confirmed defects, regressions, duplication, runtime errors and worthwhile efficiency/feature improvements without waiting for individual approval. Preserve desktop/hosted compatibility, 41 classes, thermal preprocessing defaults, folder-aware mask and all three spatial-aware masks, including their supervision/loss algorithms. M-01/M-02 excluded. Do not claim full acceptance from source inspection. GitHub workflows run independently; pushes can cancel earlier runs.

#### Source changes since previous checkpoint (commit references)
- Installer: 01da8fe validates fresh Torch probe; b5ff842 adds probe test. 77089cf improves discovery filtering/order; 812e329 filesystem stat cleanup.
- Training control: c0722ae marker stat reuse, cancellation priority and pause/resume race; 70e559c tests.
- Thermal/raster: c81a4b9 iterable contrast, a63c157 tiling checks, 18d78f6 display profile cache, 8c5eadc explicit channel layout, d223cb6 tests, 9314935 preview alpha. 7f7911f thumbnails before copying and lossless PNG level 3 tiles (larger output possible; preview resampling may differ).
- Workers: abc234a owner/pipe cleanup, 685eed9 nullable progress/kind/owner checks, 4d48288 and 1271404 tests, fbf8fff and 832498e database alias/path checks, 65387cb native path equality.
- Backup/filesystem: 6c9377b nested connection cleanup and extraction size checks; b92decd validate generated archive against restore rules; 6d888d9 source connection cleanup; 1eefcfc owned partial copy cleanup (identity check does not eliminate all filesystem races).
- Dataset/georeference: fadb0c1 affine/CRS checks source-reviewed, GDAL round-trip pending; 50d0680 lossless PNG compression level 3, potentially larger files. Dataset staging/promotion already protects against incomplete published datasets.
- Metrics: 40b20a4 browser CSV download; 8c8395a finite numeric handling; 8f2e355 positional loss labels; 314d922 share links, 4b1cc27 browser share/revoke/copy; d14fdc1 CSV share introduced malformed declaration/duplicate source, corrected by d1c4637 (supersedes intermediate d469787). 5f848e3 exclusive telemetry temp files; afbdb7e missing batch index and progress clamp. 4b56522 epoch CSV identity cache (16 entries, 8 MiB file limit), incomplete rows and verified reads; 431f1f9 host/cgroup memory budget; 938b492 chart redraw/selection improvements; 9c3e50d summary-only histories. 826e477 browser CSV header protection; e86473a application token redaction; 79bcda5 disables duplicate raw Uvicorn access logs in both launcher modes; 19665f5 monotonic share expiry, directory identity, token format, revocation recheck and CSV header safety. Share links are process-local, one hour, maximum 128; restart invalidates them. External proxy logging still needs attention.
- Latest known earlier security workflow 49166786746 passed at d63c41e; CI 49166786770 had Linux version-consistency failure (509 passed, 1 failed, 2 skipped on each Linux job), Docker runtime health/persistence passed but version check failed, Windows cancelled, YOLO/static passed. d550e28 and e3923c9 corrected version/Python preflight markers. Later head workflow status not verified. Do not extrapolate earlier passes to current main.

#### Outstanding register (candidates, not all confirmed defects)
P01 VRAM-aware batch sizing; P02 CUDA AMP validation (preserve explicit settings/default until safe); P03 prefetch before iterator creation; P04 memory-aware workers; P05 validation memory; P06 telemetry runtime/concurrency and actual Ultralytics batch fields; P07 historical selection source guards verified, browser runtime pending; P08 browser/server CSV header guards implemented, test numeric/string values and injection; P09 share security source fixes implemented, endpoint/auth/concurrency tests pending; P10 read-only MCP metrics tools NOT implemented; P11 external proxy/support bundle token logging; P12 secret rotation crash/concurrency; P13 worker snapshot persistence races; P14 backup I/O efficiency; P15 upload resume efficiency; P16 historical asset archiving; P17 SQLite ledger/backup migration; P18 Co-Pilot feature gating; P19 installer edge cases; P20 verified filesystem helper callers.

#### Next action
P10: inspect thermoai/mcp_server.py SolarPVApiClient.request and SolarPVMCPService, _select sanitization, tests/test_mcp_server.py. Add read-only list training runs, live metrics, selected historical metrics tools. Client currently rejects '?' and arbitrary query strings; retain path restrictions and allow only separately encoded validated run_name on exact GET /api/v1/train/metrics. Preserve 2 MiB response cap, authentication and path-free explicit field allowlists. Bound returned history and clearly report truncation; no credentials or metadata. No new P10 commit yet. Then P11–P20 and broader audit; P01–P05 only if safe without protected algorithm changes.

#### Required regression recheck
Inspect actual source of recent string-replacement commits, especially training.py cache/summary imports, types and epoch count, web/index.html chart guard scope and JS syntax, metrics API compilation, telemetry callback fields. Verify connected tests and actual runtime, not just successful GitHub writes. B-16 BigTIFF fixture/large JPEG memory; F-02 real browser upload/resume/cancel; H-series Windows/Linux/ASGI/cgroup/Docker; georeference round-trip; backup restore; installer execution; current security and CI workflows. Full Section 7 and repository-wide line-by-line audit not certified. No verified release ZIP available yet. Historical 12/50 checkpoint is stale; reconcile testing register with subsequent test commits and user authorization for runtime verification. Update implementation log and handover as work progresses. Deliver SolarPV_v2.1.10.71.zip only after verifying artifact exists.


### Continuation checkpoint — P10/P11 (2026-12-14)
This section supersedes the previous next-action and P10 status. The user initially skipped P10, then explicitly requested implementation.
- ab80bd85271bd6a5bfaa493ac8d268242607cf40: Co-Pilot attachment upload cleanup on disconnect, cancellation and failure; successful files retained, filesystem error details hidden. Cleanup is best-effort; verify metadata ownership, atomic publication and disconnect tests.
- cc84d48fdeb54d7527e05def10d642a3c7ff9916: P11 diagnostics redacts metrics share tokens in messages, exceptions and historical support-bundle logs; preserves complete first log record and discards potentially truncated first record. External reverse-proxy access logs and runtime regression checks remain open.
- 4f41132313418cc7e8d41e172ad28938566025058f0832caa1cc11a: P10 implemented in thermoai/mcp_server.py: solarpv_list_training_runs, solarpv_get_live_training_metrics, solarpv_get_training_metrics. Reuses authenticated GET client, restricts encoded run_name query to exact historical endpoint, limits output to 100 epochs, filters nonfinite numbers, excludes explicit path/metadata fields. No new dependencies. Verify actual telemetry field names, numeric map shape, MCP registration, response privacy, invalid run names, truncation, and existing client tests. The 2 MiB upstream response limit precedes truncation; large histories can fail. P10 is source-implemented, not runtime accepted.
- Latest source checkpoint: 4f41132313418cc7e8d41e172ad28938566025058f0832caa1cc11a. No source changes were made in the two subsequent continuation turns.

**Next implementation: P12 — secret-store concurrency and crash recovery.** Inspect thermoai/secret_store.py and all callers/tests before changing key rotation or persistence. Confirm cross-process locking, interrupted two-file rotation, atomic writes, existing credential compatibility and recovery without silent data loss. Then continue P13–P20 and outstanding P01–P06/P11 checks as applicable. Preserve all four protected masks and connected supervision/loss algorithms, taxonomy and thermal defaults. M01/M02 remain excluded. Do not mark pending runtime acceptance or release ZIP complete. Separate implementation log synchronization and current CI verification remain pending.


### P12 source inspection checkpoint (2026-12-14)
Inspected thermoai/secret_store.py. P12 is confirmed open; no implementation or tests were completed in the subsequent continuation turns. Latest source commit remains 4f41132313418cc7e8d41e172ad28938566025058f0832caa1cc11a.
- set() generates a fresh Fernet key and independently replaces .ai_api_key.key and .ai_api_key.enc. Interrupted rotation or interleaved writes can leave an undecryptable pair.
- threading.Lock is instance-local, not cross-process or shared across instances.
- get() reads both files without size limits; has_value() checks existence rather than decryptability. clear() logs deletion failures without reporting them to callers.
- Existing exclusive temporary creation, fsync, verified regular-file reads and best-effort POSIX 0600 permissions should be preserved. Windows relies on application-directory ACLs. A colocated encryption key does not protect against full directory compromise.
- Proposed, not implemented: a single atomically published credential record with backward-compatible migration, bounded reads and cross-process serialization of set/clear/migration. Inspect all callers, tests, backup/restore and support-bundle exclusions first. Preserve existing credentials on migration failure; do not silently fall back to stale credentials after clear or rotation. Verify crash recovery and concurrent writers, including Windows. Do not introduce a new storage format until compatibility and exclusions are checked.
- Resume P12 implementation rather than repeating status-only responses. Then continue the outstanding register and connected-component audit. P10/P11 runtime checks, separate implementation log synchronization, latest CI verification and validated release ZIP remain open. Preserve all four protected masks, taxonomy and thermal defaults; M01/M02 excluded.


### User-directed deferrals
P12 (credential storage) and P13 (worker snapshot persistence) are skipped by explicit user instruction; neither is resolved or runtime accepted. Resume P14 backup I/O efficiency, then P15–P20 and remaining applicable Section 7 checks. Release acceptance remains pending.


### P14 partial — backup efficiency and recovery
Commit 8a7c81aeac709b3e2e6b21e0854eace03cd25564 stores already-gzipped evidence without recompression and retains rollback directory if rollback raises. ZIP size may increase slightly. Runtime tests not executed. Snapshot-consistent evidence inventory and redundant database validation review remain open. P12/P13 skipped by user. Release ZIP not verified.


### P14 follow-up
Commit ee8008364a8bf487965ac99d21bc385ed920c1cf streams job result fields from the read-only staged SQLite snapshot instead of querying live project records, and removes redundant pre-snapshot VLM integrity scan while retaining staged validation. Earlier gzip storage and rollback preservation remain. Full checksum verification retained intentionally. External evidence may still disappear concurrently; missing evidence fails backup unless explicitly allowed for safety snapshots. Runtime and connected test acceptance pending. Next P15 after regression review.


### 2026-12-14 — F-06 / H-01 / H-02 / H-05 source implementation checkpoint
- F-06: browser dataset/train/detect selectors now initially choose 1024×1024, matching GENERAL.TileProfile before async settings load; saved configuration still overrides. Commit 9433457119ff9de1319d4c643d92e2b70cc28615, test 1f19dc32ec0f9f1b69fa11c618ce8f7a7b36693e.
- H-01: Compose no longer restricts /tmp to a 256 MiB RAM tmpfs; normal container filesystem is disk-backed, persistent uploads stay under /data. Commits a29809d0ba7e3804345bef7835070d8855c8a88a and 2c0c736f06ff7f3ee2b8b23780eac2529e884f81.
- H-02: ONNX setting default and inference runner fallback now use 'auto' (CUDA→DirectML→CPU); saved explicit CPU remains unchanged. Commits dfbfefab5769195c7de6e93da2aa4d0a71cdd367 and 250bb61460f5380b66a75625cfceedcf00f1b21c; tests e045bfd1c62477097585737520ed61f8e46e0d8c.
- H-05: Detected raw-image copies can use source sibling (legacy default) or a validated project-scoped application folder. Fixed previous copied run-* directory validation mismatch that would reject valid images. Added conservative age-based startup cleanup for unreferenced completed uploads and managed backup archives; protects active jobs, references, symlinks, unknown files, and at least two most recent backups. Commits 1788ad2e3fb887ee6630b851b2d743e848e4f9d7, 4db6916ee8695a9b5793e22b57b17ddb1cf634c6, 9cef0fbd27433800d447878478d3f294e9d92c1b, c9ccb49fb59a7363a2d2d8f3861197f1d0f726ba, aa4ae6e98d06e6e0849ab1ca272b79cc3638af40, tests b8e4b7204b751c596b38cdfe2e4cab216205778f, e1565783e4f9197baaabcc1d12bdc16da15e126f, dea9232ea98989793cb80f154fdc820d0f6a7a0b, docs b45e2dc81c372e4e49ead1caca36188c49a281e5.
- M-01 and M-02 explicitly excluded; preserve existing taxonomy and preprocessing defaults. P12/P13 remain skipped.
- Pending: GitHub CI completion and actual desktop/browser, Windows, GPU/DirectML, and Docker runtime validation; M-04, M-05, Section 7, Roadmap 8/9/10/22–24 are not marked done. No verified v2.1.10.71 ZIP release from these commits yet.


### 2026-12-14 — Section 7 / P15 / H-05 continuation
- **AI Co-Pilot feature gate**: hosted deployments default `SOLARPV_ENABLE_AI_COPILOT=0`; desktop retains enabled-by-default compatibility. Explicit boolean env parsing, authenticated 404 guard over `/api/v1/train/ai/*`, AI attachment router not mounted when disabled, UI tab/settings suppressed. Backend 261d368, UI cf32914/0ee86cf, auth sequencing 30841e8; tests b1cfdad, docs 005b065. Endpoint definitions remain present in OpenAPI even when feature denied; full feature modular extraction is pending.
- **P15 browser resume throughput**: reuses first already-paged status result from localStorage resume; sends only missing 4-MiB chunks through three asynchronous workers, waits for all workers to settle before completing, retains cancellation and resumable state. Implementation 9feddcc; static guard test a28a98e. Browser end-to-end and mobile networking acceptance pending.
- **H-05 data ownership**: completed browser folder uploads write an exclusive ownership marker, and retention only removes stale directory trees if marker is valid and no active jobs/references exist. Upload write a76cd14, cleanup 2f34625, tests 3b9e8d9/56b70f2. Unmarked user directories are not deleted.
- **Section 7 historical PDFs**: three PDFs removed from active main tree at commit 31876de, preserved byte-for-byte in `archive/audit-pdf-references-2026-12` at historical commit 30841e8. Main source-release package no longer includes historical PDFs; Git history remains unchanged. Refer to archive branch for these references.
- **Pending and excluded**: M-01/M-02 remain explicitly excluded; P12/P13 remain skipped. M-04 multispectral ONNX pipeline, M-05 multi-service architecture, OIDC/RBAC, S3/GCS, database ledger consolidation, API router extraction and hardware acceptance remain open. No complete runtime certification or verified ZIP yet. New CI/security runs may cancel previous pushes; inspect the current head after all writes.


### 2026-12-14 — M-04 multiband implementation and CI failure corrections
- Model-specific four-to-six-channel ONNX OBB input is now supported without introducing excluded M-02 `ModalityProfile`. ONNX sidecar `input_bands` (one-based raster indices) and `input_band_ranges` (physical min/max after raster scale/offset) must exactly match the model channel count, otherwise fail closed. `thermoai/onnx_detector.py` 93e56df, `thermoai/inference.py` a88a5e0 and a7f2661, `thermoai/inference_job_runner.py` 60a9696. The existing three-channel pathway and fixed 41-class taxonomy are unchanged. Coverage tests 80e396c, documentation 10d3106. No representative multiband ONNX weights/hardware numerical-parity test yet.
- CI 49174727834 (head 10d3106): static-quality and Docker hosted acceptance passed, YOLO26 passed, Linux Python 3.11/3.12 each **529 passed, four failed, two skipped**. Identified four failures: one M-04 `_open_asset_window_reader` monkeypatch signature breaking cancellation propagation; two changed legacy ONNX uint8 error messages; one stale P-10 MCP tool-list assertion. Fixed code/caller compatibility 21fbc27, ONNX error contract 05aeb10, MCP test expected registry 2e10188. CI on those fixes not yet certified; new push validation required. Windows in earlier run cancelled by superseding pushes; not accepted.
- No source ZIP at this checkpoint is certified. M-01/M-02 and user-skipped P12/P13 remain excluded; production M-05/8/9/10, installer hardware acceptance and original PDF reconciliation remain incomplete.


### 2026-12-14 — CI acceptance, detached inference and Option 2 manual audit checkpoint

**Verified CI:** The latest tested commit `bae7ec96aec643a3c5ea6d6f521f6ba008be07d7` has successful GitHub Actions runs: CI [49175047310](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/runs/49175047310) and Security [49175047426](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/actions/runs/49175047426). CI passed Linux Python 3.11/3.12, Windows Python 3.11, YOLO26 contract, Docker hosted persistence/health, static checks, and source archive packaging. Prior failed run 49174727834 (four regressions) was corrected in commits 21fbc27, 05aeb10, and 2e10188. Passing synthetic/automated checks is not a substitute for production hardware and real-site accuracy acceptance.

**Inference detachment:** `thermoai/worker_runtime.py`, `thermoai/inference_worker.py`, and `thermoai/inference_service.py` already compose and execute persisted jobs without constructing the FastAPI application. `run_training_worker.py` likewise executes independently. This is process isolation within a shared deployment, not yet a fully independent *remote* inference API. An independent host needs durable cross-host job ownership, common or object-storage-backed input/model/result paths, authenticated dispatcher/worker communication, worker status/health, and crash-safe reconciliation. Preserve desktop stdin persistent-worker support.

**Supabase architecture decision:** Supabase can provide Auth, Postgres job metadata, and Storage for raw imagery/models/results; heavyweight Python/GDAL/ONNX/GPU inference must run as a separately hosted container or VM rather than in Supabase Edge Functions. No live Supabase project, bucket, credentials or remote worker has been configured or tested. Do not claim Supabase deployment or GPU acceptance.

**Option 2 inspection:** Detect & Review uses `orthomosaic_with_raw_fallback`; the browser shows raw images primary + orthomosaic gap-fill. `InferenceExecutionService.execute` reloads persisted requests and resolves raw input paths; `InferenceJobRunner.run_detection_job` uses `run_orthomosaic_with_raw_fallback`, then translates raw/map detections to canonical review records, module associations and outputs. `InferencePipeline.run_orthomosaic_with_raw_fallback` runs raw images regardless of orthomosaic success, applies image-to-map registration, gap-fill and duplicate suppression, and retains unmapped raw images for review. Recent H-05 anomaly-output and M-04 multiband changes touch these same pathways; continue checking path boundaries, output folders, mapping reliability, review edit persistence and image ZIP consistency. End-to-end representative thermal raw/orthomosaic Option 2 validation is **not yet established** by this handover; avoid claiming it fully works until exercised.

**User requirements:** Manually audit every recent implementation plus connected components before and after correction; preserve existing canonical 41 classes, protected folder/spatial masks, training loss and thermal preprocessing defaults. Exclude M-01/M-02 and user-skipped P12/P13. Keep this handover updated with actual commits, verified test outcomes, remaining risks and acceptance boundaries. M-05 multi-service production extraction, hosted OIDC/RBAC, S3/GCS integration, Section 7 router/database consolidation and hardware acceptance remain open.


### 2026-12-14 — Hosting scope clarification and Option 2 corrective commits
- User clarified **Supabase was a question only; Supabase integration is NOT requested**. Do not add Supabase client libraries, database migrations, buckets, auth, Edge Functions, credentials, or deployment steps. Keep the inference execution boundary provider-independent. The earlier discussion is architectural guidance, not an implementation requirement.
- Option 2 manual inspection found two control-flow risks: `InferenceCancelled` thrown during orthomosaic processing was caught as a recoverable error; partial registration failure could leave stale mapped vectors and lose raw findings. Commit [af27d3d](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/af27d3d19dd9e476cc7e2e89fcd7bab4dff217eb) re-raises cancellation, discards partial map state on registrar failure, and falls back to original full-frame raw detections. Regression tests in [e6e9e2b](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/e6e9e2b853ed09020091c2961bce22d42749530a). These commits require current-head CI and representative raw/orthomosaic image registration acceptance before declaring complete.
- Maintain headless worker / portable-host compatibility as the architectural goal; do not conflate existing same-volume SQLite worker isolation with a complete remote inference deployment.


### 2026-12-14 — Provider-independent inference detachment and follow-up manual audit
- **No Supabase implementation**: per explicit user clarification, Supabase was only a question; no Supabase deployment, packages, authentication, migrations or object-storage integration is included in this implementation.
- **Hosted API dispatch switch** (commit [3a1716e](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/3a1716efc877a57dd6c9d42bce82204672f1ac92)): `SOLARPV_INFERENCE_DISPATCH_MODE=local|external`; default `local` retains the existing desktop/in-process warm-worker behavior. `external` is accepted only with `SOLARPV_DEPLOY_MODE=hosted`; the API persists/returns queued inference without spawning or claiming a local process. The existing Detect & Review routes, Option 2 workflow and persisted result/event schema are reused.
- **Safe queue persistence** ([31d7c95](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/31d7c957c2ecc685f5bcce04478e2f4ca40281f0)): preserve external queued jobs across API restarts, atomically cancel only jobs still in queued/queued status, and retain durable claims. **Important limitation**: external worker deaths are not automatically recovered based on heartbeat age or cross-container PID checks. API reaper explicitly skips external claimed workers to avoid false termination; manual, verified retirement is required after genuine worker failure.
- **Cooperative queued-job cancellation** ([cab9813](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/cab9813bb20a7b4324deace4e7eaaa7db3feef62)): JobLifecycleService first attempts atomic queued inference cancellation; running inference retains the existing safe cancellation-marker behavior.
- **Independent Python worker** ([f342c33](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/f342c3311d3814e7a1f0b8b4da0aa32e85db277d)): `thermoai.inference_worker --poll-queue` loops over transactionally claimed inference jobs with a unique owner, executes through the existing API-independent worker runtime and preserves terminal status. Graceful SIGTERM requests stop after the active job.
- **Optional Docker overlay** ([8b33200](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/8b3320004ea5ad22b98e1be13f2472a8e48c8d0d)): `docker-compose.inference-worker.yml` runs API and inference-worker on one Docker host, sharing the existing named local data volume and correct `/data/app.sqlite3` database. The worker has no exposed ports or API HTTP healthcheck. This does **not** implement remote cross-machine hosting. Documentation [3471b15](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/3471b15bdb7303f1345e182cdfe94b0af81606c8).
- **Connected tests**: hosted external mode, worker polling, desktop fail-closed mode, persisted claim/recovery and no-local-spawn ([bf08f92](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/bf08f928701e1b7c645a37c18653ef7dec6ecb06), [17c4bc7](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/17c4bc78e8d7136132bd3155abd5474939411a5b)). Locally **55 selected tests passed** with the new patch and **51 passed** before the queued-cancellation change; module compilation passed. Full local `pytest -q` exceeded execution timeout; these changes must pass GitHub Actions before release acceptance.
- **Option 2**: earlier control-flow fixes [af27d3d](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/af27d3d19dd9e476cc7e2e89fcd7bab4dff217eb) and [e6e9e2b](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/e6e9e2b853ed09020091c2961bce22d42749530a) preserve cancellation and original raw-image detections on registrar failure. **Real-site calibration, map alignment, review/edit persistence and export ZIP roundtrip remain hardware/data acceptance, not certified by synthetic tests.**
- **Scope**: M-01/M-02 remain excluded, P12/P13 remain user-skipped, canonical 41-class taxonomy and protected masks unchanged. No Supabase features added. Multi-host queue/storage protocol, OIDC/RBAC, model execution GPU performance and other roadmap/hardware acceptance remain open.


### 2026-12-14 — Option 2 raw-primary registration coverage (follow-up)
- Additional end-to-end *pipeline-level synthetic* regression [5479974](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/5479974cb9eb2c635fedf96c11f7f6bbdef30d54) verifies that a registered raw-frame issue becomes the canonical map issue, matching orthomosaic vector is suppressed, the unmatched orthomosaic vector remains as gap-fill, mapped raw is not duplicated in editable review, and original pixel-space evidence survives in `image_results`.
- This test passed locally on 2026-12-14, together with the previously selected worker/hosted/inference regression sets. It uses a deterministic identity homography and stub model; **camera calibration quality and real-site georeferencing accuracy are not validated**. Validate a representative raw-image/orthomosaic pair on actual data before production claims.
- New independent inference mode remains local-Volume only, no Supabase changes. Full CI must be evaluated against the final latest commit, not earlier cancelled workflows.

### 2026-12-14 — Authoritative audit baseline and Detect & Review scope
- Per user instruction, **SolarPV_v2.1.10.71_Updated_Audit.pdf** is the source of truth for audit scope, findings and implementation status, superseding the older deep-audit PDF. Reconcile future changes against it and update the PDF and this handover together; source inspection and actual test evidence are required before closing findings.
- The PDF and corrected source ZIP were delivered in ChatGPT. The two local corrections (external-dispatch backup restore guard and multiband normalization overflow protection) were reported as not yet committed to main. Reconcile those patches before marking GitHub current. Reported targeted runs: 55 and 31 passed; full local suite timed out; exhaustive line-by-line audit remains incomplete.
- **Detect & Review is not fully detachable.** Existing external inference execution is optional and same-host/shared-volume only. The Detect & Review frontend, review routes, result persistence, edits and exports still depend on the main application. Cross-host transport/storage, worker heartbeat and safe recovery, independent review service/UI packaging and representative end-to-end acceptance remain open. Do not describe process isolation as complete subsystem detachment.
- Preserve desktop compatibility, existing taxonomy, protected masks and thermal defaults. Supabase is not required; M-01/M-02 and P12/P13 remain excluded. Do not introduce a provider dependency solely to achieve detachment.

### Section 7 — training and export cleanup continuation
- User prioritizes Section 7 before roadmap and autonomous workflow. Removed duplicate ONNX destination guard (ada40d2), unreachable checkpoint selection branches and optional model registration (e37315c). Prior checkpoint selection correction 6d4d9a1 rejects missing/empty checkpoints and selects best/last. Source inspection only; runtime acceptance pending. Atomic checkpoint publication, metadata failure consistency, prefetch timing, full connected-component audit and remaining Section 7 design items remain open. Preserve masks, taxonomy and thermal defaults.

- Section 7 continuation bf0542c: stage checkpoint copy on destination filesystem and publish with os.replace; reuse existing worker context, use existing json import, defer completed metadata until model registration/lineage. Runtime verification, failed metadata reconciliation, collision policy and remaining Section 7 audit still open. No roadmap changes.

### 2026-12-14 — Section 7 backup/restore duplication cleanup
- Commit [4ed9f1e](https://github.com/Sharath-J-Rao/Solar-PV-Thermography-Issues-Detection/commit/4ed9f1e06de5bdb4de057ad1224d5c818739ac55) removes the second, unused managed-file enumeration in `thermoai/backup.py`. The restore path now builds `managed_paths` once from the configured files, optional VLM pattern-memory database and manifest-backed inference evidence, with the main `store.path` retained as the database target. Inspected validation, pre-restore snapshot, rollback and replacement consumers; all still use `managed_paths`.
- **Manual/local verification:** the touched file compiled successfully; `tests/test_backup_restore.py` and `tests/test_managed_retention.py` passed locally (**13 passed**). Tests were executed but not edited. No migration, database format, external storage, taxonomy or other roadmap changes.
- **Open Section 7:** consolidation of genuinely separate database ledgers only with a safe migration and backup/restore compatibility plan; Co-Pilot production gating; API and frontend code deduplication verified against callers; complete connected-component and desktop/hosted runtime acceptance. Credential-storage redesign remains user-excluded (P12). Do not mark Section 7 complete.

### 2026-12-14 — Section 7 / Make Data resume (v2.1.10.72 incremental)
- Committed 0dca5868b4d4269292ed65c8b78cab6c5c7c49ca: validation now checks generated PNG dimensions and format before Image.verify() in a single image-open context instead of opening every tile twice. Integrity checks and the error contract remain unchanged.
- Manually inspected dataset-builder staging, image/label writing, pre-promotion validation and associated tiling/index call paths. No taxonomy, masks, model, paths or output formats changed. No new runtime tests executed. Continue auditing Make Data geometry preflight and repeated decode work. Section 7 remains open.
- Incremental release label: SolarPV_v2.1.10.72. Archive validation is independent of the source commit.

### Training audit A-series continuation
- A10/A13: 7c8b23a2e43ad6568fbc0e7184965bedd0b52f65 — atomic run metadata publication, reuse initial metadata, remove redundant mkdir.
- A11: 8ca45073b5c54d9ca5d981155f8326d7adf0d209 — cache validated group mask templates, copy per image to preserve mutation isolation. CPU optimization, not a claimed VRAM reduction.
- A01–A05/A09 already addressed in inspected main source. A06–A08/A12/A14 remain open pending worker, pinned loader and database verification. No runtime tests executed in this pass.

### Training audit continuation — A07/A08/A12
- A12: 704d3ba5b65794a99ee310e3aedb4470af34a5f1 — filter Mosaic buffer by existing supervision group, avoiding repeated full compatibility set allocation.
- A07: 9d5d0f16d08d7fce94f5e73aa92d748d245c9e45 — inspected pinned Ultralytics v8.4.231 data/build.py; InfiniteDataLoader iterator is lazy; guard against changing active iterator prefetch.
- A08: ea48e758f206765782426c4094e76be3be3b7305 — split estimated prefetch allowance between persistent training and validation loaders. Minimum factor remains one; no hard RAM cap or measured VRAM reduction claimed.
- A06/A14 remain open. No runtime tests executed. Continue worker lifecycle and transactional finalization audit.

### A06/A14 training finalization checkpoint
- A06: 2374e5cb1b8a56f26f1bc802328c96cc251ed136 — explicit persistent loader and adapter cleanup.
- A14: 2de80a015875243e4d899400470f233418f82593 and f03aed59df7e532532c1ae6ec41085d56807ba1a — explicit shared SQLite connection for successful training registration, lineage and terminal state. Filesystem artifacts are not transactional; cancellation finalization and rollback runtime acceptance remain open. Review transaction duration (checkpoint hashing) and post-commit snapshot failures. No runtime tests run.

### Make Data manual audit continuation
- 96f853f0b79b6310098906296005c0164ae708af: remove unreachable negative tile branch and redundant label newline condition.
- 8de0872d62cf1f345c0a5e472b66615c0fd00e55: validate final YAML path before publishing staged dataset; remove duplicate manifest key.
- 8527e0e78a423752c0bbce8bd93806603102234c: write GSD and YAML in one operation.
- Next: repeated geometry preflight and generation, raster reopen, concurrent publication and connected callers. Preserve partial-issue counters and disk guard accuracy; no runtime tests executed.

### Make Data geometry and raster audit checkpoint
- 6ce1a1463ff2bf91cde6b9f9aeafb644885c2568: skip empty preflight windows during generation.
- 32cec596d1a456ba4fae39e018763d9a8cfd03b4: reuse polygon coverage predicate.
- b33e19cf451ca73d31de86b10e71d14f585d8afb: reconstruct rasterio CRS from inspected metadata without reopening raster; custom CRS WKT equivalence requires acceptance.
- Remaining: repeated nonempty intersections, concurrent publication, connected callers and runtime acceptance. No tests or benchmarks run.

### Native CRS preservation correction
Supersedes b33e19cf451ca73d31de86b10e71d14f585d8afb: e64f762bbdf20cd12c5e88671f4204e0d81e5ed2 captures native rasterio WKT in AssetInspection; 19331ce8b7fdb4f0d4569f31d581ae23e8b13f9e reuses it in Make Data. Each orthomosaic retains independent CRS. Existing coordinate transformation unchanged. Additive optional inspection field; connected serialization and runtime acceptance pending. No tests run.

## Workflow, Co-Pilot and MCP continuation (user priority)
Pending: background Make Data jobs with progress/cancellation; idempotency and recovery; direct MCP single/batch Make Data; Co-Pilot shared service integration; dataset-to-training; live metrics recommendations; training-to-detection; review mutations; end-to-end approval-controlled orchestration; connected manual audit and runtime acceptance. Existing MCP training/inference/metrics/job controls are present; do not duplicate. Synchronous Make Data exceeds MCP default 8-second timeout. Preserve native per-ortho CRS, taxonomy and desktop/hosted compatibility. Recent Make Data commits 196af5dbc57cd2735c7d2c5e9591a4419f996c25, b053e891dbf9225ed7391938f01321c0054829cc, 7793e1fe13bd13046e60719677a410724856a45c. Reservation stale recovery and connected acceptance pending.

### Release checkpoint v2.1.10.72
8324ae84bb76c5b8b93f25d8d52ebba82ea76498 replaces mkdir reservation with existing filelock dependency (OS-backed local locks; network filesystem semantics require verification). Package and core version incremented. Workflow/Co-Pilot/MCP implementations remain pending; no full manual audit or runtime acceptance completed. This is an interim source snapshot, not a completed workflow release.


### 2026-12-14 — v2.1.10.73 Make Data workflow integration (interim, source-level audit)
- Starting source revision cb2518776e1a29d72afbe8c164dba611eba79f1a (v2.1.10.72). Added native-CRS preserving asynchronous single/folder Make Data with cooperative generation/preflight/staged-validation cancellation, phase progress, persistent job result, and new browser progress/cancel controls. Existing synchronous desktop API remains.
- Connected components: thermoai/dataset_jobs.py, thermoai/dataset_control.py, thermoai/routes/dataset_build.py, thermoai/dataset_builder.py, thermoai/api.py, thermoai/store.py, thermoai/job_lifecycle.py, thermoai/web/index.html; no new competing tile/model pipeline.
- MCP tools solarpv_start_make_data, solarpv_start_batch_make_data, and solarpv_train_from_make_data_job use explicit user elicitation and existing API/service contracts; Co-Pilot stages the same actions for approval. Added POST /api/v1/dataset/jobs/{job_id}/train, reusing the existing training entry point only after a fully completed dataset and path verification. No auto-training without approval.
- Manual source-review corrections: avoid eager raster import on API startup (6b04afa, 9776c3d, b6568c1); atomic cross-process dataset job reservation (dbb82b0, 00967d0); PID-identity recovery (05139ef, d9fc245); hosted derived-output confinement (a1bde26, f7f899a); Windows reparse-point discovery guards (595889f); API Make Data request imports (42147df); safe failure on worker bootstrap (d6ffa16); cancellation during discovery/staged validation (e8ed5a7); correct persisted job status URL (8fec6eb); preserve partial batch outcomes (95738f5); reject linked cancellation marker (2f316e5).
- Release version set to 2.1.10.73 in package metadata and core module. This is interim, NOT an assertion of complete workflow implementation or full acceptance.
- Open: full approval-controlled multi-stage autonomous orchestration including training-to-detection, review edits and metric-triggered recommendations; idempotent retry/reconciliation; distributed/remote workers; browser refresh resume; Windows/POSIX/Docker/ASGI and representative site/hardware acceptance. In-process daemon dataset workers cannot resume after crashing; stale jobs are marked interrupted. Cancellation of a batch cannot roll back already-published site outputs. Test suite untouched and not executed this pass; manual review is not runtime acceptance.
- Preserve 41-class taxonomy, all protected masks, independent native per-ortho CRS, thermal defaults, loss algorithms, live metrics/CSV, GeoJSON and desktop compatibility. M-01/M-02, P12/P13 and Supabase excluded. Do not certify release ZIP solely because GitHub can produce a source snapshot.

- Follow-up source review commits 0ad61f3, 8f4478e and ba8d68e: clarified cancellation-file cleanup ownership, confirmed independent GeoJSON input CRS vs orthomosaic native output CRS, and rejected mismatched single/folder job request types. No runtime tests or certified archive claim.

### 2026-12-14 — Review/MCP continuation (source-level only)
- ab2627f: dataset worker shutdown admission and execution-time path revalidation.
- f1c5c5b, cbf3de2: completed-job Co-Pilot pagination and direct bounded MCP detection listing.
- 94e6eab, bf95a07, b0b1eb3: lightweight VLM job metadata, approved shared crop-analysis endpoint and direct MCP tool.
- fe72ea5, 09ce92a, f6fbbcf: completed-job review guards and direct approved single detection reclassification/exclusion.
- Preserve one integrated hosted/desktop application, existing review services and taxonomy. Hosted AI remains opt-in.
- Pending: direct VLM proposal-ledger integration, batch/add review tools, training-to-detection, full workflow recovery/idempotency, connected-component audit and runtime acceptance. No runtime tests executed or new release ZIP certified in these passes.


## Full repository audit restart — installation to VLM GeoJSON
User requires manual line-by-line source and connected-component inspection, correction of partial PDF findings, and hosting support throughout. Baseline SolarPV_v2.1.10.71_Updated_Audit.pdf; reconcile against main. Sequence: installation, hosting, startup, inputs, Make Data, training, metrics, models, detection, review, Co-Pilot, MCP, VLM, final GeoJSON/export. Single integrated deployment; preserve desktop, native CRS, taxonomy and masks. No Supabase; M01/M02/P12/P13 excluded.
Recent commits: 7bb2ec2 validates batch classes before proposal consumption; a329886 correlates proposal and batch ID; 280209a bulk payload synchronization; a067507 streams result rows (cursor/update acceptance pending). Proposal failure recovery remains open. d469c01 defaults Docker port to loopback; 1e7b0a5 reuses verified Torch; 6864358,1ea9283,3be94b4,ba8a1e2,7eb5990,6ae76ff,4d4e5d1 align Windows installer versions to 2.1.10.73. Next: source installer concurrency/rollback, remaining dependency installers, explicit hosted CPU/GPU profiles. No new runtime tests or certified ZIP. Full audit incomplete; implementation log still needs reconciliation.

### H02–H04 closure (user-directed)
H-02, H-03 and H-04 are CLOSED for implementation tracking. Hardware/runtime validation required: actual accelerator execution and fallback, SSE behavior under hosted load, and Docker detached-worker inference/restart/cancellation. Track these acceptance checks under C15; closure does not certify hardware or runtime results. H-01 and H-05 are unaffected. Continue C01/C02 source audit and correct any newly discovered regressions.

### Mandatory implementation audit gate
For every implementation, inspect the target and connected callers, callees, shared helpers, configuration, API/UI/worker contracts and applicable tests before editing. After editing, re-read the actual committed source and affected components; check syntax, imports, undefined names, signatures, data contracts, error paths, resource cleanup, concurrency, regressions, duplicate logic and especially runtime errors. Correct discovered defects before advancing. Execute applicable validation when available and record exact results; distinguish source inspection from runtime acceptance and explicitly record unavailable environments. Preserve existing functionality and desktop/hosted compatibility. This gate applies to every stage C01–C16, including cleanup and prior fixes touched by new changes.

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

### 2026-12-14 — R4/R5 connected-source corrections (after e29337b)
- R4 8741cf2a3bf74b9a6588f5c5f2902586f83bb905: upload cleanup now recognizes only managed assembly partial names and excludes files whose upload session still exists. Manifest writes use unique exclusive temporary files with cleanup on failure. This fixes specific cleanup and staging bugs, not all concurrent-upload acceptance.
- R5 dbfe5d18020c0648d2511cc67d863f6d6860212c: tile-to-parent OBB conversion uses dataclasses.replace, retaining all optional metadata and class index.
- Connected checks: upload locks, quota, spool/finalization/expiration/status, OBB validation, class-aware deduplication, tiling and run_asset caller. Post-commit source fetch verified both changes. No runtime test or manual CI run; git clone unavailable due DNS. Windows/POSIX contention and rotated/real-site acceptance remain C15.
- R1 API modularization and R2 independent workers are not claimed closed: api.py still has route/service closures; worker health, crash, cancellation and timeout contracts require complete reconciliation. R3 remains source-closed. R4/R5/R6 remain open; taxonomy, native CRS, masks and desktop/hosted contracts retained.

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

### 2026-12-14 — Hosted queue and CI/security remediation (active)
- User requires four hosted queue enhancements: show live queue positions and active jobs; cancel queued inference; prevent duplicate inference submissions; coordinate GPU training and inference. Preserve local desktop and one-host SQLite worker architecture. **Implementation in progress, not completed.**
- Last completed main CI on 7bc1bd3 (run 49203310923) failed on Linux/Windows: legacy upload orphan partial filename expectation, dataset lock sidecar test assumption, deployment preflight version check on dataset_builder.py, outdated MCP tool set, raster scaled overflow acceptance; Windows also source installer requiring Run_Installer_Locked.ps1 after staged copy. Docker build, route/ASGI/path/upload acceptance succeeded but outer preflight failed solely from dataset_builder.py version marker. Static Ruff/mypy and security workflow (49203310917) passed.
- Correct defects rather than weaken security: retain UUID-qualified orphan deletion and permanent lock file; update stale tests accordingly; fix raster finite display overflow; audit Windows installer copy/missing prerequisite; adjust MCP expected tool inventory.
- Runtime acceptance stays independent from source review; latest-head CI must pass before claiming cloud hosting ready.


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


### v2.9.2 startup repair
Three-component versions accepted by source installer; all seven batch entrypoints retain failure exit codes and pause on outer helper failure. Existing web/backend logic unchanged. Windows startup and fresh CI remain to be verified.


### 2026-12-14 — V2.9.2 Python 3.10 startup compatibility regression repair
- Historic source comparison: commit 53ed25d3a7 supported Python 3.10, but the 2.9.2 launcher and pyproject had advanced minimum to 3.11. Existing 3.10.10 venv stopped before dependency verification.
- Restored Python 3.10 in main BAT version checks, Find_Python310.ps1 candidate validation/search, pyproject metadata and thermoai/deployment.py preflight.
- Python 3.10 TOML parsing uses tomli; Pillow uses 12.x on 3.10 and 13.x on 3.11+; explicit packaging dependency added. Bumped runtime dependency marker to 7 to trigger compatible dependency refresh without deleting any existing venv or project data.
- Added Python 3.10 Ubuntu/Windows CI matrix jobs, retained 3.11/3.12 and added startup regression assertions. Full live Windows start and Python 3.10 CI acceptance must be confirmed from workflow results; code commits alone do not establish runtime success.
- Preserve application 2.9.2 version string, 41-class taxonomy, model/training data, permanent application folder and all existing features.

- Python 3.10 CI exposed an additional startup dependency regression: `filelock>=4.3,<5` excludes 3.10. Requirements now select `filelock>=3.32.7,<4` on 3.10 and `filelock>=4.3,<5` on 3.11+, and runtime marker advanced to 8. Confirmed by the Python 3.10 install failure log, not inferred from version syntax alone. Fresh post-fix CI still required.


### V2.9.3
Patch increment for Python 3.10 startup fixes and optional component CI coverage. Windows and GPU acceptance pending.


V2.9.3 startup hotfix: corrected dataset_builder version marker; isolated PyTorch hardware wheel installation from shared dependency resolution on PyPI. User Windows retest pending.


### Email integration phase 1
Opt-in TLS SMTP, environment-only credentials, fixed recipients, durable outbox, automatic completed inference GeoJSON, test/status/manual resend API. Pending: UI, OAuth/API providers, ambiguous sending-state recovery, failure notifications, integration tests and live SMTP acceptance.

Gmail-only integration: fixed TLS Gmail endpoint, app-password environment configuration, Settings panel, delivery history and explicit retry for ambiguous interrupted deliveries. Live Gmail acceptance pending.

## 2026-12-14 — user-requested cloud workflow and UI reconciliation (source checkpoint)
- Current baseline before changes: 7247b70 (Gmail outbox regression test). Existing same-host detached inference worker, durable SQLite queued claims, duplicate suppression, heartbeat, accelerator admission, job status/SSE, reviewed GeoJSON exports and VLM Review subtab were source-confirmed. docs/DETACHED_INFERENCE_DEPLOYMENT.md explicitly says cross-host authenticated worker/object-storage queue is **not implemented**; do not mark cloud remote deployment complete.
- UI: VLM Review is already in Detect & Review → VLM Review (index.html ~703 and ~808), with JS chat and approval-bound Co-Pilot actions. Added a direct AI provider settings navigation button (8722655).
- Email: current source supports opt-in Gmail SMTP only, common recipients, durable SQLite delivery history, retry/manual queue/test; does NOT support Microsoft 365 OAuth, arbitrary SMTP/API providers, CC/BCC, secure browser credential configuration or failed-inference alerting. Gmail source is docs/GMAIL_SETUP.md. Updated Settings UI to disclose provider limits and present server-supplied provider status (3d1444c); status endpoint supplies nonsecret provider name (0f41ba4).
- No claims of full application audit, full 15-item implementation, running UI browser tests or cloud/GPU acceptance. Connected review covered web Settings, VLM chat, system_integrations routes, email outbox, inference job runner auto-enqueue, worker ownership/heartbeats and existing deployment docs. Remaining scope: genuine cross-host auth/download/object storage/queue, automatic model selection, email provider expansion, worker/host-specific availability and Windows startup review; full feature-to-UI inventory and executed regression testing are pending.


## CUDA and email follow-up checkpoint — 2026-12-14

Implemented on main: CUDA-only selective torch repair (ed92997), training installer NMS validation (f93ca69), localization validation (e7c2ffb), launcher CUDA validation (9893ed1), GeoJSON completeness (f458b56), SMTP shutdown duplicate prevention (acb87d5), attachment tests (b79320a), delivery claim fencing (7c05c74).
Windows GPU acceptance and regression execution remain outstanding. Do not automatically download CPU torch or reinstall healthy CUDA packages.
Open: pre-training NMS, dependency integrity across all entrypoints, checkpoint recovery, encrypted email settings and Save/Test UI, OAuth consent setup, crash notification reconciliation, remote monitoring, cross-host dispatch/download, model selection, GPU recovery, temporary cleanup, Windows startup and MCP mutex, dedicated VLM settings, UI wiring and full connected audit.


## Remaining implementation register — 2026-12-14 (latest checkpoint)

| Implementation | Status |
|---|---|
| CUDA-only dependency installation | Implemented; Windows acceptance pending |
| Selective dependency repair | Implemented; Windows acceptance pending |
| CUDA NMS installer and training preflight | Implemented; GPU acceptance pending |
| GeoJSON attachment completeness | Implemented; regression execution pending |
| SMTP duplicate-delivery prevention | Partial: ambiguous delivery requires manual reconciliation |
| Email delivery ownership validation | Implemented; regression added f1cde78, not executed |
| Gmail OAuth2 authentication | Partial: refresh-token flow only |
| Encrypted email credential storage | Pending |
| Email configuration UI | Pending |
| Worker crash notifications | Partial |
| External inference API | Partial |
| Persistent cloud job queue | Partial |
| Cross-host inference worker | Pending |
| Authenticated orthomosaic downloader | Pending |
| Automatic model selection | Pending verification |
| Remote inference monitoring | Partial |
| GPU resource management | Partial |
| Interrupted-job recovery | Partial |
| Temporary file cleanup | Partial |
| Windows worker automatic startup | Pending |
| Windows MCP installer mutex correction | Partial: all six component installers and launcher release lock before completion/error prompts; runtime ownership and orphan protection remain open |
| Dedicated VLM configuration | Deferred at user request; not complete |
| Unwired UI/UX controls | Pending audit |
| Regression tests | Partial; execution pending |
| Full manual line-by-line audit | Incomplete |
| Handover document | Updated at this checkpoint |

MCP compatibility checks and targeted repair: aa96bb7, dfab65e, cd3a8bf, 26c3561. Prompt lock release: 095872b, d243f78, 8455724, 8e0eac0, 1b1b3d2, 17636b8, 44caa3c. Preserve shared environment protection; do not allow pip mutation while the application is active. No Windows acceptance test was executed. Next functional priority: encrypted email configuration and worker crash reconciliation; VLM deferred.


## 2026-12-17 — Cycle 1 Checkpoint & Resume Handover (v2.9.21)

- **Current application version:** `2.9.21` (incremented from uploaded baseline `2.9.20`)
- **Repository / archive source:** Uploaded `SolarPV_v2_9_20.zip` → delivered `SolarPV_v2_9_21.zip`
- **Current audit cycle:** Cycle 1 (Baseline and critical correctness — in progress)
- **Completed implementations in v2.9.21:** `AUD-2921-01` through `AUD-2921-05` (deterministic `contextlib.closing` SQLite handle release in `raw_frame_registration.py`, `routes/operations.py`, `inference_worker.py`, `run_training_worker.py`, and 5 test modules; proxy-safe `docker-compose.multi.yml` healthcheck + `SOLARPV_DATA_ROOT` and S3/GCS env parity; reusable `#useMadeDatasetBtn`/`#useMadeGrayDatasetBtn` listeners in `thermoai/web/index.html`; dynamic `v%APP_VERSION%` launcher preflight path).
- **Preserved requirements:** 41-class taxonomy (`classes.json` & `classes_v1.json`), folder-aware + 3 spatial supervision masks, YOLO26-OBB architecture & loss algorithms, per-orthomosaic native CRS, thermal preprocessing defaults, baked-in DJI Thermal SDK v1.9 binaries (Windows & Linux), desktop + hosted compatibility.
- **Environment-dependent limitations:** Execution sandbox runs Linux Python 3.10.16 offline without internet/pip, Docker daemon, Windows PowerShell/CMD host, or NVIDIA GPU runtime, and without optional wheel distributions (`fastapi`, `uvicorn`, `rasterio`, `onnxruntime`, `PyYAML`, `PyJWT`, `ultralytics`, `pytest`). Full pytest suite, live ASGI/Docker runtime acceptance, Windows launcher execution, and CUDA training/inference remain environment-dependent verification pending.
- **Next exact file and component to inspect on `Continue`:**
  1. `thermoai/dataset_builder.py`, `thermoai/dataset_jobs.py`, `thermoai/dataset_index.py`, `thermoai/grayscale_dataset.py`, and `thermoai/tiling.py` (Make Data — per-ortho native CRS, OBB seam clipping, worker thread-pool error propagation, partial-issue filtering, and memory/disk efficiency).
  2. Followed sequentially by `thermoai/training.py`, `thermoai/training_job_runner.py`, `thermoai/folder_supervision.py`, `thermoai/yolo26_obb.py`, `thermoai/inference.py`, `thermoai/radiometry.py`, `thermoai/export.py`, `thermoai/store.py`, `thermoai/api.py`, and `thermoai/web/index.html`.


## 2026-12-17 — Cycle 1 Completion & Windows `.exe` Readiness Handover (v2.9.22)

- **Current application version:** `2.9.22` (incremented from `2.9.21`)
- **Delivered archive:** `SolarPV_v2_9_22.zip`
- **Completed in v2.9.22 (`AUD-2922-01` .. `AUD-2922-05`):**
  1. Full PyInstaller Windows `.exe` runtime support (`thermoai/bundle_paths.py`, `run_api.py` `multiprocessing.freeze_support()`, `--noconsole` `None`-stream file fallback, `--internal-{dialog,training-worker,inference-worker,mcp-server,preflight,onnx-parity}` child-process multiplexer, `_MEIPASS` taxonomy/UI/DJI-SDK resolution, `CREATE_NO_WINDOW` subprocess flags, frozen-aware `deployment.py` preflight, `SolarPV.spec`, and `Build_Windows_EXE.bat`).
  2. Hosted Docker manager fixes in `thermoai/routes/system_integrations.py` (`/api/v1/healthz` proxy-free probe with allowlisted `Host` header, complete `gpu-worker` compose overlay chain, and profile-aware `ps`/`logs`/`down --remove-orphans`).
  3. Encrypted `SecretStore` persistence and Settings UI checkboxes (`#emAuto`, `#emFailure`) for `SOLARPV_EMAIL_AUTO` and `SOLARPV_EMAIL_FAILURE` across `email_delivery.py`, `inference_job_runner.py`, `system_integrations.py`, and `web/index.html`.
- **How to build the Windows `.exe` on Windows:**
  1. Extract `SolarPV_v2_9_22.zip` on your Windows machine.
  2. Run `Launch_Solar_PV_Thermography_Detection_App.bat` once (if not already installed) so the permanent private `venv` has all runtime/GPU dependencies installed and verified.
  3. Double-click `Build_Windows_EXE.bat` — it builds `dist\SolarPV_Thermography_App\SolarPV_Thermography_App.exe` using `SolarPV.spec` and runs `--internal-preflight` automatically.
- **Next exact resume point on `Continue` (Cycle 2 / Cycle 3 line-by-line deep pass):**
  1. Deep line-by-line numerical & edge-case audit of `thermoai/training.py`, `thermoai/inference.py`, `thermoai/export.py`, `thermoai/store.py`, `thermoai/vlm_review.py`, `thermoai/ai_copilot.py`, and `thermoai/web/index.html` interactive canvas/review handlers.


## 2026-12-17 — Audit & Remediation of v2.9.23–v2.9.25 Implementations (v2.9.26)

- **Current application version:** `2.9.26` (incremented from uploaded `2.9.25`)
- **Delivered archive:** `SolarPV_v2_9_26.zip`
- **Resolved issues (`AUD-2926-01` .. `AUD-2926-04`):**
  1. Fixed `NameError: _source_module_type`, duplicate-path/conflicting-mask `TrainingDataError` crashes, post-cleanup `mix_*` lineage crashes, and hosted `replay_source_dir` path-jail validation in Experience Replay Mix (`training_job_runner.py`, `api.py`, `web/index.html`).
  2. Fixed Ultralytics 8.4 `validator.nt_per_class` lookup, `ap_class_index` positional mapping in `box.p`/`ap50` fallback, `on_val_end` validator epoch/`save_dir` resolution, and duplicate per-epoch log printing (`training_live_metrics.py`, `yolo26_obb.py`, `training.py`).
  3. Completed `SyncBatchNorm`, `build_model()`, resume inheritance, and `run_metadata.json` persistence for `freeze_bn_stats` (`folder_supervision.py`, `yolo26_obb.py`, `training_job_runner.py`).
  4. Fixed `get_training_snapshot()` live phase/message/rollover and added `__live_preparing__` + `followLiveTrainingRun` in `web/index.html` so `Clear metrics` and new-run startup never flash stale historical run metrics while dataset preparation is in progress.


## 2026-12-17 — Cycle 2/3 Inference, Detect & Review, and Export Audit Handover (v2.9.27)

- **Current application version:** `2.9.27` (incremented from `2.9.26`)
- **Delivered archive:** `SolarPV_v2_9_27.zip`
- **Completed implementations (`AUD-2927-01` .. `AUD-2927-04`):**
  1. Fixed `ReferenceError: res is not defined` in `submitReview()` for manually drawn and `Alt+Drag`-copied boxes, deduplicated auto-saved `man-...` rows in `fetchAllRunDetectionsForAsset()`, and applied `D.deletedIds` filtering to CSV/JSON review exports (`thermoai/web/index.html`).
  2. Restored `crs_wkt` propagation on reviewed GeoJSON exports and added automatic mechanical↔thermal reclassification temperature zeroing / raw-frame re-measurement even when OBB geometry is unchanged (`thermoai/routes/detection_exports.py`, `thermoai/export.py`).
  3. Moved `images detected with anomaly` copying after multi-view verification in `run_standalone_batch()`, preserved `t_min_c` and `t_mean_c` in `_map_raw_detection_to_orthomosaic()`, filtered consensus-rejected mapped single-view glare out of Option 2 `raw_image_results`, and parallelized Option 2 multi-view glare radiometry (`thermoai/inference.py`).
  4. Synced live SQLite review statuses, exclusions, reclassifications, geometry edits, and manual detections into QGIS plugin GeoJSON exports (`thermoai/routes/qgis_plugin.py`).
- **Next exact resume point on `Continue` (Cycle 3/4 deep audit):**
  1. Line-by-line inspection of `thermoai/vlm_review.py`, `thermoai/ai_copilot.py`, `thermoai/mcp_server.py`, `thermoai/negative_samples.py`, `thermoai/annotation.py`, `thermoai/labelinspector.py`, `thermoai/store.py`, and `thermoai/retention.py`, followed by full cross-module integration and cleanup passes.


## 2026-12-17 — Cycle 3/4 VLM, Co-Pilot, Label Inspector, Negative Samples & Annotation Audit Handover (v2.9.28)

- **Current application version:** `2.9.28` (incremented from `2.9.27`)
- **Delivered archive:** `SolarPV_v2_9_28.zip`
- **Completed implementations (`AUD-2928-01` .. `AUD-2928-04`):**
  1. Added `VLMReviewLedger.release_consumed()` rollback on failed `store.batch_reclassify_detections()` commits (`C13`) and hardened `_parse_json_response()` against prose-wrapped Gemini/Anthropic JSON responses (`thermoai/vlm_review.py`, `thermoai/api.py`).
  2. Added percentile contrast normalization (`_scale_channel`) for 16-bit/float32 (`I`, `I;16`, `F`) thermal PNGs in VLM crop encoding, Negative Samples previews, and Annotation overviews (`thermoai/vlm_review.py`, `thermoai/negative_samples.py`, `thermoai/annotation.py`).
  3. Added automatic image + sidecar backup before deletion when clearing boxes in Label Inspector, fixed `.png.aux.xml` GDAL PAM sidecar removal, and switched label saves to atomic `os.replace` writes (`thermoai/labelinspector.py`).
  4. Added `crs_wkt` preservation and safe `json.dumps(...)` YAML `path:` quoting in Annotation dataset export, plus chained Co-Pilot job monitoring (`train_from_make_data_job`, `detect_from_training_job`) and `markReviewedZipStale()` refresh signaling (`thermoai/annotation.py`, `thermoai/web/index.html`).
- **Next exact resume point on `Continue` (Cycle 4/5 cross-module & remaining subsystem audit):**
  1. Line-by-line inspection of `thermoai/mcp_server.py`, `thermoai/ai_training.py`, `thermoai/store.py` (migrations, backup/restore, job recovery & retention interactions), `thermoai/object_storage.py`, `thermoai/defect_stitching.py`, `thermoai/module_association.py`, `thermoai/onnx_detector.py`, and final cross-module cleanup/consolidation pass.


## 2026-12-17 — Cycle 4/5 Classwise Metrics End-to-End Syncing, MCP, AI Advisor & Stitching Handover (v2.9.29)

- **Current application version:** `2.9.29` (incremented from `2.9.28`)
- **Delivered archive:** `SolarPV_v2_9_29.zip`
- **Completed implementations (`AUD-2929-01` .. `AUD-2929-04`):**
  1. Closed all remaining classwise metrics syncing edge cases (`AUD-2929-01`): zero-TP validation epochs now emit `0.00%` for `nt_per_class > 0` instead of `None` (`—`), `BaseTrainer.final_eval()` writes `best.pt` `classwise_metrics.json` to `trainer.save_dir` / `run_dir` instead of `runs/obb/val`, standard/resumed runs always pass `mirror_metrics_dir=run_dir`, UI `classwiseUserCustomSelection` auto-selects newly evaluated classes without getting stuck on early empty snapshots, and `/shared-metrics` + MCP now include `classwise`.
  2. Fixed `TypeError` in `SolarPVMCPService.head_object()` and `ValueError` in `SolarPVMCPService.get_accelerator_queue()`, plus added explicit MCP approval summaries for `review_detection` and `batch_review_detections` (`AUD-2929-02`).
  3. Hardened `thermoai/ai_training.py` against prose-wrapped Gemini/Anthropic JSON responses and fixed negative-sample file-identity hashing in `summarize_training_sources()` (`AUD-2929-03`).
  4. Fixed stale exception variable logging and merged `source_frame_aliases`, `consensus_frame_count`, `t_max_c`, and `delta_t_c` across stitched multi-tile defects in `thermoai/defect_stitching.py` (`AUD-2929-04`).
- **Next exact resume point on `Continue` (Cycle 5 final consolidation & verification pass):**
  1. Deep audit of `thermoai/store.py` (backup/restore, process recovery, SQLite schema/WAL edge cases), `thermoai/dataset_builder.py` / `thermoai/dataset_jobs.py`, `thermoai/radiometry.py`, `thermoai/photo_registration.py`, and full cross-module dead-code/duplication & documentation reconciliation pass.


## 2026-12-17 — Separate Standard vs Sequential Metrics Subtabs & Cycle 5 Audit Handover (v2.9.30)

- **Current application version:** `2.9.30` (incremented from `2.9.29`)
- **Delivered archive:** `SolarPV_v2_9_30.zip`
- **Completed implementations (`AUD-2930-01` .. `AUD-2930-03`):**
  1. Split training metrics into dedicated **Standard Metrics** and **Sequential Metrics** subtabs with separate `LIVE` indicators, run-type dropdown filtering, per-stage native `1..N` epoch charts/tables, per-stage classwise validation accuracy, and a stage summary view (`thermoai/web/index.html`, `thermoai/training.py`, `thermoai/training_job_runner.py`, `thermoai/routes/training_metrics.py`).
  2. Fixed short-column whitespace `"Image Name"` POS tables, Metashape XML child `<location>`/`<reference>` `lon`/`lat` CRS detection, and XMP DMS + Southern/Western hemisphere sign parsing (`thermoai/plugins/raw_frame_registration.py`).
  3. Added a bounded thread-safe read-only Celsius array cache in `thermoai/radiometry.py` and dynamic version header stamping in `thermoai/dataset_builder.py`.
- **Audit completion status across Cycles 1–5:**
  - All active Python modules, UI script blocks, launchers, Docker compose profiles, PyInstaller `.exe` spec, training/live-metrics/sequential-metrics pipelines, inference/radiometry/registration, review/GeoJSON/ZIP/QGIS exports, VLM/Co-Pilot/MCP, and Label Inspector/Annotation/Make Data subsystems have been audited line-by-line and verified offline. Remaining acceptance gate is live Windows/GPU/Docker runtime execution (`pytest`, `Build_Windows_EXE.bat`, and live browser smoke test).


## 2026-12-17 — Default Cross-Class/Containment NMS & Module-Dimension Minimum-Size Filter Handover (v2.9.31)

- **Current application version:** `2.9.31` (incremented from `2.9.30`)
- **Delivered archive:** `SolarPV_v2_9_31.zip`
- **Completed implementations (`AUD-2931-01` .. `AUD-2931-02`):**
  1. Enabled cross-class overlap + `>= 0.65` containment NMS by default across orthomosaic tiles, full-frame raw images, SAHI tiles, `geospatial_nms`, and Option 2 raw-to-orthomosaic fusion (`thermoai/schemas.py`, `thermoai/obb.py`, `thermoai/geo_nms.py`, `thermoai/inference.py`, `thermoai/web/index.html`).
  2. Wired **Use module dimensions** (`width_m × height_m`) to actively delete detections physically smaller than `60%` of every configured PV module size (pre-NMS on single-module classes and post-stitching on multi-module classes, exempting BOS equipment and layout containers) across projected CRS, `EPSG:4326`, Option 2 mapped raw detections, and calibrated drone raw frames (`thermoai/inference.py`, `thermoai/inference_job_runner.py`).


## 2026-12-17 — Detect & Review Save All & Manual GeoJSON Missed-Issue Importer Handover (v2.9.32)

- **Current application version:** `2.9.32` (incremented from `2.9.31`)
- **Delivered archive:** `SolarPV_v2_9_32.zip`
- **Completed implementations (`AUD-2932-01` .. `AUD-2932-03`):**
  1. Added `POST /api/v1/detect/{job_id}/save-all` and **Save all** buttons in both the Detect & Review toolbar and Review decision panel (`Ctrl+S`) backed by a revision-safe (`_editRev`) `D.pendingById` ledger so latest edits across geometry, rotation, class, status, inspector notes, exclusions, and deletions always stick.
  2. Updated `export_reviewed_missed_issue()` and `record_reviewed_missed_issue()` so **Save all** automatically syncs all manually drawn boxes (`man-...`) into **Reviewed Missed Issues**, overwrites modified already-saved manual boxes in place without stale duplicates, and removes deleted/rejected/excluded manual boxes via `delete_reviewed_missed_issue()` and `SQLiteStore.retire_detection()`.
  3. Added `thermoai/missed_geojson_import.py`, `export_reviewed_missed_issues_batch()`, `POST /api/v1/detect/{job_id}/import-missed-geojson`, and the Detect & Review **Import missed issues from manual GeoJSON** UI so an external manual QC GeoJSON can be diffed against active detections and import **only missed issues** into both the live run and **Reviewed Missed Issues**.


## 2026-12-17 — Full-Asset GeoJSON Canvas Rendering & Cycle 5/6 Integration Handover (v2.9.33)

- **Current application version:** `2.9.33` (incremented from `2.9.32`)
- **Delivered archive:** `SolarPV_v2_9_33.zip`
- **Completed implementations (`AUD-2933-01` .. `AUD-2933-08`):**
  1. Fixed imported GeoJSON missed issues (`>100` total detections) not showing on the orthomosaic canvas by streaming all active detections for the asset (`limit: 2000` cursor loop) into `D.list` while keeping the DOM **Detections** table paginated at 100 rows/page, plus `#fbbf24` amber-gold manual/GeoJSON highlighting, `#fSource` filter, auto-selection on import, and viewport-aware class labels (`AUD-2933-08`).
  2. Rehydrated compacted SQLite detections in `email_delivery.enqueue()`, enforced hosted `SOLARPV_DATA_ROOT` path-jail and `reviewer` RBAC across review endpoints, skipped `excluded`/`rejected` features in manual GeoJSON import, normalized QGIS plugin `asset_path` matching, masked GeoTIFF NoData in VLM crops, and decoupled `annotation.py` from top-level `fastapi` imports (`AUD-2933-01` .. `AUD-2933-07`).


## 2026-12-17 — Cycle 7 Independent Comprehensive Re-Audit Handover (v2.9.34)

- **Current application version:** `2.9.34` (incremented from `2.9.33`)
- **Delivered archive:** `SolarPV_v2_9_34.zip`
- **Current audit cycle:** Cycle 7 (Independent Comprehensive Re-Audit — Clean-Pass Counter Reset to `0/2` after resolving `AUD-2934-01` .. `AUD-2934-06`)
- **Completed implementations (`AUD-2934-01` .. `AUD-2934-06`):**
  1. Scaled 16-bit (`I;16*`), 32-bit integer (`I`), and float32 (`F`) thermal frames via `_scale_channel()` in `/api/v1/image` (`thermoai/routes/raster_preview.py`).
  2. Enforced hosted `SOLARPV_DATA_ROOT` / `app_home/models` path-jail, symlink/reparse rejection, and full active-training concurrency guard in `/api/v1/model/export-onnx` (`thermoai/routes/onnx_export.py`, `thermoai/api.py`).
  3. Added `.json`, `.gpkg`, `.bmp`, `.webp`, and UTF-8 BOM (`utf-8-sig`) GeoJSON validation to `/api/v1/uploads/chunked` (`thermoai/routes/chunked_uploads.py`).
  4. Added `VLM` settings aliases/descriptions in `thermoai/ai_copilot.py` and forwarded `SOLARPV_AI_PROVIDER`, `SOLARPV_AI_FALLBACK_PROVIDERS`, and `SOLARPV_VLM_*` in `docker-compose.yml` and `docker-compose.multi.yml`.
  5. Deduplicated `BUILD_INFO_v*.json` and excluded `dist`/`build` in `.github/workflows/ci.yml`.
  6. Added lazily imported `cryptography`, `cryptography.fernet`, `jwt`, and `yaml` to `SolarPV.spec` for standalone Windows `.exe` builds.
- **Next exact resume point on `Continue` (Clean Comprehensive Re-Audit Pass 1 of 2):**
  1. Execute Clean Comprehensive Re-Audit Pass 1 of 2 across all lifecycle modules (`Install/Launchers` -> `Ingest/Radiometry/Contrast` -> `Dataset Builder/Supervision/Folder Split` -> `YOLO26-OBB Training/Worker` -> `Inference/ONNX/GeoNMS/Registration/Consensus` -> `Detect & Review/VLM/Co-Pilot/MCP` -> `Export/QGIS/Email/Backup/Retention`). If zero actionable defects are found, advance to Clean Pass 2 of 2; if any defect is found, resolve immediately and reset clean-pass counter.


## 2026-12-17 — Cycle 7 Security, Persistence & Geospatial Re-Audit Handover (v2.9.35)

- **Current application version:** `2.9.35` (incremented from `2.9.34`)
- **Delivered archive:** `SolarPV_v2_9_35.zip`
- **Current audit cycle:** Cycle 7 (Independent Comprehensive Re-Audit — Clean-Pass Counter Reset to `0/2` after resolving `AUD-2935-01` .. `AUD-2935-06`)
- **Completed implementations (`AUD-2935-01` .. `AUD-2935-06`):**
  1. Enforced hosted `SOLARPV_DATA_ROOT` path-jail and symlink rejection across `/api/v1/annotation/*` (`thermoai/annotation.py`, `thermoai/api.py`).
  2. Enforced hosted `SOLARPV_DATA_ROOT` / `app_home/negative_samples` path-jail across `/api/v1/train/negative-samples/*` (`thermoai/routes/negative_samples.py`, `thermoai/api.py`).
  3. Added `reject_linked_path_components` to `LocalObjectStorage._resolve()` and hardened `/api/v1/hosted/files` against relative CWD resolution and Windows reparse junctions (`thermoai/object_storage.py`, `thermoai/routes/workspace.py`).
  4. Populated real active `detection_count` on project runs in `SQLiteStore.list_project_records()` and hardened CSV/JSON project reports against formula injection and header characters (`thermoai/store.py`, `thermoai/routes/projects.py`).
  5. Elevated `GET /api/v1/system/worker-logs`, `GET /api/v1/system/email/config`, and `GET /api/v1/system/docker-host` to `"admin"` in hosted RBAC and routed worker-log reads through bounded, secret-redacted `diagnostics._read_log_tail()` (`thermoai/auth.py`, `thermoai/routes/system_integrations.py`).
  6. Added post-reprojection `shapely.make_valid()` repair and `O(1)` `geom_id_to_index` fallback on `ModuleCatalog` (`thermoai/module_association.py`).
- **Next exact resume point on `Continue` (Clean Comprehensive Re-Audit Pass 1 of 2):**
  1. Execute Clean Comprehensive Re-Audit Pass 1 of 2 across all remaining modules (`thermoai/folder_supervision.py`, `thermoai/grayscale_dataset.py`, `thermoai/dataset_index.py`, `thermoai/training_job_runner.py`, `thermoai/training_worker_service.py`, `thermoai/plugins/raw_frame_registration.py`, `thermoai/export.py`, `thermoai/mcp_server.py`, `run_api.py`, `run_training_worker.py`, and `thermoai/web/index.html`). Advance clean-pass counter to `1/2` (and execute Pass `2/2` in the same run if zero defects are found) or fix any newly discovered defect and reset clean-pass counter.


## 2026-12-17 — Cycle 7 Completion & Two Consecutive Clean Passes Verified Within Validated Scope (v2.9.36)

- **Current application version:** `2.9.36` (incremented from `2.9.35`)
- **Delivered archive:** `SolarPV_v2_9_36.zip`
- **Current audit cycle:** Cycle 7 Completed (`2/2` consecutive clean comprehensive audit passes completed across all 225 Python modules, `thermoai/web/index.html`, `SolarPV.spec`, Windows Batch/PowerShell installers, Docker Compose profiles, and JSON schemas within the source-code & offline-automated-test scope)
- **Completed implementations (`AUD-2936-01` .. `AUD-2936-05`):**
  1. Brought `run_training_worker.py --poll-queue` into full parity with single-shot worker execution (`SOLARPV_TRAINING_JOB_TIMEOUT_SECONDS`, symlink checks, terminal-state fallback `JobTimeout`/`WorkerIncomplete`, and `.cancel`/`.pause` marker cleanup).
  2. Added BigTIFF (`.btf`) support to `thermoai/dataset_index.py` (`_RASTER_SUFFIXES`).
  3. Hardened `thermoai/export.py` (`_atomic_write_json`) with symlink rejection, unique UUID sibling `.tmp` files, `os.fsync`, and guaranteed cleanup.
  4. Hardened `thermoai/grayscale_dataset.py` with black-background alpha compositing for transparent `RGBA`/`LA`/`P` NoData pixels, atomic image saves, and dataset-local absolute + relative path remapping in `export_manifest.json`.
  5. Extended `thermoai/mcp_server.py` (`_sanitize_mcp_value`) to strip `*_dir` and `source_root` keys across all mount layouts.
- **Verification Matrix Summary:**
  - **Source-code & AST/Undefined-Name verified:** `225/225` Python files + `SolarPV.spec` + `thermoai/web/index.html` + `10/10` launcher/version markers (`0` errors).
  - **Automated-test verified (offline sandbox):** `95` test functions passed (`0` failures); `101` tests skipped due to unavailable offline third-party wheels/fixtures (`pytest`, `fastapi`, `httpx`, `rasterio`, `onnxruntime`, `PyYAML`, `torch`, `ultralytics`).
  - **Production-environment verification pending (requires target Windows/GPU/Docker host):** `Build_Windows_EXE.bat` PyInstaller `.exe` build, `python -m pytest -q` with full optional wheels installed, `deployment_preflight.py --runtime --docker`, and live CUDA training/inference parity.


## 2026-12-18 — v2.9.37 Hybrid Pipeline, VLM SFT/RAG, Multi-Tile Tracker/String/Combiner-Offline Fix & 5-Run Audit

- **Current application version:** `2.9.37`
- **Delivered archive:** `SolarPV_v2_9_37.zip`
- **5-Run Audit Summary:** `5/5` consecutive passes passed (`227` Python modules + `SolarPV.spec`, `0` undefined names, `0` unresolved OpenAPI route annotations, `607` unique HTML DOM IDs with 100% Detect & Review control parity, `99` offline unit/regression tests passed with `0` failures).


## 2026-12-18 — v2.9.38 Universal Zero-`flyr` FLIR & Sentera Radiometry + Line-by-Line Inference Hardening

- **Current application version:** `2.9.38`
- **Delivered archive:** `SolarPV_v2_9_38.zip`
- **5-Run Audit Summary:** `5/5` consecutive passes passed (`229` Python modules + `SolarPV.spec`, `0` undefined names, `0` residual `flyr` imports, `0` unresolved OpenAPI route annotations, `102` offline unit/regression tests passed with `0` failures).


## 2026-12-18 — v2.9.40 VLM `needs_review` Triage Scoping, Site RAG + Delta-T Prompt Context, Multi-Turn Tool Loop & Recent Audit Fixes

- **Current application version:** `2.9.40`
- **Delivered archive:** `SolarPV_v2_9_40.zip`
- **5-Run Audit Summary:** `5/5` consecutive passes passed (`231` Python modules + `SolarPV.spec`, `0` undefined names, `0` unresolved OpenAPI route annotations, `611` unique HTML DOM IDs, `106` executed unit/regression tests passed with `0` failures).


## 2026-12-18 — v2.9.41 Strict Thermal Reflectance Map Radiometry, QGIS Vector Suite (`V` Slanting), Clear/Replace GeoJSON & API Catalog Upgrade

- **Current application version:** `2.9.41`
- **Delivered archive:** `SolarPV_v2_9_41.zip`
- **5-Run Audit Summary:** `5/5` consecutive passes passed (`232` Python modules + `SolarPV.spec`, `0` undefined names, `0` unresolved OpenAPI route annotations, `642` unique HTML DOM IDs, `108` executed unit/regression tests passed with `0` failures).


## 2026-12-19 — v2.9.65 Master One-Time Training Readiness Audit, v2.9.63.1 Merge & Stress Verification
- **Current application version:** `2.9.65`
- **Delivered archive:** `SolarPV_v2_9_65.zip`
- **Audit cycle:** Cycle 32 (267 Python modules AST/symtable clean, 2-head BCE + AdamW/SGD/EMA PyTorch 2.2.2 math oracle PASS, 328/328 remap combinations PASS, 1,024-submission / 64-job concurrent SQLite stress test PASS, 59/59 Pydantic v2 schemas PASS; Windows Python 3.10 + NVIDIA CUDA 1024x1024 M-OBB workstation preflight gate ready to execute before starting production training).


## 2026-12-19 — v2.9.66 Universal Binary `.zip` Run Emission & Cycle 33 Audit Closure
- **Current application version:** `2.9.66`
- **Delivered archive:** `SolarPV_v2_9_66.zip`
- **Audit cycle:** Cycle 33 (267 Python files AST/symtable clean, 614k-char React JS balanced, PyTorch 2.2.2 2-head BCE + AdamW/SGD/EMA oracle PASS, 328/328 remap combinations PASS, live Orthomosaic `.zip` & Training bundle `.zip` generation + integrity tests PASS, clean-extraction `run_preflight` PASS).


## 2026-12-19 — v2.9.67 Cycle 34 Training/Dataset Handoff Supervision Closure, Security Path-Jail, Retention Guard & Automated Suite Execution
- **Current application version:** `2.9.67`
- **Delivered archive:** `SolarPV_v2_9_67.zip`
- **Audit cycle:** Cycle 34 (268 Python modules AST/symtable clean, 615k-char React JS balanced, live unit/regression suite sweep executed with 0 failures, PyTorch 2.2.2 2-head BCE + AdamW/SGD/EMA oracle PASS, 328/328 remap combinations PASS, binary `.zip` emission verified across Detection, Batch, Training, Dataset, and ONNX workflows).


## 2026-12-19 — v2.9.67.1 4-Segment Point-Release Baseline & Consolidated Change Summary
- **Current application version:** `2.9.67.1` (future point updates follow `2.9.67.2`, `2.9.67.3`, …)
- **Delivered archive:** `SolarPV_v2_9_67_1.zip`


## 2026-12-19 — v2.9.67.2 24GB GPU Two-Stage YOLO26m + Qwen3-VL-8B/32B Release, Make Data Fix, Live Metrics Sync, QGIS Select-All & Universal Log/VLM Downloads
- **Current application version:** `2.9.67.2`
- **Delivered archive:** `SolarPV_v2_9_67_2.zip`


## 2026-12-19 — v2.9.67.3 Startup `Query` / `FileResponse` / `JSONResponse` Hotfix & Live `create_app()` Verification
- **Current application version:** `2.9.67.3`
- **Delivered archive:** `SolarPV_v2_9_67_3.zip`


## 2026-12-19 — v2.9.67.4 Cycle 36 Audit Closure (VLM Model-First Loop, Unlimited Bulk Review, Persistent VLM State & Make Data Warning)
- **Current application version:** `2.9.67.4`
- **Delivered archive:** `SolarPV_v2_9_67_4.zip`


## 2026-12-19 — v2.9.67.7 Cycle 37 Full Audit Limitation & Regression Closure
- **Current application version:** `2.9.67.7`
- **Delivered archive:** `SolarPV_v2_9_67_7.zip`


## 2026-12-20 — v2.9.67.13 & v2.9.67.14 Cycle 38 Increments 1–2 (Save-All Sync, RGB Removal, Logs, 24GB GPU Batching, Master GeoJSON Collar Guard, Inference-Only Make-Data Parallelism & Parallel Train Scan)
- **Current application version:** `2.9.67.14`
- **Delivered archive:** `SolarPV_v2_9_67_14.zip`
- **Current audit cycle:** Cycle 38 (Increment 2 of 4 completed).
- **Completed in Increment 1 (`v2.9.67.13`) & Increment 2 (`v2.9.67.14`):**
  1. `ProtectedImg` recursion fix, OpenAPI log route annotation fix (`404` on missing log), Exports button unsplicing, restored `Select All [S]` bulk toolbar actions, RGB training preset & `+ RGB classes` removal, orthomosaic pin marker removal, Save-All `deleted: true` retirement + `sync_confirmed_positive_feedback_for_detection()` (`1.0x` pool copy), `viewLog()` `res.content` fix, and full inference/missed job-log download.
  2. `YOLO26OBBAdapter.predict_batch()` `torch.inference_mode()` + multi-GPU FP16, `resolve_vram_aware_batch_size()` (`8 -> 24` on `>=20 GiB` CUDA GPUs, max `64`), `1 GiB` tile prefetch buffer, batched + ONNX-capable `run_batch_folder_detect_and_compare()`, Master GeoJSON projected-CRS + exterior border-collar flood masking, Make-Data `HTTP 409` block during active `training` while allowing throttled parallelism during `inference`, and parallel pruned `discover_dataset_yamls()` + `_load_source()` label scanning.
- **Verification summary:** Source-code verified (`268` Python files passed `ast.parse` and `symtable` lexical-scope check with `0` undefined symbols; targeted unit tests executed on collar flood-masking, parallel YAML discovery, and VRAM batch resolver). Live FastAPI/CUDA 24 GB runtime acceptance pending on target workstation.
- **Next exact implementation (Increment 3 — `v2.9.67.15`):** Replace FastAPI in-process thread in `/api/v1/detect/batch-folder-job` (`thermoai/routes/detection_actions.py`) and browser `for`-loop in `DetectPage.runBatchDetectAndCompare()` (`thermoai/web/index.html`) with durable SQLite queued `inference` jobs drained by `thermoai.inference_worker` (`local` subprocess or `external` `--poll-queue` worker) with post-inference GeoJSON auto-grading in `InferenceJobRunner`, plus non-unmounting workspace tab persistence so switching tabs or refreshing never drops live progress.


## 2026-12-20 — v2.9.67.15 Cycle 38 Increment 3 (Decoupled SQLite Worker Batch Queue & Non-Unmounting Tab/Refresh Persistence)
- **Current application version:** `2.9.67.15` (Increment 3 of 4 completed).
- **Delivered archive:** `SolarPV_v2_9_67_15.zip`
- **Next exact implementation (Increment 4 — `v2.9.67.16`):** Native XYZ tile pyramid streaming (`/api/v1/runs/{run_id}/tiles/...`) + bilinear high-res GeoTIFF overviews with crisp SVG overlays, `open_manual_workspace` asset-link fix, full version synchronization, and test-suite fixture alignment.


## 2026-12-20 — v2.9.67.16 Cycle 38 Increment 4 Complete (Native XYZ Tile Streaming, Bilinear Thermal Overviews, Manual Workspace Asset Link & Full Version/Test Sync)
- **Current application version:** `2.9.67.16` (Cycle 38 Increment 4 of 4 completed).
- **Delivered archive:** `SolarPV_v2_9_67_16.zip`
- **Verification summary:** Source-verified across all 268 Python files (`ast.parse`, `symtable`, undefined-name analyzer = 0 errors), balanced JS lexer on React UI bundle, `test_detection_review_ui.py` all 6 test functions executed & passed, `enhance_display_rgb_uint8` dark-thermal stretch test passed, `open_manual_workspace` -> `run_assets` link smoke test passed, and `run_preflight` (`application_tree`, `version_consistency`, `class_taxonomy` = passed). Physical 24 GB CUDA GPU & live ASGI workstation verification remain pending on the target Windows host.


## 2026-12-20 — v2.9.67.17 Cycle 39 Full Extracted Audit, Deduplication, RBAC & Regression Closure
- **Current application version:** `2.9.67.17`
- **Delivered archive:** `SolarPV_v2_9_67_17.zip`


## 2026-12-20 — v2.9.67.18 Harvested Feedback Supervision Mask Parity & Make Dataset Master-GeoJSON Closure
- **Current application version:** `2.9.67.18`
- **Delivered archive:** `SolarPV_v2_9_67_18.zip`


## 2026-12-20 — v2.9.67.19 Review Raw-Frame Inspector Live Ortho↔Raw UI Wiring Closure
- **Current application version:** `2.9.67.19`
- **Delivered archive:** `SolarPV_v2_9_67_19.zip`


## 2026-12-20 — v2.9.67.20 AI Advisor Rebranding, 41-Tool MCP Expansion with Sequential Metrics, and 24GB Run Settings Recommender
- **Current application version:** `2.9.67.20`
- **Delivered archive:** `SolarPV_v2_9_67_20.zip`


## 2026-12-20 — v2.9.67.21 Cycle 40 Sidebar VLM/Advisor Fix, MCP Connector Status & `mcp>=1.30.0` Security Floor
- **Current application version:** `2.9.67.21`
- **Delivered archive:** `SolarPV_v2_9_67_21.zip`
