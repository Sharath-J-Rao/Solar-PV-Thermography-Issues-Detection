# PROJECT_AUDIT.md — HelioRise

## Desired Outcome & Active Requirement Checklist (`v2.9.68.10` / `cp0126`)
- [x] Verify parent checkpoint `HelioRise_v2.9.68.10_cp0125.zip` (`v2.9.68.10` / `cp0125`, SHA-256 `a0e2661f72257636dc2b0164dfc1e92d732ff39e149bd84c4fc0998be010e305`) central directory, path safety, CRC, and 862-file `FILE_MANIFEST.json` digests.
- [x] Strictly localize ALL MCP access (including `Auto-approve all tools (full)` and `solarpv_api_request`) to `PATHS.DataParentFolder` + configured SolarPV workspace (`SOLARPV_HOME`) + `app_root` (for `mcp-source/*`), blocking outside host folders, `PATHS` repointing escapes, OS browse endpoints, and MCP policy self-escalation (`HR-126`).
- [ ] Execute 2 consecutive zero-defect whole-codebase audit passes (`HR-127` next) & WS14 target-host acceptance (`HR-WS14-BOOT` + `HR-P1`–`HR-P4`).

## Release `2.9.68.10` (`cp0126`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.10_cp0126.zip` (parent `HelioRise_v2.9.68.10_cp0125.zip`, SHA-256 `a0e2661f72257636dc2b0164dfc1e92d732ff39e149bd84c4fc0998be010e305`)
- **Last verified build:** `HelioRise_v2.9.68.10_cp0126.zip` (`111` passed, `0` failed, `3` pending, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-126-MCP-PARENT-FOLDER-JAIL-MIDDLEWARE`, `HR-126-MCP-SETTINGS-NO-SELF-ESCALATION-OR-ROOT-ESCAPE`
- **Summary & Decisions:**
  - Investigated the user's boundary check ("The full access is localized to the parent folder only right?") and discovered that in desktop mode (`hosted_data_root is None`), while `mcp-data/*` and `mcp-source/*` were path-jailed, an MCP agent in `full` mode could previously supply outside paths to other endpoints (`/api/v1/dataset/inspect`, `/api/v1/train`, `/api/v1/detect`, `/api/v1/browse`) or call `PUT /api/v1/settings` to repoint `PATHS.DataParentFolder` to an arbitrary disk directory.
  - Implemented `validate_mcp_request_parent_folder_jail()` (`thermoai/mcp_data_access.py`), wired `X-SolarPV-MCP-Client: 1` on `SolarPVApiClient.request()` (`thermoai/mcp_server.py`), and enforced server-side path-jailing in `local_api_security` (`thermoai/api.py`). Every MCP path argument must now resolve inside `PATHS.DataParentFolder` (or configured SolarPV workspace / `SOLARPV_HOME`, plus `app_root` strictly for `/api/v1/system/mcp-source/*`), and MCP is blocked from mutating `AI_COPILOT.Mcp*`, repointing `PATHS.*` outside `DataParentFolder`, or invoking `/api/v1/browse`, `/api/v1/workspace/browse`, `/api/v1/system/mcp/policy`, `/api/v1/system/open-folder`, or `/api/v1/backup/restore`.
  - Clean-pass counter resets to `0` because `cp0126` fixed a real boundary gap; run `HR-127` next.
  - Rollback: restore `HelioRise_v2.9.68.10_cp0125.zip` (`a0e2661f72257636dc2b0164dfc1e92d732ff39e149bd84c4fc0998be010e305`).
- **Exact next action:** Reply `continue` for `HR-127` (Consecutive Clean Audit Pass #1) or extract `HelioRise_v2.9.68.10_cp0126.zip` on WS14, set `DataParentFolder`, and run **Run Tests → Run All Tests**.

---

## Release `2.9.68.10` (`cp0125`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.10_cp0125.zip` (parent `HelioRise_v2.9.68.10_cp0124.zip`, SHA-256 `6adea7ad733f517fb49d3c6a4d76982ed3a5a1b4f105f339e6683361e2cac159`)
- **Last verified build:** `HelioRise_v2.9.68.10_cp0125.zip` (`110` passed, `0` failed, `3` pending, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-125-DYNAMIC-SQL-AND-POPEN-PIPE-AUDIT-VERIFIED`, `HR-125-SOURCE-SENSITIVE-PATH-PRECISION`, `HR-125-LARGE-SOURCE-EDIT-REPLACE-ALL-AND-DELETE`, `HR-125-HOSTED-FULL-REMOTE-POLICY-UNLOCK`, `HR-125-MCP-LONG-OP-TIMEOUTS-AND-HOT-WORKER-RELOAD`, `HR-125-VLM-TRAINER-OPTIMIZE-SAFE-STDOUT`
- **Summary & Decisions:**
  1. Audited every dynamic SQL statement across `thermoai/store.py`, `thermoai/dataset_index.py`, `thermoai/backup.py`, and `thermoai/annotation.py` (all 100% allowlisted & `?`-parameterized) and every `subprocess.Popen` call across production modules (replacing 4 `-O`-fragile `assert *.stdout is not None` lines in `thermoai/vlm_trainer.py` with `if *.stdout is not None:`).
  2. Audited full-mode MCP source/app control end-to-end and fixed 5 real operational gaps:
     - Added `_is_sensitive_source_path()` in `thermoai/mcp_data_access.py` so real source/test/template files (`thermoai/secret_store.py`, `tests/test_*_tokens.py`, `.env.example`) are no longer falsely blocked by substring `"secret"`/`"token"`/`".env"` checks, while actual `.env`, `.enc`, `.key`, `.sqlite3`, `user_settings.json`, and `email_credentials*` files remain strictly blocked.
     - Raised `_MAX_MCP_WRITE_BYTES`, `search_mcp_source`, and `mcp_server._MAX_RESPONSE_BYTES` from `2 MiB` to `8 MiB` (covering `1.63 MiB` `thermoai/web/index.html`), added `replace_all: bool = False` to `solarpv_edit_source_file`, and added `POST /api/v1/system/mcp-source/delete` + `solarpv_delete_source_file` (gated strictly to `_require_full_connector_mode`).
     - Added `POST /api/v1/system/mcp-source/reload-workers` + `solarpv_reload_workers` (`98` total MCP tools) to invalidate Python import caches and recycle warm persistent worker subprocesses after Python source edits without manual restart.
     - Raised `SolarPVApiClient` default timeout from `8s` to `30s` (`300s` on heavy dataset/VLM/ONNX-export/preflight routes) and unlocked hosted `/api/v1/system/mcp-source/*` & `/api/v1/tests/*` when an admin explicitly locks `McpAutoApproveMode="full"` + `McpAllowRemoteAutoApprove=True`.
  - Clean-pass counter resets to `0` because `cp0125` remediated 5 findings; run `HR-126` next.
  - Rollback: restore `HelioRise_v2.9.68.10_cp0124.zip` (`6adea7ad733f517fb49d3c6a4d76982ed3a5a1b4f105f339e6683361e2cac159`).
- **Exact next action:** Reply `continue` for `HR-126` (Consecutive Clean Audit Pass #1) or extract `HelioRise_v2.9.68.10_cp0125.zip` on WS14 and run **Run Tests → Run All Tests**.

---

## Release `2.9.68.10` (`cp0124`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.10_cp0124.zip` (parent `HelioRise_v2.9.68.10_cp0123.zip`, SHA-256 `ffe667dcf5fbd1cebeffe3a7aefc068847dc0b77bc76965c84dd849af6957771`)
- **Last verified build:** `HelioRise_v2.9.68.10_cp0124.zip` (`107` passed, `0` failed, `3` pending, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-124-FIX-COMPARE-RUNS-DIR-ARG`, `HR-124-FIX-EXPORT-ONNX-AND-OLLAMA-KEYS`, `HR-124-FIX-REGISTER-AND-ACTIVE-MODEL-CONTRACTS`, `HR-124-FIX-FEEDBACK-POOLS-AND-MCP-LOG-TEXT-TAIL`
- **Summary & Decisions:**
  - Ran automated cross-layer AST linking audit across all `379` Python files (`136` prod), `290` FastAPI routes (`0` duplicates), `96` MCP tools (`92/92` valid links), and `FIELDS` schemas. Confirmed cited PDF audit defects are closed in source (including `:ort_rollback` `%ORT_RESTORED_EXTRA%` and `list_jobs()` SQL `LIMIT`), and uncovered + fixed **8 real live crash/contract bugs**:
    1. `api.py`: `compare_models_endpoint` 0-arg `resolve_configured_runs_dir()` `TypeError`.
    2. `api.py`: `export_model_unified` wrong Ollama keys (`base_ollama_model`/`output_model_name`).
    3. `api.py`: `export_model_unified` non-existent `export_model_to_onnx` `ImportError` (wired to `YOLO26OBBModel.export_onnx()`).
    4. `api.py`: `register_model_unified` invalid `settings.update({"INFERENCE": ...})` `SettingsError` (wired to `ui_state.update(...)`).
    5. `api.py` + `mcp_server.py`: `set_active_model` `model_path` vs `weights_path` HTTP 422.
    6. `routes/feedback.py`: `pools[]` silently clearing `"all"` (added canonical alias map).
    7. `mcp_server.py`: `get_worker_logs` `lines=` vs `tail=` + `kind=`.
    8. `mcp_server.py`: `get_training_log` JSON-decode crash on `text/plain` response (added `allow_text=True` + tail slicing).
  - Verified `/api/v1/annotation/*` and `/api/v1/labels/*` are mounted via `thermoai/annotation.py` and `thermoai/labelinspector.py`.
  - Clean-pass counter resets to `0` because `cp0124` fixed 8 defects; run `HR-125` next.
  - Rollback: restore `HelioRise_v2.9.68.10_cp0123.zip` (`ffe667dcf5fbd1cebeffe3a7aefc068847dc0b77bc76965c84dd849af6957771`).
- **Exact next action:** Reply `continue` for `HR-125` (consecutive clean audit pass #2) or extract `HelioRise_v2.9.68.10_cp0124.zip` on WS14 and run **Run Tests → Run All Tests**.

---

## Release `2.9.68.10` (`cp0123`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.10_cp0123.zip` (parent `HelioRise_v2.9.68.10_cp0122.zip`, SHA-256 `24a1b677567623edf868fae1583b2aee52b1162865cb9719a17abe6297b58cdb`)
- **Last verified build:** `HelioRise_v2.9.68.10_cp0123.zip` (`102` passed, `0` failed, `3` pending, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-123-PARENT-FOLDER-GEOJSON-AND-DELETE-MCP-ACCESS`, `HR-123-ERROR-LOG-AND-SOURCE-SEARCH-SELF-HEALING-MCP`, `HR-123-ANTIGRAVITY-SERVERURL-AND-REMOTE-TUNNEL-TESTS`
- **Summary & Decisions:**
  - Audited `cp0122` against the user's question ("can ChatGPT/Antigravity access everything in the parent folder, access data, and make required changes on error?") and closed three concrete gaps: added `.geojson`/`.kml`/`.xml`/`.tsv`/`.py` + `solarpv_delete_data_file` in `mcp_data_access.py`; added `solarpv_list_source_files`, `solarpv_search_source`, `solarpv_get_system_logs`, `solarpv_get_worker_logs`, and `solarpv_get_training_log` (`96` total MCP tools); unlocked `/api/v1/tests/*` over authenticated tunnels when `full + allow_remote` is locked on the server; and exposed Antigravity `"serverUrl"` remote config metadata.
  - Note on operational boundaries: Python backend source edits require restarting the HelioRise server/worker process to reload modified modules (while edited datasets, labels, GeoJSONs, settings, and HTML take effect immediately); ChatGPT Web Developer Mode requires an HTTPS tunnel to `/mcp`, whereas Antigravity & Codex can connect locally via `stdio` or remotely via `serverUrl`.
  - Rollback: restore `HelioRise_v2.9.68.10_cp0122.zip` (`24a1b677567623edf868fae1583b2aee52b1162865cb9719a17abe6297b58cdb`).
- **Exact next action:** Extract `HelioRise_v2.9.68.10_cp0123.zip` on WS14, set `DataParentFolder`, lock **Auto-approve all tools (full)** (+ **Allow remote systems** for ChatGPT HTTPS `/mcp`), and click **Run Tests → Run All Tests**.

---

## Release `2.9.68.10` (`cp0122`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.10_cp0122.zip` (parent `HelioRise_v2.9.68.10_cp0121.zip`, SHA-256 `9a80276f52ae5d591adeb5fecf42872ca8283fd9a8fc642b96b6119208a1f714`)
- **Last verified build:** `HelioRise_v2.9.68.10_cp0122.zip` (`100` passed, `0` failed, `3` pending, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-122-FIX-MCP-PUT-PATCH-AND-QUERY-PARAMS`, `HR-122-FIX-SCHEDULER-SANITIZE-TECH-ALIAS`, `HR-122-FULL-MODE-ONLY-EDIT-WRITE-MCP-AND-SOURCE-AST-GUARD`, `HR-122-CODEX-TOML-AND-ANTIGRAVITY-AUTO-CONFIG`
- **Summary & Decisions:**
  - Fixed two live runtime defects in `thermoai/mcp_server.py`: `SolarPVApiClient.request()` previously rejected `PUT`/`PATCH` and `?` in paths (breaking `solarpv_update_settings`, `solarpv_update_ui_state`, and `project_id`-scoped VLM RAG/feedback tools). Also fixed `_sanitize_run_item()` in `thermoai/training_scheduler.py` so `"poly"`/`"thinfilm"` map to canonical `"crystalline_silicon"`/`"thin_film"`.
  - Implemented strict `full`-connector-mode-only full edit & write access (`_require_full_connector_mode()`): when `Auto-approve all tools (full)` is locked in the MCP connector, Antigravity & Codex gain zero-human-intervention access to `solarpv_api_request` (any `/api/v1/*` endpoint), `solarpv_write_data_file` (path-jailed atomic writes to labels/YAML/JSON), and `solarpv_read_source_file` / `solarpv_edit_source_file` (atomic AST-validated source editing), plus `solarpv_apply_settings_preset` and `solarpv_delete_training_run` (`90` total MCP tools). When connector mode is `off` or `scoped`, those full-edit tools fail closed with `PermissionError`.
  - Extended `auto_configure_mcp_hosts()` (`thermoai/routes/system_integrations.py`) to upsert `[mcp_servers.solarpv]` into `~/.codex/config.toml` and added **Copy Codex TOML** in `thermoai/web/index.html`.
  - Rollback: restore `HelioRise_v2.9.68.10_cp0121.zip` (`9a80276f52ae5d591adeb5fecf42872ca8283fd9a8fc642b96b6119208a1f714`).
- **Exact next action:** Extract `HelioRise_v2.9.68.10_cp0122.zip` on WS14, select **Auto-approve all tools (full)** -> **Save & Lock Policy** -> **Auto-configure local hosts** (Antigravity + Codex), and click **Run Tests → Run All Tests**.

---

## Release `2.9.68.10` (`cp0121`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.10_cp0121.zip` (parent `HelioRise_v2.9.68.10_cp0120.zip`, SHA-256 `f9a180a37139b4dcc1853143ea95049e0c1fba58f2495961902dc06fa6c3b008`)
- **Last verified build:** `HelioRise_v2.9.68.10_cp0121.zip` (`98` passed, `0` failed, `3` pending, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-121-FIX-LR0-CRASH-AND-PARAM-CANONICALIZATION`, `HR-121-MCP-AUTO-APPROVE-SAVE-LOCK-AND-REMOTE-OPTIN`, `HR-121-FULL-REMOTE-WEBAPP-CONTROL-84-MCP-TOOLS`
- **Summary & Decisions:**
  - Root-caused `TrainingExecutionError: Unknown training setting: Lr0` at `thermoai/training_job_runner.py:692` to `thermoai/training_scheduler.py` emitting `"Lr0"` alongside `"LR0"`. Fixed emitter to emit canonical `"LR0"` only, normalized `technology_filter` aliases (`poly`/`thinfilm`), and added case/arg-alias canonicalization in `training_job_runner.py` so casing mismatches never crash training while unknown keys still raise `SettingsError`.
  - Added durable server-side `McpAutoApproveMode` (`off|scoped|full`) + explicit opt-in `McpAllowRemoteAutoApprove` (`bool`), `POST /api/v1/system/mcp/policy` (admin RBAC), a **Save & Lock Policy** button + **Allow remote systems (LAN / Tunnel / ChatGPT)** checkbox in `index.html`, and live server-policy lookup in `mcp_server.py` while keeping default remote policy fail-closed (`test_hr109` preserved).
  - Exposed 16 new full-webapp control/edit MCP tools (`84` total) covering Settings, UI State, Projects, Models, Scheduler Lists, Copilot Resume, VLM RAG Rules, Feedback Pools, and Test Runner.
  - Rollback: restore `HelioRise_v2.9.68.10_cp0120.zip` (`f9a180a37139b4dcc1853143ea95049e0c1fba58f2495961902dc06fa6c3b008`).
- **Exact next action:** Extract `HelioRise_v2.9.68.10_cp0121.zip` on WS14, click **Save & Lock Policy** on **Auto-approve all tools (full)** + **Allow remote systems**, and verify Sequential Train + Run All Tests (or reply `continue` for `HR-122`).

---

## Release `2.9.68.10` (`cp0120`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.10_cp0120.zip` (parent `HelioRise_v2.9.68.10_cp0119.zip`, SHA-256 `04fe3024e1b3795e092e0c51879424af36dfc40a66fe4f7820c56e0b64008bb1`)
- **Last verified build:** `HelioRise_v2.9.68.10_cp0120.zip` (`96` passed, `0` failed, `3` pending, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-120-DYNAMIC-SEQUENTIAL-ADD-RUN`, `HR-120-MCP-SCHEDULER-CONTROL-TOOLS`, `HR-120-CHATGPT-STREAMABLE-HTTP-AND-ELICIT-FALLBACK`
- **Summary & Decisions:**
  - Updated `thermoai/training_scheduler.py` (`add_run()` + dynamic `while` queue loop) and `thermoai/api.py` (`POST /api/v1/train/scheduler/add-run`) so AI models and operators can append runs mid-sequence with automatic `best.pt` chaining.
  - Updated `thermoai/mcp_server.py` (`resolve_mcp_transport_config`, `create_mcp_server`, `main`, `_approved`, `DEFAULT_SCOPED_AUTO_APPROVE_TOOLS`, plus `solarpv_add_scheduler_run`, `solarpv_start_training_scheduler`, `solarpv_stop_training_scheduler`, `solarpv_skip_scheduler_run` -> `68` total MCP tools) to support ChatGPT Developer Mode (`streamable-http` `/mcp` + `stateless_http` + `sse`) and local `stdio` clients cleanly.
  - Updated `docs/MCP_COPILOT.md` and `tests/test_mcp_server.py`, and verified live dynamic queue append + ChatGPT transport safety in `tests/test_v2_9_68_10_cp0120_mcp_scheduler_and_chatgpt_transport.py` (`2/2` PASS).
  - Rollback: restore `HelioRise_v2.9.68.10_cp0119.zip` (`04fe3024e1b3795e092e0c51879424af36dfc40a66fe4f7820c56e0b64008bb1`).
- **Exact next action:** Extract `HelioRise_v2.9.68.10_cp0120.zip` on WS14, click **Run Tests → Run All Tests**, and connect ChatGPT/Codex/Claude via `python -m thermoai.mcp_server --transport streamable-http --stateless-http` (or `stdio`).

---

## Release `2.9.68.10` (`cp0119`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.10_cp0119.zip` (parent `HelioRise_v2.9.68.10_cp0118.zip`, SHA-256 `11c28e254d7cbfd55a496c0ee857ea2fecd454c79c85085c16c000d9c8cd139e`)
- **Last verified build:** `HelioRise_v2.9.68.10_cp0119.zip` (`94` passed, `0` failed, `3` pending, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-119-MCP-EXECUTABLE-13-TOOL-PARITY`, `HR-119-MCP-VLM-EVAL-AND-YOLO-CONVERTER`, `HR-119-VLM-LORA-HYPERPARAM-AND-CHECKPOINT-RESUME`
- **Summary & Decisions:**
  - Directly answered user's MCP exposure audit: in `cp0118`, 5 of 13 tools were exposed and 8 were missing/partial (plus `solarpv_start_vlm_training` passed int `quantization_bit` to a string-literal schema and lacked LoRA rank/vision-freeze/resolution/resume arguments).
  - Implemented `thermoai/mcp_vlm_eval.py`, 7 REST routes, `VLMTrainConfigRequest.resume_from_checkpoint`, and 12 new executable MCP tools (64 total) in `thermoai/mcp_server.py` without breaking any existing contracts or tests.
  - Rollback: restore `HelioRise_v2.9.68.10_cp0118.zip` (`11c28e254d7cbfd55a496c0ee857ea2fecd454c79c85085c16c000d9c8cd139e`).
- **Exact next action:** Extract `HelioRise_v2.9.68.10_cp0119.zip` on WS14, click **Run Tests → Run All Tests**, and verify all 64 MCP tools on your workstation GPU.

---

## Release `2.9.68.10` (`cp0118`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.10_cp0118.zip` (parent `HelioRise_v2.9.68.10_cp0117.zip`, SHA-256 `5fc7a13440abffdee0f15347861565fd6138f868bbfc454ed0d6cf214d20ed18`)
- **Last verified build:** `HelioRise_v2.9.68.10_cp0118.zip` (`92` passed, `0` failed, `3` pending, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-118-AUTONOMOUS-COPILOT-SEQUENCE-SUPERVISOR`, `HR-118-PERSISTENT-RUN-LEDGER-AND-QUOTA-GUARD`, `HR-118-HUMAN-INTERVENTION-UI-BANNER-AND-API`
- **Summary & Decisions:**
  - Created `thermoai/copilot_sequence_supervisor.py` (`CopilotSequenceSupervisor`, `validate_copilot_action`, `validate_hyperparameter_overrides`) with atomic `run_ledger.json` persistence, strict `<= 2` polls/min rate-limiting, daily Gemini Helium / Flash Lite RPD tracking with deterministic local fallback, `0`-val focus class skipping, fine-tune optimizer (`SGD`/`AdamW` only, never `auto`) & `lr0` (`1e-5..2e-3`) clamping, consecutive-degradation early abort, champion promote/revert (promoting over unmeasured seed weights so `cp0100` `best.pt` chaining stays intact), and `poly -> thin_film -> stop_pipeline` transitions.
  - Wired automatic zero-click attachment into `TrainingSchedulerService.start()`, added `/api/v1/train/scheduler/copilot/{status,intervene,resume}` in `thermoai/api.py`, added PyInstaller hiddenimport in `SolarPV.spec`, and rendered the live **"Copilot Autonomous Control Active"** banner + **"Human Intervention — Take Manual Control"** button in `TrainSchedulerView` (`thermoai/web/index.html`).
  - Rollback: restore `HelioRise_v2.9.68.10_cp0117.zip` (`5fc7a13440abffdee0f15347861565fd6138f868bbfc454ed0d6cf214d20ed18`).
- **Exact next action:** Extract `HelioRise_v2.9.68.10_cp0118.zip` on WS14, click **Run Tests → Run All Tests**, and verify 0 failed / 0 errors + live Sequence Copilot banner.

---

## Release `2.9.68.10` (`cp0117`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.10_cp0117.zip` (parent `HelioRise_v2.9.68.10_cp0116.zip`, SHA-256 `9fd5d5b823a3612e6db90bd0356939dd10c0a1fd986e01f88591c5f590b3cf21`)
- **Last verified build:** `HelioRise_v2.9.68.10_cp0117.zip` (`90` passed, `0` failed, `4` pending, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-117-FIX-CP0116-AFFINE-AND-YAML-SHIM`, `HR-117-RUN-ALL-TESTS-ONE-CLICK`, `HR-117-UNIFIED-TESTS-API-CLI-AND-REPORT-BUNDLE`, `HR-117-TEST-RUNNER-MUTEX-ISOLATION`
- **Summary & Decisions:**
  1. Fixed `tests/test_v2_9_68_10_cp0116_part1_complete_closure.py` with a pure-Python `_SimpleAffine` fallback for `rasterio.transform.Affine`, `SafeLoader` YAML shim, and exact `AssetInspection` kwargs, verifying both zero-fixture single-tile retention and black-collar filtering live (`2/2` PASS).
  2. Implemented Part 2 end-to-end across `thermoai/test_runner.py`, `thermoai/api.py`, `thermoai/auth.py`, and `thermoai/web/index.html`: added `run_all` suite, `POST /api/v1/tests/run-all`, `POST /api/v1/tests/rerun-failed`, `GET /api/v1/tests/status`, `POST /api/v1/tests/stop`, `GET /api/v1/tests/report-bundle` (timestamped `JSON`+`CSV`+`.log` ZIP), CLI `python -m thermoai.test_runner --run-all`, `SOLARPV_MUTEX_NAMESPACE` isolation, admin RBAC + tunnel/hosted guards, and zero-modal one-click UI buttons.
  - Rollback: restore `HelioRise_v2.9.68.10_cp0116.zip` (`9fd5d5b823a3612e6db90bd0356939dd10c0a1fd986e01f88591c5f590b3cf21`).
- **Exact next action:** Reply `continue` to implement `HR-118` (Part 3: Autonomous Copilot Sequence Supervisor across `poly` -> `thin_film` until Human Intervention) in `cp0118`.

---

## Release `2.9.68.10` (`cp0116`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.10_cp0116.zip` (parent `HelioRise_v2.9.68.10_cp0115.zip`, SHA-256 `a3d99340bd28b66e6d2e98479f9212f223c7c9de257c7106c2894cb4ba1e5003`)
- **Last verified build:** `HelioRise_v2.9.68.10_cp0116.zip` (`87` passed, `0` failed, `4` pending, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-116-INSTALLER-DOCS-BUNDLE`, `HR-116-DATASET-BUILDER-ZERO-FIXTURE-TILES`, `HR-116-WIN-UNPRIVILEGED-SYMLINK-HELPER`, `HR-116-LOCKED-LAUNCHER-TEST-MUTEX-ISOLATION`
- **Summary & Decisions:**
  1. `HR-116-DATASET-BUILDER-ZERO-FIXTURE-TILES` (`thermoai/dataset_builder.py`): Fixed `_write_single_tile()` dropping annotated tiles on uniform zero-filled synthetic GeoTIFF fixtures (`nodata=None`) while keeping solid-black `(0,0,0)` NoData perimeter collar filtering on real non-zero orthomosaics.
  2. `HR-116-WIN-UNPRIVILEGED-SYMLINK-HELPER` (`tests/_symlink_helper.py` + 5 security test modules): Added `_winapi.CreateJunction` fallback on `WinError 1314` so unprivileged Windows runs test real NTFS reparse points via `is_link_or_reparse_point()`.
  3. `HR-116-INSTALLER-DOCS-BUNDLE` (`Install_Application_Source.ps1`): Replaced `'docs'` exclusion with `'release-logs'` so `docs/CANONICAL_DOCS_INDEX.md`, `docs/TASK3_RAW_PANEL_GRID_PLAN.md`, and `docs/AUDIT_COVERAGE.tsv` are present inside `%SOLARPV_HOME%\app\<version>\` during in-app pytest.
  4. `HR-116-LOCKED-LAUNCHER-TEST-MUTEX-ISOLATION` (`Run_Installer_Locked.ps1`, `tests/test_install_application_source_windows.py`): Added `SOLARPV_MUTEX_NAMESPACE` override so locked-launcher tests never collide with a running HelioRise instance.
  - Rollback: restore `HelioRise_v2.9.68.10_cp0115.zip` (`a3d99340bd28b66e6d2e98479f9212f223c7c9de257c7106c2894cb4ba1e5003`).
- **Exact next action:** Reply `continue` to implement `HR-117` (`POST /api/v1/tests/run-all` + Sequence-tab Autonomous Copilot Supervisor) in `cp0117`.

---

# PROJECT_AUDIT.md — HelioRise

## Desired Outcome & Active Requirement Checklist
- [x] Fix WS14 Full-Pytest `create_app(tmp_path / ...)` `RuntimeError: The application database must remain inside the selected application data directory` caused by inherited `SOLARPV_HOME` (`HR-114-TEST-ENV-ISOLATION`).
- [x] Fix `test_pycolmap_is_last_fallback_and_cannot_bypass_quality_gate` failure (`'SIFT (rot180)' != 'PyCOLMAP two-view geometry'`) (`HR-114-PYCOLMAP-FALLBACK-TEST-ALIGN`).
- [x] Put `short test summary info` at the top of `Copy Errors Only` output so large WS14 runs never truncate the summary.
- [ ] Re-run Full Pytest Suite on WS14 via **Run Tests** to verify all remaining tests pass.

## Release `2.9.68.10` (`cp0114`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.10_cp0114.zip` (parent `HelioRise_v2.9.68.10_cp0113.zip`, SHA-256 `e52c0a775f4e149db6d5cea5dbcfcd877a82fa9e2a6745f95261ed4602b0b45b`)
- **Last verified build:** `HelioRise_v2.9.68.10_cp0114.zip` (`182` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-114-TEST-ENV-ISOLATION, HR-114-PYCOLMAP-FALLBACK-TEST-ALIGN`
- **Detailed Root-Cause & Remediation Records:**
  1. **`HR-114-TEST-ENV-ISOLATION` (P0 WS14 Test Runner Failure | `thermoai/test_runner.py`, `tests/conftest.py`):**
     - *Root cause:* `TestRunnerService._run_worker()` inherited `os.environ` from the running desktop API server (`SOLARPV_HOME=D:\Sharath(DONT DELETE)\Solar PV Thermography Detection\Files`), causing every pytest test invoking `create_app(tmp_path / ...)` (on `C:\Users\WS14\AppData\Local\Temp\...`) to fail `database_input.parent.relative_to(app_home_input)` at `thermoai/api.py:210`.
     - *Fix:* Added `build_isolated_test_env()` in `thermoai/test_runner.py` stripping all live `SOLARPV_*` / `DRONETHERMO_DATA` runtime env vars for pytest/ruff/mypy steps (keeping `SOLARPV_HOME` only for `deployment_preflight.py`), added an `autouse=True` fixture in `tests/conftest.py` for manual CLI `pytest -q` runs, and reordered `extract_error_summary()` so `short test summary info` appears first.
  2. **`HR-114-PYCOLMAP-FALLBACK-TEST-ALIGN` (Medium Test Drift | `tests/test_advanced_localization.py`):**
     - *Root cause:* HR-92 inserted `CardinalRot` (180°/90°/270° rotated SIFT) before PyCOLMAP; the test's unconditional `_sift_correspondences` mock caused `rot180` to succeed on estimator call #2 before reaching PyCOLMAP.
     - *Fix:* Scoped the mock to return candidate pairs only on primary 0° SIFT (empty on rotated passes) so the full 4-stage chain reaches PyCOLMAP, and added an explicit assertion that PyCOLMAP cannot bypass the shared quality gate.
- **Rollback:** Revert to `HelioRise_v2.9.68.10_cp0113.zip` (`e52c0a775f4e149db6d5cea5dbcfcd877a82fa9e2a6745f95261ed4602b0b45b`).
- **Exact next action:** Extract `HelioRise_v2.9.68.10_cp0114.zip` on WS14, click **Run Tests → Full Pytest Suite**, and paste any remaining errors from **Copy Errors Only**.

---

## Framework Inventory (Source-Verified on `v2.9.68.10` / `cp0113`)
| Framework | Used in HelioRise? | Where / Notes |
| :--- | :--- | :--- |
| **Pydantic** | **YES** (core dependency) | `pyproject.toml` (`pydantic>=2.0`), `thermoai/schemas.py`, `response_schemas.py`, `mcp_server.py`, and 10+ FastAPI route/service modules for request/response validation. |
| **Unsloth** | **YES** (optional VLM LoRA engine) | `thermoai/vlm_trainer.py`, `thermoai/hybrid_pipeline.py`, `thermoai/schemas.py`, `thermoai/mcp_server.py`, `Install_VLM_LoRA_Components.bat` — auto-detected `unsloth-fastvision` backend for Stage-2 Qwen3-VL LoRA fine-tuning (alongside `llamafactory-cli`). |
| **LangChain** | **NO** (0 files) | Not installed or imported anywhere; AI Co-Pilot & VLM clients use direct zero-dependency stdlib `urllib.request` in `thermoai/ai_provider.py`. |
| **LlamaIndex** | **NO** (0 files) | Not installed or imported anywhere; RAG uses lightweight built-in `HybridRAGStore` (`thermoai/hybrid_pipeline.py`) storing IEC/site rules in JSON. |
| **Pydantic AI** | **NO** (0 files) | Not installed or imported anywhere; MCP server uses the official `mcp` FastMCP SDK (`thermoai/mcp_server.py`). |

## Release `2.9.68.10` (`cp0113`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.10_cp0113.zip` (parent `HelioRise_v2.9.68.10_cp0112.zip`, SHA-256 `f0256a16d868d7c5c6f08169708576a80ba11942d5c66f1a612483bfde81faaa`)
- **Last verified build:** `HelioRise_v2.9.68.10_cp0113.zip` (`181` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-113-MISSING-INLINE-CSS-UTILITIES, HR-113-TRAIN-SETUP-CONSOLE-LOG-BUTTONS, HR-113-UI-WIRING-AND-FRAMEWORK-AUDIT`
- **Detailed Root-Cause & Remediation Records:**
  1. **`HR-113-MISSING-INLINE-CSS-UTILITIES` (High UI Regression | `thermoai/web/index.html`):**
     - *Root cause:* Because `thermoai/web/index.html` uses a static precompiled Tailwind stylesheet rather than a live CSS compiler, 15 utility classes introduced across `cp0100`/`cp0109`/`cp0111` (`bg-black/40`, `bg-black/50`, `bg-black/60`, `bg-rose-500/10`, `bg-rose-500/15`, `border-rose-500/40`, `border-rose-500/45`, `text-rose-200`, `text-rose-300`, `max-h-80`, `select-all`, `line-clamp-2`, `mt-4`, `top-4`, `hover:border-[var(--border-default)]`) had no matching CSS rules.
     - *Fix & evidence:* Added all 15 utility selectors directly into the inline `<style>` sheet and added an automated CSS-parity test in `tests/test_v2_9_68_10_cp0113_ui_css_and_framework_audit.py`.
  2. **`HR-113-TRAIN-SETUP-CONSOLE-LOG-BUTTONS` (Medium UI Wiring | `thermoai/web/index.html`):**
     - *Root cause:* Removing Panel 0 (`0. Run Mode & 24GB GPU Presets`) in `cp0109` removed the 1-click full training log download button from `Train → Setup & Run`; `TestRunnerWindow` also lacked `Escape`-to-close and a manual `Refresh` control.
     - *Fix & evidence:* Restored **Full Log** download (`/api/v1/train/log`) inside `3. Run Console` header actions and added `Escape`-key close (when idle) + **Refresh** button to `TestRunnerWindow`.
  3. **End-to-End Wiring Verification:** Verified all 13 recent backend endpoints (`/api/v1/system/test-runner/*`, `/api/v1/system/mcp-data/*`, `/api/v1/train/scheduler/*`, `/api/v1/jobs/*/cancel`, `/api/v1/train/runs/prune`), `Settings → General & Paths` (`PATHS.DataParentFolder`, `PATHS.VlmTrainingDataFolder`), `Settings → Detection, AI & VLM` (`AI_COPILOT.McpUnattendedLocalAutoApprove`), all 24 referenced JS symbols/icons, and 0 broken test contracts across all 180+ test files (only `test_heliorise.py` queries `/openapi.json` in desktop mode where `expose_docs=True` remains active).
- **Rollback:** Revert to `HelioRise_v2.9.68.10_cp0112.zip` (`f0256a16d868d7c5c6f08169708576a80ba11942d5c66f1a612483bfde81faaa`).
- **Exact next action:** Extract `HelioRise_v2.9.68.10_cp0113.zip` on WS14, launch app, click **Run Tests** in the top bar (pytest/httpx auto-install), and paste any failures from **Copy Errors Only**.

---

## Release `2.9.68.10` (`cp0112`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.10_cp0112.zip` (parent `HelioRise_v2.9.68.10_cp0111.zip`, SHA-256 `a5ed8c5dcdc0e3cc5c452ca5926994476cdefd8bb77b6fc4380a009e52ac0dbd`)
- **Last verified build:** `HelioRise_v2.9.68.10_cp0112.zip` (`179` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-111-VERSION-BUMP-2-9-68-10, HR-111-BULLETPROOF-WINDOWS-CANCEL-AND-TERMINAL-NOTE, HR-111-TEST-RUNNER-AUTO-INSTALL-AND-SHIP-TESTS, HR-112-TEST-TOOL-PROBE-AND-GUARD-CLOSURE`
- **Rollback:** Revert to `HelioRise_v2.9.68.9_cp0110.zip` (`aae20e0d3255d874501c898ae4e5ce31cce97d50ec46c8186187eb0f6c575a4d`).
- **Exact next action:** Extract `HelioRise_v2.9.68.10_cp0112.zip` on WS14, launch app, click **Run Tests** (pytest auto-installs and `tests/` is included), and verify Cancel/Force Stop or the terminal force-close note below Cancel.

---

## Release `2.9.68.10` (`cp0111`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.10_cp0111.zip` (parent `HelioRise_v2.9.68.9_cp0110.zip`, SHA-256 `aae20e0d3255d874501c898ae4e5ce31cce97d50ec46c8186187eb0f6c575a4d`)
- **Last verified build:** `HelioRise_v2.9.68.10_cp0111.zip` (`179` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-111-VERSION-BUMP-2-9-68-10, HR-111-BULLETPROOF-WINDOWS-CANCEL-AND-TERMINAL-NOTE, HR-111-TEST-RUNNER-AUTO-INSTALL-AND-SHIP-TESTS`
- **Detailed Root-Cause & Remediation Records:**
  1. **`HR-111-BULLETPROOF-WINDOWS-CANCEL-AND-TERMINAL-NOTE` (P0 Windows Cancel Bug | `thermoai/store.py`, `thermoai/process_tree.py`, `thermoai/job_lifecycle.py`, `thermoai/web/index.html`):**
     - *Root causes:* (a) `process_identity_for_pid()` on Windows called `OpenProcess` + `GetProcessTimes` without checking `GetExitCodeProcess == STILL_ACTIVE (259)`, so exited/zombie processes still matched their original identity; (b) `process_tree._pid_exists()` used `os.kill(pid, 0)`, which is invalid on Windows; (c) `job_lifecycle.cancel()` skipped Force Stop if `worker_pid`/`worker_identity` was missing or `terminate_process_tree` couldn't verify identity; (d) `TrainSetupView` `3. Run Console` lacked `Force Stop` and the requested terminal force-close command note.
     - *Fix:* Added `GetExitCodeProcess == 259` checks in both `store.py` and `process_tree.py`, treated already-exited Windows leaders as `terminated=True`, added a 5s fallback daemon terminator on first cancel click + unconditional Force Stop / DB cancellation on repeat click, and added a copyable terminal command note right below the Cancel button in `3. Run Console`.
  2. **`HR-111-TEST-RUNNER-AUTO-INSTALL-AND-SHIP-TESTS` (`Install_Application_Source.ps1`, `thermoai/test_runner.py`, `thermoai/web/index.html`):**
     - *Root causes:* `Install_Application_Source.ps1` excluded `'tests'` when copying into `Files\app\<ver>`, and the runtime venv did not install `pytest`/`httpx`/`ruff`/`mypy`.
     - *Fix:* Included `'tests'` in `Install_Application_Source.ps1`, auto-installed missing `pytest`/`httpx`/`ruff`/`mypy` as Step 0 when running suites, and added a 1-click **Install Pytest & Tools** button.
  3. **`HR-111-VERSION-BUMP-2-9-68-10`:** Incremented version cleanly to `2.9.68.10` across all 14 tracked version files and verified `deployment.run_preflight` `version_consistency == passed`.
- **Rollback:** Revert to `HelioRise_v2.9.68.9_cp0110.zip` (`aae20e0d3255d874501c898ae4e5ce31cce97d50ec46c8186187eb0f6c575a4d`).
- **Exact next action:** Extract `HelioRise_v2.9.68.10_cp0111.zip` on WS14, launch app, click **Run Tests** (auto-installs pytest and finds all tests in `Files\app\2.9.68.10\tests`), and paste any failures from **Copy Errors Only**.

---

## Release `2.9.68.9` (`cp0110`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.9_cp0110.zip` (parent `HelioRise_v2.9.68.9_cp0109.zip`, SHA-256 `0b7070127cabd11c63bd047c7885ae137bf26495c96ae3e7c4e2ca073d924457`)
- **Last verified build:** `HelioRise_v2.9.68.9_cp0110.zip` (`177` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-110-SEC-JWT-ALG-CONFUSION, HR-110-SEC-RBAC-GET-LEAKS, HR-110-SEC-HOSTED-DOCS-TUNNEL-AND-TEST-RUNNER-GUARD, HR-110-SEC-SSRF-CLOUD-METADATA, HR-110-SEC-DOWNLOAD-TRAVERSAL-SYMLINK-AND-NOSNIFF`
- **Detailed Security Findings & Fixes:**
  1. **`HR-110-SEC-JWT-ALG-CONFUSION` (High | `thermoai/auth.py`):** `SOLARPV_JWT_ALGORITHMS` previously passed arbitrary strings to `jwt.decode()` without rejecting `alg=none` or preventing symmetric `HS*` algorithm confusion when an asymmetric public key or JWKS endpoint is configured. Now strictly enforces asymmetric-only vs. symmetric-only allowlists and explicitly rejects `none`.
  2. **`HR-110-SEC-RBAC-GET-LEAKS` (High | `thermoai/auth.py`):** Closed 13 GET privilege leaks: `/api/v1/system/email` and `/api/v1/system/endpoints` now require `admin`; `/api/v1/dataset/export-zip` (exact path previously missed due to trailing-slash prefix check), `/api/v1/train/export-zip` (model weights), `/api/v1/train/log`, `/api/v1/jobs/*/log`, `/api/v1/detect/live-log/download`, `/api/v1/detect/*/missed-diagnostics-log/download`, `/api/v1/system/torch-status`, `/api/v1/system/onnx-providers`, `/api/v1/system/app-update/check`, and `/api/v1/system/run-alerts` now require `operator`.
  3. **`HR-110-SEC-HOSTED-DOCS-TUNNEL-AND-TEST-RUNNER-GUARD` (High | `thermoai/api.py`):** Disabled `/docs`, `/redoc`, and `/openapi.json` in hosted mode unless `SOLARPV_ENABLE_HOSTED_DOCS=1`; blocked `POST /api/v1/system/test-runner/start` in hosted mode unless `SOLARPV_ALLOW_HOSTED_TEST_RUNNER=1`; added `/api/v1/system/test-runner/`, `/api/v1/system/mcp-data/`, and `/api/v1/browse` to the local tunnel host-admin blocklist; and added `dataset_parent` to hosted path-jail middleware keys.
  4. **`HR-110-SEC-SSRF-CLOUD-METADATA` (High | `thermoai/ai_provider.py`):** Blocked AWS/GCP/Alibaba/Azure metadata endpoints (`169.254.169.254`, `metadata.google.internal`, `100.100.100.200`, `*.internal`) and link-local/unspecified/multicast IP literals in `_validated_provider_base_url()`.
  5. **`HR-110-SEC-DOWNLOAD-TRAVERSAL-SYMLINK-AND-NOSNIFF` (Medium-High | `routes/vlm_training.py`, `routes/dataset_build.py`, `routes/qgis_plugin.py`, `routes/feedback.py`):** Blocked `..` traversal in `GET /api/v1/train/vlm/log` via `resolve_within_root`, added symlink check on desktop `GET /api/v1/dataset/export-zip`, restricted QGIS plugin asset download to image extensions only, and added `X-Content-Type-Options: nosniff` headers across file downloads.
- **Rollback:** Revert to `HelioRise_v2.9.68.9_cp0109.zip` (`0b7070127cabd11c63bd047c7885ae137bf26495c96ae3e7c4e2ca073d924457`).
- **Exact next action:** Extract `HelioRise_v2.9.68.9_cp0110.zip` on WS14, click **Run Tests** in the top bar to execute Full Pytest + GPU/CUDA + Ruff/Mypy, and paste any copied errors from **Copy Errors Only**.

---

## Release `2.9.68.9` (`cp0109`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.9_cp0109.zip` (parent `HelioRise_v2.9.68.9_cp0108.zip`, SHA-256 `f8a936947a1090e7c25e5d6ccada62518007fc16cedacd2ee654d5cd00e0b1c3`)
- **Last verified build:** `HelioRise_v2.9.68.9_cp0109.zip` (`174` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-109-SUPERVISOR-POST-TERMINAL-FLAG, HR-109-FAST-CANCELLATION, HR-109-REMOVE-SETUP-PRESET-PANEL, HR-109-INAPP-TEST-RUNNER-WINDOW, HR-109-SETTINGS-DATA-PARENT-AND-VLM-FOLDER, HR-109-MCP-AFK-VLM-AND-DATA-ACCESS, HR-109-STARTUP-SPEED-AND-CHECKPOINT-MARKER, HR-109-MAINTAINABILITY-CI-TYPING-28`
- **Detailed Root-Cause & Remediation Records:**
  1. **`HR-109-SETTINGS-DATA-PARENT-AND-VLM-FOLDER` & `HR-109-MCP-AFK-VLM-AND-DATA-ACCESS`:** Exposed `PATHS.DataParentFolder`, `PATHS.VlmTrainingDataFolder`, and loopback-only `AI_COPILOT.McpUnattendedLocalAutoApprove` in `thermoai/settings.py`. Fixed latent bug in `thermoai/mcp_server.py` where `_approved()` read `client.api_url` instead of `client.base_url`, which previously blocked loopback auto-approve. Added `thermoai/mcp_data_access.py`, operator-RBAC `/api/v1/system/mcp-data/inventory` & `/read-file`, and 9 MCP tools (3 data discovery/browse/read tools + 6 AFK-auto-approvable VLM training tools: `prepare`, `start`, `build_ollama`, `cancel`, `install_deps`, `learning_insights`).
  2. **`HR-109-INAPP-TEST-RUNNER-WINDOW`:** Added `thermoai/test_runner.py`, 4 admin-RBAC `/api/v1/system/test-runner/*` endpoints, and `TestRunnerWindow` launched from the top-bar **Run Tests** button (overlay + `?window=test_runner` standalone pop-out window) with 5 latest suites, instant process-tree Stop, and **Copy Errors Only**.
  3. **`HR-109-STARTUP-SPEED-AND-CHECKPOINT-MARKER`:** Fixed `Launch_Solar_PV_Thermography_Detection_App.bat` Fast Start marker to include `APP_CHECKPOINT=cp0109` (so newer checkpoints of the same version always refresh `app/<ver>`), bypassed redundant `Resolve_Application_Folder.ps1` / `Ensure_Application_Directories.ps1` / Python log-rotation subprocesses on already-installed launches (~3s faster), and replaced PowerShell per-file `Copy-Item` with `[System.IO.File]::Copy` in `Install_Application_Source.ps1` (~5x faster checkpoint install).
  4. **`HR-109-REMOVE-SETUP-PRESET-PANEL`, `HR-109-SUPERVISOR-POST-TERMINAL-FLAG`, `HR-109-FAST-CANCELLATION`, `HR-109-MAINTAINABILITY-CI-TYPING-28`:** Removed panel 0 from Setup & Run, surfaced prune errors, fixed `post_terminal_cleanup`/`cancel_detected` return flags, tightened cancel grace (`5.0s`/`15s`), and expanded mypy/ruff CI to 28 modules.
- **Rollback:** Revert to `HelioRise_v2.9.68.9_cp0108.zip` (`f8a936947a1090e7c25e5d6ccada62518007fc16cedacd2ee654d5cd00e0b1c3`).
- **Exact next action:** Extract `HelioRise_v2.9.68.9_cp0109.zip` on WS14, set **Parent data folder** and **Allow unattended local MCP automation (AFK mode)** in Settings, click **Run Tests**, and paste any failures from **Copy Errors Only**.

---

## Release `2.9.68.9` (`cp0108`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.9_cp0108.zip` (parent `HelioRise_v2.9.68.9_cp0107.zip`, SHA-256 `9ed0cc803184192f0fb7e5846e8a83f57ccd0b9a55ebfeb1d3a4d989eb182a57`)
- **Last verified build:** `HelioRise_v2.9.68.9_cp0108.zip` (`171` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-108-FINAL-EVAL-DATALOADER-DEADLOCK-AND-WORKER-EXIT, HR-108-SUPERVISOR-TERMINAL-EXIT-AND-CANCEL-FORCE-STOP, HR-108-RUN-SCHEDULER-LAYOUT-AND-BEST-PT-DISCOVERY`
- **Detailed Root-Cause & Remediation Records:**
  1. **`HR-108-FINAL-EVAL-DATALOADER-DEADLOCK-AND-WORKER-EXIT` (P0 Critical Hang | `thermoai/folder_supervision.py`, `thermoai/yolo26_obb.py`, `run_training_worker.py`):**
     - *Root cause:* After Epoch N/N validation completed, Ultralytics `BaseTrainer._do_train()` entered stock `final_eval()` while `self.train_loader` (Windows `spawn` PyTorch workers + `pin_memory_thread`) was still open, ran matplotlib plotting without `MPLBACKEND=Agg`, and executed `gc.collect()` before returning from `model.train()` — deadlocking PyTorch `_MultiProcessingDataLoaderIter._shutdown_workers()` on Windows BEFORE `training_job_runner.py` ever committed `status='completed'`. Additionally, `run_training_worker.py` only called `os._exit()` when non-daemon Python threads existed, allowing C++/CUDA `Py_Finalize()` `atexit` destructors to hang after completion.
     - *Fix & evidence:* Overrode `FolderMaskOBBTrainer.final_eval()` to non-blockingly tear down `train_loader` first, force `MPLBACKEND=Agg` + `plots=False` + Windows `workers=0` inside `final_eval()`, and tear down all remaining DataLoaders in `finally:` before Ultralytics `gc.collect()`; added `on_train_end` teardown callback in `yolo26_obb.py`; forced `MPLBACKEND=Agg` and guaranteed `os._exit(rc)` after stream/log flush in `run_training_worker.py`.
  2. **`HR-108-SUPERVISOR-TERMINAL-EXIT-AND-CANCEL-FORCE-STOP` (P0 Stuck Cancel Recovery | `thermoai/training_control.py`, `thermoai/job_lifecycle.py`, `thermoai/api.py`, `thermoai/web/index.html`):**
     - *Root cause & fix:* `supervise_training_process_until_exit()` only watched cancel signals and ignored already-terminal SQLite jobs; `Cancel Training` became permanently disabled while `status=='cancelling'`; and `reap_retained_workers()` computed `elapsed=0` if `cancel_requested_utc` was missing. Added 8s post-terminal lingering worker tree termination in `training_control.py`, repeat-click **Force Stop** in `job_lifecycle.cancel()` + UI banner, and `updated_at` fallback in `api.py`.
  3. **`HR-108-RUN-SCHEDULER-LAYOUT-AND-BEST-PT-DISCOVERY` (High UI/Functional | `thermoai/web/index.html`, `thermoai/training_scheduler.py`):**
     - *Root cause & fix:* Inline stylesheet had `.lg:grid-cols-12` without `.lg:col-span-4`/`.lg:col-span-8`, collapsing Run Scheduler panels into 1/12-width strips; `find_latest_completed_best_pt()` omitted `runs/obb`, stage subfolders, and `models/*_best.pt`. Added missing CSS rules and expanded `best.pt` discovery.
- **Rollback:** Revert to `HelioRise_v2.9.68.9_cp0107.zip` (`9ed0cc803184192f0fb7e5846e8a83f57ccd0b9a55ebfeb1d3a4d989eb182a57`).
- **Exact next action:** Extract `HelioRise_v2.9.68.9_cp0108.zip` on WS14 Windows GPU workstation, run a 10-epoch training run to confirm immediate completion & Cancel button clearance, check Run Scheduler layout, and run `pytest -q`.

---

## Release `2.9.68.9` (`cp0107`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.9_cp0107.zip` (parent `HelioRise_v2.9.68.9_cp0106.zip`, SHA-256 `ce4cb9d26e1626725a5095a0f0d197be03d97bb1dd891dd3ae0186248a71a556`)
- **Last verified build:** `HelioRise_v2.9.68.9_cp0107.zip` (`169` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-106-RATE-LIMITER-TRUE-LRU, HR-106-SHARED-HELPER-CONSOLIDATION, HR-106-CI-MYPY-RUFF-EXPANSION, HR-107-MANIFEST-SHA256-SYMBOL-CLOSURE`
- **Rollback:** Revert to `HelioRise_v2.9.68.9_cp0105.zip` (`e1a1699cc0eefcef3415f9d60f369fe6127e3d287c100d697009de63428ef214`).
- **Exact next action:** Extract `HelioRise_v2.9.68.9_cp0107.zip` on Windows WS14 GPU workstation and run `pytest -q` + live acceptance checks (or reply `continue` for optional `M-03`/`M-01` structural extraction).

---

## Release `2.9.68.9` (`cp0106`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.9_cp0106.zip` (parent `HelioRise_v2.9.68.9_cp0105.zip`, SHA-256 `e1a1699cc0eefcef3415f9d60f369fe6127e3d287c100d697009de63428ef214`)
- **Last verified build:** `HelioRise_v2.9.68.9_cp0106.zip` (`169` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-106-RATE-LIMITER-TRUE-LRU, HR-106-SHARED-HELPER-CONSOLIDATION, HR-106-CI-MYPY-RUFF-EXPANSION`
- **Detailed Root-Cause & Remediation Records:**
  1. **`HR-106-RATE-LIMITER-TRUE-LRU` (Medium — Audit Section 9 Rate-Limiter Flood Eviction | `thermoai/auth.py`):**
     - *Root cause & fix:* `SlidingWindowRateLimiter` previously evicted keys in FIFO insertion order (`list(self._buckets.keys())[:excess]`), allowing a >4,096-key flood to evict an active rate-limited caller and reset its counter. Converted `self._buckets` to `OrderedDict` with `move_to_end(key)` on every check (allowed or denied) and `popitem(last=False)` for true LRU eviction. Verified under a 4,200-key synthetic flood in `test_hr106_rate_limiter_lru_preserves_active_caller_under_flood`.
  2. **`HR-106-SHARED-HELPER-CONSOLIDATION` (Low/Maintainability — Duplicate Helper Consolidation | `thermoai/export.py`, `thermoai/training_preflight.py`, `thermoai/plugins/raw_frame_registration.py`):**
     - *Fix & evidence:* Consolidated duplicate `_sha256_file` implementations onto `thermoai.manifest.sha256_file` (retaining backwards-compatible `_sha256_file` aliases) and consolidated `raw_frame_registration._cached_transformer` onto `thermoai.geo._cached_transformer` (adding grid-aware PROJ datum transforms while removing a duplicate LRU cache).
  3. **`HR-106-CI-MYPY-RUFF-EXPANSION` (Medium/Maintainability `M-08` & `ISS-TEST-01` | `pyproject.toml`, `.github/workflows/ci.yml`):**
     - *Fix & evidence:* Verified zero unused imports across 9 additional core modules (`cog.py`, `geo.py`, `gsd.py`, `manifest.py`, `obb.py`, `palette.py`, `response_schemas.py`, `tiling.py`, `training_scheduler.py`) and added them to both `[tool.mypy]` and `.github/workflows/ci.yml` `ruff --select E4,E7,E9,F` (expanding coverage from 17 to 26 modules), plus added `install_torch.py` to the repo-wide F82 check.
  4. **Module-by-Module Cross-Audit Verification:** Confirmed all earlier audit PDF items (`ISS-SEC-01..05`, `ISS-DEF-01..02`, `ISS-RUN-01`, `ISS-INT-01`, `ISS-PERF-01`, `ISS-REG-01`, `ISS-POT-01..04`, `ISS-ARCH-01`, `HR-AUD-01..08`, `BUG-01..13`, `M-10`) are present and verified in source (`0` unreachable code, `0` `NotImplementedError` stubs, `0` bare/silent `except`, `0` undefined names, `0` unsafe `torch.load`).
- **Rollback:** Revert to `HelioRise_v2.9.68.9_cp0105.zip` (`e1a1699cc0eefcef3415f9d60f369fe6127e3d287c100d697009de63428ef214`).
- **Exact next action:** Extract `HelioRise_v2.9.68.9_cp0106.zip` on Windows WS14 GPU workstation and run `pytest -q` + live acceptance checks (or reply `continue` for optional `M-03`/`M-01` structural extraction).

---

## Release `2.9.68.9` (`cp0105`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.9_cp0105.zip` (parent `HelioRise_v2.9.68.9_cp0104.zip`, SHA-256 `d0cb08913b79f6bb40b5fbc3677e3cbeaf798e6a6c9b7aeeef7e7c35832ed921`)
- **Last verified build:** `HelioRise_v2.9.68.9_cp0105.zip` (`167` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-105-SCHEDULER-UI-DIRTY-STATE-AND-CONFIG-PARITY, HR-105-DEDUP-CONSOLIDATION-SPEED-AND-POST-HARVEST, HR-105-EXPORT-HANDLE-SAFETY-AND-INFRAME-MARKERS`
- **Detailed Root-Cause & Remediation Records (Recent Versions `cp0096`–`cp0104` Audit):**
  1. **`HR-105-SCHEDULER-UI-DIRTY-STATE-AND-CONFIG-PARITY` (High — Regression & Under-Implementation | `thermoai/web/index.html`, `thermoai/training_scheduler.py`, `thermoai/api.py`):**
     - *Root causes:* (a) `TrainSchedulerView` 3.5s poll unconditionally ran `setLists(nextLists)`, wiping unsaved user edits before `Save List`; (b) `TrainSchedulerView` omitted persisted Setup parameters (`valFraction`, `tileProfile` -> `imgsz_w`/`imgsz_h`, `seAttention`, `nwdLoss`, `thermalAug`, `hotspotMining`, `ignoreMask`, `freezeBn`, `valPeriod`, `cudaFastKernels`, `oneCycleLr`); (c) `TrainingSchedulerService._build_train_request()` omitted `sequential_stage_lr0`, `sequential_stage_freeze`, and `sequential_consolidation_epochs=0` for per-issue sequential runs; (d) `start_training_scheduler` didn't validate `dataset_parent` existence or `hosted_data_root` before HTTP 202; (e) `TrainSetupView` retained dead `seqTechOrder`/`setSeqTechOrder` state after `cp0100`.
     - *Fix & evidence:* Added `listsDirtyRef` guard + `Save List *` indicator, forwarded all persisted setup flags & tile dimensions, wired `sequential_stage_lr0`/`freeze`/`consolidation=0`, added upfront `dataset_parent` + `hosted_data_root` checks and `_shutdown_event.wait()`, and deleted dead `seqTechOrder` state. Verified in `tests/test_v2_9_68_9_cp0105_recent_versions_audit_and_dedup_consolidation.py`.
  2. **`HR-105-DEDUP-CONSOLIDATION-SPEED-AND-POST-HARVEST` (Medium — Duplication, Under-Implementation & Performance | `thermoai/annotation.py`, `thermoai/api.py`, `thermoai/batch_detect_compare.py`, `thermoai/inference_job_runner.py`):**
     - *Root causes:* (a) 3 duplicated dedup+list blocks in `api.py`; (b) `deduplicate_reviewed_feedback_keep_latest()` SHA-256 hashed every feedback PNG even when file sizes/labels differed; (c) batch auto-add missed only ran dedup at batch *submission* time (`detection_actions.py`), not *after* batch sites finished writing new feedback folders.
     - *Fix & evidence:* Added `list_deduplicated_review_dataset_yamls(app_home, project_id)` with a 2-stage `(img_size, canonical_labels, active_classes) -> SHA-256` cascade, replaced all 3 `api.py` call sites, and wired post-harvest dedup in `batch_detect_compare.py` and `inference_job_runner.py`.
  3. **`HR-105-EXPORT-HANDLE-SAFETY-AND-INFRAME-MARKERS` (Minor — Resource Cleanup & Marker Selection | `thermoai/export.py`):**
     - Wrapped `frame_im` in `try/finally: frame_im.close()` in `_render_annotated_image()` and prioritized `inside_frame != False` markers in `create_orthomosaic_detection_zip()`.
- **Rollback:** Revert to `HelioRise_v2.9.68.9_cp0104.zip` (`d0cb08913b79f6bb40b5fbc3677e3cbeaf798e6a6c9b7aeeef7e7c35832ed921`).
- **Exact next action:** Extract `HelioRise_v2.9.68.9_cp0105.zip` on WS14 GPU workstation for `pytest -q` and live Run Scheduler / Option 2/3 export verification.

---

## Release `2.9.68.9` (`cp0104`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.9_cp0104.zip` (parent `HelioRise_v2.9.68.9_cp0103.zip`, SHA-256 `674cb03d16515890f029706677af79d44353200571fbcc070e9f45023bfd650c`)
- **Last verified build:** `HelioRise_v2.9.68.9_cp0104.zip` (`165` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-104-WHOLE-REPO-ZERO-UNDEFINED-NAMES, HR-104-MGI-PRESERVES-HOLES-AND-OS-WALK, HR-P2-MISSED-GEOJSON-DEEP-AUDIT`
- **Detailed Root-Cause & Remediation Records:**
  1. **`HR-104-WHOLE-REPO-ZERO-UNDEFINED-NAMES` (High — 9 Production `NameError` Bugs Across 4 Modules):**
     - *Root causes:* Whole-repo lexical AST F821 scan across all production `.py` modules uncovered: (a) `thermoai/api.py:3901` passed undefined `_current_training_snapshot()` instead of `get_training_snapshot` into `TrainingSchedulerService`, breaking live-epoch progress probes for the stuck-run watchdog; (b) `thermoai/missed_geojson_import.py:1079` called `os.walk(...)` without `import os`, crashing whenever `raw_folder_path` was present; (c) `thermoai/job_lifecycle.py:223,250` and `thermoai/routes/qgis_plugin.py:655..682` called `logging.getLogger(...)` without `import logging`.
     - *Fix & evidence:* Fixed all 4 files and added permanent whole-repo F821 guard in `tests/test_v2_9_68_9_cp0104_whole_repo_nameerror_and_mgi_audit.py` (`0` undefined names across all production modules).
  2. **`HR-104-MGI-PRESERVES-HOLES-AND-OS-WALK` (Medium — GeoJSON Interior Rings | `thermoai/missed_geojson_import.py:780-795`):**
     - *Root cause & fix:* Previously projected only `part.exterior.coords` and dropped `part.interiors`. Now transforms all interior rings via `_ring_to_px()` and constructs `Polygon(px_ring, px_holes)`.
  3. **Historical Audit PDF Verification (`Complete Software Audit Report.pdf` / `v2.9.67.40` & `v2.9.67.44`):** Confirmed all critical/high items are already remediated in current source: `0` bare excepts, `0` silent `except: pass`, `0` unbounded `subprocess.run`, `0` unsafe `torch.load`, `backup.py` 64 MiB gzip cap, `auth.py` RBAC + `https://` JWKS, `settings.py` secret rejection, `object_storage.py` presign allowlist, `worker_control.py` 128-char IDs, `run_api.py` empty `PORT` handling, `Install_ONNX_*.bat` rollback extra preservation, `docker-compose.multi.yml` `solarpv` service + fail-closed token + external training dispatch, `Dockerfile` PyPI extra-index, and `install_torch.py` `--channel`/`--verify` flags.
- **Rollback:** Revert to `HelioRise_v2.9.68.9_cp0103.zip` (`674cb03d16515890f029706677af79d44353200571fbcc070e9f45023bfd650c`).
- **Exact next action:** Extract `HelioRise_v2.9.68.9_cp0104.zip` on WS14 GPU workstation and execute `pytest -q` + live Option 2/3 export & Run Scheduler acceptance.

---

## Release `2.9.68.9` (`cp0103`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.9_cp0103.zip` (parent `HelioRise_v2.9.68.9_cp0102.zip`, SHA-256 `067b8e9b14b3d38fbed04c28ed48b9a320a0fe01a60f208b5e845842929f6d4c`)
- **Last verified build:** `HelioRise_v2.9.68.9_cp0103.zip` (`164` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-103-EXIF-INTEROP-NESTING, HR-103-BATCH-EXPORT-NO-FULL-ORTHO, HR-103-DEDUP-ALL-SCAN-AND-START-PATHS, HR-103-SCHEDULER-RBAC-VALIDATION-AND-UI`
- **Post-Change Regression Audit Findings & Fixes:**
  1. **`HR-103-EXIF-INTEROP-NESTING` (`thermoai/export.py`):** `_fit_exif_for_jpeg_segment()` previously wrote `InteropIFD (40965)` to root IFD0 instead of nesting it inside `ExifIFD (34665)`, which would fail post-save `interop_tags` verification on DJI/FLIR cameras with InteropIFD + oversized MakerNote. Fixed nesting and verified full `InteropIFD` + `GPSIFD` round-trip in `test_hr101_oversized_exif_and_xmp_jpeg_annotation_preserves_gps_and_interop_without_export_error`.
  2. **`HR-103-BATCH-EXPORT-NO-FULL-ORTHO` (`thermoai/batch_detect_compare.py:448`):** Batch site export still passed `include_overview=(not fast_batch_export)`. Fixed to `include_overview=False` so no export path attaches full orthomosaic overviews.
  3. **`HR-103-DEDUP-ALL-SCAN-AND-START-PATHS` (`thermoai/api.py:3201, 3751`):** Extended keep-latest feedback deduplication to preflight and inline `start_training` auto-prepare paths.
  4. **`HR-103-SCHEDULER-RBAC-VALIDATION-AND-UI` (`thermoai/auth.py`, `thermoai/training_scheduler.py`, `thermoai/web/index.html`):** Added `operator` RBAC for `GET /api/v1/train/scheduler/*`, guarded numeric parsing/clamping in `TrainingSchedulerService.start()`, preserved multi-class `focus_classes` (`[24, 25]`) in `TrainSchedulerView`, and added per-run `LR0` input.
- **Rollback:** Revert to `HelioRise_v2.9.68.9_cp0102.zip` (`067b8e9b14b3d38fbed04c28ed48b9a320a0fe01a60f208b5e845842929f6d4c`).
- **Exact next action:** Extract `HelioRise_v2.9.68.9_cp0103.zip` on WS14 GPU workstation for hardware verification (`pytest -q`) or reply `continue` to audit `thermoai/missed_geojson_import.py` (`cp0104`).

---

## Release `2.9.68.9` (`cp0102`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.9_cp0102.zip` (parent `HelioRise_v2.9.68.9_cp0101.zip`, SHA-256 `9c80333ad23bc795b6da89f81294275b10ded469ccf392caed078ce179914ebc`)
- **Last verified build:** `HelioRise_v2.9.68.9_cp0102.zip` (`163` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-101-JPEG-OVERSIZED-CAMERA-METADATA, HR-101-FAST-SMALL-IMAGE-ANNOTATE, HR-101-ISSUE-CROP-AND-NEAREST-RAW-MARKERS-NO-FULL-ORTHO, HR-102-CP0101-GPS-TEST-CLOSURE`
- **Rollback:** Revert to `HelioRise_v2.9.68.8_cp0100.zip` (`0db91a06c4fc30f607ab895666db62c1d9da6c00e0da38fe83c6989a73c59caa`).
- **Exact next action:** Extract `HelioRise_v2.9.68.9_cp0102.zip` on WS14 GPU workstation to verify Option 2/3 export, `Train → Run Scheduler`, and `pytest -q`, or reply `continue` to audit `thermoai/missed_geojson_import.py` (`cp0103`).

---

## Release `2.9.68.9` (`cp0101`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.9_cp0101.zip` (parent `HelioRise_v2.9.68.8_cp0100.zip`, SHA-256 `0db91a06c4fc30f607ab895666db62c1d9da6c00e0da38fe83c6989a73c59caa`)
- **Last verified build:** `HelioRise_v2.9.68.9_cp0101.zip` (`163` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-101-JPEG-OVERSIZED-CAMERA-METADATA, HR-101-FAST-SMALL-IMAGE-ANNOTATE, HR-101-ISSUE-CROP-AND-NEAREST-RAW-MARKERS-NO-FULL-ORTHO`
- **Detailed Root-Cause & Remediation Records:**
  1. **`HR-101-JPEG-OVERSIZED-CAMERA-METADATA` (High — Export Failure on DJI/FLIR R-JPEGs | `thermoai/export.py`):**
     - *Root cause:* `_render_annotated_image()` rejected any EXIF or XMP APP1 payload >65,533 bytes with `ExportError: Camera metadata is too large for a standard JPEG metadata segment.`, and `render_single_issue_marked_jpeg()` passed raw `exif_bytes` straight into Pillow `save(..., exif=...)`. DJI/FLIR R-JPEGs frequently embed >64 KiB MakerNote (`37500`) / thumbnail / XMP segments.
     - *Fix & evidence:* Added 3-stage `_fit_exif_for_jpeg_segment()` (preserving 100% of GPSIFD `34853` and standard camera EXIF while stripping IFD1 thumbnails and >4 KiB non-GPS blobs when oversized), safely omitted >64 KiB APP1 XMP segments from annotated JPEGs (keeping full originals intact), and updated post-save verification to keep strict GPS equality while tolerating explicitly trimmed blobs. Verified live with a 72 KiB MakerNote + 70 KiB XMP fixture in `test_hr101_oversized_exif_and_xmp_jpeg_annotation_preserves_gps_without_export_error`.
  2. **`HR-101-FAST-SMALL-IMAGE-ANNOTATE` (High — Option 2/3 Export Latency | `thermoai/export.py`):**
     - *Root cause & fix:* Added direct in-memory Pillow rendering for `info.kind == 'image'` frames `<= 4 MP` (`640×512`, `1280×1024`) inside `_render_annotated_image()`, eliminating per-frame temp GeoTIFF creation + DEFLATE compression + GDAL JPEG copy while keeping bounded tiled rasterio streaming for large GeoTIFFs.
  3. **`HR-101-ISSUE-CROP-AND-NEAREST-RAW-MARKERS-NO-FULL-ORTHO` (High — Export Package Scope & Route Hardening | `thermoai/export.py`, `thermoai/inference_job_runner.py`, `thermoai/routes/detection_exports.py`):**
     - *Root cause & fix:* Changed `create_orthomosaic_detection_zip()` default to `include_overview=False` (omitting full orthomosaic overviews), added bounded-cache rendering of marked nearest raw images (`nearest_raw_images/`) alongside per-issue crops (`crops/` + marked 512×512 `issue_images/`), attached marked 512×512 orthomosaic issue crops + nearest marked raw images in `_prepare_reviewed_georeferenced_export()`, normalized Windows/POSIX asset path matching in `_build_reviewed_image_detection_zip()`, and added symlink rejection on `get_single_issue_marked_raw_image()`.
- **Rollback:** Revert to `HelioRise_v2.9.68.8_cp0100.zip` (`0db91a06c4fc30f607ab895666db62c1d9da6c00e0da38fe83c6989a73c59caa`).
- **Exact next action:** Extract `HelioRise_v2.9.68.9_cp0101.zip` on WS14 GPU workstation to verify Option 2/3 export, `Train → Run Scheduler`, and `pytest -q`, or reply `continue` to audit `thermoai/missed_geojson_import.py` (`cp0102`).

---

## Release `2.9.68.8` (`cp0100`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.8_cp0100.zip` (parent `HelioRise_v2.9.68.8_cp0099.zip`, SHA-256 `309776eea9305d5c85b2a04421691e60a89b435741d013c0869117568e68cdd5`)
- **Last verified build:** `HelioRise_v2.9.68.8_cp0100.zip` (`161` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-99-TRAIN-RUN-SCHEDULER-SUBTAB`
- **Detailed Record:**
  - **ID & Scope:** `HR-99-TRAIN-RUN-SCHEDULER-SUBTAB` (`thermoai/training_scheduler.py`, `thermoai/api.py`, `thermoai/web/index.html`, `tests/test_v2_9_68_8_cp0100_train_run_scheduler.py`).
  - **Changes:** (1) Removed `Sequential technology curriculum (Poly → Thin-Film)` from `TrainSetupView` (`Setup & Run`); (2) Added `TrainingSchedulerService` persisting editable per-issue & curriculum sequential run lists in `training_scheduler_state.json`, executing one-time multi-run queues through `start_training` until all epochs complete, chaining the newest completed `best.pt` into subsequent runs (`FineTune=True, BaseModel=<best.pt>, ResumeFromLast=False`), and auto-cancelling/advancing past stalled non-paused runs after `stuck_timeout_minutes`; (3) Exposed 5 `/api/v1/train/scheduler/*` endpoints and wired `shutdown()` into `api.py` lifespan; (4) Added `Train → Run Scheduler` subtab (`TrainSchedulerView`) with live badge, list editor, reorder/add/remove run controls, watchdog timeout, and live execution log.
  - **Evidence:** `161/161` sandbox checks PASS (`0` failed across all `50` test suites including live 3-run end-to-end scheduler test proving `best.pt` chaining across Run 1 → Run 2, stuck watchdog auto-cancel on Run 2, and clean recovery/chaining of Run 1's valid `best.pt` into Run 3).
- **Rollback:** Revert to `HelioRise_v2.9.68.8_cp0099.zip` (`309776eea9305d5c85b2a04421691e60a89b435741d013c0869117568e68cdd5`).
- **Exact next action:** Extract `HelioRise_v2.9.68.8_cp0100.zip` on WS14 GPU workstation or reply `continue` to audit `thermoai/routes/detection_exports.py` & `thermoai/missed_geojson_import.py` (`cp0101`).

---

## Release `2.9.68.8` (`cp0099`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.8_cp0099.zip` (parent `HelioRise_v2.9.68.8_cp0098.zip`, SHA-256 `48a9f185a1e65fc87371de7869948cd0a162df8466ca5557eb8fad61c7805864`)
- **Last verified build:** `HelioRise_v2.9.68.8_cp0099.zip` (`159` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-98-DATASET-VALUE-RANGE-UNBOUND, HR-98-DEDUP-KEEP-LATEST, HR-98-CP0097-TEST-CLOSURE, HR-99-DEDUP-HASHLIB-CLOSURE`
- **Rollback:** Revert to `HelioRise_v2.9.68.8_cp0097.zip` (`aaf74b205c5c8d29fc2c2823ca78108bd0dfe746c628eca88c25ac94b322f53f`).
- **Exact next action:** Reply `continue` to implement `HR-99-TRAIN-RUN-SCHEDULER-SUBTAB` (`Train -> Run Scheduler` subtab + removal of `Sequential technology curriculum` from `Setup & Run`) in `cp0100`.

---

## Release `2.9.68.8` (`cp0098`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.8_cp0098.zip` (parent `HelioRise_v2.9.68.8_cp0097.zip`, SHA-256 `aaf74b205c5c8d29fc2c2823ca78108bd0dfe746c628eca88c25ac94b322f53f`)
- **Last verified build:** `HelioRise_v2.9.68.8_cp0098.zip` (`159` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-98-DATASET-VALUE-RANGE-UNBOUND, HR-98-DEDUP-KEEP-LATEST, HR-98-CP0097-TEST-CLOSURE`
- **Detailed Root-Cause & Remediation Records:**
  1. **`HR-98-DATASET-VALUE-RANGE-UNBOUND` (P0 Critical Crash — Make Dataset | `thermoai/dataset_builder.py`):**
     - *Root cause:* In `_build_dataset_from_geojson_impl()`, `value_range` was bound only inside the single-worker windowed fallback (`len(prepared_tiles) <= 1 or tile_workers <= 1`), while the multi-tile RAM-preload branch bound `preload_vrange` and the parallel spatial-chunk branch bound `vrange`. Line 1597 (`export_manifest.json`) then read `value_range`, raising `UnboundLocalError: local variable 'value_range' referenced before assignment` on every multi-tile orthomosaic (`S8-01_S8-1.tif`..`S8-05_S8-5.tif`). Additionally, lines 1479–1483 counted skipped blank tiles in `saved_tiles`.
     - *Fix & evidence:* Initialized `value_range: Any = None`, captured `value_range = preload_vrange` in RAM preload and `value_range = vrange` under `progress_lock` in `write_spatial_chunk()`, and restricted `saved_tiles`/`saved_labels`/`assigned_feature_ids` accumulation to `written_tile_ids`.
  2. **`HR-98-DEDUP-KEEP-LATEST` (High — Deduplication Keep-Latest Policy | `thermoai/annotation.py`, `thermoai/training.py`, `thermoai/api.py`, `thermoai/routes/detection_actions.py`):**
     - *Root cause & fix:* Previously, `_dedup_or_merge_split_by_content` kept `group_paths[0]` (arbitrary discovery order, often the oldest copy) when identical image+label duplicates collided. Added newest-`mtime_ns` (`max(img_mtime, lbl_mtime)`) primary selection in `prepare_virtual_dataset()` AND added `deduplicate_reviewed_feedback_keep_latest()` wired into both **Scan & Prepare** and **Run Batch & Add Missed** (`/api/v1/detect/batch-folder-job`), removing older exact duplicates while keeping only the latest copy and preserving distinct labels on shared tiles.
  3. **`HR-98-CP0097-TEST-CLOSURE`:** Fixed `OBBDetection(...)` constructor args in `cp0097` test and restored `Active Sequential Implementation Queue` section heading in `PENDING_TASKS.md` (`159/159` green, `0` failed).
- **Rollback:** Revert to `HelioRise_v2.9.68.8_cp0097.zip` (`aaf74b205c5c8d29fc2c2823ca78108bd0dfe746c628eca88c25ac94b322f53f`).
- **Exact next action:** Reply `continue` to implement `HR-99-TRAIN-RUN-SCHEDULER-SUBTAB` (`Train -> Run Scheduler` subtab + removal of `Sequential technology curriculum` from `Setup & Run`) in `cp0099`.

---

## Release `2.9.68.8` (`cp0097`) — 2026-12-24
- **Delivered archive:** `HelioRise_v2.9.68.8_cp0097.zip` (parent `HelioRise_v2.9.68.7_cp0096.zip`, SHA-256 `f3c310b36201700bcdf399da58852eda0836345a8d3ec6ef9d51a7434f64348f`)
- **Last verified build:** `HelioRise_v2.9.68.8_cp0097.zip` (`157` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT` (All 48 sandbox test suites + whole-tree static/preflight/manifest gates passed 157/157 with 0 failures; WS14 Windows/CUDA wheelhouse checks remain pending target hardware)
- **Completed IDs:** `HR-97-SILENT-EXCEPT-AND-EXEC-REGRESSION, HR-97-GRAYSCALE-FALLBACK-RESET-AND-FAST-COLOR-CHECK, HR-97-LIGHTGLUE-CACHE-ATOMIC-TUPLE-AND-INFLIGHT-BOUND, HR-97-YAML-FAST-PEEK-ESCAPED-QUOTE-AND-THREAD-INIT`
- **Detailed Root-Cause & Remediation Records:**
  1. **`HR-97-SILENT-EXCEPT-AND-EXEC-REGRESSION` (High — Cross-Checkpoint CI/Security Regression):**
     - *Root cause:* Cross-running all 31 earlier suites against `cp0096` revealed two failures missed by `cp0096`'s scoped suite: (a) 7 silent `except ...: pass` handlers reintroduced in `run_training_worker.py:309`, `thermoai/api.py:4438`, `thermoai/inference_job_runner.py:553`, `thermoai/job_lifecycle.py:222,249`, and `thermoai/training_control.py:108,168` (`test_v2_9_67_94` FAILED); (b) dynamic `exec(compile(...))` in `tests/test_v2_9_68_7_cp0091_*.py:210` (`test_v2_9_67_97` FAILED).
     - *Fix & evidence:* Replaced all 7 silent `except ...: pass` blocks with structured `logging.getLogger(__name__).debug(...)` calls and replaced `exec(compile(...))` with a direct import `from thermoai.routes.detection_actions import is_batch_training_feedback_job`. Both earlier guards and our new `test_hr97_whole_repo_zero_silent_excepts_and_zero_dynamic_exec` pass cleanly.
  2. **`HR-97-GRAYSCALE-FALLBACK-RESET-AND-FAST-COLOR-CHECK` (High — Warm Worker State Leak & Wasted Batch Allocations | `thermoai/inference.py`):**
     - *Root cause:* (a) `self._paletted_hits_seen` was never reset at the start of `run_orthomosaic()` / `run_standalone_batch()`, so a warm reused `InferencePipeline` could carry a prior job's paletted hit count and skip grayscale fallback on a subsequent job; (b) `_run_grayscale_fallback_for_batch()` eagerly converted leading 0-hit tiles to 3-channel grayscale before checking whether a later tile in the same batch already had paletted hits; (c) `_is_color_rgb_uint8()` scanned every pixel on color tiles without a fast strided pre-check.
     - *Fix & evidence:* Reset `self._paletted_hits_seen = 0` at top-level run start, added zero-allocation hit-batch pre-scan before any `_convert_rgb_to_grayscale_3ch()` call, and added a 32px strided pre-check in `_is_color_rgb_uint8()`. Verified live in `test_hr97_grayscale_fallback_zero_alloc_on_hit_batch_and_warm_reset` (`conv_calls == 0` on hit batch).
  3. **`HR-97-LIGHTGLUE-CACHE-ATOMIC-TUPLE-AND-INFLIGHT-BOUND` (High — Concurrency & Infinite-Wait Guard | `thermoai/plugins/raw_frame_registration.py`):**
     - *Root cause:* Shared `ortho_lg_cache` wrote/read 4 separate keys (`device`, `features`, `sx`, `sy`) across unlocked/locked readers, risking torn scale reads under 8-thread Option 2 concurrency; and `_get_cached_crop_and_features()` looped infinitely if `wait_ev.wait(timeout=30.0)` timed out.
     - *Fix & evidence:* Published an atomic immutable 4-tuple `ortho_lg_cache['entry'] = (device, features1, sx1, sy1)` and broke out of timed-out `wait_ev.wait(timeout=30.0)` to a safe uncached local read.
  4. **`HR-97-YAML-FAST-PEEK-ESCAPED-QUOTE-AND-THREAD-INIT` (Medium — Thread Safety & Escaped Windows Path Guard | `thermoai/training.py`):**
     - *Root cause:* `_get_fast_yaml_loader()` mutated module globals without synchronization across 8 worker threads, and `_strip_yaml_inline_scalar()` truncated double-quoted YAML values containing escaped quotes/backslashes.
     - *Fix & evidence:* Replaced manual global flags with `@lru_cache(maxsize=1)` and delegated double-quoted backslash strings to full YAML parsing.
- **Rollback:** Revert to `HelioRise_v2.9.68.7_cp0096.zip` (`f3c310b36201700bcdf399da58852eda0836345a8d3ec6ef9d51a7434f64348f`).
- **Exact next action:** Extract `HelioRise_v2.9.68.8_cp0097.zip` on WS14 GPU workstation to run full `pytest -q` & live 2,121-image CUDA timing, or reply `continue` to audit `thermoai/routes/detection_exports.py` & `thermoai/missed_geojson_import.py` (`cp0098`).

---

## Release `2.9.68.7` (`cp0096`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0096.zip` (parent `HelioRise_v2.9.68.7_cp0095.zip`, SHA-256 `0c9268c88cd7793aa7e2fc94a1a35ab2487d3670f10eaf2491b8c2354d3d1378`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0096.zip` (`50` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT` (All CPU-bound stages in Option 2, Option 3, and Training Scan & Prepare are now parallelized and deduplicated; live CUDA wall-clock timing on 2,121 images remains unmeasured until executed on WS14 GPU hardware)
- **Completed IDs:** `HR-96-SINGLE-OPEN-RAW-DECODE-AND-FAST-CARDINAL-ROT`
- **Parallelism & 2,000+ Image (<2 min) Engineering Assessment:**
  - **What runs in parallel:** All CPU I/O, image decoding, anomaly copying, SIFT/RANSAC registration & multiview matching, radiometry, dataset discovery, tech filtering, label validation, blank screening, and SHA-256 deduplication run in parallel worker pools (`4–12` threads).
  - **What intentionally stays GPU-serialized:** YOLO GPU inference batches (batch size up to 24) and LightGlue/ALIKED GPU forward passes (`_LIGHTGLUE_LOCK`, with CPU resize/numpy prep moved outside the lock) remain GPU-serialized to prevent CUDA OOM/thrashing.
  - **Honest 2,121-image wall-clock estimate on WS14 (24 GB CUDA GPU, unmeasured in CPU-only sandbox):**
    - **Option 3 (2,121 raw frames):** ~1–1.5 min (under 2 min).
    - **Training Scan & Prepare (2k+ images):** Well under 2 min on SSD.
    - **Option 2 (Ortho + 2,121 raw frames + 1,653 registrations):** ~1.5–2 min when most frames align on first SIFT pass; ~2–4 min if many frames fail SIFT and fall through to GPU-locked LightGlue or Pass-2 single-crop redetection (down from 45+ min prior to `cp0092`–`cp0096`).
- **Detailed Record:**
  - **ID & Severity:** `HR-96-SINGLE-OPEN-RAW-DECODE-AND-FAST-CARDINAL-ROT` (Medium-High — Remaining Double Raw Decode, Serial Anomaly Copy & Redundant Orthogonal LightGlue Overhead on 2,000+ Image Runs).
  - **Root causes:** (1) `_prepare_full_image()` called `inspect_asset()` (`Image.open` + `image.verify()`) AND `_open_asset_window_reader()` (`Image.open` + `crop`), decoding every raw JPEG/FLIR frame twice; (2) `run_standalone_batch()` ran `Path.resolve()` and serial `_copy_anomaly_image()` over thousands of frames; (3) `_match_homography()` ran GPU-locked LightGlue on 90°/270° orthogonal rotations even when EXIF/XMP/POS `yaw_hint_deg` was known.
  - **Affected paths:** `thermoai/inference.py`, `thermoai/plugins/raw_frame_registration.py`, `tests/test_v2_9_68_7_cp0096_hr96_single_open_decode_and_fast_rot.py`, plus root tracking files.
  - **Test & evidence:** `50/50` sandbox checks PASS (`0` failed): `350/350` AST/symtable/compileall PASS, `0` undefined symbols, `deployment.run_preflight` PASS, `test_v2_9_68_7_cp0096_hr96_single_open_decode_and_fast_rot.py` (`2/2` PASS including corrupt-JPEG & unapproved-root negative cases), live 180° return-pass & nodata-cutline homography tests (`3/3` PASS), plus all `cp0081`–`cp0095` suites (`44/44` live checks PASS).
  - **Risk & rollback:** Low risk (all dimension caps, corrupt-image error paths, RGBA/grayscale conversions, SIFT 4-way rotation checks, output-root security checks, and deterministic manifest ordering are preserved). Rollback: restore `HelioRise_v2.9.68.7_cp0095.zip` (`0c9268c88cd7793aa7e2fc94a1a35ab2487d3670f10eaf2491b8c2354d3d1378`).
- **Exact next action:** Extract `HelioRise_v2.9.68.7_cp0096.zip` on WS14 GPU workstation, run `pytest -q`, and measure live 2,121-image Option 2/3 wall-clock timing (or reply `continue` for `detection_exports.py` & `missed_geojson_import.py` deep audit).

---

## Release `2.9.68.7` (`cp0095`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0095.zip` (parent `HelioRise_v2.9.68.7_cp0094.zip`, SHA-256 `80c03c99c0e14d5a5b6e3af2ffd8b62e722023f27e0e371fa8c6600bd3bebdad`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0095.zip` (`45` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT` (8,505-dataset `[DISCOVER]` stall and `[FILTER_TECH]` silent hang fixed and verified in sandbox; WS14 live 8,505-dataset Windows NTFS timing check pending target hardware)
- **Completed IDs:** `HR-95-FAST-8K-DATASET-DISCOVER-FILTER-TECH`
- **Detailed Record:**
  - **ID & Severity:** `HR-95-FAST-8K-DATASET-DISCOVER-FILTER-TECH` (High — Multi-Minute Silent Hang in `[FILTER_TECH]` & 71.77s `[DISCOVER]` Stall on 8,505 Datasets).
  - **Expected behavior:** Discovering and technology-filtering thousands of datasets completes rapidly with continuous live progress updates instead of stalling silently.
  - **Root causes:** (1) `_discover_dataset_and_mirror_yamls()` ran a single-threaded loop calling `_grayscale_mirror_source_dir()` + `_is_grayscale_mirror_yaml()`, reading every `data.yaml` **3× sequentially** (24,744 NTFS file reads for 8,248 datasets -> 71.77s); (2) `[FILTER_TECH]` called pure-Python `yaml.safe_load()` on all 8,505 files across 8 threads contending on the Python GIL, called `yaml_path.resolve()` 8,505 times inside `_source_module_type()`, and emitted zero progress during `pool.map()`; (3) post-load blank-NoData screening ran single-threaded without progress.
  - **Affected paths:** `thermoai/training.py`, `tests/test_v2_9_68_7_cp0095_hr95_fast_discover_filter_tech_8k.py`, plus root tracking files.
  - **Change & rationale:** Added cached `_fast_peek_yaml_metadata()` + `CSafeLoader` in `_safe_yaml_load()`; replaced triple sequential mirror reads with parallel single-pass `_inspect_grayscale_mirror_once()`; skipped redundant `Path.resolve()` in `_source_module_type()`; chunked `[FILTER_TECH]` parallel filtering with 0.45s live progress; and parallelized `_cached_is_all_zero_blank_image()` with live progress.
  - **Test & evidence:** `45/45` sandbox checks PASS (`0` failed): `349/349` AST/symtable/compileall PASS, `0` undefined symbols, `deployment.run_preflight` PASS, `test_v2_9_68_7_cp0095_hr95_fast_discover_filter_tech_8k.py` (`2/2` PASS — 250-dataset discover/filter_tech + live progress + mirror routing + `training_only` guard), plus all `cp0081`–`cp0094` suites (`39/39` live checks PASS).
  - **Risk & rollback:** Low risk (complex/multiline YAML scalars fall back cleanly to full `_safe_yaml_load()`, all technology/ancestry conflict checks and `training_only` validations remain identical). Rollback: restore `HelioRise_v2.9.68.7_cp0094.zip` (`80c03c99c0e14d5a5b6e3af2ffd8b62e722023f27e0e371fa8c6600bd3bebdad`).
- **Exact next action:** Extract `HelioRise_v2.9.68.7_cp0095.zip` on WS14 GPU workstation, run `pytest -q`, and re-run Scan & Prepare on the 8,505-dataset folder (or reply `continue` for `detection_exports.py` & `missed_geojson_import.py` deep audit).

---

## Release `2.9.68.7` (`cp0094`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0094.zip` (parent `HelioRise_v2.9.68.7_cp0093.zip`, SHA-256 `4d97ba059ee63b4df366f25c8c83ad32377194f4aa0f8a8be224c7b93e7bafb1`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0094.zip` (`43` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT` (Option 2 parallel registration hardened against thundering herds, CPU-under-lock serialization, and wave stragglers; WS14 live GPU benchmark pending target hardware)
- **Completed IDs:** `HR-94-TRUE-PARALLEL-REGISTRATION`
- **Detailed Record:**
  - **ID & Severity:** `HR-94-TRUE-PARALLEL-REGISTRATION` (Medium-High — Multi-Thread Contention & Idle Worker Gaps in Parallel Option 2 Registration).
  - **Expected behavior:** Option 2 registration runs continuously in parallel across 4–8 worker threads with zero duplicate reads/SIFT on overlapping snapped crops, CPU preprocessing outside `_LIGHTGLUE_LOCK`, and no wave-barrier idle gaps.
  - **Root causes:** (1) `_get_cached_crop_and_features()` released `_crop_cache_lock` before reading/extracting, causing 6 threads on consecutive frames to duplicate identical GeoTIFF reads and SIFT runs; (2) `_LIGHTGLUE_LOCK` held the global mutex across CPU image resizing and numpy post-processing; (3) wave barriers forced fast workers to sit idle behind 1 slow frame per wave while `registration_worker_count` defaulted to `cpu_count // 4`.
  - **Affected paths:** `thermoai/plugins/raw_frame_registration.py`, `thermoai/inference.py`, `tests/test_v2_9_68_7_cp0092_hr92_detection_registration_pycolmap_and_cancel.py`, `tests/test_v2_9_68_7_cp0094_hr94_parallel_registration_single_flight.py`, plus root tracking files.
  - **Change & rationale:** Added per-key `_crop_inflight` single-flight events; moved CPU resize/tensor prep & numpy post-processing outside `_LIGHTGLUE_LOCK`; switched Option 2 registration to continuous `FIRST_COMPLETED` sliding-window scheduling (`max_in_flight = registration_workers * 3`) with `registration_worker_count = max(2, min(8, cpu_count // 2))`.
  - **Test & evidence:** `43/43` sandbox checks PASS (`0` failed): `348/348` AST/symtable/compileall PASS, `0` undefined symbols, `deployment.run_preflight` PASS, `test_v2_9_68_7_cp0094_hr94_parallel_registration_single_flight.py` (`2/2` PASS — live 6-thread barrier test proves `read_calls == 1`), plus all `cp0081`–`cp0093` suites (`37/37` live checks PASS).
  - **Risk & rollback:** Low risk (thread-safe single-flight events release on `finally`, `FIRST_COMPLETED` checks cancellation every 0.25s and shuts down non-blockingly on cancel). Rollback: restore `HelioRise_v2.9.68.7_cp0093.zip` (`4d97ba059ee63b4df366f25c8c83ad32377194f4aa0f8a8be224c7b93e7bafb1`).
- **Exact next action:** Extract `HelioRise_v2.9.68.7_cp0094.zip` on WS14 GPU workstation, run `pytest -q`, and re-test Option 2 parallel registration (or reply `continue` for `detection_exports.py` & `missed_geojson_import.py` deep audit).

---

## Release `2.9.68.7` (`cp0093`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0093.zip` (parent `HelioRise_v2.9.68.7_cp0092.zip`, SHA-256 `7600ebca6f6b501fee1a7c76e7a89a371fbc091f6e83c8b23cd7c01623cb1304`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0093.zip` (`44` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT` (Option 2 45-minute registration bottlenecks resolved and verified in sandbox; WS14 live 2,121-frame Option 2 timing benchmark pending target GPU hardware)
- **Completed IDs:** `HR-93-OPT2-FAST-REGISTRATION-CACHE`
- **Detailed Record:**
  - **ID & Severity:** `HR-93-OPT2-FAST-REGISTRATION-CACHE` (High — Option 2 45-Minute Registration Latency on 1,653-Frame Surveys).
  - **Expected behavior:** Option 2 registers 1,653 raw frames in a few minutes rather than 45 minutes without losing alignment accuracy or weakening any geometric verification gate.
  - **Root causes:**
    1. `_match_homography()` was called with `ortho_features=None` from `_register_against_crop()`, re-extracting 5,000-feature SIFT AND 4,096-feature ALIKED/LightGlue on the exact same orthomosaic crop 4–5× per frame across cardinal rotations.
    2. `_lightglue_correspondences()` ran ALIKED at full 1800px/2400px/4096px with 4,096 keypoints ($O(N^2)$ Transformer attention) serialized under global `_LIGHTGLUE_LOCK`.
    3. Overlapping consecutive drone frames re-read and re-extracted overlapping orthomosaic crops from disk from scratch on every frame.
    4. Frames with valid inside-bounds GPS/POS still ran a slow 4096px whole-site overview fallback (and disk PyCOLMAP) even after both ±2048px local and ±4096px wide crops failed.
  - **Affected paths:** `thermoai/plugins/raw_frame_registration.py`, `tests/test_v2_9_68_7_cp0093_hr93_opt2_fast_registration_cache.py`, plus root tracking files.
  - **Change & rationale:** Pre-extracted ortho SIFT once per `_match_homography()`; added shared `ortho_lg_cache` + 1280px rescaled 2048-kp ALIKED/LightGlue; tuned SIFT/FLANN (`nfeatures=2500`, `trees=4`, `checks=40`); added 24-entry snapped 512px/1024px spatial crop+feature cache (`_get_cached_crop_and_features`); capped crop/overview sizes (`1280`/`1600`/`2560`); skipped disk PyCOLMAP in Option 2 when LightGlue is available (opt-in via `SOLARPV_ENABLE_PYCOLMAP_REGISTRATION=1`); and skipped redundant whole-site overview brute-force when GPS pose is inside bounds and local+wide failed.
  - **Test & evidence:** `44/44` sandbox checks PASS (`0` failed): `347/347` AST/symtable/compileall PASS, `0` undefined symbols, `deployment.run_preflight` PASS, `test_v2_9_68_7_cp0093_hr93_opt2_fast_registration_cache.py` (`2/2` PASS), live 180° return-pass & nodata-cutline homography accuracy tests (`3/3` PASS), plus all `cp0081`–`cp0092` regression suites (`38/38` live checks PASS).
  - **Risk & rollback:** Low risk (all homography geometric gates—RANSAC, convexity, determinant, structural gradient NCC, inlier ratio, pose drift cap—remain unchanged; direct `_match_homography()` calls preserve `allow_pycolmap=True` backward compatibility; `SOLARPV_ALLOW_POSE_DRIFT=1` and `SOLARPV_ENABLE_PYCOLMAP_REGISTRATION=1` remain available). Rollback: restore `HelioRise_v2.9.68.7_cp0092.zip` (`7600ebca6f6b501fee1a7c76e7a89a371fbc091f6e83c8b23cd7c01623cb1304`).
- **Exact next action:** Extract `HelioRise_v2.9.68.7_cp0093.zip` on WS14 GPU workstation, run `pytest -q`, and re-run Option 2 on the 2,121-frame site (or reply `continue` for `detection_exports.py` & `missed_geojson_import.py` deep audit).

---

## Release `2.9.68.7` (`cp0092`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0092.zip` (parent `HelioRise_v2.9.68.7_cp0091.zip`, SHA-256 `a9799ee5a8fe384df0ff69d8a543f14aebac5afc10b7baddd322c2fa3b82ed6d`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0092.zip` (`39` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT` (Detection registration `CAMERA_SINGLE_DIM_ERROR` / 32-thread stall and Option 2 wave cancellation fixed and verified in sandbox; WS14 live CUDA/pycolmap benchmark pending target GPU hardware)
- **Completed IDs:** `HR-92-PYCOLMAP-PER-IMAGE-AND-OPT2-CANCEL-SPEED`
- **Detailed Record:**
  - **ID & Severity:** `HR-92-PYCOLMAP-PER-IMAGE-AND-OPT2-CANCEL-SPEED` (Critical — Option 2 Registration 100% PyCOLMAP Failure & 4.6-Hour CPU Stall).
  - **Expected behavior:** Option 2 registers raw frames rapidly without `CAMERA_SINGLE_DIM_ERROR` or 32-thread CPU saturation, tries fast in-memory cardinal rotations before disk-based PyCOLMAP, and honors cancellation immediately during registration.
  - **Root causes (confirmed from `heliorise_d9e7a172c0a94b51b7df994c_all.log`):**
    1. `raw_frame_registration.py:1096` passed `CameraMode.SINGLE` to `pycolmap.extract_features()`, causing COLMAP to reject `raw_frame.png` (640×512) and `support_01..06.png` against `orthomosaic_window.png` (1800×1800) with `CAMERA_SINGLE_DIM_ERROR`, while still burning 32 CPU threads × 6.7s per frame extracting 20,339 SIFT features for 0 matches.
    2. `_match_homography()` ran slow disk-based PyCOLMAP BEFORE fast in-memory `CardinalRot` (180°/90°/270°), decoded 6 unused support frames even with SfM disabled, and invoked PyCOLMAP again on wide (2400px) and coarse overview (4096px) fallbacks.
    3. `inference.py:3773-3803` submitted all 1,653 registration futures at once inside a blocking `with ThreadPoolExecutor` without cancellation checks.
    4. `OrthomosaicRegistrar.camera_pose_for()` re-parsed EXIF from disk twice per frame.
  - **Affected paths:** `thermoai/plugins/raw_frame_registration.py`, `thermoai/inference.py`, `tests/test_v2_9_68_7_cp0092_hr92_detection_registration_pycolmap_and_cancel.py`, plus root tracking files.
  - **Change & rationale:** Switched PyCOLMAP to `CameraMode.PER_IMAGE` with bounded `num_threads <= 4`, `max_image_size=1280`, `max_num_features=4096`; skipped unused support frames when SfM is off; moved `CardinalRot` ahead of PyCOLMAP; disabled PyCOLMAP on wide/overview passes (`allow_pycolmap=False`); cached EXIF poses; upgraded Option 2 registration pool to bounded waves with immediate cancellation & non-blocking shutdown.
  - **Test & evidence:** `39/39` sandbox checks PASS (`0` failed): `346/346` AST/symtable/compileall PASS, `0` undefined symbols, `deployment.run_preflight` PASS, `test_v2_9_68_7_cp0092_hr92_detection_registration_pycolmap_and_cancel.py` (`2/2` PASS), plus all `cp0081`–`cp0091` regression suites (`33/33` live checks PASS).
  - **Risk & rollback:** Low risk (PyCOLMAP two-view fallback now actually succeeds instead of rejecting every raw frame, with 4×–80× lower CPU cost; all existing SIFT/LightGlue/RANSAC geometric gates preserved). Rollback: restore `HelioRise_v2.9.68.7_cp0091.zip` (`a9799ee5a8fe384df0ff69d8a543f14aebac5afc10b7baddd322c2fa3b82ed6d`).
- **Exact next action:** Extract `HelioRise_v2.9.68.7_cp0092.zip` on WS14 GPU workstation, run `pytest -q`, and re-run Option 2 on the 2,121-frame site (or reply `continue` to audit `detection_exports.py` & `missed_geojson_import.py`).

---

## Release `2.9.68.7` (`cp0091`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0091.zip` (parent `HelioRise_v2.9.68.7_cp0090.zip`, SHA-256 `5f8b25dadf1dbe71ad49947549d62f46f5a49fc4d07928fabd4ead00efd17c36`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0091.zip` (`38` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT` (Live Detection/Batch logs, Worker Console live flush, durable Clear cursor, Map Canvas refresh, strict Batch-vs-Detection training isolation, and Option 2/3 speed parity verified in sandbox; WS14 live CUDA smoke pending target GPU hardware)
- **Completed IDs:** `HR-91-DETECT-BATCH-LOGS-CLEAR-MAP-REFRESH-ISOLATION-AND-OPT23`
- **Detailed Record:**
  - **ID & Severity:** `HR-91-DETECT-BATCH-LOGS-CLEAR-MAP-REFRESH-ISOLATION-AND-OPT23` (High — Live Logs/Clear, Stale Map Canvas, Batch/Detection Cross-Leakage, & Option 2/3 Speed Parity).
  - **Expected behavior:** (1) Live logs and Worker Console update continuously for Option 1/2/3 and Batch, and Clear stays cleared until new lines arrive; (2) Map Canvas always refreshes with the newest scan's orthomosaic and vectors without stale cached imagery/tiles; (3) Batch Folder (reviewed sites -> training pools) and Detection (fresh sites -> review & exports only) never cross-leak; (4) Option 2 & 3 achieve Option 1 GPU throughput parity.
  - **Root causes:** (1) Buffered worker stdout + silent `report_progress()` left Worker Console empty; (2) Clear only wiped React state; (3) `ProtectedImg` & `useNativeXyzTiles` reused cached HTTP responses & stale `tileInfo`/`natImgDims` across scans; (4) `detection_actions.py` unconditionally wrote review edits/manual boxes from fresh Detection jobs into `reviewed_confirmed_positives`/`reviewed_missed_issues`/`hard_negatives`, `store.record_reviewed_missed_issue()` required non-null `dataset_id`, and Batch auto-called `reopenJob()`; (5) Option 2/3 lacked overlapped CPU prefetch, capped `raw_batch_size` at 16, ran single-threaded SIFT multiview, spammed per-frame DB commits, duplicated Option 2 radiometry, and ran 2× grayscale passes on healthy paletted tiles.
  - **Affected paths:** `thermoai/live_process_log.py`, `thermoai/routes/detection_status.py`, `thermoai/routes/detection_actions.py`, `thermoai/api.py`, `thermoai/inference.py`, `thermoai/inference_job_runner.py`, `thermoai/store.py`, `thermoai/web/index.html`, `tests/test_v2_9_68_7_cp0091_hr91_detect_batch_logs_clear_and_opt23_parity.py`, plus root tracking files.
  - **Test & evidence:** `38/38` sandbox checks PASS (`0` failed): `345/345` AST/symtable/compileall PASS, `0` undefined symbols across all `7` modified Python modules, JS delimiter balance PASS, `deployment.run_preflight` PASS, `test_v2_9_68_7_cp0091_hr91_detect_batch_logs_clear_and_opt23_parity.py` (`4/4` PASS), plus all `cp0081`–`cp0090` regression suites (`31/31` live checks PASS).
  - **Risk & rollback:** Low risk (durable disk logs & SQLite review/export records are never lost; fresh-site Detection review edits & manual boxes persist to SQLite and export to GeoJSON/KML/CSV normally while staying strictly out of training pools; Batch Folder reviewed sites still feed training pools). Rollback: restore `HelioRise_v2.9.68.7_cp0090.zip` (`5f8b25dadf1dbe71ad49947549d62f46f5a49fc4d07928fabd4ead00efd17c36`).
- **Exact next action:** Extract `HelioRise_v2.9.68.7_cp0091.zip` on WS14 GPU workstation, run `pytest -q`, and verify live logs/Clear, Map Canvas refresh, Batch vs Detection isolation, and Option 1/2/3 throughput.

---

## Release `2.9.68.7` (`cp0090`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0090.zip` (parent `HelioRise_v2.9.68.7_cp0089.zip`, SHA-256 `712f00003a7525dc5280db5953015ae13a9caef0f4ae249a996d1d19959cb57b`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0090.zip` (`35` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT` (Training cancellation backend hang fixed and verified in sandbox with live subprocess watchdog & callback tests; WS14 Windows/CUDA live cancellation smoke pending target hardware)
- **Completed IDs:** `HR-90-TRAINING-CANCEL-UNSTUCK`
- **Detailed Record:**
  - **ID & Severity:** `HR-90-TRAINING-CANCEL-UNSTUCK` (Critical — Training Cancellation Deadlock & Backend Lockup).
  - **Expected behavior:** Clicking Cancel during any phase of training (setup, dataset prep, preflight, active epoch/batch, validation, or hung worker) stops training promptly, updates SQLite and `training_snapshot` to `cancelled`, cleans up control markers, and releases `training_run_lock` so new runs can start immediately.
  - **Root causes (7 confirmed):**
    1. `yolo26_obb.py` / `training_control.py` only set `trainer.stop = True`, which Ultralytics never checks inside the inner batch loop and which forces `self.validate()` + `self.final_eval()` before exiting.
    2. `api.py:supervise_training_worker()` blocked forever on `process.wait()` with zero cancellation watchdog or `terminate_process_tree()` escalation, never updated `training_snapshot` on cancel, and held `app.state.training_run_lock` indefinitely if the worker hung.
    3. `training_job_runner.py` had zero cancel checks across startup, `prepare_virtual_dataset`, `run_production_training_preflight`, sequential stage staging, overnight retries, and ran `update_replay_bank()` (up to 400 images) before checking `cancel_file`.
    4. Cancelling before `data_yaml`/`initial_metadata` were initialized fell through to `status="failed"` instead of clean `cancelled`.
    5. `job_lifecycle.py:cancel()` kept orphaned jobs with already-dead worker PIDs stuck in `phase="cancelling"` forever and left stale `.pause` files behind.
    6. `run_training_worker.py` returned normally even when lingering non-daemon PyTorch/DataLoader threads existed, risking Python `threading._shutdown()` exit hangs on Windows.
    7. `thermoai/web/index.html` omitted `"cancelling"` when re-attaching `activeJobId` on reload/tab switch and permanently disabled Cancel once `Cancelling…` was shown.
  - **Affected paths:** `thermoai/training_control.py`, `thermoai/yolo26_obb.py`, `thermoai/training_job_runner.py`, `thermoai/training_worker_service.py`, `run_training_worker.py`, `thermoai/api.py`, `thermoai/job_lifecycle.py`, `thermoai/web/index.html`, `tests/test_v2_9_68_7_cp0090_hr90_training_cancel_unstuck.py`, plus root tracking files.
  - **Change & rationale:** Added `TrainingCancelled(BaseException)` raised at safe batch/pretrain/val callbacks; added `supervise_training_process_until_exit()` bounded watchdog (default 12s grace via `SOLARPV_TRAINING_CANCEL_GRACE_SECONDS`) calling `terminate_process_tree()` and updating `training_snapshot` + releasing `training_run_lock`; added `_abort_if_cancelled()` + `_finalize_early_cancellation()`; added dead-PID orphan cancel finalization + `.pause` unlink; added lingering non-daemon thread `os._exit(rc)` guard after flushing logs/streams; enabled `"cancelling"` UI re-attach and Retry Cancel.
  - **Test & evidence:** `35/35` sandbox checks PASS (`0` failed): `344/344` AST/symtable/compileall PASS, `0` undefined symbols across all `7` modified Python modules, JS delimiter balance PASS, `deployment.run_preflight` `version_consistency` PASS, `test_v2_9_68_7_cp0090_hr90_training_cancel_unstuck.py` (`5/5` PASS — live hung subprocess reaped <8s, cooperative exit verified, batch-loop break past `except Exception:`, orphan dead-PID recovery), plus all `cp0081`–`cp0089` suites (`28/28` live checks PASS).
  - **Risk & rollback:** Low risk (cooperative batch-boundary cancellation runs first and preserves `last.pt`; forceful tree kill triggers only after configurable grace timeout with PID creation-identity verification). Rollback: restore `HelioRise_v2.9.68.7_cp0089.zip` (`712f00003a7525dc5280db5953015ae13a9caef0f4ae249a996d1d19959cb57b`).
- **Exact next action:** Extract `HelioRise_v2.9.68.7_cp0090.zip` on WS14 GPU workstation, run `pytest -q`, and verify live training cancellation stops immediately and frees backend locks.

---

## Release `2.9.68.7` (`cp0089`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0089.zip` (parent `HelioRise_v2.9.68.7_cp0088.zip`, SHA-256 `181ff18841809e4c0e5c15b17960829fb31553fb7fd130f6b43d5c395b39f82d`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0089.zip` (`39` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT` (All 9 requested sequential user increments `cp0081`–`cp0089` complete and verified in sandbox; WS14 Windows/CUDA wheelhouse acceptance remains pending target hardware)
- **Completed IDs:** `HR-89-GRAYSCALE-VALIDATION-AND-FALLBACK-PARITY`
- **Detailed Record:**
  - **ID & Severity:** `HR-89-GRAYSCALE-VALIDATION-AND-FALLBACK-PARITY` (High — Grayscale Validation Evaluation & Robust Grayscale Detection Fallback).
  - **Expected behavior:** (1) Validation includes grayscale data alongside paletted data across all 3 split strategies without any train-vs-val leakage; (2) `force_grayscale=True` works across every inference path (windowed orthomosaic, RAM preload, normalized orthomosaic, full-image, and raw batch); (3) when paletted detection returns 0 hits on a color image, inference automatically falls back to a 3-channel luminance grayscale pass while incurring zero redundant passes on native grayscale raw frames.
  - **Root cause:** (1) `prepare_virtual_dataset()` explicitly dropped validation-side grayscale mirrors across `source_folder` (`skipped (validation mirror)`), `image` (`continue`), and `testing_dataset` (mirrors under `validation_dataset_dir` were never discovered); (2) `force_grayscale` was applied only in `preloaded_ram_rgb` (when contrast was `"none"`) and `_prepare_raw_image`, skipping windowed GeoTIFF, normalized ortho, and `run_full_image`; (3) no automatic grayscale fallback existed when paletted detection returned 0 hits.
  - **Affected paths:** `thermoai/training.py`, `thermoai/inference.py`, `thermoai/inference_job_runner.py`, `thermoai/schemas.py`, `thermoai/api.py`, `thermoai/web/index.html`, `tests/test_v2_9_68_7_cp0089_hr89_grayscale_val_and_fallback.py`, plus root tracking files (`PENDING_TASKS.md`, `PROJECT_STATE.json`, `PROJECT_AUDIT.md`, `TEST_RESULTS.md`, `REGRESSION_REGISTER.md`, `STATUS.md`, `CHANGELOG.md`, `BUILD_INFO_v2.9.68.7.json`, `docs/AUDIT_HANDOVER.md`, `docs/AUDIT_COVERAGE.tsv`, `FILE_MANIFEST.json`).
  - **Change & rationale:** Added validation-side grayscale mirror discovery & leak-free split routing across all 3 split strategies with `grayscale_mirror_val_images` telemetry; added `_is_color_rgb_uint8()` and unified `force_grayscale` across all 5 inference paths; added `grayscale_fallback: bool = True` and `_run_grayscale_fallback_for_batch()` wired into `_predict_tile_batch`, `_predict_raw_batch_core`, and `run_full_image`.
  - **Test & evidence:** `39/39` sandbox checks PASS (`0` failed): `343/343` AST/symtable/compileall PASS, `0` undefined symbols across all `11` modified `thermoai/*.py` modules, JS delimiter balance PASS, `deployment.run_preflight` `version_consistency` PASS, `test_v2_9_68_7_cp0089_hr89_grayscale_val_and_fallback.py` (`2/2` PASS), plus all 12 prior increment & adjacent regression test suites (`32/32` live test functions PASS).
  - **Risk & rollback:** Low risk (additive `grayscale_fallback=True` skips native grayscale and non-empty paletted tiles with zero extra GPU calls; zero train/val leakage verified across all 3 split strategies). Rollback: restore `HelioRise_v2.9.68.7_cp0088.zip` (`181ff18841809e4c0e5c15b17960829fb31553fb7fd130f6b43d5c395b39f82d`).
- **Exact next action:** Extract `HelioRise_v2.9.68.7_cp0089.zip` on WS14 GPU workstation, run `pytest -q`, and launch training/detection with grayscale validation enabled.

---

## Release `2.9.68.7` (`cp0088`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0088.zip` (parent `HelioRise_v2.9.68.7_cp0087.zip`, SHA-256 `a627e48a9ebdc9da73e73ed0aef35a753ea047d2a1e7743d02e79cf349effa9f`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0088.zip` (`31` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT` (Increment 8 of 9 complete; Increment 9 strictly untouched until `cp0088` is exported)
- **Completed IDs:** `HR-88-UNTRAINED-LAYOUT-CLASSES-UI-AND-INFERENCE-GUARD`
- **Detailed Record:**
  - **ID & Severity:** `HR-88-UNTRAINED-LAYOUT-CLASSES-UI-AND-INFERENCE-GUARD` (High — Untrained-Class Zero-Firing Guarantee & Focus Picker Hygiene).
  - **Expected behavior:** Non-defect layout/component classes (`Modules`, `Strings`, `Combiner Boxes`, `Inverters`, `Table`, `Homerun`, `Train Boundary`) absent from user data must not appear in the default Focus Classes picker, and untrained classes must never fire during detection (PyTorch `.pt`, copied standalone `.pt`, exported `.onnx`, or Pass-2 hybrid proposals).
  - **Root cause:** (1) `filterStage1Classes()` in `thermoai/web/index.html` included all `group: "components"` and layout classes (`table`, `modules`, `strings`, `combiner_boxes`, `inverter`, `homerun`, `train_boundary`) before Scan Dataset ran; (2) `thermoai/routes/onnx_export.py` omitted `trained_classes` from `.onnx.metadata.json` and `resolve_trained_classes_for_checkpoint()` never read `.metadata.json` or checked HR-97 dormant head rows (`w=0, b<=-11.5`); (3) `thermoai/inference_job_runner.py` left `allowed_output_cls=None` whenever `request.model_classes` was `None`, allowing Pass-2 to fire untrained classes; (4) `thermoai/training_job_runner.py` recorded all dataset folder classes in `run_metadata.json["trained_classes"]` even on strict sequential focus runs without consolidation; (5) `thermoai/inference.py:_verify_standalone_raw_multiview` referenced undefined `math`.
  - **Affected paths:** `thermoai/web/index.html`, `thermoai/yolo26_obb.py`, `thermoai/routes/onnx_export.py`, `thermoai/inference.py`, `thermoai/inference_job_runner.py`, `thermoai/training_job_runner.py`, `tests/test_v2_9_68_7_cp0088_hr88_untrained_layout_classes_and_firing_guard.py`, plus root tracking files (`PENDING_TASKS.md`, `PROJECT_STATE.json`, `PROJECT_AUDIT.md`, `TEST_RESULTS.md`, `REGRESSION_REGISTER.md`, `STATUS.md`, `CHANGELOG.md`, `BUILD_INFO_v2.9.68.7.json`, `docs/AUDIT_HANDOVER.md`, `docs/AUDIT_COVERAGE.tsv`, `FILE_MANIFEST.json`).
  - **Change & rationale:** Added `NON_DEFECT_LAYOUT_CLASS_NAMES` / `isNonDefectLayoutClass()` in `index.html` hiding absent layout classes from default Focus Classes picker; added `trained_classes` persistence in ONNX export sidecars + ONNX sidecar & dormant-row (`w=0, b<=-11.5`) fallback in `resolve_trained_classes_for_checkpoint()`; unified `resolve_allowed_output_classes()` in `inference.py` & `inference_job_runner.py` so `trained_class_set` blocks untrained classes in both model outputs and Pass-2 even when `model_classes is None`; narrowed `run_metadata.json["trained_classes"]` on strict sequential focus runs; and added missing `import math` in `thermoai/inference.py`.
  - **Test & evidence:** `31/31` sandbox checks PASS (`0` failed): `342/342` AST/symtable/compileall PASS, `0` undefined symbols, JS delimiter balance PASS, `deployment.run_preflight` `version_consistency` PASS, `test_v2_9_68_7_cp0088_hr88_untrained_layout_classes_and_firing_guard.py` (`3/3` PASS), `test_v2_9_67_97_untrained_class_zero_init_with_negatives.py` (`3/3` PASS), `test_v2_9_67_99_inference_pass2_filter_opt3_homography_retention_and_tenant.py` (`6/6` PASS), plus all `cp0081`–`cp0087` suites (`24/24` live test functions PASS).
  - **Risk & rollback:** Low risk (legacy checkpoints without metadata or dormant rows remain unrestricted; user datasets that genuinely label layout classes still display them after Scan Dataset). Rollback: restore `HelioRise_v2.9.68.7_cp0087.zip` (`a627e48a9ebdc9da73e73ed0aef35a753ea047d2a1e7743d02e79cf349effa9f`).
- **Exact next action:** Reply `continue` to execute Increment 9 (`cp0089` — `HR-89-GRAYSCALE-VALIDATION-AND-FALLBACK-PARITY`: validation on grayscale data alongside paletted data + robust grayscale detection fallback) and export `HelioRise_v2.9.68.7_cp0089.zip`.

---

## Release `2.9.68.7` (`cp0087`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0087.zip` (parent `HelioRise_v2.9.68.7_cp0086.zip`, SHA-256 `3ed00abbc7ecb5285e84012e881f013ed35874c9b988607a54c23545d17c0cfc`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0087.zip` (`27` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT` (Increment 7 of 9 complete; Increments 8–9 strictly untouched until `cp0087` is exported)
- **Completed IDs:** `HR-87-STAGE-FOCUS-ISOLATION-AND-LOSS-MASK`
- **Detailed Record:**
  - **ID & Severity:** `HR-87-STAGE-FOCUS-ISOLATION-AND-LOSS-MASK` (High — Sequential Focus Isolation & Zero Cross-Class Drift).
  - **Expected behavior:** For a selected focus class (e.g., `Hotspot`), train on target-class images plus the configured replay subset for recall retention, and mask classification loss in `thermoai/folder_supervision.py` so unselected classes receive exact `0.0` loss/gradient and zero weight/bias drift on another class's focus tiles.
  - **Root cause:** `stage_class_virtual_dataset()` and `stage_technology_virtual_dataset()` copied `base_manifest` (`supervision_manifest.json`) verbatim with multi-class `group_masks` and retained co-occurring non-target OBB boxes on focus tiles, allowing unselected classes to train and drift on focus tiles while defeating inactive-row protection in `FolderMaskOBBTrainer.optimizer_step()`.
  - **Affected paths:** `thermoai/training.py`, `thermoai/folder_supervision.py`, `thermoai/supervision.py`, `tests/test_v2_9_68_7_cp0087_hr87_stage_focus_isolation_and_loss_mask.py`, plus root tracking files (`PENDING_TASKS.md`, `PROJECT_STATE.json`, `PROJECT_AUDIT.md`, `TEST_RESULTS.md`, `REGRESSION_REGISTER.md`, `STATUS.md`, `CHANGELOG.md`, `BUILD_INFO_v2.9.68.7.json`, `docs/AUDIT_HANDOVER.md`, `docs/AUDIT_COVERAGE.tsv`, `FILE_MANIFEST.json`).
  - **Change & rationale:** Added `_isolate_focus_tile_copy()` (stripping co-occurring non-target boxes into `focus_isolated/` without modifying source files) and `_write_isolated_stage_supervision_manifest()` (strict `[target_class_index]` focus groups separated from replay groups + pruned unreferenced/stale groups); added `enforce_stage_focus_class_mask()` and `compute_masked_cls_bce()` wired into `FolderMaskYOLODataset`, `_validate_batch_supervision_on_cpu`, `FolderMaskedOBBLoss`, and `_MaskAwareBCE`; and added fail-closed `stage_focus_class`/`stage_focus_groups` validation in `validate_manifest_payload()`.
  - **Test & evidence:** `27/27` sandbox checks PASS (`0` failed): `341/341` AST/symtable/compileall PASS, `0` undefined symbols, `deployment.run_preflight` `version_consistency` PASS, `test_v2_9_68_7_cp0087_hr87_stage_focus_isolation_and_loss_mask.py` (`2/2` PASS — live PyTorch autograd + AdamW `weight_decay` bit-exact zero-drift proof), zero-init guards PASS, plus all `cp0081`–`cp0086` suites (`21/21` live test functions PASS).
  - **Risk & rollback:** Low risk (strictly scoped to sequential class stages; standard multi-class runs unaffected; original source labels never modified). Rollback: restore `HelioRise_v2.9.68.7_cp0086.zip` (`3ed00abbc7ecb5285e84012e881f013ed35874c9b988607a54c23545d17c0cfc`).
- **Exact next action:** Reply `continue` to execute Increment 8 (`cp0088` — `HR-88-UNTRAINED-LAYOUT-CLASSES-UI-AND-INFERENCE-GUARD`: hide absent layout classes in Focus Classes picker and block untrained classes from firing during detection) and export `HelioRise_v2.9.68.7_cp0088.zip`.

---

## Release `2.9.68.7` (`cp0086`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0086.zip` (parent `HelioRise_v2.9.68.7_cp0085.zip`, SHA-256 `93e510291de3afa5210ee72370a4a79b8adc225f8a2b1e5a659553259235d3ea`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0086.zip` (`29` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT` (Increment 6 of 9 complete + full diff audit of `cp0081`–`cp0085` closed; Increments 7–9 strictly untouched until `cp0086` is exported)
- **Completed IDs:** `HR-86-SKIP-ZERO-VAL-FOCUS-CLASSES`, `HR-86-AUDIT-CP81-CP85-FIXES`
- **Detailed Records:**
  1. **`HR-86-SKIP-ZERO-VAL-FOCUS-CLASSES` (High — Sequential Validation Guard & User Visibility):**
     - *Expected behavior:* Before staging sequential stages, verify validation instance counts for every selected focus class; skip any selected class with `0` validation instances (failing closed with explicit message if all selected classes have `0` val) and surface a clear UI warning and log entry naming the skipped class(es).
     - *Root cause:* `plan_sequential_focus_stages()` previously checked only training split presence (`discover_present_classes_in_dataset`), allowing 0-val focus classes to be staged without warning or validation signal.
     - *Change & rationale:* Added `count_split_class_instances()` and `require_val_instances=True` validation filtering inside `plan_sequential_focus_stages()`; wired pre-staging checks and structured `skipped_zero_val_focus_classes` / `zero_val_focus_warning` reporting into `thermoai/api.py` (`POST /api/v1/train`), `thermoai/training_job_runner.py` (worker warning log + `run_metadata.json` + job status/snapshot), and `thermoai/web/index.html` (amber button highlight, inline amber warning banner, `[WARN/SEQUENTIAL]` Run Console log, and toast).
  2. **`HR-86-AUDIT-CP81-CP85-FIXES` (High/Medium — Independent Second-Pass Audit of `cp0081`–`cp0085`):**
     - *`AUDIT-BUG-01` (High, `thermoai/api.py`):* Hosted-mode `/api/v1/train/preflight` rejected `app_home/cache/datasets/*/data.yaml` with HTTP 403 because it checked `hosted_data_root` after resolving cache YAML. Fixed by validating cache YAMLs against `_pf_cache_root` with symlink rejection and setting `_d_yaml_in_app_cache`.
     - *`AUDIT-BUG-02` (Medium, `thermoai/api.py`):* `start_training()` rejected `ResumeFromLast` when `sequential_class_finetuning=True` and `focus_classes=None`. Exempted active resume runs.
     - *`AUDIT-BUG-03` (Medium, `thermoai/training_preflight.py`):* Replaced silent `except Exception: return None` in `_is_prepared_scan_cache_fresh` with structured debug logging.
     - *`AUDIT-BUG-04` (Medium, `thermoai/web/index.html`):* Fixed stale React `focusClassIds` closure after inline `handleScan({ autoStart: true })` by deriving `effectiveFocusIds` directly from `activeScan`.
     - *`AUDIT-BUG-05` (Low, `thermoai/training_job_runner.py`):* Preserved exact user-selected order in `initial_metadata["focus_classes"]`.
  - **Test & evidence:** `29/29` sandbox checks PASS (`0` failed): `340/340` AST/symtable/compileall PASS, `0` undefined symbols across all 5 modified modules, JS delimiter balance PASS, `deployment.run_preflight` `version_consistency` PASS, `test_v2_9_68_7_cp0086_hr86_skip_zero_val_and_audit.py` (`2/2` PASS), plus all `cp0085`/`cp0084`/`cp0083`/`cp0082`/`cp0080`/`cp0081`/GeoJSON-dedup/thin-film guards (`22/22` live test functions PASS).
  - **Risk & rollback:** Low risk (additive warning fields, strict fail-closed when 0 eligible classes remain, zero new CSS classes). Rollback: restore `HelioRise_v2.9.68.7_cp0085.zip` (`93e510291de3afa5210ee72370a4a79b8adc225f8a2b1e5a659553259235d3ea`).
- **Exact next action:** Reply `continue` to execute Increment 7 (`cp0087` — `HR-87-STAGE-FOCUS-ISOLATION-AND-LOSS-MASK`: isolate stage focus data and verify/mask classification loss in `thermoai/folder_supervision.py` so unselected classes cannot train or drift on another class's focus tiles) and export `HelioRise_v2.9.68.7_cp0087.zip`.

---

## Release `2.9.68.7` (`cp0085`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0085.zip` (parent `HelioRise_v2.9.68.7_cp0084.zip`, SHA-256 `920c1904c4385646e7ff09eae1a395de1a46385707e22eebc65259655222d481`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0085.zip` (`26` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT` (Increment 5 of 9 complete; Increments 6–9 strictly untouched until `cp0085` is exported)
- **Completed IDs:** `HR-85-STRICT-FOCUS-CLASS-SELECTION`
- **Detailed Record:**
  - **ID & Severity:** `HR-85-STRICT-FOCUS-CLASS-SELECTION` (High — Sequential Stage Isolation & Training Scope Control).
  - **Expected behavior:** Restrict sequential stage generation exclusively to the exact focus class(es) selected by the user; never auto-schedule unselected classes (neither via empty-selection fallback nor via implicit all-class consolidation).
  - **Root cause:** (1) `training_job_runner.py` fell back to `discover_present_classes_in_dataset()` whenever `focus_classes` was empty/`None`, auto-scheduling every class in the dataset; (2) `consolidation_epochs` defaulted to `stage_epochs // 3` when unspecified, auto-scheduling an all-class consolidation stage across unselected classes; (3) `TrainSetupView` displayed `Focus classes (All)` when 0 classes were selected and allowed launching without selecting any focus class.
  - **Affected paths:** `thermoai/training.py`, `thermoai/training_job_runner.py`, `thermoai/api.py`, `thermoai/web/index.html`, `tests/test_v2_9_68_7_cp0085_hr85_strict_focus_class_selection.py`, plus root tracking files (`PENDING_TASKS.md`, `PROJECT_STATE.json`, `PROJECT_AUDIT.md`, `TEST_RESULTS.md`, `REGRESSION_REGISTER.md`, `STATUS.md`, `CHANGELOG.md`, `BUILD_INFO_v2.9.68.7.json`, `docs/AUDIT_HANDOVER.md`, `docs/AUDIT_COVERAGE.tsv`, `FILE_MANIFEST.json`).
  - **Change & rationale:** Added `plan_sequential_focus_stages()` to strictly validate and schedule only the user's exact selected focus class(es) in selection order (failing closed if none selected or none present in training data); defaulted `consolidation_epochs=0` for sequential focus runs unless explicitly requested (`>0`); added HTTP 422 API validation and UI launch guard; updated UI label from `(All)` to `(N selected)`; and updated `stage_class_virtual_dataset`/`stage_technology_virtual_dataset` to use `_safe_yaml_load`/`_dump_minimal_dataset_yaml`.
  - **Test & evidence:** `26/26` sandbox checks PASS (`0` failed): `339/339` AST/symtable/compileall PASS, JS delimiter balance PASS, `deployment.run_preflight` `version_consistency` PASS, `test_v2_9_68_7_cp0085_hr85_strict_focus_class_selection.py` (`2/2` PASS), `test_v2_9_67_98_suspected_crack_thinfilm_only_poly_to_hotspot.py` (`2/2` PASS), plus all `cp0084`/`cp0083`/`cp0082`/`cp0080`/`cp0081`/GeoJSON-dedup guards (`20/20` live tests PASS).
  - **Risk & rollback:** Low risk (explicitly scoped to sequential class fine-tuning; standard training and explicit consolidation runs unchanged). Rollback: restore `HelioRise_v2.9.68.7_cp0084.zip` (`920c1904c4385646e7ff09eae1a395de1a46385707e22eebc65259655222d481`).
- **Exact next action:** Reply `continue` to execute Increment 6 (`cp0086` — `HR-86-SKIP-ZERO-VAL-FOCUS-CLASSES`: verify validation counts for every selected focus class before staging, skip 0-val classes, and surface UI warning + log entry) and export `HelioRise_v2.9.68.7_cp0086.zip`.

---

## Release `2.9.68.7` (`cp0084`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0084.zip` (parent `HelioRise_v2.9.68.7_cp0083.zip`, SHA-256 `268e9acec378b55c1de4d60120d6b8eb753938a815a1c69c43d6937a0774cc7b`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0084.zip` (`22` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT` (Increment 4 of 9 complete; Increments 5–9 strictly untouched until `cp0084` is exported)
- **Completed IDs:** `HR-84-SEQUENTIAL-PICKER-TRAIN-VAL-COUNTS`
- **Detailed Record:**
  - **ID & Severity:** `HR-84-SEQUENTIAL-PICKER-TRAIN-VAL-COUNTS` (Medium — Sequential Training Visibility & Pre-Run Diagnostics).
  - **Expected behavior:** Render exact per-class `train` and `val` instance counts from the scan manifest beside each class in `Train -> Setup & Run` Focus Classes picker (e.g., `Hotspot (1,913 train, 741 val)`).
  - **Root cause:** `prepare_virtual_dataset()` computed `class_counts` and `val_class_counts` by name only (no ID-keyed maps) and `TrainSetupView` rendered bare `c.display_name || c.name` buttons without reading `scanData.class_counts` / `scanData.val_class_counts`.
  - **Affected paths:** `thermoai/training.py`, `thermoai/training_preflight.py`, `thermoai/training_job_runner.py`, `thermoai/web/index.html`, `tests/test_v2_9_68_7_cp0084_hr84_sequential_picker_counts.py`, plus root tracking files (`PENDING_TASKS.md`, `PROJECT_STATE.json`, `PROJECT_AUDIT.md`, `TEST_RESULTS.md`, `REGRESSION_REGISTER.md`, `STATUS.md`, `CHANGELOG.md`, `BUILD_INFO_v2.9.68.7.json`, `docs/AUDIT_HANDOVER.md`, `docs/AUDIT_COVERAGE.tsv`, `FILE_MANIFEST.json`).
  - **Change & rationale:** Extended `_accumulate_split_counts()` to return both name-keyed and canonical-ID-keyed (`train_class_counts_by_id`, `val_class_counts_by_id`) split counts into `dataset_manifest.json`, `/api/v1/train/prepare`, and cache-reuse payloads, and updated the Focus Classes picker to format `${baseLabel} (${train} train, ${val} val)` with tooltip parity and zero new CSS classes.
  - **Test & evidence:** `22/22` sandbox checks PASS (`0` failed): `338/338` AST/symtable/compileall PASS, JS delimiter balance PASS, `deployment.run_preflight` `version_consistency` PASS, `test_v2_9_68_7_cp0084_hr84_sequential_picker_counts.py` (`2/2` PASS), plus all `cp0083`/`cp0082`/`cp0080`/`cp0081`/GeoJSON-dedup guards (`16/16` live test functions PASS).
  - **Risk & rollback:** Low risk (additive manifest/response fields; UI gracefully falls back to bare class names before scan runs). Rollback: restore `HelioRise_v2.9.68.7_cp0083.zip` (`268e9acec378b55c1de4d60120d6b8eb753938a815a1c69c43d6937a0774cc7b`).
- **Exact next action:** Reply `continue` to execute Increment 5 (`cp0085` — `HR-85-STRICT-FOCUS-CLASS-SELECTION`: restrict sequential stage generation exclusively to the exact focus class(es) selected by the user) and export `HelioRise_v2.9.68.7_cp0085.zip`.

---

## Release `2.9.68.7` (`cp0083`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0083.zip` (parent `HelioRise_v2.9.68.7_cp0082.zip`, SHA-256 `f9b7b05909244415ec3e680e48c2dae6475b4f81c83cf3a3625dfc5749e194be`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0083.zip` (`20` passed, `0` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT` (Increment 3 of 9 complete; Increments 4–9 strictly untouched until `cp0083` is exported)
- **Completed IDs:** `HR-83-AUTORUN-SCAN-AND-PREFLIGHT-ON-START`
- **Detailed Record:**
  - **ID & Severity:** `HR-83-AUTORUN-SCAN-AND-PREFLIGHT-ON-START` (High — Training Launch Reliability & Zero-Footgun UX).
  - **Expected behavior:** Starting training (from UI or API) automatically executes Scan & Prepare when missing or stale (reusing fresh matching scan cache when valid) and runs production training preflight inline before spawning the training worker, halting strictly on actual `FAIL` blockers while allowing non-blocking warnings / `NOT_VERIFIED` notices to proceed.
  - **Root cause:** `TrainSetupView.handleStart()` posted directly to `/api/v1/train` without verifying scan freshness (`valFraction` wasn't even in the invalidation effect) or running preflight, and `POST /api/v1/train` in `thermoai/api.py` spawned the worker asynchronously before validating dataset/preflight blockers.
  - **Affected paths:** `thermoai/training_preflight.py`, `thermoai/supervision.py`, `thermoai/api.py`, `thermoai/web/index.html`, `tests/test_v2_9_68_7_cp0083_hr83_autorun_scan_and_preflight.py`, plus root tracking files (`PENDING_TASKS.md`, `PROJECT_STATE.json`, `PROJECT_AUDIT.md`, `TEST_RESULTS.md`, `REGRESSION_REGISTER.md`, `STATUS.md`, `CHANGELOG.md`, `BUILD_INFO_v2.9.68.7.json`, `docs/AUDIT_HANDOVER.md`, `docs/AUDIT_COVERAGE.tsv`, `FILE_MANIFEST.json`).
  - **Change & rationale:** Added `auto_prepare_and_preflight_training()` and `_is_prepared_scan_cache_fresh()` plus explicit `blockers` / `has_blockers` fields in `run_production_training_preflight()`; wired inline auto-scan + preflight into `POST /api/v1/train` (preserving 409 lock precedence) and `TrainSetupView.handleStart()` (with double-click `startingTrain` lock and 9-min / exact-config freshness guard); added `_safe_yaml_load` fallback in `validate_training_artifacts()`.
  - **Test & evidence:** `20/20` sandbox checks PASS (`0` failed): `337/337` AST/symtable/compileall PASS, JS delimiter balance PASS, `deployment.run_preflight` `version_consistency` PASS, `test_v2_9_68_7_cp0083_hr83_autorun_scan_and_preflight.py` (`3/3` PASS), plus `cp0082`, `cp0080`, `cp0081`, and `test_geojson_dedup_master_and_grayscale_guards.py` all green (`14/14` live test functions PASS).
  - **Risk & rollback:** Low risk (backward-compatible additive fields; preserves 409 accelerator lock order and standalone YAML handling). Rollback: restore `HelioRise_v2.9.68.7_cp0082.zip` (`f9b7b05909244415ec3e680e48c2dae6475b4f81c83cf3a3625dfc5749e194be`).
- **Exact next action:** Reply `continue` to execute Increment 4 (`cp0084` — `HR-84-SEQUENTIAL-PICKER-TRAIN-VAL-COUNTS`: display exact train & val instance counts beside each class in `Train -> Setup & Run`) and export `HelioRise_v2.9.68.7_cp0084.zip`.

---

## Release `2.9.68.7` (`cp0082`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0082.zip` (parent `HelioRise_v2.9.68.7_cp0081.zip`, SHA-256 `9b5a4b7e632596483274800d7e9055ee77b4fef27c95afb2685004996fa02511`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0082.zip` (`16` passed, `0` failed, `4` pending host/wheelhouse, `1` skipped)
- **Status:** `CHECKPOINT` (Increment 2 of 9 complete; Increments 3–9 strictly untouched until `cp0082` is exported)
- **Completed IDs:** `HR-89-AUDIT-DUPLICATE-HANDLING`
- **Detailed Record:**
  - **ID & Severity:** `HR-89-AUDIT-DUPLICATE-HANDLING` (High — Training Data Integrity & Leakage Accuracy).
  - **Expected behavior:** Scan & Prepare merges `.txt` OBB labels and `known_active_classes` (and intersects `known_absent_classes`) for multi-box reviewed feedback tiles sharing an image SHA-256 without dropping labels, and excludes/separates 100% solid-black all-zero NoData tiles (including `_gray` mirrors, negative samples, and uncompressed >96 KiB TIFFs) BEFORE split selection and cross-site/cross-split leakage accounting.
  - **Root cause:** (1) `cp0080` placed blank-tile filtering after `_select_validation_source_folders` and grayscale-mirror validation skipping, causing `test_v2_9_68_7_dedup_feedback_merge_and_blank_tile_audit.py` to fail (`blank_nodata_images_skipped == 2` vs `3`), inflating `source_summaries`, and allowing blank tiles to consume validation slots under `image` split; (2) blank negative samples incremented `duplicate_negative_images_skipped`; (3) `_cached_is_all_zero_blank_image` skipped probing >96 KiB uncompressed `.tif`/`.bmp`; (4) `_dedup_or_merge_split_by_content` did not compare `known_absent_classes`; (5) `_read_split_image_paths` used raw `import yaml` instead of `_safe_yaml_load`; (6) `update_replay_bank` did not skip blank NoData tiles or merge wider `known_active_classes` when box counts matched.
  - **Affected paths:** `thermoai/training.py`, `thermoai/api.py`, `thermoai/web/index.html`, `tests/test_v2_9_68_7_cp0082_hr89_duplicate_and_blank_nodata_audit.py`, `tests/test_v2_9_68_7_cp0081_hr98_defer_vlm_macro_scanner.py`, plus root tracking files (`PENDING_TASKS.md`, `PROJECT_STATE.json`, `PROJECT_AUDIT.md`, `TEST_RESULTS.md`, `REGRESSION_REGISTER.md`, `STATUS.md`, `CHANGELOG.md`, `BUILD_INFO_v2.9.68.7.json`, `docs/AUDIT_HANDOVER.md`, `docs/AUDIT_COVERAGE.tsv`, `FILE_MANIFEST.json`).
  - **Change & rationale:** Moved blank NoData exclusion ahead of split assignment while recording per-source `blank_nodata_images_skipped`, separated `cross_split_leakage_skipped` / `within_split_duplicate_images_skipped` / `blank_nodata_images_skipped` / `consolidated_multibox_tiles` in `dataset_manifest.json`, `/api/v1/train/prepare`, and UI console/toast summaries, hardened multi-box mask merging and `update_replay_bank()`, and unified YAML parsing in `_read_split_image_paths()`.
  - **Test & evidence:** `16/16` sandbox checks PASS (`0` failed, `1` skipped `pytest`-only module): `336/336` AST/symtable/compileall PASS, `deployment.run_preflight` `version_consistency` PASS, `test_v2_9_68_7_dedup_feedback_merge_and_blank_tile_audit.py` (`1/1` PASS — fixed), `test_v2_9_68_7_cp0082_hr89_duplicate_and_blank_nodata_audit.py` (`3/3` PASS), `test_v2_9_68_7_cp0081_hr98_defer_vlm_macro_scanner.py` (`3/3` PASS), and `test_geojson_dedup_master_and_grayscale_guards.py` (`4/4` PASS).
  - **Risk & rollback:** Low risk (scoped to dataset preparation/dedup and scan summary formatting; preserves all existing API response keys while adding separated counters). Rollback: restore `HelioRise_v2.9.68.7_cp0081.zip` (`9b5a4b7e632596483274800d7e9055ee77b4fef27c95afb2685004996fa02511`).
- **Exact next action:** Reply `continue` to execute Increment 3 (`cp0083` — `HR-83-AUTORUN-SCAN-AND-PREFLIGHT-ON-START`: auto-run Scan & Prepare when missing/stale and inline preflight on Start Training) and export `HelioRise_v2.9.68.7_cp0083.zip`.

---

## Release `2.9.68.7` (`cp0081`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0081.zip` (parent `HelioRise_v2.9.68.7_cp0080.zip`, SHA-256 `cfda3d16c8cd9c78f514b178eb22f46487c8a5a8e539a80c34b489402c961abe`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0081.zip` (`8` passed, `1` failed, `4` pending host/wheelhouse, `0` skipped)
- **Status:** `CHECKPOINT` (Increment 1 of 9 complete; Increments 2–9 strictly untouched until `cp0081` is exported)
- **Completed IDs:** `HR-98-DEFER-VLM-MACRO-SCANNER`
- **Detailed Record:**
  - **ID & Severity:** `HR-98-DEFER-VLM-MACRO-SCANNER` (Scope Governance — Increment 1).
  - **Expected behavior:** Record the string/tracker/combiner-box VLM Macro Scanner as a deferred future-version task in `PENDING_TASKS.md`, keep it out of this build, and export `cp0081` before touching Increment 2.
  - **Root cause:** Prior `cp0080` records scheduled `HR-81-VLM-MACRO-SCANNER` (`thermoai/vlm_macro_scan.py`) as the Priority 0 next increment across `PENDING_TASKS.md`, `PROJECT_STATE.json`, `PROJECT_AUDIT.md`, `STATUS.md`, and `docs/AUDIT_HANDOVER.md`.
  - **Affected paths:** `PENDING_TASKS.md`, `PROJECT_STATE.json`, `PROJECT_AUDIT.md`, `STATUS.md`, `CHANGELOG.md`, `BUILD_INFO_v2.9.68.7.json`, `TEST_RESULTS.md`, `REGRESSION_REGISTER.md`, `docs/AUDIT_HANDOVER.md`, `docs/AUDIT_COVERAGE.tsv`, `tests/test_v2_9_68_7_cp0081_hr98_defer_vlm_macro_scanner.py`, `FILE_MANIFEST.json`.
  - **Change & rationale:** Moved `HR-98` VLM Macro Scanner to `Deferred Future-Version Tasks` in `PENDING_TASKS.md`, synchronized all handover/state records to the 9-increment sequential plan, and added `tests/test_v2_9_68_7_cp0081_hr98_defer_vlm_macro_scanner.py` (`3/3` PASS) guaranteeing zero macro-scanner symbols or files exist in runtime code.
  - **Evidence & baseline observation:** Whole-tree AST/symtable/compileall (`335/335` PASS), `deployment.run_preflight` `version_consistency` (PASS), `HR-98` guards (`3/3` PASS), and archive/manifest verification (PASS). A read-only baseline check of unmodified `cp0080` `test_v2_9_68_7_dedup_feedback_merge_and_blank_tile_audit.py` reproduced a real failure (only 2 of 3 solid-black NoData tiles excluded — grayscale mirror blank tile missed), confirming why Increment 2 (cp0082 / HR-89) must audit and resolve it next.
  - **Risk & rollback:** Minimal risk (zero production code modified in `cp0081`). Rollback: restore `HelioRise_v2.9.68.7_cp0080.zip` (`cfda3d16c8cd9c78f514b178eb22f46487c8a5a8e539a80c34b489402c961abe`).
- **Exact next action:** Reply `continue` to execute Increment 2 (`cp0082` — `HR-89-AUDIT-DUPLICATE-HANDLING`) and export `HelioRise_v2.9.68.7_cp0082.zip`.

---

## Release `2.9.68.7` (`cp0080`) — 2026-12-22
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0080.zip` (parent `HelioRise_v2.9.68.7_cp0079.zip`, SHA-256 `f1d82e55649f418580cfc1e7f2213d214a99877a4fe71575147635ca116882b9`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0080.zip` (`113` passed, `0` failed, `4` pending host/wheelhouse)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-79-DEDUP-FEEDBACK-MERGE, HR-79-BLANK-NODATA-SKIP, HR-79-MAKEDATA-SPARSE-COLLAR-AND-BLANK-TILE-GUARD, HR-79-STORE-EMAIL-TEMP-PARITY, HR-80-DEDUP-E2E-VERIFIED`
- **Rollback:** Revert to `HelioRise_v2.9.68.6_cp0078.zip` (`ad6c745c4b32ba87c5ac2bdc58fc66e37d4a6f5405d90e63eab6b2914a9df452`).
- **Exact next action:** Reply `continue` to build, test, and export Increment 2 (`cp0081` — `vlm_macro_scan.py` String/Tracker/Combiner Offline VLM Scanner + UI integration).

---

## Release `2.9.68.7` (`cp0079`) — 2026-12-22
- **Delivered archive:** `HelioRise_v2.9.68.7_cp0079.zip` (parent `HelioRise_v2.9.68.6_cp0078.zip`, SHA-256 `ad6c745c4b32ba87c5ac2bdc58fc66e37d4a6f5405d90e63eab6b2914a9df452`)
- **Last verified build:** `HelioRise_v2.9.68.7_cp0079.zip` (`114` passed, `0` failed, `4` pending host/wheelhouse)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-79-DEDUP-FEEDBACK-MERGE, HR-79-BLANK-NODATA-SKIP, HR-79-MAKEDATA-SPARSE-COLLAR-AND-BLANK-TILE-GUARD, HR-79-STORE-EMAIL-TEMP-PARITY`
- **Detailed Root-Cause & Remediation Records:**
  1. **`HR-79-DEDUP-FEEDBACK-MERGE` (Critical — Training Data Loss Bug | `thermoai/training.py`):**
     - *Root cause:* `export_reviewed_missed_issue()` saves each reviewed box in its own mini-dataset folder containing an identical copy of the `1024×1024` tile (`ICR_02_r0003_c0001.png`) and a 1-box `.txt` (`known_active_classes=[cls]`). `_dedup_split_by_content()` deduplicated strictly by image `SHA-256`, discarding 7 of 8 valid reviewed boxes (`missing_module`, `diode_failure`, `string_failure` ×2, `module_failure` ×2, `hotspot`) and keeping only a 1-class supervision mask. `update_replay_bank()` had the same `digest_` skip when banking exemplars.
     - *Fix & evidence:* Replaced image-only dropping with `_dedup_or_merge_split_by_content()`: when same-SHA-256 images carry distinct OBB boxes or active masks, HelioRise stages a consolidated tile + merged `.txt` inside `merged_dir/consolidated_feedback/<split>/`, unions all contributing `known_active_classes` in `supervision_manifest.json`, preserves `2.0x` missed-issue multiplicity, updates `class_counts`, and merges multi-box updates in `update_replay_bank()`. Verified live in `test_scan_prepare_merges_8_reviewed_feedback_boxes_on_same_tile_and_skips_blank_nodata_tiles`.
  2. **`HR-79-BLANK-NODATA-SKIP` & `HR-79-MAKEDATA-SPARSE-COLLAR-AND-BLANK-TILE-GUARD` (High — Cross-Site Nodata Tile Collision | `thermoai/training.py`, `thermoai/dataset_builder.py`):**
     - *Root cause:* Overview-less GeoTIFFs `>4096×4096` skipped `_build_raster_valid_interior_mask()`, and all-zero NoData windows compressed to byte-identical solid-black PNGs (and `_gray.png` copies) across unrelated sites (`Brazoria_West` and `Atlas_6`).
     - *Fix & evidence:* Added `_cached_is_all_zero_blank_image()` pre-filter in `prepare_virtual_dataset()`, sparse `Window(0, y, width, 1)` scanline sampling for overview-less large GeoTIFFs in `_build_raster_valid_interior_mask()`, and `if not np.any(tile_rgb): return None` in `_write_single_tile()`.
  3. **`HR-79-STORE-EMAIL-TEMP-PARITY` (Medium — Calibrated Temperature Hydration | `thermoai/store.py`):**
     - *Root cause & fix:* Promoted `detection['extra_measurement']` temperature fields (`t_max_c`, `delta_t_c`, `t_ref_c`, etc.) into top-level `measurement_json` in `persist_inference_result()` and `_serialize_detection_rows()`.
- **Rollback:** Revert to `HelioRise_v2.9.68.6_cp0078.zip` (`ad6c745c4b32ba87c5ac2bdc58fc66e37d4a6f5405d90e63eab6b2914a9df452`).
- **Exact next action:** Reply `continue` to implement Increment 2 (`cp0080`): `thermoai/vlm_macro_scan.py` + `json_mode` + `record_vlm_macro_detections` + UI `Scan Macro` integration.

---

## Release `2.9.68.6` (`cp0078`) — 2026-12-23
- **Delivered archive:** `HelioRise_v2.9.68.6_cp0078.zip` (parent `HelioRise_v2.9.68.5_cp0077.zip`, SHA-256 `457700bfb5e6b975ded8ee51ae5034b18fb410a7b8b4a9bcfb64acfe9c94c20f`)
- **Last verified build:** `HelioRise_v2.9.68.6_cp0078.zip` (`108` passed, `0` failed, `4` pending host/wheelhouse)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-78-UPLOAD-ZIP-SYMLINK-AND-PT-MAGIC, HR-78-EMAIL-ZIP-JAIL-AND-TEMP-HYDRATION, HR-78-LABELINSPECTOR-VLM-ISOLATION-AND-LINK-GUARDS`
- **Detailed Root-Cause & Remediation Records:**
  1. **`HR-78-EMAIL-ZIP-JAIL-AND-TEMP-HYDRATION` (High — Path-Jail Security & Export Data Completeness | `thermoai/email_delivery.py`):**
     - *Root cause:* `_resolve_result_image_zip()` accepted arbitrary `result['image_zip_path']` paths anywhere on disk without verifying containment inside `SOLARPV_HOME`; `_hydrate_compacted_email_assets()` left top-level `t_max_c`/`delta_t_c` as `None` when calibrated temperatures were persisted inside `extra_measurement`; and `enqueue()` crashed on `SOLARPV_EMAIL_MAX_MIB=''`.
     - *Fix & evidence:* Enforced `reject_linked_path_components(home_root, ...)` + `resolve_within_root(home_root, ..., must_exist=True)` on `exports_dir` and `image_zip_path`, hydrated missing top-level temperature fields from `extra_measurement`, guarded `SOLARPV_EMAIL_MAX_MIB` parsing, and added `\x00` NUL check to `gmail_access_token()`.
  2. **`HR-78-LABELINSPECTOR-VLM-ISOLATION-AND-LINK-GUARDS` (Medium-High — Provider Isolation & Symlink Hardening | `thermoai/labelinspector.py`):**
     - *Root cause:* `audit_dataset_labels_for_ground()` fell back to `target='copilot'` when VLM was unconfigured (violating Strict Provider Isolation and sending base64 crops to text-only Co-Pilot) and did not strip Qwen3-VL `<think>...</think>` blocks before greedy `Ellipsis` JSON matching; `_read_class_labels()` could read `root.parent / 'data.yaml'` outside `allowed_root`; `scan_dataset()` used `rglob('*')` + `.is_symlink()` (traversing linked directories / NTFS junctions); and `_safe_label_path()` did not reject pre-planted symlinked `.txt` files.
     - *Fix & evidence:* Restricted `audit_dataset_labels_for_ground()` strictly to `configured_vlm_only_providers()` (`target='vlm_strict'`), applied `strip_vlm_thinking_blocks()`, guarded `root.parent / 'data.yaml'` against `allowed_root`, migrated `scan_dataset()` to `os.walk(..., followlinks=False)` + `is_link_or_reparse_point`, rejected linked label/sidecar paths, and added POSIX case-insensitive `labels`/`.txt` matching.
  3. **`HR-78-UPLOAD-ZIP-SYMLINK-AND-PT-MAGIC` (Medium — Upload Archive Validation | `thermoai/routes/chunked_uploads.py`):**
     - *Root cause & fix:* Added central-directory symlink bit (`0o120000`) and case-folded duplicate member rejection for `.zip` uploads, plus PyTorch ZIP checkpoint container + `data.pkl` header verification for `.pt` uploads in `complete_upload()`.
- **Rollback:** Revert to `HelioRise_v2.9.68.5_cp0077.zip` (`457700bfb5e6b975ded8ee51ae5034b18fb410a7b8b4a9bcfb64acfe9c94c20f`).
- **Exact next action:** Reply `continue` to audit `thermoai/routes/detection_actions.py`, `thermoai/routes/detection_exports.py`, and `thermoai/missed_geojson_import.py`, or validate `HelioRise_v2.9.68.6_cp0078.zip` on WS14.

---

## Release `2.9.68.5` (`cp0077`) — 2026-12-22
- **Delivered archive:** `HelioRise_v2.9.68.5_cp0077.zip` (parent `HelioRise_v2.9.68.4_cp0076.zip`, SHA-256 `49816b5d2d23572ded8b6a572fbb09efea32e6b6e814469ba03fbca344b7c862`)
- **Last verified build:** `HelioRise_v2.9.68.5_cp0077.zip` (`101` passed, `0` failed, `4` pending host/wheelhouse)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-77-VLM-MATH-IMPORT, HR-77-COPILOT-LEDGER-RELEASE-AND-PARENT-LINK, HR-77-QGIS-FEEDBACK-SYNC, HR-77-MCP-MULTI-TIF-AND-PAUSE-PHASE`
- **Detailed Root-Cause & Remediation Records:**
  1. **`HR-77-VLM-MATH-IMPORT` (High — Runtime `NameError` Regression Fix | `thermoai/vlm_service.py`):**
     - *Root cause:* `_iec_severity_cue_label()` added in `cp0076` called `math.isfinite(dt)` without `import math` in `vlm_service.py`.
     - *Fix & evidence:* Added top-level `import math` in `thermoai/vlm_service.py`; both `test_v2_9_68_4` (render visual cue JPEG) and `test_v2_9_68_5` (finite + `NaN`/`Inf` float inputs) now pass cleanly.
  2. **`HR-77-COPILOT-LEDGER-RELEASE-AND-PARENT-LINK` (Medium-High — Approval Token Reliability & Symlink Hardening | `thermoai/ai_copilot.py`, `thermoai/api.py`):**
     - *Root cause:* `PendingActionLedger` did not check `is_link_or_reparse_point(self.path.parent)` and permanently deleted tokens inside `consume()` before `execute_copilot_action()` ran—destroying the operator's approval token on any transient `409 Busy` or `422` error.
     - *Fix & evidence:* Added parent symlink rejection, auto-migrated `consumed_at` column for single-use atomic claims, added `release_pending_action()` on execution error and `finalize_pending_action()` on success.
  3. **`HR-77-QGIS-FEEDBACK-SYNC` (Medium — Training Feedback Pool Integrity | `thermoai/routes/qgis_plugin.py`):**
     - *Root cause:* `plugin_review_detection()` removed `1.0x` TP feedback on `reject`/`exclude`, but never exported `2.0x` reviewer hard-negative crops (`sync_reviewer_hard_negative_crop`), never cleared stale hard-negative crops on `approve`/`needs_review`, and did not re-sync pools on `undo`.
     - *Fix & evidence:* Added `_sync_plugin_feedback()` across `approve`, `reject`, `needs_review`, `exclude`, and `undo` to maintain 100% parity with the web Review workspace and VLM Auditor.
  4. **`HR-77-MCP-MULTI-TIF-AND-PAUSE-PHASE` (Medium — MCP Status & Multi-Ortho Parity | `thermoai/mcp_server.py`):**
     - *Root cause:* `pause_job()`, `resume_job()`, and `cancel_job()` stripped `phase` and `effective_status` via `_select(..., ('job_id', 'status', 'message'))`, reporting paused jobs as `status='running'`; batch MCP tools also lacked `selected_tif_paths` forwarding.
     - *Fix & evidence:* Switched `pause_job`/`resume_job`/`cancel_job` to `_job_summary(payload)` (`effective_status='paused'`) and forwarded `selected_tif_paths` in `start_batch_make_data` and `start_batch_folder_detection`.
- **Rollback:** Revert to `HelioRise_v2.9.68.3_cp0075.zip` (`d1acd1ec5806607bb61ea7ce4b92b82a42bb67e6cc6022177f38d2ea0c6e2ee3`).
- **Exact next action:** Reply `continue` to audit `thermoai/routes/chunked_uploads.py`, `thermoai/email_delivery.py`, and `thermoai/labelinspector.py`, or validate `HelioRise_v2.9.68.5_cp0077.zip` on WS14.

---

## Release `2.9.68.4` (`cp0076`) — 2026-12-22
- **Delivered archive:** `HelioRise_v2.9.68.4_cp0076.zip` (parent `HelioRise_v2.9.68.3_cp0075.zip`, SHA-256 `d1acd1ec5806607bb61ea7ce4b92b82a42bb67e6cc6022177f38d2ea0c6e2ee3`)
- **Last verified build:** `HelioRise_v2.9.68.4_cp0076.zip` (`98` passed, `0` failed, `4` pending host/wheelhouse)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-76-CF-IPV6-DUAL-LOOPBACK, HR-76-CF-STARTUP-GATE-AND-HTTP2, HR-76-VLM-VISUAL-CUES-AND-BEGINNER-STEPPER`
- **Why Cloudflare Localhost Could Not Connect (What Changed & How `cp0076` Fixes All 4 Causes):**
  1. **IPv6 `[::1]` Refusal on `localhost:<port>` (`HR-76-CF-IPV6-DUAL-LOOPBACK` | `run_api.py`):** `run_api.py` bound only IPv4 `127.0.0.1`. On Windows 10/11, when a Cloudflare Named Tunnel or `cloudflared tunnel --url http://localhost:8765` dials `localhost`, Go's resolver dials IPv6 `[::1]:8765` first and gets `ECONNREFUSED` (`502 Bad Gateway`). *Fix:* `_try_bind_ipv6_loopback_companion()` now binds `[::1]:port` alongside `127.0.0.1:port`.
  2. **Prior Security Gate Change (`cp0058`/`cp0060`) Blocked External/Restarted `cloudflared` with `HTTP 400` (`HR-76-CF-STARTUP-GATE-AND-HTTP2` | `thermoai/api.py`):** `cp0058`/`cp0060` introduced `app.state.local_tunnel_gate`, which initialized `active=False, hosts=set()` on every app startup without reading `local_tunnel_config.json` and rejected any `cloudflared` process not clicked via the UI Start button (`HTTP 400 'This application accepts local requests only.'`). *Fix:* `create_app()` now pre-hydrates `local_tunnel_config.json` on startup and recognizes loopback `cloudflared` requests (`Cf-Ray` / `Cf-Connecting-IP` from `127.0.0.1` / `::1`) for configured hostnames and `*.trycloudflare.com` while strictly requiring the `local_tunnel_config.json` Bearer token and blocking host-admin endpoints (`403`).
  3. **QUIC UDP 7844 Firewall Drops, Stale Saved Port & `cp0074` Stop Pipe Race (`thermoai/routes/system_integrations.py`):** `cloudflared` defaulted to QUIC (UDP 7844, often blocked by ISPs/firewalls), kept stale saved ports if HelioRise hopped ports (`8765 -> 8766`), and `cp0074` closed `proc.stdout` on the stop request thread while the reader thread was still reading it. *Fix:* Defaulted tunnels to `--protocol http2` (TCP 443, selectable in UI), auto-healed non-listening saved ports to live `detected_port`, let the reader thread own `proc.stdout.close()`, and added a 1-click **Copy 1-Click Login Link (`#access_token=...`)** button that auto-logs in remote browsers.
- **Beginner Step-by-Step Visual VLM Upgrade (`HR-76-VLM-VISUAL-CUES-AND-BEGINNER-STEPPER`):**
  - Fixed `sendVlm()` in `web/index.html` hardcoding `mode: 'review'` (which previously prevented `Audit`, `Fix Label`, and `Triage Queue` buttons from triggering `audit_focused`, `fix_label`, and `triage_queue` workflows in `vlm_service.py`).
  - Added `GET /api/v1/vlm/crop-preview` (`render_vlm_visual_cue_crop_jpeg`) + live crop preview card in VLM Review showing cyan 4-corner OBB outlines, yellow corner ticks, IEC 62446-3 ΔT Severity 1/2/3 badges, multi-angle glare-vs-fault visual legend bars, color-coded Verdict pills, 1-click Teach chips, a 4-step Beginner Guide in VLM Review, and a 5-step From-Scratch Roadmap in `Train -> VLM Studio`.
- **Rollback:** Revert to `HelioRise_v2.9.68.3_cp0075.zip` (`d1acd1ec5806607bb61ea7ce4b92b82a42bb67e6cc6022177f38d2ea0c6e2ee3`).
- **Exact next action:** Test Local Desktop Cloudflare Tunnel (`Copy 1-Click Login Link`) and the 4-step Visual VLM Guide on WS14, or reply `continue` to audit `thermoai/ai_copilot.py`, `thermoai/mcp_server.py`, and `thermoai/routes/qgis_plugin.py`.

---

## Release `2.9.68.3` (`cp0075`) — 2026-12-22
- **Delivered archive:** `HelioRise_v2.9.68.3_cp0075.zip` (parent `HelioRise_v2.9.68.3_cp0074.zip`, SHA-256 `68858319d397278e53af34f3a3120e62f7441972cbafc9935d6948da04214a1c`)
- **Last verified build:** `HelioRise_v2.9.68.3_cp0075.zip` (`95` passed, `0` failed, `4` pending host/wheelhouse)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-74-VLM-TINY-EDGE-BBOX-COORD-PARITY, HR-74-VLM-OWNERSHIP-AND-FEEDBACK-SYNC, HR-74-STORE-SQL-ALLOWLIST-CLOSURE, HR-74-TUNNEL-PIPE-DRAIN-AND-REAP, HR-75-VLM-RECLASS-SCOPE-CLOSURE`
- **Rollback:** Revert to `HelioRise_v2.9.68.2_cp0073.zip` (`1a06881c089843ec04e5b16930f9b6ed36ca638fd965fb67418b43da7a597579`).
- **Exact next action:** Reply `continue` to audit `thermoai/ai_copilot.py`, `thermoai/mcp_server.py`, and `thermoai/routes/qgis_plugin.py`, or run `pytest -q` on WS14.

---

## Release `2.9.68.3` (`cp0074`) — 2026-12-22
- **Delivered archive:** `HelioRise_v2.9.68.3_cp0074.zip` (parent `HelioRise_v2.9.68.2_cp0073.zip`, SHA-256 `1a06881c089843ec04e5b16930f9b6ed36ca638fd965fb67418b43da7a597579`)
- **Last verified build:** `HelioRise_v2.9.68.3_cp0074.zip` (`95` passed, `0` failed, `4` pending host/wheelhouse)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-74-VLM-TINY-EDGE-BBOX-COORD-PARITY, HR-74-VLM-OWNERSHIP-AND-FEEDBACK-SYNC, HR-74-STORE-SQL-ALLOWLIST-CLOSURE, HR-74-TUNNEL-PIPE-DRAIN-AND-REAP`
- **Rollback:** Revert to `HelioRise_v2.9.68.2_cp0073.zip` (`1a06881c089843ec04e5b16930f9b6ed36ca638fd965fb67418b43da7a597579`).
- **Exact next action:** Reply `continue` to audit `thermoai/ai_copilot.py`, `thermoai/mcp_server.py`, and `thermoai/routes/qgis_plugin.py`, or run `pytest -q` on WS14.

---

## Release `2.9.68.2` (`cp0073`) — 2026-12-22
- **Delivered archive:** `HelioRise_v2.9.68.2_cp0073.zip` (parent `HelioRise_v2.9.68.1_cp0072.zip`, SHA-256 `2addbc0d19b87f19da0b50a2970e201208a964828509ab4eebc10abcb03fa6ef`)
- **Last verified build:** `HelioRise_v2.9.68.2_cp0073.zip` (`92` passed, `0` failed, `4` pending host/wheelhouse)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-73-EXPORT-ORTHO-ZIP-MEASUREMENT-AND-LINKS, HR-73-BACKUP-HEARTBEAT-FENCE, HR-73-MGI-BOUNDED-RAW-WALK, HR-73-VLM-INSTALL-PERSIST-AND-CANCEL`
- **Detailed Root-Cause & Remediation Records:**
  1. **`HR-73-EXPORT-ORTHO-ZIP-MEASUREMENT-AND-LINKS` (High — Data Correctness & Filesystem Security | `thermoai/export.py`):**
     - *Root cause:* `create_orthomosaic_detection_zip()` omitted `measurement_state`, `run_id`, and `extra_measurement` fallback temperatures when building `geo_asset_in`, causing `build_inference_geojson()` to mark every non-mechanical detection `measurement_state='unavailable'` inside `{stem}_detections_wgs84.geojson` and `{stem}_detections.kml`; `ExportService.export_kml()` similarly rebuilt an uncalibrated `asset_dict` instead of reusing `geo_res.payload`; ZIP exporters did not check `is_link_or_reparse_point()` on `archive_path` or Windows NTFS reparse points; `_safe_csv_cell()` missed leading spaces before tab/newline (`'  \t=1+1'`) and leading pipe DDE strings (`'|...'`).
     - *Fix & evidence:* Enriched `geo_asset_in` with `measurement_state`, `run_id`, `source_type`, and `extra_measurement` Celsius fields; wired `ExportService.export_kml()` directly to `_kml_from_geojson(geo_res.payload, ...)`; added `is_link_or_reparse_point()` checks on `archive_path`, `archive_path.parent`, and raster inputs; hardened `_safe_csv_cell()`. Verified in `test_v2_9_68_2_export_backup_fence_and_vlm_persist_audit.py`.
  2. **`HR-73-BACKUP-HEARTBEAT-FENCE` (High — Cross-Process SQLite WAL Safety | `thermoai/backup.py`):**
     - *Root cause:* `restore_backup_file()` checked `home / 'logs' / 'training_worker_heartbeat.json'` and `'inference_worker_heartbeat.json'`, whereas `run_training_worker.py:60` writes `home / 'cache' / 'training_workers' / 'training_worker_heartbeat.json'` and `inference_worker.py:155` writes `home / 'cache' / 'inference_workers' / 'worker_heartbeat.json'`.
     - *Fix & evidence:* Checked both real `cache/*_workers/` heartbeat files and legacy `logs/` paths, fencing active jobs (`<=45s`) and live `poll_queue` workers (`<=15s`) before `PRAGMA wal_checkpoint(TRUNCATE)` and WAL unlink. Verified live with `SQLiteStore` backup/restore tests.
  3. **`HR-73-MGI-BOUNDED-RAW-WALK` & `HR-73-VLM-INSTALL-PERSIST-AND-CANCEL` (Medium — Reliability | `thermoai/missed_geojson_import.py`, `thermoai/vlm_trainer.py`):**
     - *Root cause:* `missed_geojson_import.py:1078` ran an unbounded symlink-following `rf_path.rglob('*')`; `vlm_trainer.py:1118` returned early on `install_torch.py` failure/cancel without calling `self._persist_state()`.
     - *Fix & evidence:* Replaced with 20,000-file-capped `os.walk(..., followlinks=False)` + `is_regular_nonsymlink_file()`; moved `self._persist_state()` into `finally:` and checked `self._cancel_requested` before marking LoRA setup completed.
- **Rollback:** Revert to `HelioRise_v2.9.68.1_cp0072.zip` (`2addbc0d19b87f19da0b50a2970e201208a964828509ab4eebc10abcb03fa6ef`).
- **Exact next action:** Reply `continue` to audit `thermoai/vlm_review.py`, `thermoai/vlm_service.py`, and `thermoai/store.py` (`3500..4450`), or run `pytest -q` on WS14.

---

## Release `2.9.68.1` (`cp0072`) — 2026-12-22
- **Delivered archive:** `HelioRise_v2.9.68.1_cp0072.zip` (parent `HelioRise_v2.9.68.1_cp0071.zip`, SHA-256 `0d4023800280acb912c9a94d983efc1f9f2bd87d1802951bb9cbf0cadce8c47b`)
- **Last verified build:** `HelioRise_v2.9.68.1_cp0072.zip` (`90` passed, `0` failed)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-71-MULTI-ORTHO-PAIRING-AND-SELECT, HR-71-50-ORTHO-FAST-BATCH-AND-MAKEDATA, HR-72-GEOJSON-META-COMPAT`
- **Rollback:** Revert to `HelioRise_v2.9.68.0_cp0070.zip` (`de568fe25fbb9216fd40418693ca38ff3d1012d38f5557bb81f4cdb3dbcc4ea1`).
- **Exact next action:** Test 50-orthomosaic Make Dataset & Batch Folder on WS14 with `HelioRise_v2.9.68.1_cp0072.zip`, or reply `continue` to audit `thermoai/export.py`.

---

## Release `2.9.68.1` (`cp0071`) — 2026-12-22
- **Delivered archive:** `HelioRise_v2.9.68.1_cp0071.zip` (parent `HelioRise_v2.9.68.0_cp0070.zip`, SHA-256 `de568fe25fbb9216fd40418693ca38ff3d1012d38f5557bb81f4cdb3dbcc4ea1`)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-71-MULTI-ORTHO-PAIRING-AND-SELECT, HR-71-50-ORTHO-FAST-BATCH-AND-MAKEDATA`
- **Root Causes Found, Fixed & Second-Pass Regression Checks:**
  1. **Multi-Orthomosaic Pairing & Selection (`HR-71-MULTI-ORTHO-PAIRING-AND-SELECT`):**
     - `_normalised_pair_stem()` previously stripped `_issues`/`_annotations` from GeoJSONs but did not strip `_orthomosaic`/`_ortho`/`_thermal`/`_mosaic`/`_transparent_mosaic_group1`/`_detections`, causing 50-ortho folders (`Site_01_orthomosaic.tif` + `Site_01_issues.geojson`) to fail stem matching. Added `_ortho_and_issue_stripped_stem()` and enhanced `_block_stem()` while reducing standalone generic words (`Orthomosaic.tif`, `Issues.json`) to `""` so genuinely ambiguous folders (`Orthomosaic.tif` + `Second.tif` + `Issues.json`) still fail closed.
     - Excluded sibling `*_index_thermal.tif` / `*_reflectance.tif` rasters in `discover_orthomosaic_geojson_pairs()` (matching `discover_batch_detect_pairs()`).
     - Added native `kind="files"` (`askopenfilenames`) multi-`.tif` selection across `api.py`, `run_api.py`, and `routes/workspace.py` (keeping `kind in ('file', 'dir', 'zip')` 100% unchanged for `test_browse_dialog.py`), added `POST /api/v1/dataset/discover-pairs` + `Multi-.tif` & `Scan pairs` checklist UI in Make Dataset, and wired `selected_tif_paths` into both Make Dataset and Batch Folder.
  2. **50-Orthomosaic Throughput (`HR-71-50-ORTHO-FAST-BATCH-AND-MAKEDATA`):**
     - Added C-level `(N, 4)` NumPy bbox pre-filtering before per-feature Python iteration (`50` sites × `5,000` Master GeoJSON features filtered in `< 0.1s`), cached `_fast_canonical_taxonomy()`, scaled Make Dataset `site_workers` up to `16`, avoided full-raster preloads on sparse 1–3 tile sites, defaulted server batch-queue submissions (`start_server_batch_folder_job`) to `hybrid_in_memory_loader=True` and `fast_batch_export=True` (preserving `settings.py` and `export_batch_site()` unit-test defaults), and throttled inter-site `gc.collect()` to every 16th batch job.
- **Rollback:** Revert to `HelioRise_v2.9.68.0_cp0070.zip` (`de568fe25fbb9216fd40418693ca38ff3d1012d38f5557bb81f4cdb3dbcc4ea1`).
- **Exact next action:** Test 50-orthomosaic Make Dataset & Batch Folder on WS14 with `HelioRise_v2.9.68.1_cp0071.zip`, or reply `continue` to audit `thermoai/export.py`.

---

## Release `2.9.68.0` (`cp0070`) — 2026-12-22
- **Delivered archive:** `HelioRise_v2.9.68.0_cp0070.zip` (parent `HelioRise_v2.9.68.0_cp0069.zip`, SHA-256 `b303b303f16aae00e827c5f49195da35edbfeb78fe0f604cbd9e7bdea12d87cf`)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-69-MAKEDATA-RAM-PRELOAD, HR-69-MAKEDATA-VEC-GRID, HR-69-MAKEDATA-GEOJSON-FAST, HR-69-MAKEDATA-FAST-IO-GRAY, HR-70-MAKEDATA-SILENT-EXCEPT-CLOSURE`
- **Rollback:** Revert to `HelioRise_v2.9.67.99_cp0068.zip` (`a59aa24c13325ef0c5239f748cd40442bdf98f91d576b3ee261c9580825cff59`).
- **Exact next action:** Benchmark `HelioRise_v2.9.68.0_cp0070.zip` Make Dataset on WS14 and run `pytest -q`, or reply `continue` to audit `thermoai/export.py` and `thermoai/missed_geojson_import.py`.

---

## Release `2.9.68.0` (`cp0069`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.68.0_cp0069.zip`
- **Parent archive:** `HelioRise_v2.9.67.99_cp0068.zip`
- **Parent SHA-256:** `a59aa24c13325ef0c5239f748cd40442bdf98f91d576b3ee261c9580825cff59`
- **Last verified build:** `HelioRise_v2.9.68.0_cp0069.zip`
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-69-MAKEDATA-RAM-PRELOAD, HR-69-MAKEDATA-VEC-GRID, HR-69-MAKEDATA-GEOJSON-FAST, HR-69-MAKEDATA-FAST-IO-GRAY`

### Root-Cause Diagnosis: Why Make Dataset Was Slow & How `cp0069` Fixes Memory + Parallelism
1. **Defect 1 — In-Memory Orthomosaic Preload Was Disabled on Default Runs (`HR-69-MAKEDATA-RAM-PRELOAD`):**
   - *Why it was slow:* In `thermoai/dataset_builder.py:1053`, preloading the GeoTIFF into RAM (`normalized_orthomosaic_rgb`) was gated on `if effective_contrast_method != "none" and dense_coverage and (width * height) <= 120_000_000:`. Because default Make Dataset runs have `thermal_contrast_normalization=False` (`effective_contrast_method == "none"`) and PV defects typically cover `<45%` of tiles, **in-memory preloading never ran on normal datasets**. Instead, `write_partition()` (`line 1140`) opened up to 12 separate GDAL/Rasterio file handles on the same LZW/DEFLATE-compressed GeoTIFF and assigned round-robin `range(start, N, workers)` tiles—forcing every worker handle to repeatedly seek from disk and decompress shared 512×512 TIFF blocks/strips with near-zero GDAL block-cache reuse. Furthermore, `inference.py:_available_ram_bytes_safe()` only checked `psutil` (not installed by default) and POSIX `os.sysconf` (absent on Windows), returning `None` on Windows workstations!
   - *Fix:* Wired `_available_ram_bytes_safe()` to `available_host_memory_bytes()` (`GlobalMemoryStatusEx` on Windows, cgroup + `/proc/meminfo` on Linux); added a thread-safe `_MakeDataMemoryBudget` (`45%` of available host RAM up to `8 GiB`, configurable via `SOLARPV_MAKE_DATASET_MAX_RAM_MB`); enabled single-read full-orthomosaic RAM preloading **even when `effective_contrast_method == "none"`** so worker threads slice NumPy memory in `<0.05 ms/tile`; and changed the >RAM giant-BigTIFF fallback to spatially contiguous row-major partitions per handle so GDAL block caches stay hot.
2. **Defect 2 — Serial 50,000-Window Python Preflight Loop (`HR-69-MAKEDATA-VEC-GRID`):**
   - *Why it was slow:* Lines `911–926` looped single-threaded in Python over every window in the orthomosaic grid (up to 50,000 windows), allocating a Shapely `box()` and calling `spatial_index.query()` one by one even across 90%+ empty background tiles.
   - *Fix:* Replaced with a single C-vectorized Shapely 2 `spatial_index.query(shapely.box(w_x0, w_y0, w_x1, w_y1), predicate="intersects")` pass (`< 3 ms`) and parallelized OBB polygon clipping across `ThreadPoolExecutor` when `>= 48` windows contain defects.
3. **Defect 3 — Repeated Master GeoJSON Reads/Hashes & Full-Plant Polygon Projection (`HR-69-MAKEDATA-GEOJSON-FAST`):**
   - *Why it was slow:* Each site read/hashed the GeoJSON file up to 3 times (`lines 1525, 509, 707`) and ran `shape()`, `make_valid()`, and `pyproj.Transformer.transform()` on every feature in a plant-wide Master GeoJSON—even the 95%+ of polygons lying outside the current GeoTIFF block.
   - *Fix:* `_load_geojson_with_meta()` now reads, hashes, and extracts raw coordinate bounding boxes once into memory across all batch sites, and `_build_dataset_from_geojson_impl()` inverse-projects the raster's expanded geographic envelope once to reject disjoint Master GeoJSON polygons in $O(1)$ float comparisons.
4. **Defect 4 — Artificial 12-Thread Cap, PNG Buffer Copies, Validation `lstat` Storms & Slow PIL Grayscale Mirror (`HR-69-MAKEDATA-FAST-IO-GRAY`):**
   - *Why it was slow:* `tile_workers` and `cpu_budget` were hardcoded to `min(..., 12)` (leaving 50%+ of cores idle on 24–32-thread workstations); `_save_tile_png_fast` copied `buf.tobytes()` on every tile; `_validate_staged_dataset` re-walked parent `lstat` chains $2 \times N$ times; and `create_grayscale_dataset_mirror()` serially called `Image.open()` on every PNG just to estimate disk space before re-decoding every PNG via Pillow.
   - *Fix:* Added `resolve_make_dataset_cpu_budget()` scaling up to `32` threads (affinity/cgroup-aware); switched PNG writes to zero-copy `memoryview(buf)`; pre-verified `images/` and `labels/` directory links once before per-tile checks; and upgraded `grayscale_dataset.py` with $O(1)$ 24-byte PNG `IHDR` header reads, OpenCV C++ grayscale conversion, and coordinated `max_workers` preventing nested $N \times 8$ thread oversubscription.
- **Risks & Rollback:** Low risk; preserves exact 41-class OBB coordinates, atomic `.building` staging, symlink protections, and grayscale mirror format. Rollback: revert to `HelioRise_v2.9.67.99_cp0068.zip` (`a59aa24c13325ef0c5239f748cd40442bdf98f91d576b3ee261c9580825cff59`).
- **Exact next action:** Extract `HelioRise_v2.9.68.0_cp0069.zip` on WS14 to benchmark Make Dataset on multi-GB orthomosaics and run `pytest -q`, or continue auditing `thermoai/export.py` and `thermoai/missed_geojson_import.py`.

---

## Release `2.9.67.99` (`cp0068`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.67.99_cp0068.zip`
- **Parent archive:** `HelioRise_v2.9.67.99_cp0067.zip` (`6c755bb8b8d068e3979ae4f9ce746b771bdb550518db3b50926ef04339c1f936`)
- **Last verified build:** `HelioRise_v2.9.67.99_cp0068.zip`
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-67-RAD-01, HR-67-RAD-02, HR-67-FLIR-01, HR-67-VLM-01, HR-68-VLM-TEST-SCHEMA`
- **Change & Rationale:** Post-export runtime testing of `cp0067` verified `HR-67-RAD-01`, `HR-67-RAD-02`, `HR-67-FLIR-01`, and `HR-67-VLM-01` DB mutation (`Suspected Crack 7 -> Hotspot 1`) while catching a return-dict key mismatch (`changed_count`/`results` vs `updated_count`) at line 152 of `test_v2_9_67_99_cp0067_radiometry_flir_and_vlm_guards.py`. Rather than overwriting `cp0067.zip`, `cp0068.zip` increments the checkpoint sequence cleanly.
- **Rollback:** Revert to `HelioRise_v2.9.67.99_cp0067.zip` (`6c755bb8b8d068e3979ae4f9ce746b771bdb550518db3b50926ef04339c1f936`).
- **Exact next action:** Audit `thermoai/export.py`, `thermoai/missed_geojson_import.py`, and `thermoai/vlm_review.py` line-by-line, or validate `HelioRise_v2.9.67.99_cp0068.zip` on WS14.

---

## Release `2.9.67.99` (`cp0067`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.67.99_cp0067.zip`
- **Parent archive:** `HelioRise_v2.9.67.99_cp0066.zip`
- **Parent SHA-256:** `8ea57ebb43a13fc7ff0ccccb1222319b34ce83d0bcc8b6ef91fa07fb1dbd3b4e`
- **Last verified build:** `HelioRise_v2.9.67.99_cp0067.zip` (pre-export AST/symtable/compileall/JSON/doc-sync gates passed; full clean-extract runtime test suite executed post-export per user instruction)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-67-RAD-01, HR-67-RAD-02, HR-67-FLIR-01, HR-67-VLM-01`
- **Findings & Remediations:**
  1. **`HR-67-RAD-01` (High / Multi-View Radiometry Accuracy — `thermoai/radiometry.py:861–886`):**
     - *Root Cause:* `reconcile_multiframe_glare_temperatures()` set `low_m, high_m = ordered[0], ordered[-1]`, comparing the hottest view against the *coldest* view instead of the *second-hottest* view (`ordered[-2]`). Whenever 3 frames consistently measured a real `58°C` (`ΔT = 18°C`) hotspot and 1 oblique/edge frame measured `46°C` (`ΔT = 6°C`), `(58.5 - 46.0) > 6.0` triggered false glare rejection and replaced the defect's temperature with `46.0°C`.
     - *Fix:* Compare `ordered[-1]` against `ordered[-2]`, and reconcile median `t_max_c` / mean `t_min_c` across `ordered[:-1]` whenever a true single-frame spike is rejected.
  2. **`HR-67-RAD-02` (Medium / DJI `int16` Sentinel & Reflectance NaN Bleed — `thermoai/radiometry.py:318–325, 1210–1225`):**
     - *Fix:* Mask unphysical `int16` sentinels (`<= -95°C` or `>= 650°C`) and require finite non-zero spread in `_extract_dji_celsius_via_irp_cli()`, and replace raw `cv2.resize(sub_c)` on `full_celsius_cache` windows with NaN-safe normalized bilinear resampling.
  3. **`HR-67-FLIR-01` (Medium / FLIR `.seq` Filesystem & Memory Safety — `thermoai/flir_radiometry.py:621–660, 890–935`):**
     - *Fix:* Added `256 MiB` / `512 MiB` file-size guards, clamped unphysical `flirpy` outputs (`<= -95°C` or `>= 800°C`) to `NaN`, sanitized `src.stem` in `split_flir_seq_frames()`, and rejected symlink/reparse output directories and target files via `is_link_or_reparse_point()`.
  4. **`HR-67-VLM-01` (High / VLM Approval Atomicity, Cross-Run Ownership & Tech Rules — `thermoai/vlm_service.py`, `thermoai/api.py:1468–1515`):**
     - *Fix:* Added `release_vlm_pending_action()` rollback on execution error in `/api/v1/vlm/actions/execute`; enforced detection run-ownership (`_lookup_detections_by_ids`) and `_VALID_VLM_REVIEW_STATUSES` on `review_detection` / `batch_review_detections`; enforced `MODULE_TYPE_EXCLUDED_CLASS_NAMES` and `consolidate_class_index_for_technology()` on `batch_reclassify_detections`; and switched VLM job lookups to $O(1)$ `_fast_job_meta()`.
- **Risks & Rollback:** Minimal risk; rollback to `HelioRise_v2.9.67.99_cp0066.zip` (`8ea57ebb43a13fc7ff0ccccb1222319b34ce83d0bcc8b6ef91fa07fb1dbd3b4e`).
- **Exact next action:** Audit `thermoai/export.py`, `thermoai/missed_geojson_import.py`, and `thermoai/vlm_review.py` line-by-line, or validate `HelioRise_v2.9.67.99_cp0067.zip` on WS14.

---

## Release `2.9.67.99` (`cp0066`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.67.99_cp0066.zip`
- **Parent archive:** `HelioRise_v2.9.67.98_cp0065.zip`
- **Parent SHA-256:** `08d4d8cc3e27c59d0dabba4663e3bc6e6ee7e27bb299f2d7f4dcbe24c114eb4b`
- **Last verified build:** `HelioRise_v2.9.67.99_cp0066.zip` (sandbox static + 53 live unit/regression checks passed, 0 failed; full wheelhouse `pytest` & CUDA/Windows gates pending WS14)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-99-INFER-PASS2-CLASS-FILTER, HR-99-OPT3-MULTIVIEW-HOMOGRAPHY-GUARD, HR-99-RETENTION-FAST-JSON1, HR-99-INFER-ZIP-WARN-AND-RUN-STOP-PARITY, HR-99-TENANT-ALLOWLIST-ISOLATION`
- **Findings & Remediations:**
  1. **`HR-99-INFER-PASS2-CLASS-FILTER` (Medium-High / Inference Correctness — `thermoai/inference.py`, `thermoai/inference_job_runner.py`):**
     - *Root Cause:* When a user explicitly restricted `DetectRequest.model_classes` (e.g., `[5]` for `string_failure` only), `predict_for_module` filtered Pass-1 YOLO predictions, but `InferencePipeline.run_asset()` (`lines 2241–2266`), `run_full_image()` (`lines 2514–2550`), and `_predict_raw_batch()` (`lines 2742–2752`) unconditionally injected synthetic Pass-2 `hotspot`/`cell_failure` (`1`/`21`) and `string_failure` (`5`) detections. Additionally, `_pixel_to_local_metres_matrix()` indexed `crs.axis_info[1]` without checking `len(crs.axis_info) >= 2`.
     - *Change & Evidence:* Added `InferenceConfig.allowed_output_classes`, populated it from consolidated `request.model_classes` in `InferenceJobRunner`, gated all 3 Pass-2 proposal sites on `allowed_output_classes`, guarded `len(crs.axis_info) >= 2`, and added structured debug logging to `filter_detections_by_module_dimensions()`. Verified live across `_predict_raw_batch` and `run_full_image`.
  2. **`HR-99-OPT3-MULTIVIEW-HOMOGRAPHY-GUARD` (High / Option-3 Photogrammetry — `thermoai/inference.py`):**
     - *Root Cause:* In `_verify_standalone_raw_multiview()` (`line 1649`), pairwise SIFT RANSAC checked `abs(float(np.linalg.det(H_ij))) > 1e-10`, accepting mirror-flipped negative determinants (`det < 0`), non-finite `+inf` determinants, and folded non-convex frame projections between repetitive solar rows.
     - *Change & Evidence:* Enforced `np.isfinite(H_ij).all()`, strictly positive `det_hij > 1e-10`, convex projected frame corners (`cv2.isContourConvex`), and finite `np.linalg.inv(H_ij)`. Verified live against a synthetic negative-determinant mirror homography.
  3. **`HR-99-RETENTION-FAST-JSON1` (High / Startup & Periodic Performance — `thermoai/store.py`, `thermoai/retention.py`):**
     - *Root Cause:* `cleanup_managed_artifacts()` (triggered 5s after startup and every 6h) called `store.list_project_records(project_id, "jobs")`, executing `SELECT * FROM jobs` and `json.loads()` on every historical job's multi-MB `result_json` detection array.
     - *Change & Evidence:* Added `SQLiteStore.list_jobs_for_retention()` projecting only file/ZIP/evidence references and `assets[*].asset_path` via SQLite C-level JSON1 on `result_json > 32 KiB` rows. Verified live alongside all 4 `test_managed_retention.py` tests.
  4. **`HR-99-INFER-ZIP-WARN-AND-RUN-STOP-PARITY` & `HR-99-TENANT-ALLOWLIST-ISOLATION` (`HR-AUD-09` — `thermoai/inference_job_runner.py`, `thermoai/dataset_jobs.py`, `thermoai/routes/system_integrations.py`, `thermoai/auth.py`, `.env.example`, `HOSTED_DEPLOYMENT.md`):**
     - *Change & Evidence:* Removed premature `return` on `image_zip_error` so batch superseding and GeoJSON auto-email still run, wired `email_delivery.enqueue_run_stopped()` into inference and Make Data terminal paths, retained `SOLARPV_API_TOKEN` in `_build_antigravity_mcp_json()` for non-loopback tunnel targets (matching `mcp_server._validated_api_url()`), and enforced `SOLARPV_ALLOWED_TENANT_ID` JWT tenant fencing (HTTP 403 on mismatch).
- **Risks & Rollback:** Minimal risk; default `allowed_output_classes=None` and unset `SOLARPV_ALLOWED_TENANT_ID` preserve existing behavior. Rollback: revert to `HelioRise_v2.9.67.98_cp0065.zip` (`08d4d8cc3e27c59d0dabba4663e3bc6e6ee7e27bb299f2d7f4dcbe24c114eb4b`).
- **Exact next action:** Audit `thermoai/radiometry.py`, `thermoai/flir_radiometry.py`, and `thermoai/vlm_service.py` line-by-line, or validate `HelioRise_v2.9.67.99_cp0066.zip` on WS14.

---

## Release `2.9.67.98` (`cp0065`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.67.98_cp0065.zip`
- **Parent archive:** `HelioRise_v2.9.67.97_cp0064.zip`
- **Parent SHA-256:** `7b36d7c917cdfe386a47180560d76d395a8d84ddcfbf322f98c548f93225919b`
- **Last verified build:** `HelioRise_v2.9.67.98_cp0065.zip` (sandbox static + 46 live unit/regression checks passed, 0 failed; full wheelhouse `pytest` & CUDA/Windows gates pending WS14)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-98-SUSPECTED-CRACK-THINFILM-ONLY-POLY-HOTSPOT`
- **Change & Connected-Component Analysis (`HR-98-SUSPECTED-CRACK-THINFILM-ONLY-POLY-HOTSPOT`):**
  - **User Requirement:** Make Suspected Crack (`potential_induced_degradation`, index `7`, PID) Thin-Film only as a standalone class, and map Suspected Crack on Poly (`crystalline_silicon`) to `hotspot` (index `1`) since it is a visual issue.
  - **Connected Modules Updated & Verified:**
    1. `thermoai/module_types.py`: Added `"potential_induced_degradation"` to `POLY_CONSOLIDATED_SOURCE_CLASSES` (`-> "hotspot"`), kept it out of `THIN_FILM_CONSOLIDATED_SOURCE_CLASSES` and `MODULE_TYPE_EXCLUDED_CLASS_NAMES`, computed `ALL_STAGE1_REMAPPED_SOURCE_CLASSES` as the intersection of non-primary classes across both technologies (keeping Thin-Film's `potential_induced_degradation` active in `"all"` mode), and updated `consolidate_classwise_rows_for_technology()` so combined `"all"`-technology runs do not roll Thin-Film's `potential_induced_degradation` validation instances into `hotspot`.
    2. `thermoai/dataset_builder.py`: Updated `hotspot_remap["potential_induced_degradation_excluded"]` to reflect `False` on Poly (`remapped_absent_classes` automatically includes `"potential_induced_degradation"`, training index `7` as absent on Poly folders while converting Poly crack polygons to `hotspot`) and `True` on Thin-Film.
    3. `thermoai/training_job_runner.py`: Updated sequential per-class fine-tuning stage planning to exclude `resolve_technology_class_consolidation(tech_step)[1]` per technology step so Poly steps skip `potential_induced_degradation` while Thin-Film steps train it.
    4. `thermoai/defect_reference.py`: Added Thin-Film advisory guidance and high-voltage qualified-personnel caution for `"potential_induced_degradation"` (`Suspected Crack Module` / PID).
    5. `thermoai/web/index.html`: Added `"potential_induced_degradation"` to `POLY_REMAP_NAMES` and `POLY_REMAP_SET`, and updated `ALL_STAGE1_REMAPPED_NAMES` so `filterStage1Classes()` hides `Suspected Crack Module` in Poly Stage-1 pickers while keeping it visible in Thin-Film and All/Mixed views.
    6. Updated superseded assertions in `test_v2_9_50`, `test_v2_9_54`, and `test_v2_9_67_36` (which previously tested the retired rule keeping PID unconsolidated on Poly) and added `tests/test_v2_9_67_98_suspected_crack_thinfilm_only_poly_to_hotspot.py`.
- **Risks & Rollback:** Low risk; existing 41-class indices (`0..40`) and checkpoint architectures remain 100% compatible. Rollback: revert to `HelioRise_v2.9.67.97_cp0064.zip` (`7b36d7c917cdfe386a47180560d76d395a8d84ddcfbf322f98c548f93225919b`).
- **Exact next action:** Extract `HelioRise_v2.9.67.98_cp0065.zip` on WS14 and run `Launch_Solar_PV_Thermography_Detection_App.bat` + `pytest -q`, or continue line-by-line audit of `thermoai/inference.py`.

---

## Release `2.9.67.97` (`cp0064`) — 2026-12-22 (Audit & Remediation of Uploaded `cp0063`)

- **Delivered archive:** `HelioRise_v2.9.67.97_cp0064.zip`
- **Parent archive:** `HelioRise_v2.9.67.97_cp0063.zip`
- **Parent SHA-256:** `516e9881c272424eb73a2aab4bf8cf4910b81f2dff590a7d20e3ba92dea49000`
- **Last verified build:** `HelioRise_v2.9.67.97_cp0064.zip` (sandbox static + 40 live unit/regression checks passed, 0 failed; full wheelhouse `pytest` & CUDA/Windows gates pending WS14)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-97-UNTRAINED-CLASS-ZERO-INIT, HR-97-ZERO-INIT-AUDIT-01, HR-97-ZERO-INIT-AUDIT-02, HR-97-ZERO-INIT-AUDIT-03, HR-97-ZERO-INIT-AUDIT-04, HR-97-ZERO-INIT-AUDIT-05`
- **Bugs Found in Uploaded `cp0063` & Remediations Applied:**
  1. **`HR-97-ZERO-INIT-AUDIT-01` (High / Silent Class Loss at Inference — `thermoai/folder_supervision.py`, `thermoai/training_job_runner.py`):**
     - *Root Cause in `cp0063`:* When `is_same_taxonomy_finetune=True` and `not base_set` (an untagged legacy 41-class checkpoint), `_resolve_untrained_class_head_rows()` returned `([], trained_union)` where `trained_union = sorted(dataset_positive)` (e.g., `[1]`), and `get_model()` line 1553 executed `model.yaml["heliorise_trained_classes"] = [1]` (while `training_job_runner.py:1552` wrote `"trained_classes": [1]` to `run_metadata.json`). Because `DetectRequest.filter_untrained_classes` is `True` by default, Detect & Review would silently drop 100% of detections for all other previously learned classes in that legacy model.
     - *Fix & Verification:* `_resolve_untrained_class_head_rows()` now returns `([], [])` when `is_same_taxonomy_finetune and not base_set`, `_apply_class_head_zero_init_and_wakeup()` pops any narrowed `heliorise_trained_classes` on unrestricted legacy checkpoints, and `training_job_runner.py` keeps `run_metadata.json["trained_classes"] = None` when fine-tuning an unrestricted checkpoint.
  2. **`HR-97-ZERO-INIT-AUDIT-02` (High / Fine-Tune Convergence — `thermoai/folder_supervision.py`):**
     - *Root Cause in `cp0063`:* Clamping untrained rows to `w=0.0, b=-12.0` (`sigmoid = 6.14e-6`) left `w = 0` (`∂L/∂x = 0` on step 1) and required `~20,000` AdamW steps at fine-tune `lr=5e-4` to lift `b` into detection range (verified live: after 200 pure-positive AdamW steps, `b = -11.89`, `max_prob = 0.00397`), starving newly added classes on short fine-tunes.
     - *Fix & Verification:* On same-taxonomy fine-tunes (`resume=False`), any newly positive class (`c in dataset_positive`) whose loaded `cv3`/`one2one_cv3` row is dormant (`|w|_max <= 1e-7, b <= -11.5`) wakes up with `kaiming_uniform_` weights and `-4.595` (`1%` foreground prior) bias.
  3. **`HR-97-ZERO-INIT-AUDIT-03` (Medium / Lineage, `--resume` & Orphan Groups — `thermoai/folder_supervision.py`):**
     - *Root Cause in `cp0063`:* `get_model()` ignored `tuple` YAML entries and sibling `run_metadata.json` (`resolve_trained_classes_for_checkpoint`), mutated weights even when `self.args.resume=True` (desynchronizing saved AdamW state), did not filter `group_masks` against `image_groups` (allowing deduplicated orphan groups to mark absent classes active), and ignored string class names in `classes_present`.
     - *Fix & Verification:* Added `resolve_trained_classes_for_checkpoint()` fallback, `resume=True` non-mutation guard, `image_groups` reference filtering, and `manifest_doc["classes"]` string-to-index resolution.
  4. **`HR-97-ZERO-INIT-AUDIT-04` (Medium / Test Hygiene & `0 eval/exec/compile` Policy — `thermoai/folder_supervision.py`, `tests/test_v2_9_67_97_*.py`):**
     - *Root Cause in `cp0063`:* `_is_negative_only_group_id` and `_resolve_untrained_class_head_rows` were placed at line 667 inside `if _HAS_TORCH_ULTRALYTICS:`, forcing `test_v2_9_67_97` to use `ast.parse` + `exec(compile(...))`.
     - *Fix & Verification:* Moved helpers above `if _HAS_TORCH_ULTRALYTICS:`, switched `test_v2_9_67_97` to direct imports + live 6-head PyTorch `Conv2d` verification, and added a whole-repo AST assertion enforcing `0` `eval`/`exec`/`compile` calls.
  5. **`HR-97-ZERO-INIT-AUDIT-05` (High / Failing Existing Regression Test & Record Drift — `PROJECT_STATE.json`, `PENDING_TASKS.md`, `docs/AUDIT_COVERAGE.tsv`):**
     - *Root Cause in `cp0063`:* `PROJECT_STATE.json` left `"checkpoint": 62` while setting `"archive_filename": "HelioRise_v2.9.67.97_cp0063.zip"`, causing `test_v2_9_67_94_audit_rag_tunnel_installer_and_records.py` to FAIL with `AssertionError`; `PENDING_TASKS.md` referenced non-existent `HelioRise_v2.9.67.97_cp0062.zip`; `docs/AUDIT_COVERAGE.tsv` omitted `BUILD_INFO_v2.9.67.97.json` and `test_v2_9_67_97`.
     - *Fix & Verification:* Synchronized all 6 root records + `docs/AUDIT_COVERAGE.tsv` to `v2.9.67.97` (`cp0064`); re-ran `test_v2_9_67_94` and `test_v2_9_67_45` (`PASS`).
- **Risks & Rollback:** Minimal risk; rollback to `HelioRise_v2.9.67.97_cp0063.zip` (`516e9881c272424eb73a2aab4bf8cf4910b81f2dff590a7d20e3ba92dea49000`) or `HelioRise_v2.9.67.96_cp0062.zip` (`aa4997c00480f1c3eaff7df17012f44a5ce14eceaacea65cce18e85848bc5bee`).
- **Exact next action:** Extract `HelioRise_v2.9.67.97_cp0064.zip` on WS14, verify live GPU YOLO26-OBB training + `pytest -q`, or continue line-by-line audit of `thermoai/inference.py`.

---

## Release `2.9.67.97` (`cp0063`) — 2026-12-22 (Uploaded Baseline)
- **Delivered archive:** `HelioRise_v2.9.67.97_cp0063.zip` (`516e9881c272424eb73a2aab4bf8cf4910b81f2dff590a7d20e3ba92dea49000`, parent `HelioRise_v2.9.67.96_cp0062.zip`)
- **Completed IDs:** `HR-97-UNTRAINED-CLASS-ZERO-INIT` (subsequently audited & hardened in `cp0064`)

---

## Release `2.9.67.96` (`cp0062`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.67.96_cp0062.zip`
- **Parent archive:** `HelioRise_v2.9.67.95_cp0061.zip`
- **Parent SHA-256:** `951c9f2be73c6619a5ae0b9e03e5aacedc5d57c158a41f5b386b6c4d71618768`
- **Last verified build:** `HelioRise_v2.9.67.96_cp0062.zip` (sandbox static + 37 live unit/regression checks passed; full wheelhouse `pytest` & CUDA/Windows gates pending WS14)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-96-FAST-CACHE-CLEANUP, HR-96-NONBLOCKING-DATALOADER-TEARDOWN, HR-96-SNAPSHOT-BEFORE-CLEANUP`
- **Findings & Remediations:**
  1. **`HR-96-FAST-CACHE-CLEANUP` (Critical / Post-Training Hang — `thermoai/store.py`, `thermoai/training_job_runner.py`, `thermoai/api.py`, `thermoai/routes/projects.py`):**
     - *Expected vs Root Cause:* After finishing the final epoch and committing `best.pt`, `cleanup_virtual_dataset_cache()` called `store.list_project_records(training_project["id"], "jobs")`, which executed `SELECT * FROM jobs WHERE project_id=?` and ran `json.loads()` on every historical job's multi-megabyte `result_json` detection payload just to check `status IN ('queued','running','cancelling','interrupted')`. Sibling endpoints in `api.py:1817` and `routes/projects.py:104` had the same full-table hydration pattern.
     - *Change & Evidence:* Added `SQLiteStore.list_retryable_job_dataset_refs(project_id, exclude_job_id=...)` querying only `id, status, request_json, progress_json` for `status IN ('queued','running','cancelling','interrupted')` (skipping `result_json` and all completed/failed/cancelled history), wired `cleanup_virtual_dataset_cache()` to use it, and switched `api.py` / `routes/projects.py` to `list_jobs(..., include_large_results=False)` / `summary["counts"]["jobs"]`. Verified live on an 80-job bulky SQLite fixture (`<15 ms`).
  2. **`HR-96-NONBLOCKING-DATALOADER-TEARDOWN` (Critical / Post-Training Hang — `thermoai/training_job_runner.py`, `thermoai/yolo26_obb.py`, `run_training_worker.py`):**
     - *Expected vs Root Cause:* At training exit, `gc.collect()` and synchronous `close_loader()` / `adapter.close()` triggered PyTorch `_MultiProcessingDataLoaderIter._shutdown_workers()` and `multiprocessing.Queue` feeder joins synchronously on the main worker thread (and at Python `atexit` in `run_training_worker.py`), stalling for minutes or deadlocking when persistent `InfiniteDataLoader` workers or `pin_memory` queues blocked on OS pipes.
     - *Change & Evidence:* Implemented `_teardown_dataloader_nonblocking()` and `_teardown_trainer_dataloaders_nonblocking()` running graceful `close()` + `_shutdown_workers()` inside a bounded daemon thread (`1.5s` default via `SOLARPV_DATALOADER_TEARDOWN_TIMEOUT_SECONDS`), calling `cancel_join_thread()` on `_worker_result_queue`/`_data_queue`/`_index_queues`, setting `_shutdown = True` before detaching `_iterator`/`iterator` so subsequent `gc.collect()` cannot re-enter `__del__`, force-stopping any still-alive worker subprocesses, avoiding cold `torch` imports via `sys.modules.get("torch")` in `_release_trainer_memory()`, and cleaning up lingering `multiprocessing.active_children()` before `run_training_worker.py` single-job exit. Verified live against a deadlocked loader + live sleeping child `multiprocessing.Process` (`~0.26s` total elapsed).
  3. **`HR-96-SNAPSHOT-BEFORE-CLEANUP` (High / UI Liveness & Job State — `thermoai/training_job_runner.py`, `thermoai/training_worker_services.py`):**
     - *Expected vs Root Cause:* `execute_training_job()` ran `cleanup_virtual_dataset_cache()`, `gc.collect()`, and `torch.cuda.empty_cache()` BEFORE calling `update_training_snapshot(status="completed", ...)` (and in `_handle_cancellation` / `except Exception`, ran `cleanup_virtual_dataset_cache()` even before `store.update_job`!), leaving `/api/v1/train/live-metrics` stuck in `"running"`/`"cancelling"` throughout cleanup; furthermore, `TrainingWorkerServices.update_training_snapshot()` overwrote `"Training completed."` with `"Training completed…"` and could overwrite structured `error` dicts with raw strings.
     - *Change & Evidence:* Moved terminal `update_training_snapshot()` and `_mail.enqueue_run_stopped()` immediately after `store.update_job()` and strictly before DataLoader teardown, `cleanup_virtual_dataset_cache()`, `gc.collect()`, and `cuda.empty_cache()` across all 3 terminal paths (`completed`, `cancelled`, `failed`), followed by a metadata refresh attaching `cache_cleanup`, and preserved exact terminal job messages and structured `error` dicts in `TrainingWorkerServices`.
- **Risks & Rollback:** Low risk; active/interrupted virtual-merge cache protection and fail-closed DB error handling are preserved identically. Rollback: revert to `HelioRise_v2.9.67.95_cp0061.zip` (`951c9f2be73c6619a5ae0b9e03e5aacedc5d57c158a41f5b386b6c4d71618768`).
- **Exact next action:** Run WS14 GPU training completion & `pytest -q` verification on `HelioRise_v2.9.67.96_cp0062.zip`, or continue line-by-line audit of `thermoai/inference.py` and `thermoai/missed_geojson_import.py`.

---

## Release `2.9.67.95` (`cp0061`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.67.95_cp0061.zip`
- **Parent archive:** `HelioRise_v2.9.67.94_cp0060.zip`
- **Parent SHA-256:** `7d46a0da553c8b7e2fc4dea1bf5001579ee388ea6bf7b2fe3cb153585ecb0d1c`
- **Last verified build:** `HelioRise_v2.9.67.95_cp0061.zip` (sandbox static + 30 live unit/regression checks passed; full wheelhouse `pytest` & CUDA/Windows gates pending WS14)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-95-P1-REGISTRATION-GATES, HR-95-P2-GEO-EXPORT-AND-REVIEW-GUARDS, HR-95-HOST-ADMIN-RBAC-AND-TUNNEL-BOUNDARY`
- **Findings & Remediations:**
  1. **`HR-95-P1-REGISTRATION-GATES` (High / Geospatial Photogrammetry — `thermoai/plugins/raw_frame_registration.py`):**
     - *Root Cause:* `_estimate_homography_from_pairs()` checked keypoint collinearity (`minor_std < 0.015`) only in raw-frame coordinates, allowing spread raw features that collapsed onto a single 1-D PV row edge in the orthomosaic window to pass; additionally, `OrthomosaicRegistrar.register()` checked GPS/POS pose drift ONLY on the coarse overview thumbnail, allowing repetitive-row aliased matches inside wide `local`, `wide`, or `refined` windows to bypass the GPS/POS prior.
     - *Change & Evidence:* Added `ortho_inlier_minor_std < 0.012` rejection, verified native mapped quad convexity and orthomosaic bounds overlap in `_register_against_crop()`, and enforced stage-specific GPS/POS camera pose-prior drift caps across `local`, `wide`, and `refined` crop registrations. Verified live with synthetic collinear-collapse, aliased-drift, and out-of-bounds unit tests.
  2. **`HR-95-P2-GEO-EXPORT-AND-REVIEW-GUARDS` (High / GIS Privacy, Export Correctness & UI Concurrency — `thermoai/geo.py`, `thermoai/export.py`, `thermoai/web/index.html`):**
     - *Root Cause:* `ensure_proj_datum_grids()` defaulted `SOLARPV_PROJ_NETWORK` to `"1"` (outbound HTTPS calls to `cdn.proj.org` on first transform); `export.py` computed planar `area_m2` from exterior vertices only without subtracting interior hole rings and skipped polygon topology validation in `ExportService.export_geojson()`; and `App.openOrReloadDetectionJob`, `DetectPage.reopenJob`, and `ReviewPage` async inspect/raw-projection hooks lacked monotonic generation guards on rapid site switching.
     - *Change & Evidence:* Defaulted `SOLARPV_PROJ_NETWORK` to `"0"` (opt-in via `SOLARPV_PROJ_NETWORK=1`), preserved strict projected-only `polygon_area_m2()` while adding `holes=...` subtraction plus explicit `geodesic_wgs84_polygon_area_m2()`, added WGS84 bounds and Shapely validity checks in `ExportService.export_geojson()`, and wired `openJobReqGenRef`, `detectReopenGenRef`, `AbortController`, and `reviewRunGenRef` guards in `index.html`.
  3. **`HR-95-HOST-ADMIN-RBAC-AND-TUNNEL-BOUNDARY` (Medium-High / Security & Access Control — `thermoai/auth.py`, `thermoai/api.py`, `thermoai/routes/system_integrations.py`):**
     - *Root Cause:* `required_role_for_request()` granted `"viewer"`/`"operator"` instead of `"admin"` to `/api/v1/system/local-tunnel*` and `/api/v1/system/preflight`; hosted `/api/v1/system/preflight` created directories and ran `pip check`; and `via_local_tunnel` did not block `/api/v1/system/open-folder`, `folder-path`, `folder-map`, `app-update/apply`, `startup`, `preflight`, or `mcp*`.
     - *Change & Evidence:* Required `"admin"` role on all `/api/v1/system/local-tunnel*` and `/api/v1/system/preflight` calls, passed `create_directories=is_desktop, skip_pip_check=(not is_desktop)` in `/api/v1/system/preflight`, and blocked all host-OS administration routes on `via_local_tunnel` requests with HTTP 403.
- **Risks & Rollback:** Low risk; `SOLARPV_PROJ_NETWORK=1` and `SOLARPV_ALLOW_POSE_DRIFT=1` remain available as explicit opt-ins, and `polygon_area_m2` preserves its exact projected-only contract. Rollback: revert to `HelioRise_v2.9.67.94_cp0060.zip` (`7d46a0da553c8b7e2fc4dea1bf5001579ee388ea6bf7b2fe3cb153585ecb0d1c`).
- **Exact next action:** Inspect `thermoai/inference.py`, `thermoai/missed_geojson_import.py`, and `thermoai/folder_supervision.py` line-by-line for technology remapping, nodata clipping, and supervision-mask edge cases.

---

## Release `2.9.67.94` (`cp0060`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.67.94_cp0060.zip`
- **Parent archive:** `HelioRise_v2.9.67.93_cp0059.zip`
- **Parent SHA-256:** `b8a10d1bedf29d47b16653a622d0cae61a176a598be9a1d1003def3ef96ba30f`
- **Last verified build:** `HelioRise_v2.9.67.94_cp0060.zip` (sandbox static + 22 live functional/regression checks passed; full wheelhouse `pytest` & CUDA/Windows gates pending WS14)
- **Status:** `CHECKPOINT`
- **Completed IDs:** `HR-94-TORCH-CLI-CONTRACT, HR-94-VLM-TORCH-RC, HR-94-RAG-HARDENING, HR-94-LOCAL-TUNNEL-SECURITY, HR-94-AUTH-IMG-RELOAD, HR-94-SILENT-EXCEPT-ZERO, HR-94-RELEASE-RECORDS-SYNC`
- **Findings & Remediations:**
  1. **`HR-94-TORCH-CLI-CONTRACT` (High / Integration — `install_torch.py`, `thermoai/routes/system_integrations.py`, `thermoai/web/index.html`):**
     - *Root Cause:* `/api/v1/system/install-torch` invoked `install_torch.py --channel <ch> --log <path> [--verify]`, while `install_torch.py` only defined `--log` (exiting code 2) and omitted `cu128` while API/UI omitted `cu132`.
     - *Fix & Evidence:* Added `--channel` (`auto|cpu|cu126|cu128|cu130|cu132`) and `--verify` to `install_torch.main(argv)`, added `(12, 8, "cu128")` to `CUDA_INDEXES`, kept `auto` mode fail-closed against CPU downgrades while supporting explicit `--channel cpu`, aligned API route allowlists, and added `cu130`/`cu132` options in `index.html`.
  2. **`HR-94-VLM-TORCH-RC` (High / Worker Lifecycle — `thermoai/vlm_trainer.py`):**
     - *Root Cause:* `t_proc.wait()` discarded `install_torch.py`'s exit code during VLM LoRA environment provisioning, allowing failed CUDA PyTorch setups to report `"completed"`.
     - *Fix & Evidence:* Captured `torch_rc = t_proc.wait()` and immediately transitioned job state to `"failed"` (or `"cancelled"`) before running `pip install llamafactory`.
  3. **`HR-94-RAG-HARDENING` (High / Security & Data Integrity — `thermoai/hybrid_pipeline.py`, `thermoai/routes/detection_exports.py`):**
     - *Root Cause:* `HybridRAGStore` wrote through predictable `.json.tmp` paths (following pre-planted symlinks outside `vlm_rag/`), collapsed distinct project IDs (`north/site` vs `north_site`, case variants) into one file, and silently overwrote malformed JSON files.
     - *Fix & Evidence:* Implemented `_atomic_write_bytes()` using `os.open(..., O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600)` with unpredictable UUID temp names, collision-free `--<sha256_16>` filename mapping, verified project existence in `/api/v1/vlm/rag/rules*`, and preserved malformed JSON bytes untouched with `.corrupt-*` quarantine snapshots.
  4. **`HR-94-LOCAL-TUNNEL-SECURITY` & `HR-94-AUTH-IMG-RELOAD` (High / Security, CSRF & UI — `thermoai/api.py`, `thermoai/routes/system_integrations.py`, `thermoai/web/index.html`):**
     - *Root Cause:* Remote requests via Local Desktop Cloudflare Tunnel (`via_local_tunnel`) could reach host-only admin endpoints (`/api/v1/system/local-tunnel*` leaking `access_token`, `/api/v1/system/docker-host*`, `/api/v1/workspace/browse`, `/api/v1/system/install-torch`, `/api/v1/backup/restore`), valid tunnel mutations with `Cf-Visitor` or mixed-case `Host` could fail `Origin` checks, and `ProtectedImg` neither dispatched `solarpv:auth-required` on 401 nor reloaded map tiles/crops after token entry.
     - *Fix & Evidence:* Blocked host-administration routes with HTTP 403 when `via_local_tunnel` is active, parsed `Cf-Visitor` alongside `X-Forwarded-Proto`, compared `origin_host` against case-folded `req_host_cf`, pruned exited `tunnel_procs`, hardened `_save_local_tunnel_config` with `O_CREAT | O_EXCL | O_NOFOLLOW`, and wired `solarpv:auth-changed` + 401 prompt into `ProtectedImg`.
  5. **`HR-94-SILENT-EXCEPT-ZERO` & `HR-94-RELEASE-RECORDS-SYNC` (Medium / Reliability & Traceability):**
     - *Fix & Evidence:* Replaced all 13 remaining silent `except ...: pass` blocks in `api.py`, `store.py`, `routes/system_integrations.py`, and `training.py` with structured `logging.debug` diagnostics (`0` remaining across all 131 non-test `.py` files); regenerated `docs/AUDIT_COVERAGE.tsv` over the full file inventory; backfilled `cp0058`/`cp0059` history; synchronized all 6 root records to `v2.9.67.94` (`cp0060`).
- **Risks & Rollback:** Minimal risk; clean canonical project IDs keep existing `vlm_rag/<id>_rules.json` filenames, and loopback desktop admin routes remain unchanged. Rollback: revert to `HelioRise_v2.9.67.93_cp0059.zip` (`b8a10d1bedf29d47b16653a622d0cae61a176a598be9a1d1003def3ef96ba30f`).
- **Exact next action:** Audit `thermoai/plugins/raw_frame_registration.py` (`HR-P1` repetitive-grid pose/inlier gates) and `thermoai/inference.py` -> `export.py` (`HR-P2` rotated-affine/CRS & Review `AbortController` guards), or run WS14 full wheelhouse `pytest -q` + launcher verification.

---

## Release `2.9.67.93` (`cp0059`) — 2026-12-22 (Backfilled Record)
- **Delivered archive:** `HelioRise_v2.9.67.93_cp0059.zip` (parent `HelioRise_v2.9.67.92_cp0058.zip`, SHA-256 `b49680778ab7d39a61ba31f406033cd122b84056f903b572e66104081b6bc666`)
- **Completed IDs:** `HR-93-SQLITE-LOCK-FREE-INIT, HR-93-SQLITE-READ-FIRST-RECOVERY, HR-93-SQLITE-NONBLOCKING-STARTUP`

## Release `2.9.67.92` (`cp0058`) — 2026-12-22 (Backfilled Record)
- **Delivered archive:** `HelioRise_v2.9.67.92_cp0058.zip` (parent `HelioRise_v2.9.67.91_cp0057.zip`)
- **Completed IDs:** `HR-92-LOCAL-TUNNEL, HR-92-DOCKER-TUNNEL-UPGRADE, HR-92-RUN-STOP-ALERTS`

---

## Release `2.9.67.89` (`cp0055`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.67.89_cp0055.zip`
- **Parent archive:** `HelioRise_v2.9.67.88_cp0054.zip`
- **Parent SHA-256:** `f61b6a7cb05de1ab116c4c9861b8e60ef525ba8b96fa2693af813942f4ef4424`
- **Status:** `CHECKPOINT` (sandbox verified: 131 Python files 0 silent/bare excepts, 0 undefined names, 0 untimed subprocesses, 0 broken imports, 260 unique routes; 0 missing CSS classes across entire `index.html`, 121 JSX components 0 undefined; E2E verified duplicate-skipping `prepare_virtual_dataset`, overhanging edge zero-padding in `clip_region` / `export_excluded_detection_crops` / `encode_crop_jpeg_bytes` / `_open_asset_window_reader`, VLM `(140,112)->(160,128)` contract parity, human-readable Make Data logs + Review halo contracts, and 8/8 core preflight gates)
- **Completed IDs:** `HR-89-SCAN-SKIP-DUPLICATES, HR-89-HUMAN-JOB-LOGS, HR-89-EDGE-CROP-PADDING, HR-89-REVIEW-ZOOMOUT-HALO`
- **Rollback:** Revert to `HelioRise_v2.9.67.88_cp0054.zip` (`f61b6a7cb05de1ab116c4c9861b8e60ef525ba8b96fa2693af813942f4ef4424`).
- **Exact next action:** Extract `HelioRise_v2.9.67.89_cp0055.zip` on WS14, press `Ctrl+F5`, and confirm Scan & Prepare skips duplicates cleanly, Make Data renders clean logs, edge crops pad cleanly, and zoomed-out detections show crisp halo markers.

---

## Release `2.9.67.88` (`cp0054`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.67.88_cp0054.zip`
- **Parent archive:** `HelioRise_v2.9.67.87_cp0053.zip`
- **Parent SHA-256:** `57178c22e00101e6ba86f8d581924337d73a060526f0248145720d75e548808e`
- **Status:** `CHECKPOINT` (verified: all Python files AST-valid, zero untimed `subprocess.run`, HR-49 TF32/cuDNN invariants preserved, unit-tested `HR-88-HEAD-PARITY` train `nms` propagation & legacy `one2many` checkpoint auto-alignment, consolidation BN unfreeze & ignore-mask warmup clamp, `eff_warmup=None` serialization, validator unknown-class filter audit, and root doc/manifest sync)
- **Completed IDs:** `HR-88-HEAD-PARITY, HR-88-CONSOLIDATION-BN, HR-88-CONSOLIDATION-WARMUP, HR-88-RESOLVED-CFG-NONE, HR-88-VAL-MASK-AUDIT`
- **Rollback:** Revert to `HelioRise_v2.9.67.87_cp0053.zip` (`57178c22e00101e6ba86f8d581924337d73a060526f0248145720d75e548808e`).
- **Exact next action:** Extract `HelioRise_v2.9.67.88_cp0054.zip`, verify live detections on existing `best.pt` (auto-aligned to `one2many+NMS`), and run fresh training with matched `one2one` validation and unfrozen consolidation BN stats.

---

## Release `2.9.67.87` (`cp0053`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.67.87_cp0053.zip`
- **Parent archive:** `HelioRise_v2.9.67.86_cp0052.zip`
- **Parent SHA-256:** `eb03ede24ee2483d34c184e127cb308d12cbd49f2e2051cb9a384ceee1e91f74`
- **Status:** `CHECKPOINT` (sandbox verified: 126 Python files 0 silent/bare excepts, 0 undefined names, 0 broken imports, 260 unique routes, `folder_supervision.py` HR-49 TF32/cuDNN invariant intact; 0 missing CSS classes across entire `index.html`, 121 JSX components 0 undefined; E2E verified `stage_technology_virtual_dataset()` Poly->Thin-Film staging + empty-stage guard, Fast Scan & Prepare v2 with verified zero-copy hardlink negative staging, overnight OOM/worker recovery detectors + early CUDA allocator setup + Windows awake guard, and 8/8 core preflight gates)
- **Completed IDs:** `HR-87-SEQ-POLY-THINFILM, HR-87-FAST-SCAN-PREPARE-V2, HR-87-OVERNIGHT-STABILITY`
- **Rollback:** Revert to `HelioRise_v2.9.67.86_cp0052.zip` (`eb03ede24ee2483d34c184e127cb308d12cbd49f2e2051cb9a384ceee1e91f74`).
- **Exact next action:** Extract `HelioRise_v2.9.67.87_cp0053.zip` once active training finishes, press `Ctrl+F5`, test fast Scan & Prepare, and configure **Poly first → Thin-Film → Consolidate** (e.g. `10` ep stages + `20` ep consolidation) for your next overnight run.

---

## Release `2.9.67.86` (`cp0052`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.67.86_cp0052.zip`
- **Parent archive:** `HelioRise_v2.9.67.85_cp0051.zip`
- **Parent SHA-256:** `7a429c9eebc95c39c305b3f968d765317c107019175b0e8b6af8304105d7a2e4`
- **Status:** `CHECKPOINT` (sandbox verified: 126 Python files 0 silent/bare excepts, 0 undefined names, 0 broken imports, 260 unique routes; 0 missing CSS classes across entire `index.html`, 121 JSX components 0 undefined; E2E verified `start_server_batch_folder_job` skipping already-done same-issue sites + legacy pre-cp0052 path-tag sites, queueing changed-issue and brand-new sites, returning clean completed snapshot when all sites already done, forcing all sites when toggle OFF, and 8/8 core preflight gates)
- **Completed IDs:** `HR-86-BATCH-SKIP-DONE`
- **Rollback:** Revert to `HelioRise_v2.9.67.85_cp0051.zip` (`7a429c9eebc95c39c305b3f968d765317c107019175b0e8b6af8304105d7a2e4`).
- **Exact next action:** Extract `HelioRise_v2.9.67.86_cp0052.zip` once active training finishes, press `Ctrl+F5`, and re-run Batch Folder Detect on your parent folder — already-done sites with unchanged issues will skip automatically while new/changed sites run.

---

## Release `2.9.67.85` (`cp0051`) — 2026-12-22

- **Delivered archive:** `HelioRise_v2.9.67.85_cp0051.zip`
- **Parent archive:** `HelioRise_v2.9.67.84_cp0050.zip`
- **Parent SHA-256:** `123a96f6d09fb73cb2d67b36ef7083d0782f1130f8dc5938e563ed49f0f8be29`
- **Status:** `CHECKPOINT` (sandbox verified: 126 Python files 0 silent/bare excepts, 0 undefined names, 0 broken imports, 260 unique routes; 0 missing CSS classes across entire `index.html`, 121 JSX components 0 undefined; E2E verified cross-run `record_reviewed_missed_issues_bulk` without PK collision, `validate_raster_mbtiles()` accepting PNG raster MBTiles & rejecting vector `.pbf` MBTiles, auto-inherited Master GeoJSON pairing with `.mbtiles` in Make Data & Batch Detect, and 8/8 core preflight gates)
- **Completed IDs:** `HR-85-MANUAL-ID-COLLISION, HR-85-RASTER-MBTILES`
- **Rollback:** Revert to `HelioRise_v2.9.67.84_cp0050.zip` (`123a96f6d09fb73cb2d67b36ef7083d0782f1130f8dc5938e563ed49f0f8be29`).
- **Exact next action:** Extract `HelioRise_v2.9.67.85_cp0051.zip` once active training finishes, press `Ctrl+F5`, and re-run Batch Detect / GeoJSON import (and optionally test raster `.mbtiles` sites).

---

## Release `2.9.67.84` (`cp0050`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.84_cp0050.zip`
- **Parent archive:** `HelioRise_v2.9.67.83_cp0049.zip`
- **Parent SHA-256:** `ce27a694658ea9834e2240f81e98aa6730583e994d5f28fd004bc5f56f027907`
- **Status:** `CHECKPOINT` (sandbox verified: 126 Python files 0 silent/bare excepts, 0 undefined names, 0 broken imports, 260 unique routes; 0 missing CSS classes across entire `index.html`, 121 JSX components 0 undefined; E2E verified loopback-only MCP auto-approve off/scoped/full + remote block, saved folder auto-fallback with zero raw path leaks, cp0049 MCP training flags, and 8/8 core preflight gates)
- **Completed IDs:** `HR-84-MCP-AUTO-APPROVE, HR-84-MCP-SAVED-FOLDERS, HR-84-MCP-TRAIN-SPEED-FLAGS, HR-84-MCP-UI-AUTOCONFIG`
- **Rollback:** Revert to `HelioRise_v2.9.67.83_cp0049.zip` (`ce27a694658ea9834e2240f81e98aa6730583e994d5f28fd004bc5f56f027907`).
- **Exact next action:** Extract `HelioRise_v2.9.67.84_cp0050.zip` once active training finishes, open **AI Advisor → MCP**, pick **Auto-approve train & detect (scoped)**, click **Auto-configure local hosts**, and reconnect Antigravity.

---

## Release `2.9.67.83` (`cp0049`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.83_cp0049.zip`
- **Parent archive:** `HelioRise_v2.9.67.82_cp0048.zip`
- **Parent SHA-256:** `2a80f7381c98f1036a48414f9c4a07b90f650cdfc357cdc6544b70cf68206cc6`
- **Status:** `CHECKPOINT` (sandbox verified: 126 Python files 0 silent/bare excepts, 0 undefined names, 0 broken imports, 260 unique routes, `folder_supervision.py` HR-49 TF32/cuDNN invariant intact; 0 missing CSS classes across entire `index.html`, 121 JSX components 0 undefined; E2E verified exact `<1e-12` numerical LR & momentum parity between `PerBatchOneCycleController` and PyTorch `2.2.2` `torch.optim.lr_scheduler.OneCycleLR`, epoch-shim non-overwrite, over-step clamp, resume fast-forward, and 8/8 core preflight gates)
- **Completed IDs:** `HR-83-ONECYCLE-LR, HR-83-ZERO-RISK-GPU-OPTIM`
- **Rollback:** Revert to `HelioRise_v2.9.67.82_cp0048.zip` (`2a80f7381c98f1036a48414f9c4a07b90f650cdfc357cdc6544b70cf68206cc6`).
- **Exact next action:** After the active training run finishes, extract `HelioRise_v2.9.67.83_cp0049.zip` on WS14, press `Ctrl+F5`, and use **OneCycleLR (per-batch super-convergence)** on fresh 60–80 epoch runs (keeping it OFF for gentle sequential fine-tunes).

---

## Release `2.9.67.82` (`cp0048`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.82_cp0048.zip`
- **Parent archive:** `HelioRise_v2.9.67.81_cp0047.zip`
- **Parent SHA-256:** `fabe410e25f130995340b4a222af5dec604e07fffd84bbc0168c409d09c73688`
- **Status:** `CHECKPOINT` (sandbox verified: 126 Python files 0 silent/bare excepts, 0 undefined names, 0 broken imports, 260 unique routes, `folder_supervision.py` HR-49 TF32/cuDNN invariant intact; 0 missing CSS classes across entire `index.html`, 121 JSX components 0 undefined; E2E verified hosted-safe idle VRAM unload in `serve()` & `poll_persisted_jobs()`, `should_validate_epoch()` schedule, `ValPeriod`/`cuda_fast_kernels` schema & defaults, and 8/8 core preflight gates)
- **Completed IDs:** `HR-82-DETECTOR-VRAM-RELEASE, HR-82-OPTIONAL-VAL-PERIOD, HR-82-OPTIN-CUDA-FAST-KERNELS`
- **Rollback:** Revert to `HelioRise_v2.9.67.81_cp0047.zip` (`fabe410e25f130995340b4a222af5dec604e07fffd84bbc0168c409d09c73688`).
- **Exact next action:** Let the current WS14 training run complete, then extract `HelioRise_v2.9.67.82_cp0048.zip`, press `Ctrl+F5`, and verify automatic pre-training detector VRAM release plus the optional `Validate every N epochs` and `Fast CUDA kernels` controls in **Train → Setup & Run**.

---

## Release `2.9.67.81` (`cp0047`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.81_cp0047.zip`
- **Parent archive:** `HelioRise_v2.9.67.80_cp0046.zip`
- **Parent SHA-256:** `1c30131c18b088c143fab53c9e72a3739905738f302ebc8837b9b6c7b46a0a56`
- **Status:** `CHECKPOINT` (sandbox verified: 126 Python files 0 silent/bare excepts, 0 undefined names, 0 broken imports, 260 unique routes; 0 missing CSS classes across entire `index.html`, 121 JSX components 0 undefined; fast PNG/JPEG O(1) scan + truncation rejection + 300-file speed benchmark; untrained-class resolution E2E; 8/8 core preflight gates passed)
- **Completed IDs:** `HR-81-REVIEW-ASPECT-SYNC, HR-81-ZERO-MISSING-CSS, HR-81-FAST-SCAN-PREPARE, HR-81-UNTRAINED-CLASS-GUARD`
- **Rollback:** Revert to `HelioRise_v2.9.67.80_cp0046.zip` (`1c30131c18b088c143fab53c9e72a3739905738f302ebc8837b9b6c7b46a0a56`).
- **Exact next action:** Let any active `cp0046` training run finish first, then extract `HelioRise_v2.9.67.81_cp0047.zip` on WS14, press `Ctrl+F5`, and verify fast Scan & Prepare, crisp unstretched PV tables in Review, styled Classwise modals, and clean detections with zero untrained-class noise.

---

## Release `2.9.67.80` (`cp0046`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.80_cp0046.zip`
- **Parent archive:** `HelioRise_v2.9.67.79_cp0045.zip`
- **Parent SHA-256:** `1cfca3179aa5b572807da33972664f29091fc6a23fee46460b5199f0c4a87de3`
- **Status:** `CHECKPOINT` (sandbox verified: 126 Python files 0 silent/bare excepts, 0 undefined names, 0 broken relative imports, 260 unique routes, 121 JSX components 0 undefined + E2E tests for Classwise Store/Batch/History/Feedback, Training & Detection Run Compare, `app_version` recording, and 8/8 core preflight gates passed)
- **Completed IDs:** `HR-80-CLASSWISE-STORE, HR-80-CLASSWISE-BATCH-API, HR-80-CLASSWISE-HISTORY-API, HR-80-CLASSWISE-FEEDBACK-API, HR-80-CLASSWISE-UI, HR-80-RUN-COMPARE, HR-80-RUN-APP-VERSION, HR-80-ZERO-SILENT-EXCEPT`
- **Rollback:** Revert to `HelioRise_v2.9.67.79_cp0045.zip` (`1cfca3179aa5b572807da33972664f29091fc6a23fee46460b5199f0c4a87de3`).
- **Exact next action:** Extract `HelioRise_v2.9.67.80_cp0046.zip` on WS14, press `Ctrl+F5`, and test the Classwise-First views, Training & Detection Run Comparison, and `v2.9.67.80` badges on new runs.

---

## Release `2.9.67.79` (`cp0045`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.79_cp0045.zip`
- **Parent archive:** `HelioRise_v2.9.67.78_cp0044.zip`
- **Parent SHA-256:** `23d6510a6581790b5bd1e8daa9d10f508c58170627082717d6074fc12df0488f`
- **Status:** `CHECKPOINT` (sandbox verified: NCC warn-default + strict opt-in + hull preference/fallback + OOM single Pass-2 split + RawBatchSize=16 FP32 cap + Option 3 SAHI bounds clamp + 126-file AST/symtable/undefined-name scan + 8/8 core preflight gates passed)
- **Completed IDs:** `HR-79-OPT2-NCC-WARN, HR-79-OPT2-HULL-FALLBACK, HR-79-OPT3-SAHI-CLAMP, HR-79-RAW-OOM-CORE, HR-79-OPT23-RAW-BATCH-16`
- **Rollback:** Revert to `HelioRise_v2.9.67.78_cp0044.zip` (`23d6510a6581790b5bd1e8daa9d10f508c58170627082717d6074fc12df0488f`).
- **Exact next action:** Extract `HelioRise_v2.9.67.79_cp0045.zip` on WS14, press `Ctrl+F5`, and validate Option 2 (`orthomosaic_with_raw_fallback`) and Option 3 (`standalone_thermal_batch`) runs alongside Option 1.

---

## Release `2.9.67.78` (`cp0044`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.78_cp0044.zip`
- **Parent archive:** `HelioRise_v2.9.67.77_cp0043.zip`
- **Parent SHA-256:** `ed3f319de0b3873cc871971cc2ba78afd518526cfd05333c451274655e98f609`
- **Status:** `CHECKPOINT` (sandbox verified: FP32 CUDA predict parity + opt-in FP16 test + border-stitching/coalescing `[0..W, 0..H]` clamp tests + non-fatal export branch check + 126-file AST/symtable/undefined-name scan + 8/8 core preflight gates passed)
- **Completed IDs:** `HR-78-FP32-INFER-PARITY, HR-78-STITCH-BOUNDS-CLAMP, HR-78-NONFATAL-ZIP-EXPORT`
- **Rollback:** Revert to `HelioRise_v2.9.67.77_cp0043.zip` (`ed3f319de0b3873cc871971cc2ba78afd518526cfd05333c451274655e98f609`).
- **Exact next action:** Extract `HelioRise_v2.9.67.78_cp0044.zip` on WS14, press `Ctrl+F5`, and re-run the same orthomosaic at `conf = 0.25` to verify clean FP32 predictions without garbage classes or border `ExportError`.

---

## Release `2.9.67.77` (`cp0043`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.77_cp0043.zip`
- **Parent archive:** `HelioRise_v2.9.67.76_cp0042.zip`
- **Parent SHA-256:** `d4fd0df074108012ca6372e4cf053daeffb37ee33a939db3f455b8bb63761b16`
- **Status:** `CHECKPOINT` (sandbox verified: 0 undefined Python names across 126 files + 0 broken relative imports + 0 undefined JSX components across 121 components + RBAC hardening + CLAHE enhancement runtime check + feedback sites summary + 8/8 core preflight gates passed)
- **Completed IDs:** `HR-77-01-SHUTIL-IMPORT-FIX, HR-77-02-THERMAL-CONTRAST-IMPORT-FIX, HR-77-03-VACUUM-CACHE-FLUSH-FIX, HR-77-04-TRAINING-SNAPSHOT-SYNC-FIX, HR-77-05-BATCH-EMPTY-GEOJSON-FIX, HR-77-06-RBAC-ADMIN-HARDENING, HR-77-07-PROJ-DATUM-GRID-ACCURACY, HR-77-08-FEEDBACK-PER-SITE-UI`
- **Rollback:** Revert to `HelioRise_v2.9.67.76_cp0042.zip` (`d4fd0df074108012ca6372e4cf053daeffb37ee33a939db3f455b8bb63761b16`).
- **Exact next action:** Extract `HelioRise_v2.9.67.77_cp0043.zip` on WS14, press `Ctrl+F5`, and confirm **Train → Reviewed Feedback (1×/2×)** shows the new **Harvested Orthomosaic Sites** bar, **Settings → Email & Backup** Vacuum flushes cleanly, and Master GeoJSON batch runs complete without 0-feature or `shutil` errors.

---

## Release `2.9.67.76` (`cp0042`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.76_cp0042.zip`
- **Parent archive:** `HelioRise_v2.9.67.75_cp0041.zip`
- **Parent SHA-256:** `4024abeb8d6df5784c9d3fac849a3c0c2ea755446d8ad963d9303abc13844631`
- **Status:** `CHECKPOINT` (sandbox verified: real SQLite & VLM DB freelist/WAL `VACUUM` reclamation + `GET /storage` & `POST /vacuum` route execution + active-job `409` guard + admin RBAC + 124-file AST/symtable + 8 core preflight gates passed)
- **Completed IDs:** `HR-76-STORAGE-SQLITE-VACUUM-UI`
- **Rollback:** Revert to `HelioRise_v2.9.67.75_cp0041.zip` (`4024abeb8d6df5784c9d3fac849a3c0c2ea755446d8ad963d9303abc13844631`).
- **Exact next action:** Extract `HelioRise_v2.9.67.76_cp0042.zip` on WS14, press `Ctrl+F5`, open **Settings → Email & Backup**, and click **Storage & SQLite Vacuum Cleanup** whenever no training/detection job is running.

---

## Release `2.9.67.75` (`cp0041`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.75_cp0041.zip`
- **Parent archive:** `HelioRise_v2.9.67.74_cp0040.zip`
- **Parent SHA-256:** `37fde3a35d89519ca03b65b97b2b08f0342543a475802c46a18f3ac7ce2e621b`
- **Status:** `CHECKPOINT` (sandbox verified: UI aspect-ratio alignment & SVG `preserveAspectRatio='none'` markers + 124-file AST/symtable + 8 core preflight gates passed)
- **Completed IDs:** `HR-75-REVIEW-VECTOR-ASPECT-ALIGN`
- **Rollback:** Revert to `HelioRise_v2.9.67.74_cp0040.zip` (`37fde3a35d89519ca03b65b97b2b08f0342543a475802c46a18f3ac7ce2e621b`).
- **Exact next action:** Extract `HelioRise_v2.9.67.75_cp0041.zip` on WS14, press `Ctrl+F5`, open the same wide orthomosaic in **Review**, and confirm the cyan dashed boxes align cleanly to the top and bottom edges of every solar table at both 100% and zoomed-in native XYZ tiles.

---

## Release `2.9.67.74` (`cp0040`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.74_cp0040.zip`
- **Parent archive:** `HelioRise_v2.9.67.73_cp0039.zip`
- **Parent SHA-256:** `da11bdfc6b55663b21b50195e1c5f887e8574532b695cf79426f9db1af13a735`
- **Status:** `CHECKPOINT` (sandbox verified: Master GeoJSON STRtree clip return fix + 124-file AST/symtable + 8 core preflight gates passed; `has_geo_deps=False`)
- **Completed IDs:** `HR-74-MASTER-GEOJSON-CLIP-RETURN-FIX`
- **Rollback:** Revert to `HelioRise_v2.9.67.73_cp0039.zip` (`da11bdfc6b55663b21b50195e1c5f887e8574532b695cf79426f9db1af13a735`).
- **Exact next action:** Extract `HelioRise_v2.9.67.74_cp0040.zip` on WS14, press `Ctrl+F5`, and re-run Batch Folder detection with the Master GeoJSON option enabled to confirm every site completes `[geojson_compare]` cleanly.

---

## Release `2.9.67.73` (`cp0039`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.73_cp0039.zip`
- **Parent archive:** `HelioRise_v2.9.67.72_cp0038.zip`
- **Parent SHA-256:** `44b98f63cc0f9b66b3d5e0029a69b0bc36c0a6445d866b729319011470c6500d`
- **Status:** `CHECKPOINT` (sandbox verified: fresh DB + legacy DB `run_datasets` CHECK rebuild + FK check + `SCHEMA_VERSION == 13` + 124-file AST/symtable + 8 core preflight gates passed)
- **Completed IDs:** `HR-73-TP-LINEAGE-ROLE-FIX`
- **Rollback:** Revert to `HelioRise_v2.9.67.72_cp0038.zip` (`44b98f63cc0f9b66b3d5e0029a69b0bc36c0a6445d866b729319011470c6500d`).
- **Exact next action:** Extract `HelioRise_v2.9.67.73_cp0039.zip` on WS14, press `Ctrl+F5`; your already-trained weights from `Run_A-3-5-2_20261221_112302_438329` are already saved on disk under `<APP_HOME>\models\Run_A-3-5-2_20261221_112302_438329_best.pt`, and future training runs with Confirmed Positives (`1.0×`) will commit cleanly as `completed`.

---

## Release `2.9.67.72` (`cp0038`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.72_cp0038.zip`
- **Parent archive:** `HelioRise_v2.9.67.71_cp0037.zip`
- **Parent SHA-256:** `7b7fe2e612e68b2d804e99a69d9624cbb87e54b1736f0854a82502807014ce9f`
- **Status:** `CHECKPOINT` (sandbox verified: PyTorch FP32 & `.half()` Attention forward tests + 124-file AST/symtable + 8 core preflight gates passed)
- **Completed IDs:** `HR-72-ATTN-HALF-DTYPE-FIX`
- **Rollback:** Revert to `HelioRise_v2.9.67.71_cp0037.zip` (`7b7fe2e612e68b2d804e99a69d9624cbb87e54b1736f0854a82502807014ce9f`).
- **Exact next action:** Extract `HelioRise_v2.9.67.72_cp0038.zip` on WS14, press `Ctrl+F5`, and re-run sequential training with `AMP=True` to confirm Stage 1 validation & Stage 2+ handoff complete cleanly.

---

## Release `2.9.67.71` (`cp0037`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.71_cp0037.zip`
- **Parent archive:** `HelioRise_v2.9.67.70_cp0036.zip`
- **Parent SHA-256:** `c1f8fd463747ae546e3bbc6e0efcde4c210796d66c9a088426c6858c5ec189ac`
- **Parity baseline audited:** `SolarPV_v2_9_59.zip` (unmodified)
- **Status:** `CHECKPOINT` (sandbox verified: 124-file AST/symtable, E2E class-only 2.0x negative export + `validate_manifest_payload`, 8/8 core preflight gates)
- **Completed IDs:** `HR-71-CLASS-ONLY-2X-NEG, HR-71-UI-PARITY-V59, HR-71-TRAIN-AMP-NO-SYNC, HR-71-MAKEDATA-NO-FULL-READ`
- **Rollback:** Revert to `HelioRise_v2.9.67.70_cp0036.zip` (`c1f8fd463747ae546e3bbc6e0efcde4c210796d66c9a088426c6858c5ec189ac`).
- **Exact next action:** Extract `HelioRise_v2.9.67.71_cp0037.zip` on WS14, press `Ctrl+F5`, test **`2× Neg`** in Review, verify **Refresh/Download Images ZIP** in Review → Exports, **Show all 41** in Focus classes, and benchmark Make Data & AMP Training speed.

---

## Release `2.9.67.70` (`cp0036`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.70_cp0036.zip`
- **Parent archive:** `HelioRise_v2.9.67.69_cp0035.zip`
- **Parent SHA-256:** `a7cf160f10b0994b0599c17d446df42155b4660a7db834a67440e4b4de79a5b8`
- **Status:** `CHECKPOINT` (sandbox verified; 10,000-detection `bulk_review_detections` in `1.480s`)
- **Completed IDs:** `HR-70-METRICS-DATA-CLASSES-ONLY, HR-70-SAVE-ALL-FAST-FULL-SEND, HR-70-BULK-REVIEW-SQL, HR-70-REVIEW-SITE-RESET, HR-70-BULK-SET, HR-70-FAST-POLL`
- **Rollback:** Revert to `HelioRise_v2.9.67.69_cp0035.zip` (`a7cf160f10b0994b0599c17d446df42155b4660a7db834a67440e4b4de79a5b8`).
- **Exact next action:** Extract `HelioRise_v2.9.67.70_cp0036.zip` on WS14, press `Ctrl+F5`, check Metrics shows only data classes, and verify Save All + Bulk Confirm/Reject complete immediately without freezing.

---

## Release `2.9.67.69` (`cp0035`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.69_cp0035.zip`
- **Parent archive:** `HelioRise_v2.9.67.68_cp0034.zip`
- **Parent SHA-256:** `62c36df5005bd69b3921a6321fe43b7c1cba460eeb053f812ec8416f44cdb0c3`
- **Status:** `CHECKPOINT` (sandbox verified; `node --check`=False)
- **Completed IDs:** `HR-69-FOCUS-CLASSES-GEOJSON, HR-69-REVIEW-SITE-LABEL, HR-69-CLEAR-QUEUE-PERSIST`
- **Rollback:** Revert to `HelioRise_v2.9.67.68_cp0034.zip` (`62c36df5005bd69b3921a6321fe43b7c1cba460eeb053f812ec8416f44cdb0c3`).
- **Exact next action:** Extract `HelioRise_v2.9.67.69_cp0035.zip` on WS14, press `Ctrl+F5`, click **Clear Queue** once, verify the stale 22-site batch stays gone, verify Review displays the actual site name, and click **Scan Dataset** in **Train** to confirm **Focus classes** lists only your data GeoJSON classes.

---

## Release `2.9.67.68` (`cp0034`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.68_cp0034.zip`
- **Parent archive:** `HelioRise_v2.9.67.67_cp0033.zip`
- **Parent SHA-256:** `1b9443acb8e9daba07107c47f2bd87f2afab5146f05dd1291f7ad087dbbbf87c`
- **Status:** `CHECKPOINT` (sandbox verified; 17,000-detection bulk clear verified in `0.100s`)
- **Completed IDs:** `HR-68-BULK-CLEAR-FIX`
- **Summary of changes & rationale:**
  1. **`HR-68-BULK-CLEAR-FIX`:** Both `POST /api/v1/detect/{job_id}/clear-all` (`thermoai/routes/detection_actions.py:775`) and `import_missed_issues_from_geojson(replace_existing=True)` (`thermoai/missed_geojson_import.py:610`) iterated over every cleared detection ID calling `delete_reviewed_missed_issue()` and `remove_confirmed_positive_feedback_for_detection()` one by one—causing ~250,000 SQLite opens/commits on a 17,000-detection run and freezing both Clear All and Import GeoJSON. Replaced both loops with `delete_reviewed_exports_bulk()` and `remove_confirmed_positive_feedback_bulk()` in `thermoai/annotation.py`.
- **Rollback:** Revert to `HelioRise_v2.9.67.67_cp0033.zip` (`1b9443acb8e9daba07107c47f2bd87f2afab5146f05dd1291f7ad087dbbbf87c`).
- **Exact next action:** Extract `HelioRise_v2.9.67.68_cp0034.zip` on WS14, press `Ctrl+F5`, click **Clear All** and **Import GeoJSON** on the active run to confirm instant completion.

---

## Release `2.9.67.67` (`cp0033`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.67_cp0033.zip`
- **Parent archive:** `HelioRise_v2.9.67.66_cp0032.zip`
- **Parent SHA-256:** `8f487a79da3206a790bed9aded6876e445e67ab52964a1dbe9bdd96771722ab8`
- **Status:** `CHECKPOINT` (sandbox verified; WS14 live `[geojson_compare]` benchmark pending)
- **Completed IDs:** `HR-67-SQLITE-PURGE, HR-67-DIAG-STRTREE`
- **Summary of changes & rationale:**
  1. **`HR-67-SQLITE-PURGE` (`thermoai/annotation.py`):** Eliminated per-site full-directory JSON manifest scanning in `purge_reviewed_exports_for_asset()` by persisting indexed `asset_path_norm` and `issues_sha256` columns in `review_export_index` (with idempotent `ALTER TABLE` + one-time legacy backfill). Verified **0 `export_manifest.json` reads** during purge while preserving issue-hash isolation. Also indexed `tp-geo-*` lookup in `remove_confirmed_positive_feedback_for_detection()`.
  2. **`HR-67-DIAG-STRTREE` (`thermoai/missed_diagnostics.py`, `thermoai/missed_geojson_import.py`):** Added `STRtree` spatial indexing for `model_det_entries` in `diagnose_missed_issue()` (prebuilt once in `_shared_diag_ctx` and lazily built if omitted), reducing per-missed-issue overlap checks from $O(N)$ to $O(\log N)$ (100 missed issues × 2,000 model detections verified in `0.301s` with 100/100 exact overlap hits).
- **Rollback:** Revert to `HelioRise_v2.9.67.66_cp0032.zip` (`8f487a79da3206a790bed9aded6876e445e67ab52964a1dbe9bdd96771722ab8`).
- **Exact next action:** Extract `HelioRise_v2.9.67.67_cp0033.zip` on WS14, press `Ctrl+F5`, and re-run `11.tif` to confirm faster `[geojson_compare]` alongside the `cp0032` throughput profile.

---

## Release `2.9.67.66` (`cp0032`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.66_cp0032.zip`
- **Parent archive:** `HelioRise_v2.9.67.65_cp0031.zip`
- **Parent SHA-256:** `06936b9404a90e3a3c600bac41cc1ee1a96c2bc9ba39d2a92c1c2db72c54571a`
- **Baseline audited:** `HelioRise_v2.9.67.48_cp0014.zip` (unmodified)
- **Detailed audit report:** `docs/BATCH_PERF_AUDIT_cp0014_vs_cp0031.md`
- **Status:** `CHECKPOINT` (syntax, imports, targeted quicktests, backup compatibility & 8 preflight gates passed; WS14 RTX 4090 + rasterio live benchmark pending)
- **Completed IDs:** `HR-66-AUDIT-CP14-VS-CP31, HR-66-ADAPTIVE-PEAK-RAM-OFF-DEFAULT, HR-66-TILE-BATCH-24-RTX4090, HR-66-PERSISTENT-POST-POOL, HR-66-RADIOMETRY-STRTREE, HR-66-STRTREE-GRID-FALLBACK, HR-66-PASS2-SPECKLE-CAP, HR-66-STAGE-PROGRESS-10S-HEARTBEAT, HR-66-INDEXED-BULK-CLEANUP-V13COMPAT, HR-66-NO-UNCONDITIONAL-GC`
- **Rollback:** Revert to `HelioRise_v2.9.67.65_cp0031.zip` (`06936b9404a90e3a3c600bac41cc1ee1a96c2bc9ba39d2a92c1c2db72c54571a`).
- **Exact next action:** Extract `HelioRise_v2.9.67.66_cp0032.zip` on WS14, press `Ctrl+F5`, and benchmark full-site `11.tif` with `HybridInMemoryLoader=False`, `TileBatchSize=24`, persistent worker pool, `10s` stage telemetry heartbeat, and `STRtree` radiometry/merging.

---

## Release `2.9.67.65` (`cp0031`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.65_cp0031.zip`
- **Parent archive:** `HelioRise_v2.9.67.64_cp0030.zip`
- **Parent SHA-256:** `116de939498ce01bc6638cac883f984f7c48acb34d58284d330cbd60fef8e1f8`
- **Status:** `CHECKPOINT` (sandbox verified; Windows WS14 live CUDA verification pending)
- **Completed IDs:** `HR-65-POST-TILE-HANG-FIX, HR-65-FAST-CANCEL, HR-65-VAL-SPEEDUP-AND-CLEANUP, HR-65-ISSUE-DUP-VALIDITY`
- **Summary of changes & rationale:**
  1. **`HR-65-POST-TILE-HANG-FIX` (Fixes `image_d423da.png` 30–50 min post-tile hang at `Processed 231 of 231`):**
     - Root cause #1: `InferenceJobRunner._job_update()` throttled updates within `1.0s` without checking `"phase"` changes, silently dropping the `merging` log update milliseconds after tile `231/231`.
     - Root cause #2: `coalesce_collinear_linear_anomalies()` ran an unindexed $O(N^2)$ pairwise `pa.distance(pb)` loop across all linear fragments—at `conf=0.10`, thousands of fragments froze 1 CPU core for 30–50 minutes. Replaced with per-class `Shapely STRtree` spatial indexing (`<1.5s` on 1,500+ fragments).
     - Root cause #3: Normal single-orthomosaic Option 1 still ran synchronous 500-JPEG `create_orthomosaic_detection_zip()` without `eff_fast_batch` parity or `phase="export"` updates. Mirrored lightweight batch export (instant GeoJSON/KML/CSV + automatic full upgrade on download) onto single-ortho runs and capped worker-pool `GDAL_NUM_THREADS="2"`.
  2. **`HR-65-FAST-CANCEL` (Instant Stop/Cancel):** Propagated `cancel_check` through `coalesce_collinear_linear_anomalies`, `deduplicate_tile_detections`, `stitch_tile_spanning_detections`, `geospatial_nms`, and `create_orthomosaic_detection_zip`, drained `batch_queue` before `producer.join(timeout=15.0)`, and added an inline **Stop** button beside `Running inference…` in **Detect → Run Setup**.
  3. **`HR-65-VAL-SPEEDUP-AND-CLEANUP` (Training Validation Speedup & Strictly Post-Use Cleanup):** Vectorized `FolderMaskOBBValidator.update_metrics()` (1 device transfer per batch + fast-path skip) and raised Windows val worker cap to `min(2, orig)`. Moved `cleanup_virtual_dataset_cache()` strictly AFTER `create_training_run_bundle_zip()`, `persist_training_dataset_lineage()`, and `store.update_job(..., status="completed")`, and ensured RAM/GC/CUDA cleanup in both inference and training runs strictly after every consumer finishes.
  4. **`HR-65-ISSUE-DUP-VALIDITY` (Issue-Keyed Duplication Validity):** Added `compute_geojson_issues_sha256()` and scoped `purge_reviewed_exports_for_asset()`, `remove_confirmed_positive_feedback_for_detection()`, `_purge_auto_hard_negatives_for_asset()`, `export_batch_site()`, and `supersede_prior_batch_runs_for_asset()` by `issues_sha256` so identical ortho/site names with different issues are preserved rather than overwritten.
- **Rollback:** Revert to `HelioRise_v2.9.67.64_cp0030.zip` (`116de939498ce01bc6638cac883f984f7c48acb34d58284d330cbd60fef8e1f8`).
- **Exact next action:** Extract `HelioRise_v2.9.67.65_cp0031.zip` on WS14, press `Ctrl+F5`, re-run the `conf=0.10` 231-tile orthomosaic to verify `merging -> deduplicating -> export -> completed` finishes rapidly without hanging and responds immediately to **Stop**.

---

## Release `2.9.67.64` (`cp0030`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.64_cp0030.zip`
- **Parent archive:** `HelioRise_v2.9.67.63_cp0029.zip`
- **Parent SHA-256:** `9e6f37febc9e8245234aceb1b5ebef0f73abe0351a4550a2e9058d1a8cae569f`
- **Status:** `CHECKPOINT` (sandbox verified; Windows WS14 live CUDA sub-minute site benchmark pending)
- **Completed IDs:** `HR-64-HYBRID-RAM-LOADER, HR-64-PARALLEL-TILE-POST, HR-64-QUANTIZE-HALF, HR-64-STRTREE-GEONMS, HR-64-FAST-BATCH-EXPORT`
- **Summary of changes & rationale:**
  1. **`HR-64-HYBRID-RAM-LOADER` (Optional Single-Read RAM Loader + 1-Site Cache — Options 1 & 2):** Added configurable `HybridInMemoryLoader` (default `True`, `2048 MB` / `25%` free-RAM ceiling) with UI toggles in **Module & SAHI**, **Batch Folder**, and **Settings -> Detection**. Normal site orthomosaics decode once sequentially into RAM and serve inference tiles, feedback tiles, diagnostic windows, and overview thumbnails with zero repeated GDAL strip decompression, falling back automatically to `_fast_gdal_env` Rasterio windowed reads on oversized mosaics or when toggled off.
  2. **`HR-64-PARALLEL-TILE-POST` & `HR-64-QUANTIZE-HALF` (Options 1, 2 & 3):** Moved per-tile and per-raw-frame OpenCV box splitting and Hybrid Pass-2 recovery off the single-threaded GPU loop onto bounded CPU worker pools, auto-scaled untouched `RawLoadWorkers` for Option 2 & 3 raw batches, and resolved Ultralytics `quantize` dynamically to eliminate `'half' is deprecated` log spam.
  3. **`HR-64-STRTREE-GEONMS` & `HR-64-FAST-BATCH-EXPORT` (Post-Tile Merging & Export):** Indexed `geospatial_nms()` with `Shapely STRtree` + cached polygons ($O(N \log N)$ vs $O(N^2)$) and added optional `FastBatchLightweightZip` so batch sites write GeoJSON/KML/CSV immediately and upgrade 500 crop/strip JPEGs on demand when downloaded.
- **Rollback:** Revert to `HelioRise_v2.9.67.63_cp0029.zip` (`9e6f37febc9e8245234aceb1b5ebef0f73abe0351a4550a2e9058d1a8cae569f`).
- **Exact next action:** Extract `HelioRise_v2.9.67.64_cp0030.zip` on WS14, press `Ctrl+F5`, and run Option 1 / Option 2 / Option 3 or Batch Folder to verify sub-minute per-site detection throughput and zero `'half' is deprecated` warnings.

---

## Release `2.9.67.63` (`cp0029`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.63_cp0029.zip`
- **Parent archive:** `HelioRise_v2.9.67.62_cp0028.zip`
- **Parent SHA-256:** `4e5338cf41239624d273342de169e18d6cde5939659421abbe5e71154406eda9`
- **Status:** `CHECKPOINT` (sandbox verified; Windows WS14 live 100-site CUDA throughput verification pending)
- **Completed IDs:** `HR-63-BATCH-PERF-READER, HR-63-BATCH-PERF-BULK-SQLITE, HR-63-BATCH-PERF-MASTER-STRTREE, HR-63-BATCH-PERF-TILE-CONTRAST, HR-63-RUNS-SCROLL-LIVE-TOP`
- **Summary of changes & rationale:**
  1. **Per-Site Batch Throughput Acceleration (`HR-63-BATCH-PERF-*`):** Eliminated six compounding I/O and CPU bottlenecks that made batch runs take many minutes per site across 100-site campaigns:
     - Single shared open GDAL/PIL window reader across all 250 `crops/` + 250 `issue_images/` `512x512` strips in `create_orthomosaic_detection_zip()` (`compresslevel=1`), reducing ~750 `rasterio.open()` IFD parses per site to 1.
     - Single shared open window reader, precomputed tile/detection geometry, and batched diagnostic log flushing across `diagnose_missed_issue()`.
     - Bulk SQLite transactions (`record_reviewed_missed_issues_bulk` and `retire_detections_bulk`), collapsing 500–1,200 separate SQLite `COMMIT`s and `result_json` rewrites per site into 2–3 commits.
     - In-memory `STRtree` spatial index cache in `_filter_geojson_to_raster_bounds()` so a plant-wide Master GeoJSON is parsed and CRS-projected once across all 100 sites rather than 100 times, plus skipping redundant synchronous `estimate_raster_gsd()` opens during 100-site HTTP enqueue when `training_gsd` is unset.
     - Parallel per-tile `Wallis`/`CLAHE` execution across the 4-worker reader pool *after* NoData skipping (instead of a blocking single-threaded 120M-pixel whole-raster pre-pass), integer fast-path in `_to_rgb_uint8()`, lossless `compress_level=1` on harvested feedback PNGs, and coalesced tile-progress SQLite updates.
  2. **Scrollable Detection Runs Table with Live & Queued Pinned Top (`HR-63-RUNS-SCROLL-LIVE-TOP`):** Wrapped the **Completed Detection Runs** table (`subTab === "history"`) in a `max-h-72 overflow-y-auto` scrollable container with a `sticky top-0 z-10` header, sorted `running` (live) and `queued` (FIFO) runs above finished historical runs with `2.5s` live polling and inline **Stop / Cancel** actions, ensuring **GPU Queue & Worker Logs** stays visible right below the table even when 100 site runs accumulate.
- **Rollback:** Revert to `HelioRise_v2.9.67.62_cp0028.zip` (`4e5338cf41239624d273342de169e18d6cde5939659421abbe5e71154406eda9`).
- **Exact next action:** Extract `HelioRise_v2.9.67.63_cp0029.zip` on WS14, press `Ctrl+F5`, and run your multi-site batch folder to verify per-site speed and the pinned live/queued scrollable **Runs & Queue** view.

---

## Release `2.9.67.62` (`cp0028`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.62_cp0028.zip`
- **Parent archive:** `HelioRise_v2.9.67.61_cp0027.zip`
- **Parent SHA-256:** `1aa231bbfcccd65e3506390419db3e5e8e891620227dba200ec0c6b02a313e22`
- **Status:** `CHECKPOINT` (sandbox verified; Windows WS14 live browser & CUDA verification pending)
- **Completed IDs:** `HR-62-BATCH-QUEUE-CLEAR, HR-62-QUEUE-PERSIST-REFRESH, HR-62-QGIS-CANVAS-ZOOM, HR-62-MODAL-CSS-PARITY`
- **Summary of changes & rationale:**
  1. **`HR-62-BATCH-QUEUE-CLEAR` (Batch Process Queue Clearing):** Added `SQLiteStore.clear_queued_inference_jobs()` and `POST /api/v1/detect/batch-folder-job/clear-queue` so operators can cancel pending queued batch/inference jobs (and optionally stop active batch runs) and clear the batch queue window in one action, plus remove/cancel individual queued sites.
  2. **`HR-62-QUEUE-PERSIST-REFRESH` (Hard-Refresh Queue Window Persistence):** Persisted queue state (`det.batchSites`, `det.batchStatus`, `det.batchSkipped`, `det.queueWindowOpen`, `det.gpuQueueEntries`, `det.gpuQueueSummary`) via `localStorage` + string-safe `UIStateStore` updates (`"batchQueueCleared": "true"/"false"`), protected freshly scanned pre-run queues from being overwritten by older finished manifests on `Ctrl+F5`, and prevented cleared manifests from resurrecting after refresh.
  3. **`HR-62-QGIS-CANVAS-ZOOM` & `HR-62-MODAL-CSS-PARITY` (QGIS-Style Canvas Zooming & CSS Completeness):** Replaced center-only passive wheel zooming with exact cursor-anchored `computeQgisWheelZoom()` bound via non-passive `wheel` listeners across `ReviewPage`, `CanvasAnnotatorView`, `NativeTileModal`, `LabelInspectorView`, and `RawImageModal`. Added `Shift + Left-Drag` / **Zoom Box (`B`)** marquee zooming (`computeQgisBoxZoom`), Spacebar-hold pan, double-click cursor zoom, `+`/`-`/`0` extent keys, feature-framing **Zoom to Selection (`Z`)** / **Focus on Map**, and compiled `.h-[65vh]`, `.max-h-full`, and `.overscroll-none` CSS utility rules.
- **Rollback:** Revert to `HelioRise_v2.9.67.61_cp0027.zip` (`1aa231bbfcccd65e3506390419db3e5e8e891620227dba200ec0c6b02a313e22`).
- **Exact next action:** Extract `HelioRise_v2.9.67.62_cp0028.zip` on WS14, hard-refresh browser (`Ctrl+F5`), and verify batch queue persistence/clearing plus QGIS cursor-anchored wheel & marquee zooming on an orthomosaic.

---

## Release `2.9.67.61` (`cp0027`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.61_cp0027.zip`
- **Parent archive:** `HelioRise_v2.9.67.60_cp0026.zip`
- **Parent SHA-256:** `bd762699fcc527e2b8033b2f2d9c984a8a68c0a9fa00cfe36a376a2783ab34db`
- **Status:** `CHECKPOINT` (sandbox verified; Windows WS14 live CUDA/rasterio runtime check pending)
- **Completed IDs:** `HR-61-LIVE-DETECT-BATCH-LOG, HR-61-OPT2-REG-IMPORT, HR-61-P1-NODATA-SIFT, HR-61-P1-STRUCTURAL-ANCHOR, HR-61-P1-YAW-FIRST, HR-61-P1-MULTIVIEW-HULL`
- **Summary of changes & rationale:**
  1. **`HR-61-LIVE-DETECT-BATCH-LOG` (Live Detection & Batch Process Log Window):** Operators previously had no live log window on **Run Setup** or **Batch Folder** (only a 1-line status bar and an admin-gated worker-log button hidden under **Runs & Queue**). Added `thermoai/live_process_log.py`, operator-accessible `GET /api/v1/detect/live-log` + `/api/v1/detect/live-log/download` routes (registered above `/api/v1/detect/{job_id}`), and full-width terminal log panels on both **Run Setup** and **Batch Folder** with 1.5s active polling, auto-scroll, pause/resume, source filters (`Combined`, `Events`, `Worker Console`, `Missed Diagnostics`), clear, collapse, and `.log` download.
  2. **`HR-61-OPT2-REG-IMPORT`:** Replaced broken registrar import in `missed_diagnostics.py` with `with OrthomosaicRegistrar(..., target_crs=ortho_crs) as registrar:`.
  3. **`HR-61-P1-NODATA-SIFT`, `HR-61-P1-STRUCTURAL-ANCHOR`, `HR-61-P1-YAW-FIRST`, `HR-61-P1-MULTIVIEW-HULL`:** Masked exterior nodata cutlines in SIFT, added independent Sobel-gradient structural NCC (`>= 0.18`) alongside explicit `reversibility_max_error_px` telemetry, tested yaw-aligned cardinal rotations ahead of `0°` on rotated passes, and gated multi-view projection on `support_polygon` + `absolute_anchor_verified`.
- **Rollback:** Revert to `HelioRise_v2.9.67.60_cp0026.zip` (`bd762699fcc527e2b8033b2f2d9c984a8a68c0a9fa00cfe36a376a2783ab34db`).
- **Exact next action:** Extract `HelioRise_v2.9.67.61_cp0027.zip` on WS14, hard-refresh browser (`Ctrl+F5`), verify live log streaming during a 2-site batch run and 1-epoch CUDA validation, or advance to `HR-P2`.

---

## Release `2.9.67.60` (`cp0026`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.60_cp0026.zip`
- **Parent archive:** `HelioRise_v2.9.67.59_cp0025.zip`
- **Parent SHA-256:** `e6971f5c783c3d217b6d9df06d4b037d54cc622adc6d284ec9dd43defcecb708`
- **Status:** `CHECKPOINT` (sandbox verified; Windows WS14 CUDA/rasterio runtime check pending)
- **Completed IDs:** `HR-60-E2E-VAL-TUPLE, HR-60-HTML-DETECT, HR-60-HTML-FEEDBACK, HR-60-HTML-STRIP, HR-60-TRAIN-CFG, HR-60-VRAM-BATCH, HR-60-RERUN-REPLACE, HR-60-SAME-CLS, HR-60-OPT2-WIRE, HR-60-EXPORT-WIN, HR-60-VLM`
- **Summary of changes & rationale:**
  1. **`HR-60-E2E-VAL-TUPLE` (Critical training validation crash):** `FolderMaskedE2ELoss.__call__` indexed `preds["one2many"]` directly, crashing with `TypeError: tuple indices must be integers or slices, not str` when Ultralytics `OBB` head ran in `model.eval()` mode during epoch/final validation and returned `(decoded_y, raw_branch_dict)`. Added tuple unwrapping matching `E2ELoss.__call__`.
  2. **`HR-60-HTML-DETECT`, `HR-60-HTML-FEEDBACK`, `HR-60-HTML-STRIP`:** Fixed unbound JSX helpers in `DetectPage` and `ReviewedFeedbackView`, and added `GET /api/v1/detect/{job_id}/detections/{detection_id}/issue-ortho-strip` for centered `512x512` Option 1 issue strips.
  3. **`HR-60-TRAIN-CFG` & `HR-60-VRAM-BATCH`:** Fixed premature `configured_seed` reference in `resolved_run_config.json` and added multi-tier VRAM batch scaling (`32`/`16`/`8`) for default `{8, 32}` batch sizes.
  4. **`HR-60-RERUN-REPLACE`, `HR-60-SAME-CLS`, `HR-60-OPT2-WIRE`, `HR-60-EXPORT-WIN`:** Replaced prior per-orthomosaic feedback pools, batch ZIPs, and finished SQLite batch jobs on re-run; enforced same-class mismatch guard on persistent queue workers; wired Option 2 raw-miss routing ledger; and switched Option 1 GeoTIFF strip rendering to bounded `512x512` window reads while keeping Option 2/3 raw frames unclipped.
  5. **`HR-60-VLM`:** Compensated centered Qwen-VL canvas margins in `bbox_2d` projections, preserved rotated module OBB tilt angles, hardened nested fenced-JSON parsing, and added Unsloth JSONL fallback + merged 16-bit checkpoint export.
- **Rollback:** Revert to `HelioRise_v2.9.67.59_cp0025.zip` (`e6971f5c783c3d217b6d9df06d4b037d54cc622adc6d284ec9dd43defcecb708`).
- **Exact next action:** Extract `HelioRise_v2.9.67.60_cp0026.zip` on Windows workstation WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, and run a 1-epoch YOLO26-OBB validation pass + 2-site batch re-run check.

---

## Release `2.9.67.59` (`cp0025`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.59_cp0025.zip`
- **Parent archive:** `HelioRise_v2.9.67.58_cp0024.zip`
- **Parent SHA-256:** `72c54ba839e8d606d8095479d186acfa413a4493b4cbec8b3fbc18a26956a4d1`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.58` (`cp0024`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.58_cp0024.zip`
- **Parent archive:** `HelioRise_v2.9.67.57_cp0023.zip`
- **Parent SHA-256:** `c9699050a4afe42265089db721eeb4854dc1f17bb51a0b0bc736b6012222c146`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.57` (`cp0023`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.57_cp0023.zip`
- **Parent archive:** `HelioRise_v2.9.67.56_cp0022.zip`
- **Parent SHA-256:** `51cbd2a3b3c44e845d1cb593df916e5f9bc1e1588b5d863e0f110a0662ebd08f`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.56` (`cp0022`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.56_cp0022.zip`
- **Parent archive:** `HelioRise_v2.9.67.54_cp0020.zip`
- **Parent SHA-256:** `7205d33eea4e7149917460759a94ebef0ac465d6e6556d17518b3461d99a3981`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.54` (`cp0020`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.54_cp0020.zip`
- **Parent archive:** `HelioRise_v2.9.67.53_cp0019.zip`
- **Parent SHA-256:** `be96119ae55c2eade57b0e9472fc803dce116b07cc1012f6da38cdd17a3bb361`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.53` (`cp0019`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.53_cp0019.zip`
- **Parent archive:** `HelioRise_v2.9.67.52_cp0018.zip`
- **Parent SHA-256:** `1ce5e37e06cfc2cbf41ffd342eccc0079e5c7438751fd596f1b31ac97b903315`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.52` (`cp0018`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.52_cp0018.zip`
- **Parent archive:** `HelioRise_v2.9.67.51_cp0017.zip`
- **Parent SHA-256:** `4a7ff0bcddf5425918888f66add29dd060419da0875415d802a5658680faadd0`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.51` (`cp0017`) — 2026-12-21

- **Delivered archive:** `HelioRise_v2.9.67.51_cp0017.zip`
- **Parent archive:** `HelioRise_v2.9.67.50_cp0016.zip`
- **Parent SHA-256:** `7522bc6d29689fa00308826d13232489dae6c61c79961c26fe2b1a8eb8c916f4`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.50` (`cp0016`) — 2026-12-20

- **Delivered archive:** `HelioRise_v2.9.67.50_cp0016.zip`
- **Parent archive:** `HelioRise_v2.9.67.49_cp0015.zip`
- **Parent SHA-256:** `cf03c401d4719ae4ce51b2f25d8002a15493f2b40a08e20d23003f5692556e79`
- **Status:** `CHECKPOINT`

---

## Release `2.9.67.49` (`cp0015`) — 2026-12-20 (Pre-BCE `torch.where` Masking, TF32/cuDNN Configuration Telemetry & Dual CPU+CUDA Preflight Math Oracle)

- **Delivered archive:** `HelioRise_v2.9.67.49_cp0015.zip`
- **Parent archive:** `HelioRise_v2.9.67.48_cp0014.zip`
- **Parent SHA-256:** `c9d6f97a1ca885a4e74f3a5e400f64bb17205e870a334edb2df848d2e5897fe9`
- **Desired outcome:** Cross-check TF32/cuDNN numerical configuration against `.59`, eliminate the shared `.59`/`.45`–`.48` post-BCE masking weakness (`raw = F.binary_cross_entropy_with_logits(...); return raw * mask`) where `NaN`/`±Inf` on ignored classes survived `0.0` multiplication, audit all six downgraded subsystems (pretrained-backbone loading, SE initialization on CUDA, Freeze BatchNorm, GradScaler skip handling, live telemetry throttling, and parallel dataset scanning), and export a verified checkpoint ZIP.
- **Status:** `CHECKPOINT` (`293` Python files AST/symtable/SQLite-timeout verified, pre-BCE `NaN`/`+Inf`/`-Inf` forward+backward isolation verified in PyTorch autograd, `130` passing sandbox checks)

### Engineering Records (`2.9.67.49` / `cp0015`)
- **`HR-49-PRE-BCE-MASK-01` (`thermoai/folder_supervision.py`, `thermoai/training_preflight.py`):** Masked `prediction` and `target` via `torch.where(active_bool, ..., zeros)` *before* `F.binary_cross_entropy_with_logits` and `torch.where(active_bool, raw, zeros)` *after* in `_MaskAwareBCE.__call__` (and pre-sanitized inactive logits before `sigmoid()` in `incomplete_label_ignore`).
- **`HR-49-TF32-CUDNN-AUDIT-01` (`thermoai/training_job_runner.py`, `thermoai/training_preflight.py`):** Recorded live `cuda_matmul_allow_tf32`, `cudnn_allow_tf32`, `cudnn_benchmark`, `cudnn_deterministic`, `weights_init_mode`, and `pretrained_backbone_path` into `run_metadata.json` and `preflight_receipt.json`.
- **`HR-49-CUDA-ORACLE-TELEMETRY-01` (`thermoai/training_preflight.py`, `thermoai/folder_supervision.py`, `thermoai/training_live_metrics.py`):** Added live CUDA AMP `SEChannelAttention` + `GradScaler` Inf-skip preflight verification when CUDA is available, added `found_inf_per_device` checking in `FolderMaskOBBTrainer.optimizer_step()`, and skipped `trainer.tloss` readback when `batch == 0` at epoch start.
- **Next action:** Extract `HelioRise_v2.9.67.49_cp0015.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, click **`IR · 24GB Fast`** or **`IR · GPU Fresh Run`**, and run multi-epoch RTX 4090 training.

---

## Release `2.9.67.48` (`cp0014`) — 2026-12-20 (Pickle-Safe FP32 `Attention` `save_model()` Fix, Zero-D2H-Sync Loss, Restored Windows `file_system` Sharing, Full PNG `image.verify()` & Grayscale Mirror Replay Leak Prevention)

- **Delivered archive:** `HelioRise_v2.9.67.48_cp0014.zip`
- **Parent archive:** `HelioRise_v2.9.67.47_cp0013.zip`
- **Parent SHA-256:** `5012f3fc4eddf4c3074fca27844de9a4f3d31746baf3ddf46de24e21f0c4e531`
- **Desired outcome:** Fix the end-of-Epoch-1 `save_model()` crash (`Can't pickle local object '_wrap_attention_modules_fp32.<locals>._make_fp32_attn_fwd.<locals>._fp32_attn_fwd'`), eliminate all remaining per-batch CUDA-to-CPU synchronizations, restore `.59`'s Windows `file_system` sharing strategy and full Pillow PNG integrity verification, close the grayscale mirror omission in replay leak prevention, and harden NWD/ProbIoU/BCE/TF32 numerical parity.
- **Status:** `CHECKPOINT` (`292` Python files AST/symtable/SQLite-timeout verified, live `pickle.dumps` + `copy.deepcopy(model).half()` + `torch.save`/`torch.load` verified, truncated-PNG rejection verified, grayscale-mirror replay leak blocking verified, `125` passing sandbox checks)

### Engineering Records (`2.9.67.48` / `cp0014`)
- **`HR-48-ATTN-PICKLE-01` (`thermoai/folder_supervision.py`):** Replaced instance-level closure patching on `Attention.forward` with top-level `_heliorise_attention_fp32_forward` bound at the class level (`mod.__dict__` stays clean for `deepcopy` and `torch.save`).
- **`HR-48-ZERO-SYNC-WIN-FS-01` (`thermoai/folder_supervision.py`):** Validated supervision masks on CPU before `super().preprocess_batch()`, removed all `.cpu()` and `torch.isfinite` host-device syncs from `FolderMaskedOBBLoss.loss()` and AMP `optimizer_step()`, restored Windows `set_sharing_strategy("file_system")` + validation worker cap, and removed post-seed `allow_tf32` / `cudnn.benchmark` mutations.
- **`HR-48-PNG-VERIFY-01`, `HR-48-GRAY-REPLAY-LEAK-01` & `HR-48-NWD-LOSS-PARITY-01` (`thermoai/training.py`, `thermoai/training_job_runner.py`, `thermoai/web/index.html`):** Restored full Pillow `image.verify()` on PNG/JPEG/TIFF sources, added grayscale mirror discovery + `_gray` base-stem exclusion in replay leak prevention, clamped foreground OBB `w, h >= 1e-3` prior to `probiou`/`NWD`, kept `hsv_s = 0.0` in `thermal_aug`, and matched `.59` unchecked defaults for optional `nwdLoss`/`thermalAug`.
- **Next action:** Extract `HelioRise_v2.9.67.48_cp0014.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, click **`IR · 24GB Fast`** or **`IR · GPU Fresh Run`**, and verify multi-epoch checkpoint saving (`last.pt` / `best.pt`) and convergence.

---

## Release `2.9.67.47` (`cp0013`) — 2026-12-20 (`v2.9.59`-Aligned OBB AMP Numerical Stability, Training Cancelled Popup Modal & AI Assistant Clear Conversation)

- **Delivered archive:** `HelioRise_v2.9.67.47_cp0013.zip`
- **Parent archive:** `HelioRise_v2.9.67.46_cp0012.zip`
- **Parent SHA-256:** `b47f373a5561a0281fbbc7e56082954c6da267eb05ead5c631ba1bee8ad36077`
- **Desired outcome:** Reconcile `v2.9.67.46` against the `SolarPV_v2_9_59.zip` reference baseline to restore `v2.9.59`'s numerical stability and per-batch speed under `AMP=True` (`~17s/epoch` on `1024x1024` tiles without Epoch-5 bias spikes or Epoch-7 `FP16 probiou` `NaN`), add a clear popup dialog when training is cancelled or stops, add `"Clear"` conversation buttons + backend SQLite clearing to the AI Assistant (both sidebar and workspace page), and export a verified checkpoint ZIP.
- **Status:** `CHECKPOINT` (all `291` Python files AST/symtable/SQLite-timeout verified, strict full-bundle JS lexer & 0-missing-CSS verified across `32.9k` lines of `index.html`, `0` PyTorch `UserWarning`s, and `121` passing sandbox gates)

### Engineering Records (`2.9.67.47` / `cp0013`)
- **`HR-47-FP32-OBB-LOSS-01` (`thermoai/folder_supervision.py`):** Wrapped `FolderMaskedOBBLoss.loss()` and `C2PSA` `Attention` in `_disable_amp_autocast()` + FP32 tensor promotion, skipped redundant CUDA `b_cls`/`b_idx` `.cpu()` syncs, guarded `loss_items` against single-batch `tloss` `NaN` latching, and added `FolderMaskOBBTrainer._repair_nonfinite_model_buffers()`.
- **`HR-47-V2959-OPT-AMP-01` (`thermoai/settings.py`, `thermoai/training_job_runner.py`, `thermoai/training_preflight.py`, `thermoai/training.py`):** Enabled `TRAINING.AMP = True` by default (CPU-safe via `effective_amp`), set GPU presets to `Warmup_Bias_LR = 0.0` and 41-class safe `AdamW` `LR0` (`0.0005` fresh / `0.0003` fine-tune) with automatic `warmup_bias_lr` & `close_mosaic` clamps, added `.detach()` at `training_preflight.py:86`, and deduplicated `replay_bank` OBB label lines.
- **`HR-47-AI-CLEAR-01` & `HR-47-UI-CANCEL-POPUP-01` (`thermoai/store.py`, `thermoai/ai_copilot.py`, `thermoai/api.py`, `thermoai/auth.py`, `thermoai/web/index.html`):** Added `POST /api/v1/train/ai/conversation/{conversation_id}/clear`, `rotateUuid()`, `"Clear"` conversation buttons in both `AiVlmSidebar` (`AI Advisor` & `VLM Review`) and `AdvisorPage` (`HelioRise Assistant`), `"Training Cancelled Safely"` / `"Training Failed"` popup modals in `TrainSetupView` & `MetricsView`, and a live `"Cancel Training"` button on the `MetricsView` banner.
- **Next action:** Extract `HelioRise_v2.9.67.47_cp0013.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, click **`IR · 24GB Fast (<2.5h · 60 ep · Batch 16)`** (or **`IR · GPU Fresh Run`**) once to apply the updated preset values, and verify smooth RTX 4090 training.

---

## Release `2.9.67.46` (`cp0012`) — 2026-12-20 (Complete 18-Script Windows Launcher, EXE Builder & Docker Script Audit Closure)

- **Delivered archive:** `HelioRise_v2.9.67.46_cp0012.zip`
- **Parent archive:** `HelioRise_v2.9.67.45_cp0011.zip`
- **Parent SHA-256:** `42c68cf7933206eaaa473eeeda260bbb050c0fc71f1ea50359758bd86826c7d1`
- **Desired outcome:** Audit all 12 Windows `.bat` launchers/installers and all 6 `.ps1` helper scripts line-by-line (specifically checking paths with spaces, parentheses like `D:\Sharath(DONT DELETE)\...`, and apostrophes, plus all launcher regression tests across the 162-file test suite), resolve every defect found, and export a verified checkpoint ZIP.
- **Status:** `CHECKPOINT` (all 12 `.bat` and 6 `.ps1` scripts audited line-by-line, 0 unquoted path variables inside `cmd.exe` parenthesized blocks, 0 missing `goto` labels, `test_pip_consistency_and_vlm_isolation.py` `6/6` and `test_v2_9_57_2` `3/3` passing, and 455+ whole-suite sandbox unit/integration checks passing with 0 failures)

### Engineering Records (`2.9.67.46` / `cp0012`)
- **`HR-46-LNCH-01` (`Launch_Solar_PV_Thermography_Detection_App.bat`):** Removed redundant `pip install --no-deps` lines in `[Fast Upgrade]` that tripped `test_pip_consistency_and_vlm_isolation.py` (`assert "--no-deps" not in bat_txt`), ensured `%INSTALL_DIR%\logs` exists at `:fast_launch_server`, and replaced single-quoted `'%INSTALL_DIR%\logs\application.log'` in `:fail` with `$env:SOLARPV_HOME`.
- **`HR-46-LNCH-02` (`Build_Windows_EXE.bat`, `Install_Training_Components.bat`):** Quoted `"%BUILT_EXE%"` inside `if not exist "%BUILT_EXE%" (...)` so `cmd.exe` block parsing never breaks on paths containing `(` and `)` (such as `D:\Sharath(DONT DELETE)\...`), and passed `"%INSTALL_DIR%"` via `sys.argv[1]` in `Install_Training_Components.bat`.
- **`HR-46-LNCH-03` (`Update_Hosted_Docker.bat`, `Stop_Hosted_Docker.bat`, `thermoai/hybrid_pipeline.py`):** Added `docker info` liveness, `.env` existence, and active `docker-compose.multi.yml` stack detection to `Update_Hosted_Docker.bat` (plus `docker info` precheck in `Stop_Hosted_Docker.bat`), and documented `qwen-vl-utils>=0.0.14` in `train_vlm_lora.py` (`thermoai/hybrid_pipeline.py`).
- **Next action:** Extract `HelioRise_v2.9.67.46_cp0012.zip` on WS14 and run `Launch_Solar_PV_Thermography_Detection_App.bat` (`HR-WS14-BOOT`, `HR-P1..P4`).

---

## Release `2.9.67.45` (`cp0011`) — 2026-12-20 (Root Tracking Ledger Synchronization & `install_torch.py` Subprocess Timeout Closure)

- **Delivered archive:** `HelioRise_v2.9.67.45_cp0011.zip`
- **Parent archive:** `HelioRise_v2.9.67.44_cp0010.zip`
- **Parent SHA-256:** `2ed727f584d88c4c3f3e460b68193ca551be05afb73f6fc8f3bce06ca7f855e7`
- **Desired outcome:** Close the final housekeeping gaps identified on `cp0010`—add bounded `timeout` handling to the two root `pip install` `subprocess.run` calls in `install_torch.py` without breaking `test_installation_persistence_and_live_metrics.py`, synchronize all six root tracking documents (`PROJECT_STATE.json`, `CHANGELOG.md`, `PROJECT_AUDIT.md`, `PENDING_TASKS.md`, `REGRESSION_REGISTER.md`, `TEST_RESULTS.md`) to `v2.9.67.45` (`cp0011`), and lock both invariants with automated regression tests.
- **Status:** `CHECKPOINT` (all Python files AST/symtable/SQLite-timeout/duplicate-key verified, 0 non-test silent `except ...: pass` blocks, 0 `extractall` calls, 0 untimed `subprocess.run` calls across all non-test `.py` files including root entrypoints, 13-file `version_consistency` preflight passed, and all 6 root tracking records verified in sync; live WS14 Windows 24 GB GPU run and `HR-P1..P4` field benchmarks remain pending on workstation hardware)

### Engineering Records (`2.9.67.45` / `cp0011`)
- **`HR-45-TORCH-TIMEOUT-01` (`install_torch.py`, `tests/test_installation_persistence_and_live_metrics.py`):** Added `SOLARPV_PIP_INSTALL_TIMEOUT_SECONDS` (default `3600s`, minimum `120s`) `timeout=pip_timeout` and `subprocess.TimeoutExpired` exit-code `124` handling to `install_torch.install()`, and updated `fake_run` in `tests/test_installation_persistence_and_live_metrics.py` to accept `**_kwargs`.
- **`HR-45-DOC-SYNC-01` (`PROJECT_STATE.json`, `CHANGELOG.md`, `PROJECT_AUDIT.md`, `PENDING_TASKS.md`, `REGRESSION_REGISTER.md`, `TEST_RESULTS.md`):** Recorded both `v2.9.67.44` (`cp0010`) and `v2.9.67.45` (`cp0011`) entries across all root audit/state ledgers and added automated version-sync assertions in `tests/test_v2_9_67_45_doc_sync_and_root_subprocess_timeouts.py`.
- **Next action:** Extract `HelioRise_v2.9.67.45_cp0011.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, apply **`IR · 24GB Fast (<2.5h · 60 ep · Batch 16)`**, run **Preflight Gate**, and execute RTX 4090 training (`HR-WS14-BOOT`, `HR-P1..P4`).

---

## Release `2.9.67.44` (`cp0010`) — 2026-12-20 (`Run_1` Epoch-9 `NaN` Weight-Poisoning Immunity, `ir_gpu` AMP Enablement & Section 20 Deep-Walkthrough Closure)

- **Delivered archive:** `HelioRise_v2.9.67.44_cp0010.zip`
- **Parent archive:** `HelioRise_v2.9.67.43_cp0009.zip`
- **Parent SHA-256:** `b83b95dd36832c105bb10de281385038044c48e4d316084c55111c8b8ed0e3da`
- **Summary:** Guarded `FolderMaskOBBTrainer.optimizer_step()` (`thermoai/folder_supervision.py`) against `clip_grad_norm_` `Inf -> NaN` weight/EMA corruption when `GradScaler` is disabled (`Run_1` Epoch 9 Batch 438) and sanitized `probiou` (`HR-44-TRN-NAN-01`); enabled `AMP=True` and `AutoWorkers=True` on `PRESETS["ir_gpu"]` and added a `Cache="disk"` `>=960px` warning (`HR-44-TRN-AMP-01`); replaced `zf.extractall` in `thermoai/vlm_trainer.py` with bounded ZipSlip/symlink-safe extraction, added `timeout=60` to `thermoai/runtime_acceptance.py` Docker cleanup, omitted `X-SolarPV-Saved-Path` in hosted mode, and hardened `HybridRAGStore` (`HR-44-SEC-ZIP-01`).

---

## Release `2.9.67.43` (`cp0009`) — 2026-12-20 (GPU Training Throughput Acceleration & Complete Software Audit Report Remediation)

- **Delivered archive:** `HelioRise_v2.9.67.43_cp0009.zip`
- **Parent archive:** `HelioRise_v2.9.67.42_cp0008.zip`
- **Parent SHA-256:** `565ff4988231a51244627a7a4f27e4e19e83d9475d077e1eea68103f868d072a`
- **Desired outcome:** Diagnose and resolve the GPU training throughput bottleneck alongside all findings in the *Complete Software Audit, Deep Code Inspection, Stress Testing & Regression Analysis Report* (`ISS-DEF-01..02`, `ISS-RUN-01`, `ISS-INT-01`, `ISS-PERF-01`, `ISS-SEC-01..05`, `ISS-REL-01`, `ISS-REG-01`, `ISS-POT-01..04`, `ISS-TEST-01`), verify all guards, and export a restorable checkpoint ZIP.
- **Status:** `CHECKPOINT` (all `287` Python files AST/symtable/SQLite-timeout/duplicate-key verified, **0** silent `except ...: pass` handlers across all non-test `.py` files, strict full-bundle JS lexer & 0-missing-CSS verified across 32.9k lines, and `66` sandbox functional/PyTorch/security/lifecycle/preflight gates passed; live WS14 Windows 24 GB GPU run and `HR-P1..P4` field benchmarks remain pending on workstation hardware)

### Training Slowdown Root-Cause & Fix (`TRN-SPEED-01..05`)
1. **108 Per-Batch `cudaStreamSynchronize` Host-Device Stalls Removed (`thermoai/folder_supervision.py`):** In PyTorch CUDA, every boolean mask index (`tensor[bool_mask]` and `tensor[bool_mask] = vals`) invokes `torch.nonzero(bool_mask)`, forcing a synchronous D2H copy that stalls the GPU stream. `_snapshot_inactive_rows`, `_restore_inactive_rows`, and `_restore_ema_rows` executed 96 boolean-mask operations per optimizer step across 48 parameter/optimizer/EMA tensors, while `FolderMaskedOBBLoss.loss`, `_MaskAwareBCE`, and `_NWDProbIoUBboxLoss` executed 12 more `bool(cuda_tensor)` syncs per batch. Replaced boolean indexing with a single CPU-derived 1D `int64` index tensor via asynchronous `index_select(0, idx)` / `index_copy_(0, idx, ...)` (plus an instant no-op short-circuit when all 41 classes are active), replaced `bool(torch.any(fg_mask))` with `weight.numel() > 0`, and moved loss invariant validation to CPU tensors before `non_blocking=True` H2D transfers.
2. **Windows DataLoader Starvation, `file_system` IPC & Pickle Bloat Fixed (`thermoai/training_job_runner.py`, `thermoai/folder_supervision.py`):** Raised the Windows `>=960px` auto-worker cap from `2` to `4` when `>=12 GiB` RAM is available (with a `4 GiB` queue budget), removed the `file_system` multiprocessing sharing override, enabled Ampere/Ada TensorCore `allow_tf32` + `cudnn.benchmark=True`, and cleared duplicate `supervision_manifest` / `image_groups` dictionaries after `FolderMaskYOLODataset` initialization to shrink Windows `spawn` worker pickling.

### Complete Software Audit Report Remediation Matrix (`2.9.67.43` / `cp0009`)
- **`ISS-DEF-01` (`PASS`):** `Install_ONNX_CUDA_Components.bat` & `Install_ONNX_DirectML_Components.bat` `:ort_rollback` detect `ORT_RESTORED_EXTRA` (`inference`, `cuda`, or `directml`) from `providers.txt` before `--heal`.
- **`ISS-DEF-02` (`PASS`):** Added `SQLiteStore.cancel_queued_job()` and wired `JobLifecycleService.cancel()` to cancel unclaimed queued `training`, `dataset`, and `inference` jobs immediately (releasing the accelerator slot); aligned `_JOB_ID_RE` to `1..128` chars in `worker_control.py` and `api.py`.
- **`ISS-RUN-01` (`PASS`):** `run_api.py` handles `PORT=""` cleanly, fails fast before socket/thread creation if `uvicorn` is missing, and sends an allowed `Host` header from `SOLARPV_ALLOWED_HOSTS` in `_open_browser_after_health()`.
- **`ISS-INT-01` (`PASS`):** Unified `docker-compose.multi.yml` (`solarpv` service with `api` network alias, required `SOLARPV_API_TOKEN:?`, and `SOLARPV_TRAINING_DISPATCH_MODE: external` supported in `thermoai/api.py`), `deploy/Caddyfile`, `Dockerfile` (`--extra-index-url https://pypi.org/simple`), and `Stop_Hosted_Docker.bat`.
- **`ISS-PERF-01` (`PASS`):** Rewrote `SQLiteStore.list_jobs()` to paginate in SQL (`LIMIT ?`), batched `prune_inference_jobs()`, combined `get_project_summary()` table counts into one query, and bounded `retention.py` plugin directory traversal to 4,096 entries.
- **`ISS-SEC-01` & `ISS-REL-01` (`PASS`):** Bounded `.json.gz` sidecar decompression in `_validate_evidence_file()` to `64 MiB` and fenced active jobs / fresh worker heartbeats in `restore_backup_file()`.
- **`ISS-SEC-02` / `ISS-POT-01` (`PASS`):** Switched fallback `torch.load` in `thermoai/folder_supervision.py` to `weights_only=True`.
- **`ISS-SEC-03` & `ISS-POT-04` (`PASS`):** Explicit reviewer allowlist on `/api/v1/vlm/*` (requiring `operator` for VLM training/Ollama/export and `operator`/`admin` for sensitive `GET` routes); enforced pre-import `https://`, cloud-metadata SSRF blocking, `timeout=5`, and `_JWKS_LOCK` around `PyJWKClient` key resolution in `thermoai/auth.py`.
- **`ISS-SEC-04` (`PASS`):** Explicit `GET`/`HEAD`/`PUT` allowlist (`HEAD -> head_object`) in `S3ObjectStorage` & `GCSObjectStorage` `presign_url` plus parent-symlink validation and atomic temp-file staging in `download_file`.
- **`ISS-SEC-05` (`PASS`):** `coerce()` & `SettingsStore` reject non-empty `"type": "secret"` fields so API keys can only be persisted in encrypted `SecretStore`.
- **`ISS-POT-02` & `ISS-POT-03` (`PASS`):** Verified line-by-line that all 17 dynamic SQL `WHERE`/`IN` builders in `store.py` and `dataset_index.py` concatenate exclusively hardcoded column literals and `?` placeholders with parameterized value bindings; added deterministic `finally: proc.stdout.close()` pipe cleanup and single-instance tunnel guards in `system_integrations.py` and `vlm_trainer.py`.
- **`ISS-REG-01` & `ISS-TEST-01` (`PASS`):** Replaced all 87 remaining silent `except ...: pass` handlers across every non-test `.py` file (`0` remaining), added `Build_Windows_EXE.bat` and `Update_Hosted_Docker.bat` to `deployment.py` `version_consistency`, and expanded `pyproject.toml`, `ci.yml`, and `security.yml` (`bandit --severity-level medium`).
- **Next action:** Extract `HelioRise_v2.9.67.43_cp0009.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, apply **`IR · 24GB Fast (<2.5h · 60 ep · Batch 16)`**, run **Preflight Gate**, and verify accelerated RTX 4090 training throughput.

---

## Release `2.9.67.42` (`cp0008`) — 2026-12-20 (VLM Batch Reclassification Crash Fix, `HR-P1` Embedded DJI XMP + Lawnmower `180°/90°/270°` Registration Recovery & SQLite `LIKE` Escaping)

- **Delivered archive:** `HelioRise_v2.9.67.42_cp0008.zip`
- **Parent archive:** `HelioRise_v2.9.67.41_cp0007.zip`
- **Parent SHA-256:** `f43bbebdd16bf35e652f68802ceb24571c566bd9fd6408dc0f7276ca08508148`
- **Desired outcome:** Audit remaining core runtime modules (`vlm_service.py`, `raw_frame_registration.py` for `HR-P1`, `store.py`, `onnx_detector.py`, `inference.py`, `supervision.py`), resolve every real runtime/geospatial defect without weakening safety gates, add behavioral regression tests, and export a verified checkpoint ZIP.
- **Status:** `CHECKPOINT` (all `286` Python files AST/symtable/SQLite-timeout/duplicate-key verified, **0** silent `except Exception: pass` blocks across all 123 `thermoai/` modules, strict full-bundle JS lexer & 0-missing-CSS verified across 32.9k lines, and `61` sandbox functional/geospatial/ATen-dtype/preflight gates passed; live WS14 Windows 24 GB GPU run and `HR-P1..P4` field dataset benchmarks pending on workstation hardware)

### Engineering Records (`2.9.67.42` / `cp0008`)
- **`HR-42-VLM-BATCH-01` (Critical — VLM Approved Batch Reclassification Crash in `thermoai/vlm_service.py`):**
  - *Symptom & Root Cause:* Approving a `batch_reclassify_detections` proposal in Standalone VLM Review (`thermoai/vlm_service.py:508-514`) omitted `"class_name"` and `"class_display_name"` from `enriched` (required by `SQLiteStore.batch_reclassify_detections` at `thermoai/store.py:3571-3574`) and passed `notes=rationale` instead of `rationale=rationale` (raising `TypeError: got an unexpected keyword argument 'notes'`).
  - *Fix:* Populated `"class_name"` and `"class_display_name"` from `cmap.model_by_index[ci]` and passed `rationale=rationale` to `store.batch_reclassify_detections`.
  - *Evidence:* `test_vlm_approved_batch_reclassify_detections_end_to_end` verifies full SQLite persistence, proposal consumption, and mechanical-zero temperature reset.
- **`HR-42-REG-POSE-ROT-01` (High — `HR-P1` Embedded/Sidecar DJI XMP Pose, Rational/Bytes EXIF GPS & Lawnmower `180°/90°/270°` Cardinal Rotation + `2x` Pose Window in `thermoai/plugins/raw_frame_registration.py`):**
  - *Root Cause:* (1) `embedded_photo_pose()` checked `str(lat_ref).upper() == "S"`, which failed on `bytes` (`b"S"` -> `"B'S'"`), crashed on `(numerator, denominator)` rational EXIF tuples, and ignored embedded DJI `<x:xmpmeta>` APP1/TIFF-700 packets and sibling `.xmp` sidecars (losing RTK GPS and `GimbalYawDegree`); (2) on `180°` southbound return passes or `±90°` cross-passes, `ALIKED + LightGlue` and CLAHE+SIFT lost matches on upside-down frames, while oblique turn frames exceeding `2 * radius` jumped straight to a low-resolution whole-mosaic thumbnail.
  - *Fix:* Added `_exif_rational_float`, `_decode_exif_ref`, and embedded/sibling XMP RDF extraction in `embedded_photo_pose()`; added yaw-ordered `180°/90°/270°` cardinal rotation fallback in `_match_homography()` that maps keypoints back to exact unrotated `raw_rgb` coordinates BEFORE running full `_estimate_homography_from_pairs` validation (zero relaxation of RANSAC/convexity/anisotropy/PCA/GPS gates); and added a `2x` wider (`4 * radius`, `2400 px`) pose-guided window before whole-mosaic overview fallback.
  - *Evidence:* `test_embedded_photo_pose_parses_dji_xmp_bytes_refs_and_rational_tuples` and `test_cardinal_rotation_point_inversion_and_180deg_return_pass_homography` (`< 1.2 px` corner error on `180°` return-pass frame).
- **`HR-42-SQL-LIKE-01` (Medium — SQLite `LIKE` Wildcard Escaping in `thermoai/store.py`):**
  - *Fix:* Escaped `\`, `%`, and `_` with `ESCAPE '\'` in `SQLiteStore.list_detections_page()` so detection IDs and snake_case class queries filter literally (`det_a1` does not match `detXa1`).
- **Next action:** Extract `HelioRise_v2.9.67.42_cp0008.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, apply **`IR · 24GB Fast (<2.5h · 60 ep · Batch 16)`**, run **Preflight Gate**, and execute RTX 4090 training and M1 raw-frame registration verification.

---

## Release `2.9.67.41` (`cp0007`) — 2026-12-20 (`HR-P2` & `HR-P4` Deep Audit: Review Map Coordinate 422 Fix, Module-Split Integrity, Multi-CRS & Hole-Aware KML/GeoJSON, Token-Cost Telemetry & Package-Wide Zero Silent Exceptions)

- **Delivered archive:** `HelioRise_v2.9.67.41_cp0007.zip`
- **Parent archive:** `HelioRise_v2.9.67.40_cp0006.zip`
- **Parent SHA-256:** `79d7ed42a5eb58d3aa16e6bb6fa0564413abb0e4e4dfa7d3e4926246f0817f48`
- **Desired outcome:** Continue full line-by-line audit across all 123 `thermoai/` modules, 150+ frontend-backend API contracts, geospatial/export pipelines (`HR-P2`), and VLM/AI benchmarking (`HR-P4`); resolve every newly uncovered defect without regressions and export a verified checkpoint archive.
- **Status:** `CHECKPOINT` (all `285` Python files AST/symtable/SQLite-timeout/duplicate-key verified, **0** silent `except Exception: pass` blocks across all 123 `thermoai/` modules, 100% frontend-backend `/api/v1/*` route match, strict full-bundle JS lexer & 0-missing-CSS verified across 32.9k lines, and `58` sandbox functional/geospatial/ATen-dtype/preflight gates passed; live WS14 Windows 24 GB GPU run and `HR-P1..P4` field dataset benchmarks pending on workstation hardware)

### Engineering Records (`2.9.67.41` / `cp0007`)
- **`HR-41-COORD-01` (High — `ReviewPage` Map Click WGS84/CRS Coordinate Lookup HTTP 422 Fix):**
  - *Symptom & Root Cause:* Clicking the map in `ReviewPage` (`thermoai/web/index.html:21330`) sent `?x=...&y=...` to `/api/v1/runs/{run_id}/tiles/{asset_id}/coordinates`, whereas `thermoai/routes/raster_preview.py:152` declared `pixel_x: float = Query(...), pixel_y: float = Query(...)`. FastAPI rejected every `ReviewPage` click with HTTP 422, causing `.catch(...)` to fall back to pixel-only text (`px (...)`) without WGS84 or Native CRS coordinates.
  - *Fix:* Updated `ReviewPage` to send `pixel_x` and `pixel_y`, updated `get_native_pixel_coordinates` (`thermoai/routes/raster_preview.py`) to accept both `pixel_x`/`pixel_y` and `x`/`y` query parameters, and added `-180.0 <= lon <= 180.0` bounds validation.
- **`HR-41-MOD-SPLIT-01` (High — `split_multi_module_footprint_detections` Partial-Fragment Data-Loss Guard, `HR-P2`):**
  - *Root Cause:* When a single-module OBB intersected 2 footprints in `STRtree` but one intersection was a degenerate boundary touch/line (`rect.geom_type != "Polygon"`), `split_multi_module_footprint_detections` (`thermoai/module_association.py:391-410`) appended the single surviving fragment immediately inside the loop (potentially renaming it `-m2` if `part_i == 2`) instead of preserving the unsplit detection.
  - *Fix:* Collected valid polygon fragments in `candidate_parts` first and only replaced `det` when `len(candidate_parts) >= 2`, numbering emitted parts `1..k` sequentially and keeping `det` untouched otherwise.
- **`HR-41-KML-CRS-01` (High — Multi-CRS GeoJSON/KML Export, KML `<innerBoundaryIs>` Holes & `errcheck=True` PROJ Validation, `HR-P2`):**
  - *Fix:* Updated `build_inference_geojson` and `_kml_from_geojson` (`thermoai/export.py`) to validate PROJ transforms with `errcheck=True`, preserve optional `interior_rings`/`holes` in both RFC 7946 GeoJSON and OGC KML (`<innerBoundaryIs>`), attach per-feature `geometry_source_crs`, and normalize both `crs` and `crs_wkt` in `orthomosaic_crs` across multi-CRS exports.
- **`HR-41-TOK-BENCH-01` (High — VLM & AI Advisor Token-Cost & Latency Telemetry, `HR-P4`):**
  - *Fix:* Normalized `usage` (`prompt_tokens`, `completion_tokens`, `total_tokens`) across OpenAI-compatible, Anthropic (`input_tokens`/`output_tokens`), and native Ollama (`prompt_eval_count`/`eval_count`) plus `latency_ms` in `thermoai/ai_provider.py`, and exposed per-call and per-model token totals + `avg_tokens_per_crop` in `thermoai/vlm_service.py` (`/api/v1/vlm/chat` and `/api/v1/vlm/compare`).
- **`HR-41-SILENT-01` (Medium — Package-Wide Elimination of Remaining 61 Silent `except Exception: pass` Blocks, `API-05`):**
  - *Fix:* Replaced all 61 remaining silent `except Exception: pass` blocks across the remaining 24 `thermoai/*.py` modules with `logging.getLogger(__name__).debug(..., exc_info=True)`, verified by `test_package_wide_zero_silent_except_exception_pass` across all 123 `thermoai/` modules.
- **Next action:** Extract `HelioRise_v2.9.67.41_cp0007.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, apply **`IR · 24GB Fast (<2.5h · 60 ep · Batch 16)`**, run **Preflight Gate**, and execute RTX 4090 YOLO26m-OBB + Qwen3-VL training and `/api/v1/vlm/compare` token/latency benchmark.

---

## Release `2.9.67.40` (`cp0006`) — 2026-12-20 (Complete `FE-01..08`, `API-01..05`, `TRN-01..11` / `BUG-01..13`, `GIS-01..04` & `PKG-01` Audit Closure)

- **Delivered archive:** `HelioRise_v2.9.67.40_cp0006.zip`
- **Parent archive:** `HelioRise_v2.9.67.39_cp0005.zip`
- **Parent SHA-256:** `3ceb4932cdbdfc9d8ab707af6eeb70989baf1cb1c6e40ffbccc8d3b7e2730dec`
- **Desired outcome:** Audit every finding in the Gemini Helium Remediation Specification (`FE-01..08`, `API-01..05`, `TRN-01..11`, `BUG-01..13`, `GIS-01..04`, `PKG-01`, and PDF Sections 3.1–3.6) and close every remaining gap or connected-component edge case without regressions.
- **Status:** `CHECKPOINT` (all `284` Python files AST/symtable/SQLite-timeout/duplicate-key verified, zero silent `except Exception: pass` across all audited route/VLM modules, strict full-bundle JS lexer & 0-missing-CSS verified across 32.9k lines, and `53` sandbox functional/ATen-dtype/preflight gates passed; live WS14 Windows 24 GB GPU run and `HR-P1..P4` field benchmarks remain pending on workstation hardware)

### Item-by-Item Reconciliation Matrix (`FE-01..08`, `API-01..05`, `TRN-01..11` / `BUG-01..13`, `GIS-01..04`, `PKG-01`)
- **`FE-01` (`PASS`):** Escaped all raw `0x0A` newlines in JS string literals; guarded by full-bundle JS lexer (`test_v2_9_67_31_strict_js_syntax_and_metrics_wiring.py`).
- **`FE-02` (`PASS`):** `GET /api/v1/jobs` implemented in `thermoai/routes/job_lifecycle.py` and wired to `fetchCompletedTrainingExperimentJobs()`.
- **`FE-03` (`PASS` — enhanced in `2.9.67.40`):** Added `VAL/ANGLE_LOSS` column to the Epoch Metrics table so all 8 loss series (4 train + 4 val) match across table, loss chart, and CSV export.
- **`FE-04` (`PASS` — hardened in `2.9.67.40`):** Unified `ReviewPage` transient state reset (`selectedId`, `multiSelectedIds`, `deletedItems`, `dirtyCount`, `undoStack`, `mapCoordReadout`, `vlmPatternsInfo`, `zoom`, `pan`, `polyDraft`, `panning`, `movingBox`, `dragBox`, `page`) after all `useState` declarations on `[activeJobId, activeRunId, assetPath]`.
- **`FE-05` (`PASS` — hardened in `2.9.67.40`):** Updated `api()` to rethrow `AbortError` instead of wrapping cancelled fetches as `"Local backend unreachable"`, and attached `AbortController` + `cancelled` cleanup across `AiWorkspace`, `ReviewPage` (`defect-guidance` + coordinate click), `TrainWorkspace`, and `TrainSetupView`.
- **`FE-06` (`PASS` — enhanced in `2.9.67.40`):** Added `PAUSED` vs `LIVE` subtab badges in `TrainWorkspace` alongside `TrainSetupView`, `MetricsView`, and `mcp_server.py` `effective_status="paused"`.
- **`FE-07` (`PASS`):** All 33+ CSS utility rules verified (`0` missing selectors across all JSX `className` tokens in `thermoai/web/index.html`).
- **`FE-08` (`PASS` — closed in `2.9.67.40`):** Consolidated duplicate `mcpInstallCmd` copy controls into a single `"Copy install command"` button in `AiWorkspace` MCP Connector and wired a live `/api/v1/system/integrations` & Gmail OAuth Callback (`/api/v1/system/email/gmail/callback`) status panel into `SettingsWorkspace` (`RuntimeDockerView`).
- **`API-01` (`PASS` — hardened in `2.9.67.40`):** Removed the `*_onnx_package.zip` filename-suffix bypass in desktop `GET /api/v1/model/export-onnx-zip`; desktop downloads must reside inside `app_home`, configured `RunsDir`, or `exported_onnx_zips`.
- **`API-02` (`PASS` — hardened in `2.9.67.40`):** Added `_sweep_expired_ds_zips` on `GET /api/v1/dataset/export-zip/status/{task_id}` as well as task creation, plus immediate `tmp_dir` cleanup if `_bg_zip` fails.
- **`API-03` (`PASS`):** `enforce_inference_only_boundary` blocks `/api/v1/train*`, `/api/v1/dataset*`, `/api/v1/labels*`, `/api/v1/annotation/export*`, `/api/v1/model/export-onnx*`, `/api/v1/vlm/export-sft-rag`, and `/api/v1/vlm/sft-packages*`.
- **`API-04` (`PASS` — hardened in `2.9.67.40`):** Hosted `403` `reject_linked_path_components`, `pf_neg_samples` + `pf_review_yamls` (both `reviewed_missed_issues` & `reviewed_confirmed_positives`), `TrainDevice` resolution, and debug logging.
- **`API-05` (`PASS` — closed in `2.9.67.40`):** Replaced all 48 silent `except Exception: pass` blocks across `detection_actions.py`, `detection_exports.py`, `system_integrations.py`, `vlm_service.py`, `vlm_trainer.py`, and `hybrid_pipeline.py` with `logger.debug(..., exc_info=True)`.
- **`TRN-01..11` & `BUG-01..13` (`PASS` — `TRN-03` enhanced in `2.9.67.40`):** `tp_root` lineage (`TRN-01`), live CUDA probe (`TRN-02`), pretrained OBB backbone transfer + deterministic `rng.shuffle(train_images)` in `train.txt` for `Rect=True` multi-class/feedback/negative mixing (`TRN-03`), resilient worker heartbeat (`TRN-04`), `install_folder/logs/<log_file>` log resolution (`TRN-05`), `technology_filter` & deduplicated classwise logging (`TRN-06`), 1D/2D/3D stride alignment + exact `0.0625` float32 NWD (`TRN-07`), YAML + DDP env model options (`TRN-08`), `normalize_module_type` & fail-closed validation leak hashing (`TRN-09`), `copy.deepcopy(settings.get())` & shared `resolve_is_cuda_device` (`TRN-10`), and POSIX case-insensitive paths + lazy `folder_supervision` imports + `O(1)` cached Freeze-BN (`TRN-11`).
- **`GIS-01..04` & `PKG-01` (`PASS` — `GIS-01/02` & `PKG-01` enhanced in `2.9.67.40`):** Safe edge-window clamping + adaptive `0.78` mutual-nearest-neighbor SIFT fallback before LightGlue/PyCOLMAP (`GIS-01`); GPS/POS drift gate + `det > 0` + convex quad + opposite-edge/aspect-anisotropy bounds + PCA non-collinear inlier gate (`GIS-02`); 0 duplicate dict keys (`GIS-03`); 100% `sqlite3.connect(..., timeout=...)` (`GIS-04`); compatible `torch`/`torchvision` version ranges, `install_torch`/`tifffile` in `SolarPV.spec`, and Windows DLL/`rasterio.libs` path diagnostics in `deployment.py` (`PKG-01`).
- **Next action:** Extract `HelioRise_v2.9.67.40_cp0006.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, click **`IR · 24GB Fast (<2.5h · 60 ep · Batch 16)`**, verify **Preflight Gate** passes, and run RTX 4090 training.

---

## Release `2.9.67.39` (`cp0005`) — 2026-12-20 (`c10::Half` vs `float` Bias Hotfix with `AMP=True` Preserved)

- **Delivered archive:** `HelioRise_v2.9.67.39_cp0005.zip`
- **Parent archive:** `HelioRise_v2.9.67.38_cp0004.zip`
- **Parent SHA-256:** `f784715b7b6972e8b5e75c5386106b8e3640607c7c91c504ba1a1e54eed6b030`
- **Desired outcome:** Resolve `TrainingExecutionError: Input type (struct c10::Half) and bias type (float) should be the same` on Windows WS14 RTX 4090 while keeping `AMP=True` enabled for `<2.5h` Mixed Precision training.
- **Status:** `CHECKPOINT` (all `283` Python files AST/symtable/SQLite-timeout verified, strict full-bundle JS lexer & 0-missing-CSS verified across 32.8k lines, and `49` sandbox functional/ATen-dtype/preflight gates passed; live WS14 RTX 4090 run pending)

### Engineering Records (`2.9.67.39` / `cp0005`)
- **`HR-39-AMP-01` (Critical — `Input type (struct c10::Half) and bias type (float) should be the same` Root Cause & Fix):**
  - *Symptom & Reproduction:* Starting a training job in `v2.9.67.38_cp0004` failed inside `execute_training_job` -> `run_production_training_preflight()` -> `verify_supervision_and_optimizer_math_oracle()` (`thermoai/training_preflight.py:74..83`), where `se_mod = SEChannelAttention(32, reduction=8)` (FP32 `float` weights & biases) was called on `x_fp16 = torch.randn(..., dtype=torch.float16)` (`struct c10::Half` on Windows MSVC) outside `autocast`, triggering ATen `Convolution.cpp`'s `Input type (struct c10::Half) and bias type (float) should be the same`. The same mismatch could also occur during un-autocasted FP16 validation/export if `se_blocks` remained FP32 while inputs were FP16.
  - *Fix & Rationale:* Updated `SEChannelAttention.forward()` (`thermoai/yolo26_obb.py`) to pool spatial `HxW -> 1x1` first in `x.dtype`, align the `(B, C, 1, 1)` vector to each `1x1` `Conv2d`'s exact `bias`/`weight` dtype and device before convolution, and cast the `1x1` gate back to `x.dtype`; updated `attach_se_attention_to_nn_model()` to match `head`'s parameter dtype as well as device. `AMP=True` remains enabled.
  - *Evidence:* `tests/test_v2_9_67_39_amp_half_bias_dtype_and_se_oracle.py` reproduces `Input type (struct c10::Half) and bias type (float) should be the same` on unaligned `Conv2d` and verifies `SEChannelAttention.forward` across `(FP32 mod, FP16 input)`, `(FP32 mod, FP32 input)`, `(FP16 .half() mod, FP16 input)`, and `(FP16 .half() mod, FP32 input)`.
- **`HR-39-AMP-02..03` (High — Master FP32 Checkpoint Unification, Missing `np` Import in Preflight Oracle & Fail-Safe Wrapper):**
  - *Root Cause:* `training_preflight.py` line 88 referenced `np.array(...)` inside `verify_supervision_and_optimizer_math_oracle()` without importing `numpy as np` in `thermoai/training_preflight.py`, and had no `try/except` wrapper; additionally, FP16-saved `.pt` checkpoints loaded via fallback `torch.load` in `FolderMaskOBBTrainer.get_model()` needed explicit `.float()` unification before `GradScaler` setup.
  - *Fix:* Added `import numpy as np` and a fail-safe `try/except` wrapper in `thermoai/training_preflight.py`, added `model = model.float()` at the end of `FolderMaskOBBTrainer.get_model()` plus `_MaskAwareBCE` target dtype and L1 `float32` alignment in `thermoai/folder_supervision.py`, and added pre-Ampere CUDA `bf16 -> fp16` fallback in `thermoai/vlm_trainer.py`.
- **Next action:** Extract `HelioRise_v2.9.67.39_cp0005.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, keep **`AMP = ON`** (`IR · 24GB Fast (<2.5h · 60 ep · Batch 16)`), click **Preflight Gate** to confirm `PASS`, and click **Start Training**.

---

## Release `2.9.67.38` (`cp0004`) — 2026-12-20 (Deep Audit: SE Channel Attention, NWD + ProbIoU Loss, Ignore Mask, Freeze-BN, VLM Training Studio & Docs Reconciliation)

- **Delivered archive:** `HelioRise_v2.9.67.38_cp0004.zip`
- **Parent archive:** `HelioRise_v2.9.67.37.zip`
- **Parent SHA-256:** `19c759e8e5c6bf735e05ebd180b2241caa04a2f46bd3a28d7bc8f6ae082ee025`
- **Desired outcome:** Audit and verify SE Channel Attention, NWD + ProbIoU loss, Incomplete-Label Ignore Mask, Freeze BatchNorm Stats, VLM Training Studio, and active modules/docs line-by-line without regressions.
- **Status:** `CHECKPOINT` (all `282` Python files AST/symtable/SQLite-timeout verified, strict full-bundle JS lexer & 0-missing-CSS verified across 32.8k lines, and `47` sandbox functional/math/preflight gates passed; live WS14 Windows 24 GB GPU YOLO + VLM execution and `HR-P1..P4` field benchmarks pending on workstation hardware)

### Engineering Records (`2.9.67.38` / `cp0004`)
- **`HR-38-NWD-01` (Critical — NWD + ProbIoU 2D Gaussian Bures-Wasserstein Determinant & AMP `fp16` Overflow):** In `thermoai/folder_supervision.py:_NWDProbIoUBboxLoss.forward`, `sqrt_det_prod` used `0.25 * |wp*hp*wt*ht|` instead of `0.0625` (`1/16`), clamping shape/angle covariance $W_2^2$ to `0.0` on nearby boxes, while `float16` covariance products `ap * at > 65504` could overflow on boxes `> 32 px` under `amp=True`. Fixed constant to `0.0625`, promoted NWD covariance math to `float32`, and aligned `stride_batched` in the DFL-free L1 branch.
- **`HR-38-SE-01` (High — SE Channel Attention Saddle-Point Freeze, AMP Dtype & Hook Idempotency):** Zero-initialized `SEChannelAttention.fc[3]` with `alpha = 0.20` (`thermoai/yolo26_obb.py`), preserving step-0 identity (`y == x`) while delivering immediate non-zero Batch-1 gradients into `fc[3]`; cast `alpha` and `fc(x)` to `x.dtype` under `fp16`/`bf16`; and added `_ensure_single_se_pre_hook` across `ModelEMA` updates and checkpoint reloads.
- **`HR-38-SUP-01..02` (High — Incomplete-Label Ignore Mask DDP/Checkpoint Propagation & `O(1)` Every-Batch Freeze-BN):** Added `SOLARPV_ACTIVE_TRAIN_OPTIONS_JSON` environment propagation in `active_training_model_options()` plus durable `model.yaml["heliorise_train_options"]` persistence inside `FolderMaskOBBTrainer.get_model()`; cached `_cached_bn_modules` for every-batch `.eval()` enforcement when `freeze_bn_stats=True`; and expanded `verify_supervision_and_optimizer_math_oracle()` (`thermoai/training_preflight.py`) to verify SE, NWD, Ignore-Mask, and Freeze-BN.
- **`VLM-BUG-01..07` (Critical/High — Full VLM Training Studio Closure):** Added `_vlm_env_has_package()` scanning isolated `<SOLARPV_HOME>/venv_vlm_lora` for `qwen_vl_utils`, `llamafactory`, and `unsloth`; wired `install_torch.py` + `bitsandbytes` into `VLMTrainingManager.install_lora_dependencies()` and `Install_VLM_LoRA_Components.bat` (added to `deployment.py` preflight); omitted LoRA keys when `finetuning_type == "full"`, set Windows `dataloader_num_workers=0`, added `trust_remote_code: true` to merge YAMLs, and auto-adapted `qwen3_vl` -> `qwen2_vl` on legacy LLaMA-Factory builds; closed PIL handles in `train_unsloth_qwen3vl_lora.py`; recorded `source_class` on false-positive SFT targets for per-class insights; used `terminate_process_tree()` on VLM cancel; and preserved `0` numeric inputs in `TrainVlmWorkspace` UI.
- **Next action:** Extract `HelioRise_v2.9.67.38_cp0004.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, run **Preflight Gate** (confirming the expanded 6-part Math Oracle passes), and start YOLO26m-OBB (`IR · 24GB Fast`) and Qwen3-VL training.

---

## Release `2.9.67.37` — 2026-12-20 (Live Epoch-1 Metrics Streaming, Stale-Server UI Guard, Windows `cache=disk` Fix & `<2.5h` 24GB GPU Preset)

- **Delivered archive:** `HelioRise_v2.9.67.37.zip`
- **Parent archive:** `HelioRise_v2.9.67.36.zip`
- **Parent SHA-256:** `ba28ee83d014c24d1e1c48f0c9a74b88e1ea2df9f2d9c65cc3ba6f3308581542`
- **Desired outcome:** Ensure launching `2.9.67.37` serves the updated UI rather than reusing an older background server or stale browser cache, stream batch progress and live training losses into the table and loss chart during Epoch 1, eliminate Windows `cache=disk` `[WinError 5]` and `replay_bank` `[Errno 2]` failures seen on WS14 RTX 4090, and provide a 1-click `<2.5h` 24GB GPU preset (`60` epochs, `Batch=16`, clean thermal hyperparameters).
- **Status:** `CHECKPOINT` (all `281` Python files AST/symtable/SQLite-timeout verified, strict full-bundle JS lexer & 0-missing-CSS verified across 32.8k lines, and `40` sandbox functional/preflight gates passed; live WS14 RTX 4090 run pending)

### Engineering Records (`2.9.67.37`)
- **`HR-37-UI-01..03` (Critical — Stale Port `8765` & Fast-Upgrade Package Sync):** Added `pip install --no-deps "%APP_DIR%"` to `[Fast Upgrade]` in `Launch_Solar_PV_Thermography_Detection_App.bat`; checked `version` / HTML `appVersion` in `run_api._probe_existing_instance()` so a minimized older server on port `8765` is not reused; added `?v=2.9.67.37` to browser launch URLs and `no-store` headers on `thermoai/routes/ui_root.py`.
- **`HR-37-MET-01..03` (High — Real-Time Epoch-1 Batch Progress & Live Loss Table/Chart):** Tracked `batch_in_epoch` and `len(train_loader)` via `on_train_epoch_start`/`on_train_batch_end` in `thermoai/yolo26_obb.py`, extracted named losses via `trainer.label_loss_items(trainer.tloss, prefix="train")` in `thermoai/training_live_metrics.py`, and rendered live in-progress epoch rows (`displayEpochs`) in both the Epoch Metrics table and Training/Validation Loss chart in `thermoai/web/index.html`.
- **`HR-37-TRN-01..05` (Critical — Windows `cache=disk` Crash Fix, Replay Protection & `<2.5h` Preset):** Overrode `cache="disk"` to `False` on Windows NTFS in `FolderMaskOBBTrainer.build_dataset()` (`thermoai/folder_supervision.py`); moved `update_replay_bank()` post-train (`thermoai/training_job_runner.py`) and protected active `train.txt` paths (`thermoai/training.py`); deduplicated identical remapped tile OBB rows (`thermoai/dataset_builder.py`); marked `Label_Smoothing` `legacy=True` and passed integer `imgsz` when square; added `ir_gpu_fast_2h` (`60` ep, `Batch=16`) + unsafe-setting reset banner (`thermoai/settings.py`, `thermoai/web/index.html`).
- **Next action:** Extract `HelioRise_v2.9.67.37.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, click **`IR · 24GB Fast (<2.5h · 60 ep · Batch 16)`** in **Train → Setup & Run**, click **Scan & Prepare**, and click **Start Training**.

---

## Release `2.9.67.36` — 2026-12-20 (End-to-End Supervision Mask & Stage-1 Technology Remapping Closure)

- **Delivered archive:** `HelioRise_v2.9.67.36.zip`
- **Parent archive:** `HelioRise_v2.9.67.35.zip`
- **Parent SHA-256:** `b8d67634725460c7b12f29065a708a43a83108575760c3a6650905d5edec1f4a`
- **Desired outcome:** Verify and close every remaining supervision-mask, Stage-1 technology-remapping, and registration bug across Make Dataset, Grayscale Mirroring, Canvas Annotation Export, Training/Replay, and Single/Batch Detection & Review exports with zero feature removals.
- **Status:** `CHECKPOINT` (all 280 Python files AST/symtable/SQLite-timeout verified, strict full-bundle JS lexer & 0-missing-CSS verified across 32.7k lines, and 33 sandbox functional/preflight gates passed; Windows 24 GB GPU runtime & `HR-P1..P4` field benchmarks pending on WS14)

### Engineering Records (`2.9.67.36`)
- **`HR-36-REM-01` (Critical — Single & Batch Detection Hybrid Pass-2 Target Class):** Wired `module_type` into `InferenceConfig` from `inference_job_runner.py` and `batch_detect_compare.py` so `detect_thermal_hotspot_proposals()` emits `cell_failure` (`21`) on Thin-Film sites and `hotspot` (`1`) on Poly/other sites.
- **`HR-36-REM-02` (Critical — Review Manual Missed Issues, Edits & Server Undo Parity):** Guarded `save_reviewed_missed_issue()` and `edit_detection_action()` against technology-excluded classes, persisted consolidated `train_cls_idx` identically in SQLite and `reviewed_missed_issues`/`reviewed_confirmed_positives` training tiles, and re-synced confirmed-positive feedback on `Server Undo` (`thermoai/routes/detection_actions.py`).
- **`HR-36-REM-03..04` (Critical — Canvas Annotation & Grayscale Mirror Label/YAML Mask Alignment):** Applied `consolidate_class_index_for_technology()` to `.txt` labels and `known_active_classes` in `export_dataset()` and `export_folder_dataset()` (`thermoai/annotation.py` + additive technology/consolidation controls in `CanvasAnnotatorView`), guarded `sync_confirmed_positive_feedback_for_detection()` against excluded classes, and updated `grayscale_dataset._rewrite_yaml()` so `consolidate_module_type` updates `module_type`, `known_absent_classes`, `remapped_absent_classes`, and `known_active_classes` in `data.yaml`.
- **`HR-36-REM-05..07` (High — Review YOLO Export, Replay Invariant & GPS-Prior Registration Gate):** Mapped `mixed` inference runs to training-safe `other` and remapped `.txt` labels in `export_reviewed_yolo_dataset_zip()` (`thermoai/routes/detection_exports.py`); enforced `known_absent_classes` subset invariant in `update_replay_bank()` (`thermoai/training.py`); and gated `OrthomosaicRegistrar.register()` global-overview fallback against camera GPS/POS coordinates (`thermoai/plugins/raw_frame_registration.py`).
- **Next action:** Extract `HelioRise_v2.9.67.36.zip` on WS14, run `Launch_Solar_PV_Thermography_Detection_App.bat`, press `Ctrl+F5`, and start the GPU YOLO26m-OBB training and batch orthomosaic runs.

---

## Release `2.9.67.35` — 2026-12-20 (Launcher, Batch Processing, Pretrained Training Transfer & Full-App Hardening)

- **Delivered archive:** `HelioRise_v2.9.67.35.zip`
- **Parent archive:** `HelioRise_v2.9.67.34.zip`
- **Parent SHA-256:** `ef5e1059c813bda99f2c68e69e2b35cc8532d67002a217260fc5d7629ae9a164`
- **Desired outcome:** Additive-only resolution (zero feature removals) of all launcher, batch processing, fresh-run training convergence, API confinement, `HR-P1` edge-crop/homography, SQLite timeout, and frontend CSS/state issues ahead of live workstation training and full-app demo.
- **Status:** `CHECKPOINT` (all sandbox static, AST/symtable, strict JS lexer, 0-missing-CSS, and 33 targeted functional/preflight gates passed; Windows 24 GB GPU runtime execution and real-flight `HR-P1..P4` benchmarks remain pending on WS14)

### Engineering Records (`2.9.67.35`)
- **`HR-35-LNCH-01..03` (High — Launcher & Preflight):** Filtered `WARNING:`/`DEPRECATION:` pip stderr banners in `thermoai/deployment.py:evaluate_pip_check_output()` so ignored `llamafactory`/`gradio` conflicts cannot trip `[4/6]`; gated `[Fast Upgrade]` in `Launch_Solar_PV_Thermography_Detection_App.bat` on `deployment_preflight.py --skip-pip-check` with automatic self-heal fallback; cleared `FAST_READY_MARKER` and printed `application.log` tail on startup failure; ensured `$StateDir` and `%INSTALL_DIR%` exist in `Resolve_Application_Folder.ps1` and `Install_Training_Components.bat`; pre-cached `yolo26m-obb.pt` in `Install_Training_Components.bat`; added `install_torch` and `tifffile` to `SolarPV.spec`. *Rollback:* Revert launcher/deployment hunks to `2.9.67.34`.
- **`HR-35-TRN-01..05` (Critical — Pretrained OBB Backbone Transfer & Training Stability):** Added `_resolve_or_download_pretrained_obb_weights()` in `thermoai/yolo26_obb.py`, recorded `pretrained_weights_path` in `heliorise_train_options`, and loaded it directly in `FolderMaskOBBTrainer.get_model()` (`thermoai/folder_supervision.py`) when `weights is None` so Ultralytics YAML-initialized `self.ckpt=None` runs never discard pretrained backbone weights; restricted `0`-epoch ignore warmup to same-`nc` (`41`-class) checkpoints; deduplicated nested feedback YAMLs and ordered primary colour datasets before grayscale mirrors in `thermoai/training.py`; copied `training.log` inside `finally:`; made `run_training_worker.py` heartbeats resilient (`continue` on transient errors). *Rollback:* Set `pretrained_backbone=False` or revert to `2.9.67.34`.
- **`HR-35-BAT-01..04` (High — Batch Detect & Make Dataset):** Added `_BATCH_EXCLUDED_DIRS` and `.building*` pruning plus guaranteed `finally: adapter.close()` VRAM release in `thermoai/batch_detect_compare.py`; removed 3 duplicate literal manifest keys in `thermoai/dataset_builder.py`; added `lastScannedBatchKeyRef` invalidation and >80 KB Make Dataset `<pre>` compaction in `thermoai/web/index.html`.
- **`HR-35-APP-01..05` (High — API, GIS `HR-P1`, SQLite & Full UI CSS):** Added `GET /api/v1/jobs` (`thermoai/routes/job_lifecycle.py`); confined desktop `export-onnx-zip` (`thermoai/routes/onnx_export.py`); added TTL + post-download cleanup for async dataset ZIPs (`thermoai/routes/dataset_build.py`); expanded `SOLARPV_INFERENCE_ONLY=1` and `/api/v1/train/preflight` parity (`thermoai/api.py`); clamped `HR-P1` pose-guided edge search windows and enforced `det > 0` + convex projected corner gates (`thermoai/plugins/raw_frame_registration.py`); set `timeout=30.0` on all remaining `sqlite3.connect()` calls; reset `ReviewPage` zoom/pan/polyDraft/page on site switch; injected all 21 remaining CSS utility classes (`0` undefined classes across the entire 32,500-line bundle).
- **Next action:** Extract `HelioRise_v2.9.67.35.zip` on WS14, launch `Launch_Solar_PV_Thermography_Detection_App.bat`, press `Ctrl+F5`, run **Preflight Gate** + **Start Training** in **Train → Setup**, and verify Epoch 1–5 loss drop with pretrained `yolo26m-obb.pt` backbone transfer.

---

## Release `2.9.67.34` — 2026-12-20 (Full-Width HiDPI Metrics Charts & Complete MetricsView CSS Coverage)

- **Delivered archive:** `HelioRise_v2.9.67.34.zip`
- **Parent archive:** `HelioRise_v2.9.67.33.zip`
- **Parent SHA-256:** `8413c407f3457aa3b09d7160cf07c03ff6ebf033f0cd4698cdb5a4baff0ff160`
- **Status:** `CHECKPOINT` (full-width stacked HiDPI Loss & Validation Quality charts with inline bar-swatch legends & hover values implemented, and all missing MetricsView CSS classes injected so mAP progress-bar tracks & cyan KPIs render cleanly; Windows GPU runtime & HR-P1..P4 remain open)

### Engineering Records (`2.9.67.34`)
- **`HR-34-MV-01` (Visual Parity & Chart Crispness):** Replaced the cramped 50/50 split charts with full-width stacked dark chart cards (`#070d19`, `270px` tall) using `devicePixelRatio` + `ResizeObserver` scaling, top horizontal line-swatch legends with live/hovered values, 2.5px curves, right-side endpoint labels, and interactive crosshair tooltips.
- **`HR-34-MV-02` (Zero Missing MetricsView CSS Classes):** Injected all 11 previously missing CSS utility classes (`bg-slate-800`, `bg-slate-900/80`, `bg-emerald-400`, `text-cyan-400`, `text-emerald-400`, `text-cyan-300/80`, `hover:bg-cyan-500/10`, `mb-2`, `text-[12.5px]`, `gap-x-4`, `gap-y-1.5`) plus explicit bar-track colors so classwise mAP@50 & mAP@50–95 horizontal bar tracks and bold cyan KPI numbers render cleanly.

---

## Release `2.9.67.33` — 2026-12-20 (Audit Patch Execution: BUG-01..BUG-13 + Frontend-to-API Contract Hardening)

- **Delivered archive:** `HelioRise_v2.9.67.33.zip`
- **Parent archive:** `HelioRise_v2.9.67.32.zip`
- **Parent SHA-256:** `cce136ce48cdfd103a1720d72c51707682e4f4c815371138fb9e8a709cbfa36a`
- **Status:** `CHECKPOINT` (all 13 verified training/supervision/runner defects BUG-01..BUG-13 and all Phase-3 frontend/API contract gaps resolved & guarded in sandbox; Windows 24 GB GPU fresh-run validation & HR-P1..P4 remain open)

### Completed Engineering Records (`2.9.67.33`)
- **`BUG-01` (P0):** Added first-class `reviewed_confirmed_positives` (`tp_root`) project-level lineage aggregation and validation in `thermoai/training_job_runner.py`.
- **`BUG-02` & `BUG-11` (P0/P2):** Unified `resolve_is_cuda_device()` in `thermoai/yolo26_obb.py`, replaced hardcoded `cuda_available=True` in `training_job_runner.py` with live `torch.cuda.is_available()` and clean `auto`→`cpu` fallback, and fixed `"auto"` / `","` FP16 handling in `predict_batch()`.
- **`BUG-03` (P0):** Added `pretrained_backbone: bool = True` and `_resolve_local_pretrained_obb_weights()` in `thermoai/yolo26_obb.py` so fresh runs transfer local `yolo26{scale}-obb.pt` backbone/neck weights into the 41-class model while keeping final classification heads fresh.
- **`BUG-04` & `BUG-05` (P1):** Added `technology_filter` to `YOLO26OBBConfig`, passed normalized `tech_filter` from `training_job_runner.py`, consolidated `classwise_metrics.json` inside `write_classwise_metrics()` (`training_live_metrics.py`), deduplicated `cw_sig` before disk writes, and eliminated duplicate `print()` log tables.
- **`BUG-06`, `BUG-07`, `BUG-13` (P1/P2):** Fixed 2D `(B, A)` stride indexing in `_NWDProbIoUBboxLoss` (`_align_nwd_stride_tensor`), persisted `heliorise_train_options` inside generated model YAMLs for DDP spawn workers (`_resolve_model_training_options`), guarded heavy `torch`/`ultralytics` top-level imports so `folder_supervision_manifest_path` works without torch, and froze BatchNorm once per epoch instead of every batch.
- **`BUG-08`, `BUG-09`, `BUG-10`, `BUG-12` (P1/P2):** Normalized `tech_filter` via `normalize_module_type()`, made replay leak-prevention scanning/hashing fail closed on validation errors and warn on unreadable files, deep-copied `settings.get()` before per-request overrides, and added POSIX case-variant `Data.yaml`/`Labels/`/`.TXT` resolution in `thermoai/training.py`.
- **Frontend-to-API Contracts (Phase 3):** Added 4th OBB `train/angle_loss` & `val/angle_loss` to `MetricsView` (chart, table, CSV), injected the 4 missing layout CSS classes (`0` missing across bundle), normalized `effective_status="paused"` in `subscribeJobLifecycle` & MCP `_job_summary`, and added `AbortController` + generation guards on Review Map tiles & CRS coordinate lookups.

---

## Release `2.9.67.32` — 2026-12-20 (Final Metrics Endpoint & Live-Hero Wiring Fix)

- **Delivered archive:** `HelioRise_v2.9.67.32.zip`
- **Parent archive:** `HelioRise_v2.9.67.31.zip`
- **Parent SHA-256:** `0c39442c434ec06e697233918037c7a92332426fde1180e6e9c6b889f0e260ae`
- **Status:** `CHECKPOINT` (100% of Metrics page endpoints verified against real backend routes, Live Hero banner decoupled from Follow live, and strict full-bundle JS lexer passed with 0 errors; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open)

### Engineering Records (`2.9.67.32`)

#### `HR-32-MV-01` — Fix Broken `/api/v1/jobs?` 404 Route & Decouple Live Hero Polling from `Follow live` (High)
- **Findings during full 115-endpoint UI-to-backend route audit on `v2.9.67.31`:**
  1. `MetricsView` ("Compare completed AI experiments") and `AiWorkspace` ("Use Latest Completed") called `GET /api/v1/jobs?kind=training`, which does not exist in FastAPI (`404`). Real route is `GET /api/v1/projects/{project_id}/jobs`.
  2. `MetricsView`'s `pollLive` returned early when `followLive === false`, hiding the **LIVE TRAINING** hero banner and **Jump to Live Run →** button whenever a user browsed an older run or clicked **Clear metrics**.
- **Change & rationale:** Added `fetchCompletedTrainingExperimentJobs()` using `GET /api/v1/system/integrations` -> `GET /api/v1/projects/{project_id}/jobs`, decoupled `globalLiveState` / `liveBanner` polling from `followLive` (while keeping run auto-switching gated by `followLive`), and propagated live status back to `TrainWorkspace` tab badges via `onLiveModeChange`.

---

## Release `2.9.67.31` — 2026-12-20 (HOTFIX Blank-Page JS Syntax Errors + Strict JS Lexer + Metrics Wiring & v2.9.59 Metrics Elements)

- **Delivered archive:** `HelioRise_v2.9.67.31.zip`
- **Parent archive:** `HelioRise_v2.9.67.30.zip`
- **Parent SHA-256:** `40b283628682cd099719e4b53435c6e99b61b79067fb2f0918b9cc9d7fe6a0bb`
- **Status:** `CHECKPOINT` (all 3 unescaped-newline JS syntax errors fixed and strictly verified across every `<script>` block, backend/UI metrics live/paused/sequential wiring fixed, and v2.9.59 Metrics UI elements added; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open)

### Engineering Records (`2.9.67.31`)

#### `HR-31-HOTFIX-01` — Fix Blank Dark Page Caused by 3 Unescaped Newlines in JS String Literals (Critical)
- **Reproduction:** Opening `http://127.0.0.1:8765` on `v2.9.67.30` showed an empty dark page (`image_3a0a3a.png`) because Chrome rejected the main `<script>` with `SyntaxError: Invalid or unexpected token`.
- **Root cause:** Three `.join("\n")` calls added in `v2.9.67.30` (`ReviewPage` VLM patterns, `RuntimeDockerView` hosted files, and `MetricsView` Epoch CSV) were written in non-raw Python strings, emitting literal newlines inside JS `"..."` strings, and the earlier lexer did not reject raw newlines inside single/double-quoted strings.
- **Change & rationale:** Fixed all 3 string literals to `.join("\n")` using raw Python strings and added `tests/test_v2_9_67_31_strict_js_syntax_and_metrics_wiring.py::test_zero_js_syntax_and_unescaped_newline_bugs_across_entire_bundle` to scan 100% of all `<script>` blocks strictly.

#### `HR-31-MV-01` — End-to-End Metrics Connection Audit Fixes & v2.9.59 Metrics UI Elements (High)
- **Findings & fixes:**
  1. `thermoai/training_worker_services.py`: Added `"paused": "running"` to `status_map` in `update_training_snapshot()` so paused worker state persists reliably.
  2. `thermoai/web/index.html`: Unified `isSequentialLivePayload()` & `isSequentialRunRecord()` across `TrainWorkspace` and `MetricsView` so preparing/paused/running sequential runs match `sequential_class_finetuning` before `stage_*` folders exist on disk.
  3. Added v2.9.59 Metrics UI elements additively: **LIVE TRAINING** hero banner with batch progress bar & `Jump to Live Run →`, `Standard Runs (N)` / `Sequential Runs (N)` quick-switch pills + status badge, `Clear metrics`, `Auto-delete runs > 12h`, and collapsible **Compare completed AI experiments** card in Standard Metrics.

---

## Release `2.9.67.30` — 2026-12-20 (Additive-Only v2.9.59 UI Regression Audit & Recovery)

- **Delivered archive:** `HelioRise_v2.9.67.30.zip`
- **Parent archive:** `HelioRise_v2.9.67.29.zip`
- **Parent SHA-256:** `78c2e8c2562dbf8d706b2e6d254c5e7fd630ccae1be5c2fd26b22ffb2e083bd5`
- **Baseline audited against:** `SolarPV_v2_9_59.zip` (`157` UI endpoints / `295` buttons)
- **Status:** `CHECKPOINT` (all 11 UI regressions from `SolarPV_v2_9_59.zip` restored additively with zero removals, mapping & training metrics verified wired end-to-end; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open)

### UI Regression Audit (`SolarPV_v2_9_59.zip` vs `HelioRise_v2.9.67.29.zip`) & Additive Fixes (`2.9.67.30`)

#### `HR-30-MAP-01` — Review Mapping & Inspector Regressions Restored (Additive Only)
- **Findings vs `v2.9.59`:** Main Review Map lacked the `Issues: On / Off` toggle, live click-to-read native CRS + WGS84 coordinates (`/api/v1/runs/{id}/tiles/{asset_id}/coordinates`), `+ Missed Training` (`/api/v1/detect/{id}/reviewed-missed-issues`), `Server Undo` (`/api/v1/detections/{id}/undo`), and `Compare Issue Patterns with VLM` (`/api/v1/detect/{id}/vlm-patterns`). Also `CanvasAnnotatorView` and `LabelInspectorView` accidentally collided on `insp.showBoxes`/`insp.showNames`.
- **Change & rationale:** Added all five Review controls without removing or replacing any existing button, and isolated `ann.showBoxes/ann.showNames` from `insp.showBoxes/insp.showNames`.

#### `HR-30-TRN-01` — Training Lifecycle, Metrics Wiring & Run Comparison Regressions Restored (Additive Only)
- **Findings vs `v2.9.59`:** `TrainSetupView`'s `Resume` button checked `jobStatus === "Paused"` even though `/api/v1/jobs/{id}/status` keeps `status="running"` and sets `phase="paused"`/`"pause_requested"`, causing Resume to fail after 3.5 s; `TrainSetupView` lost `activeJobId` on reload and lacked a `Metrics →` shortcut; `TrainWorkspace` lacked `LIVE` badges on Standard/Sequential Metrics tabs; `MetricsView` lacked `Epoch CSV`, `Copy Link`, and `Clear All` history; and `AiWorkspace` lacked the `Compare Selected Runs` (`/api/v1/train/ai/experiments/compare`) UI.
- **Change & rationale:** Fixed Pause/Resume phase detection (`isPausedState`), added live-job auto-reattach on reload, wired `Metrics →` + `LIVE` tab badges, added `Epoch CSV` / `Copy Link` / `Clear All`, and added the ranked **Compare Selected Runs** panel in `AiWorkspace`.

#### `HR-30-PAR-01` — Persistent AI/VLM Chat History, Make Dataset Handoff & Hosted Files Restored (Additive Only)
- **Change & rationale:** Added automatic conversation history hydration (`/api/v1/train/ai/conversation/{id}`, `/api/v1/vlm/conversation/{id}`) + VLM `Clear` (`/clear`), MCP `Copy install command`, `MakeDatasetView` `Use in Train →` handoff, and `RuntimeDockerView` `Hosted Workspace Files` (`/api/v1/hosted/files`).

---

## Release `2.9.67.29` — 2026-12-20 (Standard & Sequential Training Metrics Wiring Audit & Bold Visual Overhaul)

- **Delivered archive:** `HelioRise_v2.9.67.29.zip`
- **Parent archive:** `HelioRise_v2.9.67.28.zip`
- **Parent SHA-256:** `8578e4ee4f9ee3178ebe81131f9e83a65ee5f0e7dccd73d2364e405f8b996536`
- **Status:** `CHECKPOINT` (Standard & Sequential Metrics wiring defects fixed and bold epoch table, value-annotated charts, Sequential Stage View, and interactive class-filtered mAP implemented & verified; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open)

### Engineering Records (`2.9.67.29`)

#### `HR-29-MV-01` — Fix Standard vs. Sequential Metrics Wiring & Stage Auto-Follow Defects (High)
- **Root causes found during wiring audit:**
  1. `TrainWorkspace` rendered `MetricsView` without a `key` per mode, and `MetricsView` used shared `metrics.selectedRunName` / `metrics.hideZero` keys for both Standard and Sequential—allowing a Standard run to remain visible on the Sequential page.
  2. `/api/v1/train/live-metrics` polling auto-selected any active run regardless of whether `live.metrics.is_sequential` matched `mode`.
  3. Sequential mode's default `stageIdx === -1` merged cumulative epochs across stages instead of auto-following the active/latest stage's native `Epoch 1..N`, and switching stages triggered redundant `/api/v1/train/metrics` fetches despite all `stages[]` already being loaded.
  4. `normalizeEpochRows()` dropped `time`, `train/dfl_loss`, `val/cls_loss`, `val/dfl_loss`, and `recall` was omitted from the Validation Quality chart.
- **Change & rationale:** Keyed `MetricsView` by `metrics-${subTab}`, scoped persisted keys to `metrics.std.*` / `metrics.seq.*`, gated live-metrics auto-selection on `liveIsSeq === isSeq`, cached `metricsDoc` in state for instant stage switching, and parsed all 12 epoch columns.

#### `HR-29-MV-02` — Bold Metrics UI Elements Across Both Standard & Sequential (High)
- **Change & rationale:** Added **SEQUENTIAL STAGE VIEW** (stage dropdown, `Auto-follow Active`, native `Epoch 1..N`, `S1..SN` pills, `Stage Summary` comparison table), live run path & `• LIVE batch` telemetry readout, scrollable **EPOCH METRICS · LIVE UPDATES** table above the charts, 6-series **TRAINING / VALIDATION LOSS** and 4-series **VALIDATION QUALITY** charts with live value pills + right-side endpoint labels + interactive hover crosshair tooltip, and **CLASSWISE ACCURACY LOG & CLASS-FILTERED MAP** with per-class checkboxes, dynamic 4 KPI cards (`SELECTED MAP@50`, `SELECTED MAP@50–95`, `SELECTED PRECISION`, `SELECTED RECALL`), `Classes with instances / All evaluated / Clear / Export CSV`, sort dropdown, `IMAGES` column, and color progress bars—retaining every existing Run ZIP, Train Log, Accuracy Log, Share, Delete, and Prune control.

---

## Release `2.9.67.28` — 2026-12-20 (Run Comparison Documentation, Universal Settings Persistence & Sync, Full-App Efficiency & HR-P1 Gate Diagnostics)

- **Delivered archive:** `HelioRise_v2.9.67.28.zip`
- **Parent archive:** `HelioRise_v2.9.67.27.zip`
- **Parent SHA-256:** `39bde847547a0792e67fdec96c9d114016fa795456638819d7084d0691e6f075`
- **Status:** `CHECKPOINT` (75+ UI settings persisted & synced across all pages, `TrainSetupView` `techFilter` TDZ crash fixed & guarded, SQLite/UI efficiency applied, and HR-P1 homography gate diagnostics + tests added; M1 real-image flight validation and Priorities P1–P4 on Windows GPU remain open)

### How Comparison Between Two Runs Works
1. **Training Run Comparison (`POST /api/v1/train/ai/experiments/compare` → `thermoai/ai_training.py:compare_validation_runs`):** Compares `2` to `12` completed training jobs launched from a saved AI experiment plan. Every compared job must share the exact same `dataset_fingerprint`, have `validation_image_count >= 1`, and have a verified `best.pt` (`model_id`, `model_path`, `model_sha256`). Runs are ranked descending by `(mAP50-95, mAP50, precision, recall)`, returning `ranking` and `recommended_candidate` (`deployment_allowed: false` so model promotion requires explicit approval).
2. **VLM A/B Model Comparison (`POST /api/v1/vlm/compare` → `thermoai/vlm_service.py`):** Evaluates two VLM model tags (e.g., `qwen3-vl:8b-instruct` vs `qwen3-vl:32b-instruct`) model-first (avoiding VRAM thrash) on the same detection crops and reports `avg_latency_ms`, `bbox_2d_emission_rate`, `human_qa_agreement`, and `inter_model_agreement_count`.

### Engineering Records (`2.9.67.28`)

#### `HR-28-UI-01` — Fix `TrainSetupView` `techFilter` TDZ Crash & Add Permanent 110-Function TDZ Static Guard (Critical)
- **Root cause:** In `v2.9.67.27`, `useEffect(() => { setScanData(null); }, [..., techFilter, ...])` appeared on L12143 before `const [techFilter, setTechFilter]` on L12156, triggering a `ReferenceError` TDZ crash on mount.
- **Change & rationale:** Moved `techFilter` declaration above the effect and added `test_zero_temporal_dead_zone_bugs_across_all_react_components` scanning every React component in `thermoai/web/index.html`.

#### `HR-28-SYNC-01` — Universal Reload-Safe Settings Persistence & Live Cross-Page Sync (High)
- **Change & rationale:** Implemented `usePersistedState(key, fallback)`, `_uiStateListeners`, `hydrateServerUiStateValues()`, and cross-tab `window.addEventListener("storage", ...)` in `thermoai/web/index.html`; migrated 75+ settings across all workspace pages (`MakeDatasetView`, `LabelInspectorView`, `DetectPage`, `ReviewPage`, `TrainVlmWorkspace`, `VlmFinetuneView`, `VlmEvalRunsView`, `VlmDeployView`, `TrainSetupView`, `MetricsView`, `NegativeSamplesView`, `ExportOnnxView`, `AiVlmSidebar`, `App`) to `usePersistedState`; and wired `TrainingParamsView` (`saveTrainField`, `applyPreset`, `resetDefaults`) and `SchemaSettingsView` (`saveField`) to `publishServerSettings()` + `saveLocal()` so Settings, Parameters, Detect, Train, and Make Dataset stay synchronized across reloads and tabs.

#### `HR-28-PERF-01` — Full-App Local Efficiency Without Regressions (High)
- **Change & rationale:** Added SQLite `PRAGMA temp_store=MEMORY` and `PRAGMA cache_size=-16384` (16 MiB page cache) in `thermoai/store.py`; passed `isActiveTab` to `DetectPage` to pause hidden-tab batch polling; and memoized VLM status & comparison JSON strings (`cmpResultText`, `vlmStatusText`) with `useMemo`.

#### `HR-28-P1-01` — HR-P1 Raw-Frame Registration Geometric Failure Diagnostics & Regression Fixtures (In Progress)
- **Change & rationale:** Enhanced `_estimate_homography_from_pairs()` in `thermoai/plugins/raw_frame_registration.py` to emit exact `failed_checks` diagnostics (`inliers`, `inlier_ratio`, `median_reproj_px`, `hull_coverage`, `spread_x`, `spread_y`) without relaxing any quality threshold, and added deterministic valid, 1D-collinear repetitive-grid, and low-coverage corner regression tests in `tests/test_v2_9_67_28_persistence_sync_perf_and_hr_p1.py`.

---

## Release `2.9.67.27` — 2026-12-20 (Scrollable Log Windows, Include Grayscale Mirrors Toggle & Local Lag Reduction)

- **Delivered archive:** `HelioRise_v2.9.67.27.zip`
- **Parent archive:** `HelioRise_v2.9.67.26.zip`
- **Parent SHA-256:** `c31a51740162abf8563c42388379a18df36154cd2f7a8a8b18358ba2aa62beb3`
- **Status:** `CHECKPOINT` (all 10 missing static CSS height/max-height classes + `<pre>` scrollbars fixed, leak-free `include_grayscale_mirrors` toggle wired end-to-end, and local backend/UI scanning & polling lag resolved; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open)

### Engineering Records (`2.9.67.27`)

#### `HR-27-UI-01` — Make All Log & JSON Windows Scrollable (High)
- **Reproduction:** Screenshot `image_383540.png` showed `TrainSetupView`'s `scanData` JSON `<pre>` growing past the viewport bottom and right edge without vertical or horizontal scrollbars.
- **Root cause:** `thermoai/web/index.html` bundles a pre-compiled static Tailwind `<style>` block; ten height/max-height classes added later (`h-[180px]`, `h-[460px]`, `max-h-32`, `max-h-44`, `max-h-56`, `max-h-64`, `max-h-[230px]`, `max-h-[62vh]`, `max-h-[90vh]`, `min-h-screen`) were completely absent from `<style>`, and `Panel` `<section>` lacked `min-w-0`.
- **Change & rationale:** Injected all 10 missing utility classes into `<style>`, enforced `max-width: 100%; overflow: auto !important; overscroll-behavior: contain; scrollbar-gutter: stable` + styled 8px scrollbars on `<pre>` log windows, and added `min-w-0` to `Panel`.

#### `HR-27-GS-01` — Add Leak-Free `Include Grayscale Mirrors (gray scale/)` Toggle to Training Data (High)
- **Change & rationale:** Added `include_grayscale_mirrors: bool = False` across `PrepareDatasetRequest`, `TrainRequest`, `prepare_virtual_dataset()`, `run_production_training_preflight()`, `/api/v1/train/prepare`, `/api/v1/train/preflight`, `training_job_runner.py`, and `TrainSetupView` (**Include Grayscale Mirrors (`gray scale/`) in training data** switch). Grayscale mirrors are kept strictly aligned with the training split (never leaking a validation holdout site or image into training across `testing_dataset`, `source_folder`, or `image` splits).

#### `HR-27-PERF-01` — Eliminate Local Scanning & UI Lag Without Regressions (High)
- **Root causes identified:**
  1. `thermoai/training.py` hashed 100% of validation images single-threaded unconditionally (`val_shas = {_hash_image_file(vp): ...}`) even when zero training images matched those byte sizes.
  2. `_inspect_training_image_modes()` opened every PNG sequentially via Pillow.
  3. `_is_issue_geojson()` in `thermoai/dataset_builder.py` ran full `json.loads()` on multi-MB Master GeoJSONs during directory walks.
  4. `TrainSetupView` re-ran `JSON.stringify(scanData, null, 2)` on every keypress, `saveLocal()` fired redundant `PUT /api/v1/ui-state` calls for unchanged primitives, hidden tabs (`MetricsView`, `TrainSetupView`, `TrainVlmWorkspace`) kept polling in the background, and `api.py` served 1.4 MB HTML + large JSON payloads uncompressed.
- **Change & rationale:** Switched SHA-256 leak checking to size-first intersection + parallel `@lru_cache(maxsize=65536)` hashing (`0` file reads when byte sizes don't overlap); added 26-byte PNG IHDR fast header mode inspection + parallel scanning; added 4 KB fast peek in `_is_issue_geojson()`; enabled `GZipMiddleware(minimum_size=2048)` in `api.py`; memoized `scanDataText` with `useMemo` and auto-invalidated stale `scanData` on config change; paused hidden/background-tab polling via `isActiveTab` & `document.hidden`; and skipped no-op writes in `saveLocal()`.

---

## Release `2.9.67.26` — 2026-12-20 (In-Bounds GeoJSON Dedup, Master GeoJSON UI & Grayscale Mirror Guards)

- **Delivered archive:** `HelioRise_v2.9.67.26.zip`
- **Parent archive:** `HelioRise_v2.9.67.25.zip`
- **Parent SHA-256:** `9741d0cfe174c578607f8783e0f93ad8ede62d3519ce6614424921a7c26fd4b2`
- **Status:** `CHECKPOINT` (in-bounds GeoJSON deduplication, Master GeoJSON Make Data UI + empty-block skip, undeclared `setUserTouchedTrainTile` fix, and co-located grayscale mirror duplicate guards verified in sandbox; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open)

### Engineering Records (`2.9.67.26`)

#### `HR-26-MD-01` — In-Bounds GeoJSON Deduplication & Same-Named Orthomosaic Disambiguation (High)
- **Expected behavior:** Two different orthomosaics sharing the same filename (e.g., `Orthomosaic.tif`) with different GeoJSONs must both build without false duplicate errors. A single Master GeoJSON covering multiple orthomosaics must ignore out-of-bounds defects, use only in-bounds defects per orthomosaic, and cleanly skip blocks containing zero defects.
- **Root cause:** `build_dataset_from_geojson()` rejected any existing `final_dir` solely by `tif.stem` (`FileExistsError`), had no in-bounds GeoJSON content fingerprint (`in_bounds_geojson_sha256`), and raised `DatasetBuildError` when a Master GeoJSON block contained zero in-bounds features.
- **Change & rationale:** Added `_compute_in_bounds_geojson_sha256()` (canonical rounded world-coordinate hash), `_read_existing_dataset_manifest()`, and `_build_unique_dataset_name()` in `thermoai/dataset_builder.py`; stamped `issue_geojson_sha256`, `in_bounds_geojson_sha256`, and `skipped_outside_raster` into `export_manifest.json`; added `allow_empty_in_bounds` and thread-safe `duplicate_geojson_registry` skipping true duplicate in-bounds GeoJSON defect sets; and pre-disambiguated colliding `dataset_name`s inside `build_datasets_from_folder()`.

#### `HR-26-UI-01` — Master GeoJSON Field in Make Dataset Batch Folder UI & `setUserTouchedTrainTile` Fix (High)
- **Change & rationale:** Exposed the existing `folderMasterGeojson` state in `MakeDatasetView` (`#mdMasterGeo` input + Browse button) when `mode === "folder"`, and fixed the undeclared `setUserTouchedTrainTile(true)` call (`ReferenceError` when changing Tile Profile) to `setUserTouchedTiling(true)`.

#### `HR-26-GS-01` — Grayscale Mirror Metadata & Co-Located Duplicate Guard (Medium)
- **Finding:** `gray scale/` exclusion in `training.py` (`EXCLUDED_DIRS`) is intentional so training on `Datasets/` does not double-count mirrors while selecting `Datasets/gray scale/` directly trains on grayscale. However, a mirror placed directly beside its color source (e.g., `Datasets/poly/site_a_dataset_gray`) had no metadata marker and could collide with byte-identical already-grayscale source tiles across train/val.
- **Change & rationale:** Stamped `is_grayscale_mirror: true` and `mirror_source_dataset` in `_rewrite_yaml()` and `_rewrite_manifest()` (`thermoai/grayscale_dataset.py`), updated `discover_dataset_yamls()` (`thermoai/training.py`) to skip co-located mirrors only when their color source is also discovered under a non-grayscale root, and clarified the SHA-256 leakage hint.

---

## Release `2.9.67.25` — 2026-12-20 (Line-by-Line UI & Crash-Vector Hardening)

- **Delivered archive:** `HelioRise_v2.9.67.25.zip`
- **Parent archive:** `HelioRise_v2.9.67.24.zip`
- **Parent SHA-256:** `a72d86a231d28d1a561769b584c6c73d4b0377243aa330152b207245c4969259`
- **Status:** `CHECKPOINT` (line-by-line audit of all 14,800+ JS lines across 110 functions + startup/dataset modules completed and hardened; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open on local workstation)

### Engineering Records (`2.9.67.25`)

#### `HR-25-UI-01` — 4-Zone `PanelErrorBoundary` Isolation with `resetKey` Auto-Recovery (High)
- **Expected behavior:** Any render error in a workspace tab, modal dialog, sidebar, or corrupted cached preference must remain isolated with 1-click **Retry** and **Reset UI Cache**, and automatically clear when the operator switches sub-tabs or closes the modal/sidebar.
- **Change & rationale:** Wrapped root `<App />`, every open workspace tab (`resetKey: tab.id + ':' + tab.subTab`), `AiVlmSidebar` (`resetKey: sidebarOpen + ':' + currentPage`), and the 6-modal dialog group in `PanelErrorBoundary`, adding `componentDidUpdate(prevProps)` auto-reset and `clearCachedUiPreferences()` (preserving `tpai.hosted_token`).

#### `HR-25-UI-02` — Safe `hasLocal()` / Type-Coercing `loadLocal()` & Removal of Raw `solarpv.*` `localStorage` Calls (High)
- **Root cause:** Five component sites called raw `localStorage.getItem("solarpv.*")` outside `try/catch` (wrong key prefix vs `tpai.` and vulnerable to browser storage `SecurityError`), and `loadLocal()` returned uncoerced JSON values capable of crashing `.trim()` / `.toFixed()` callers.
- **Change & rationale:** Added `hasLocal(key)` and `coerceLocalType(val, fallback)` inside `loadLocal()`, plus non-array object validation on `/api/v1/ui-state` hydration.

#### `HR-25-UI-03` — Line-by-Line String, Array, JSX-Child, Port & Error-Handler Hardening Across All 110 JS Functions (High)
- **Findings resolved during line-by-line pass (`L1`–`L14,800`):**
  1. Replaced every `(x || []).map/filter/find/slice/length` non-array fallback across `loadInferenceJobForReview`, `NativeTileModal`, `LabelInspectorView`, `DetectPage`, `ReviewPage`, `RuntimeDockerView`, `VlmRagView`, `TrainSetupView`, `MetricsView`, and `TrainingParamsView` with `asArray(...)` (`0` remaining `(x || [])` hazards).
  2. Guarded nullable/numeric string methods (`String(selectedBox?.id ?? "").startsWith("man-")`, `Boolean(activeJobId)` crop fetch guard preventing `/api/v1/detect/null/...`, `String(d.id ?? "").toLowerCase()` & `String(d.class_name ?? "").toLowerCase()` in Review search, `String(p.name/id ?? "")` in Projects filter, `String(c.name ?? "")` in Annotate class search, `String(it.image / fl.image / zip_path ?? "").split(...)` in Label Inspector & ONNX Export).
  3. Wrapped dynamic JSX children and `notify()` toast messages (`connStatus`, `pa.title/summary/status`, `r.error`, `r.status_message`, `fl.reason`, `s.summary`, `ep.summary`, `verdict_summary`, `statusMsg`, `st?.error`) in `toText(...)` to prevent React Error #31 (`Objects are not valid as a React child`).
  4. Fixed hardcoded `http://127.0.0.1:8000` cURL generator in `EndpointsCatalogView` to use `window.location.origin` (fallback `http://127.0.0.1:8765`), extracted JSON error `detail` in `uploadChatAttachment()`, guarded `liveBanner.batch.losses` against array/null values, and converted every bare `e.message` in `.catch(...)` handlers to optional-chained `e?.message`.
  5. Updated `docs/AUDIT_COVERAGE.tsv` to record `reviewed_v2.9.67.25` for the line-audited modules.

---

## Release `2.9.67.24` — 2026-12-20

- **Delivered archive:** `HelioRise_v2.9.67.24.zip`
- **Parent archive:** `HelioRise_v2.9.67.23.zip`
- **Parent SHA-256:** `d6b36fea809f61714998ae7f678945242a5f6859de369f196f8a51727d47c4c0`
- **Status:** `CHECKPOINT` (AI/VLM top-bar blank-screen crash fixed, Make Data ↔ Training parallel execution unlocked, local desktop post-build `.zip` skipped, and multi-GB tiling I/O accelerated; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open)

### Engineering Records (`2.9.67.24`)

#### `HR-24-UI-01` — Fix `AiVlmSidebar` React Hooks Order Crash & Add `PanelErrorBoundary` (Critical)
- **Expected behavior:** Clicking **AI / VLM** in the top bar toggles the right-hand **AI Advisor / VLM Review** sidebar smoothly from any workspace tab without unmounting the UI.
- **Reproduction:** Clicking **AI / VLM** in `v2.9.67.23` immediately replaced the entire `#root` view with a blank dark `#0b1120` screen.
- **Root cause:** Inside `AiVlmSidebar` (`thermoai/web/index.html`), `const watchAction = useActionJobs(notify);` (2 hooks) and `const acting = import_react.useRef(new Set());` (1 hook) were placed **after** `if (!open) return null;`. On initial mount (`open=false`), `AiVlmSidebar` executed 11 hooks and returned `null`; on click (`open=true`), it executed 14 hooks, causing React 19 to throw `Error: Rendered more hooks than during the previous render` and unmount the root tree.
- **Affected paths:** `thermoai/web/index.html`, `tests/test_ui_hooks_and_makedata_parallel.py`.
- **Change & rationale:** Moved `useActionJobs(notify)` and `useRef(new Set())` above `if (!open) return null;`, wrapped `AiVlmSidebar` in a `PanelErrorBoundary` class component with inline **Retry / Close** recovery, and added an automated static AST/lexer guard verifying zero React components or custom hooks across the 50+ functions in `web/index.html` call hooks after an early return.
- **Rollback:** Revert `thermoai/web/index.html` to `HelioRise_v2.9.67.23.zip` (not recommended due to crash).

#### `HR-24-MD-01` — Full Parallel Execution of Make Data Alongside Training & Inference (High)
- **Change & rationale:** Removed reciprocal `HTTP 409` / `DatasetJobBusy` blocks between `dataset` and `training` across `thermoai/api.py`, `thermoai/dataset_jobs.py`, and `thermoai/routes/dataset_build.py`, while applying a polite `<=4` CPU thread cap during active GPU Training or Inference runs.

#### `HR-24-MD-02` — Skip Local Desktop Post-Build `.zip` Compression & Accelerate Multi-GB Tiling I/O (High)
- **Change & rationale:** Skipped post-build `cache/dataset_exports/dataset_<id>.zip` compression on local desktop sessions (`self.allowed_root is None`); replaced full-file `sha256_file` on `>64 MiB` GeoTIFFs with `<5 ms` sampled SHA-256 (`_fast_orthomosaic_digest`); cached `_load_geojson()`; made `_build_raster_valid_interior_mask()` lazy, single-pass, and corner-probed; added thread-local Rasterio window readers + OpenCV PNG encoding + fast `IHDR`/`IEND` validation; and updated the Make Dataset button to display live phase/tile progress instead of `"Submitting…"`.

---

## Release `2.9.67.23` — 2026-12-20

- **Delivered archive:** `HelioRise_v2.9.67.23.zip`
- **Parent archive:** `HelioRise_v2.9.67.22.zip`
- **Parent SHA-256:** `5775a6a6f8e7cab5be979d346ac78259e39fa560d8506607445fd4183cfa8595`
- **Status:** `CHECKPOINT` (WS14 `mcp 1.30.0` / `pydantic 2.10.6` conflict and all sibling cross-extra upgrade/remediation traps resolved and verified in sandbox; Windows workstation startup confirmation and Priorities P1–P4 remain open)

### Engineering Records (`2.9.67.23`)

#### `HR-23-DEP-01` — Cross-Extra Shared Floor Alignment (`pydantic`, `PyJWT`, `anyio`, `httpx`) (High)
- **Expected behavior:** Upgrading HelioRise inside an existing persistent `venv` where `mcp>=1.30.0,<2` (or `runtime`/`test` extras) is present must upgrade all shared transitive packages to versions compatible with every HelioRise component.
- **Reproduction:** On WS14, `HelioRise_v2.9.67.22` passed the `llamafactory`/`gradio` filter, installed `drone-thermoai-engine-2.9.67.22`, and failed `deployment_preflight.py --pip-check-only` at `Launch_Solar_PV_Thermography_Detection_App.bat:167` with: `mcp 1.30.0 has requirement pydantic<3.0.0,>=2.11.0; python_version < "3.14", but you have pydantic 2.10.6.`
- **Root cause:** `[project].dependencies` in `pyproject.toml` declared `"pydantic>=2.6,<3"` and `"PyJWT>=2.8,<3"` (and omitted `"anyio>=4.5,<5"`), so `pip install --upgrade` (default `only-if-needed`) kept `pydantic 2.10.6` while `mcp 1.30.0` required `pydantic>=2.11.0,<3.0.0`, `pyjwt>=2.15.0`, `anyio>=4.5`, and `httpx>=0.27.1`. Furthermore, `Launch_Solar_PV_Thermography_Detection_App.bat:194` and `Install_MCP_Components.bat:66` had a `--no-deps` fallback (`pip install --force-reinstall --no-deps "mcp>=1.28,<2"`) capable of installing `mcp 1.30.0` without upgrading `pydantic`.
- **Affected paths:** `pyproject.toml`, `Launch_Solar_PV_Thermography_Detection_App.bat`, `Install_MCP_Components.bat`, `install_torch.py`.
- **Change & rationale:** Raised `[project].dependencies` floors to `pydantic>=2.11.0,<3`, `PyJWT>=2.15.0,<3`, and `anyio>=4.5,<5` (and `httpx>=0.27.1,<1` in `test`/`runtime`); eliminated `--no-deps` from MCP installation paths; updated MCP version probes to `>=1.30.0,<2` plus full `importlib.metadata.requires('mcp')` specifier verification; and bumped `RUNTIME_DEPS_REV=9` so cached v8 markers re-validate cleanly.
- **Rollback:** Revert to `HelioRise_v2.9.67.22.zip`.

#### `HR-23-DEP-02` — Co-Installed Extra Unification, Scoped `--extras`, and `--heal` Auto-Remediation (High)
- **Expected behavior:** Step `[4/6]` must solve core runtime (`raster,image,%ORT_EXTRA%`) together with already-installed optional extras (`mcp`, `vector`), repair any stale transitive requirements on installed HelioRise packages automatically, and never abort core server startup over unrequested optional extras before `:auto_*` stages run.
- **Affected paths:** `thermoai/deployment.py`, `Launch_Solar_PV_Thermography_Detection_App.bat`, `Install_*.bat`, `tests/test_pip_consistency_and_vlm_isolation.py`.
- **Change & rationale:** `Launch_Solar_PV_Thermography_Detection_App.bat` now dynamically includes already-installed `mcp` and `vector` extras in `RUNTIME_EXTRAS`; `thermoai/deployment.py` adds `--extras` blocking-closure scoping (`CORE_RUNTIME_EXTRAS` default for `run_preflight`) and `--heal` PEP 508 requirement extraction/remediation (`extract_pip_conflict_remediations`), wired across all seven `.bat` scripts.
- **Evidence:** `tests/test_pip_consistency_and_vlm_isolation.py` (`6/6` guard tests PASS) + `44` total verification checks PASS (`0` failed).
- **Next action:** Run `Launch_Solar_PV_Thermography_Detection_App.bat` from `HelioRise_v2.9.67.23.zip` on WS14 to confirm `pydantic` upgrades to `>=2.11.0` and server starts cleanly, then continue Priority 1 (`HR-P1`: M1 raw-frame registration rejected indices `0, 799, 899, 1099`).

---

## Release `2.9.67.22` — 2026-12-20

- **Delivered archive:** `HelioRise_v2.9.67.22.zip`
- **Parent archive:** `HelioRise_v2.9.67.22-verification.zip`
- **Parent SHA-256:** `8434d590a2f202020ff23977bd93d535342ff9001b573498a48b2bc11c47ce32`
- **Source revision:** `codex/solar-pv-2.9.67.22` (`395db2d`)
- **Status:** `CHECKPOINT` (scoped dependency fix, VLM LoRA isolation, and single-ZIP collation verified in sandbox; Windows GPU/Rasterio runtime and Priorities P1–P4 remain open on local workstation)

### Desired User Outcome & Requirement Checklist
- [x] **HR-22-DEP-01:** Resolve `Launch_Solar_PV_Thermography_Detection_App.bat` startup failure (`:installfail`) reported in `runtime_dependencies_install.log` when `llamafactory 0.9.3` (`numpy<2.0.0`) and `gradio 5.31.0` (`pillow<12.0,>=8.0`) coexist in the shared `venv` alongside HelioRise's `numpy 2.2.6` and `Pillow 12.3.0`.
- [x] **HR-22-DEP-02:** Prevent future `Install_VLM_LoRA_Components.bat` or in-app VLM LoRA installs from downgrading `numpy`/`Pillow` inside HelioRise's primary `%INSTALL_DIR%\venv`.
- [x] **HR-22-COL-01:** Collate `Gemini_Carbon_Prompt.md`, `HelioRise_Pending.md`, and all six required root tracking files into a single clean versioned ZIP (`HelioRise_v2.9.67.22.zip`, with checkpoint suffixes removed everywhere per user directive) so no extra files need to be uploaded on subsequent turns.
- [ ] **HR-P1..P4:** HelioRise pending priorities from `docs/HelioRise_Pending.md` (M1 raw-frame registration rejected indices `0, 799, 899, 1099`; real detector remapping/coordinate persistence; Windows Rasterio native diagnostic & GPU run validation; supervision mask & VLM/Advisor benchmarking).

### Engineering Records

#### `HR-22-DEP-01` — Scoped Runtime `pip check` in Launcher, Component Installers & Preflight (High)
- **Expected behavior:** `Launch_Solar_PV_Thermography_Detection_App.bat` and `Install_*.bat` must fail closed if `drone-thermoai-engine` or any direct/transitive HelioRise dependency has a broken requirement, while not aborting startup over unrelated third-party metadata pins (`llamafactory`, `gradio`) present in an existing workstation `venv`.
- **Reproduction:** `runtime_dependencies_install.log` on WS14 showed `pip install --upgrade "%APP_DIR%[raster,image,cuda]"` succeeded (`Successfully installed drone-thermoai-engine-2.9.67.22`), after which unscoped `"%PYTHON%" -m pip check` at `Launch_Solar_PV_Thermography_Detection_App.bat:167` (and `:158`, `:224`) exited `1` due to `llamafactory 0.9.3` (`numpy<2.0.0` vs `2.2.6`) and `gradio 5.31.0` (`pillow<12.0` vs `12.3.0`), jumping to `:installfail`.
- **Root cause:** Raw `python -m pip check` validates every distribution in `site-packages` globally rather than scoping to `drone-thermoai-engine` and its dependency closure.
- **Affected paths:** `thermoai/deployment.py`, `Launch_Solar_PV_Thermography_Detection_App.bat`, `Install_Advanced_Localization_Components.bat`, `Install_MCP_Components.bat`, `Install_Module_Vector_Components.bat`, `Install_ONNX_CUDA_Components.bat`, `Install_ONNX_DirectML_Components.bat`, `Install_Training_Components.bat`, `tests/test_pip_consistency_and_vlm_isolation.py`.
- **Change & rationale:** Added PEP 503/508 transitive dependency closure resolution (`heliorise_managed_distributions`, including a pure-stdlib TOML fallback for Python 3.10 environments without `tomli`), deterministic conflict evaluation (`evaluate_pip_check_output`, `check_pip_consistency`), and `--pip-check-only` CLI mode to `thermoai/deployment.py`. Wired all seven `.bat` scripts and `run_preflight()` to use this scoped check. Unparseable lines or conflicts involving any HelioRise-managed package still fail closed (`rc=1`).
- **Evidence:** `tests/test_pip_consistency_and_vlm_isolation.py` (`4/4` guard tests PASS) + `subprocess::deployment_preflight.py --pip-check-only` (`rc=0`).
- **Risk & rollback:** Low risk; revert `thermoai/deployment.py` and `.bat` call sites to `HelioRise_v2.9.67.22-verification.zip` if strict whole-venv `pip check` is desired on a clean single-purpose venv.

#### `HR-22-DEP-02` — Sidecar Virtual Environment (`venv_vlm_lora`) for VLM LoRA Fine-Tuning (Medium)
- **Expected behavior:** Installing LLaMA-Factory (`llamafactory`, `gradio`) for optional Qwen3-VL LoRA fine-tuning must not downgrade `numpy` (`<2.0`) or `Pillow` (`<12.0`) in `%INSTALL_DIR%\venv`.
- **Affected paths:** `Install_VLM_LoRA_Components.bat`, `Install_Application_Source.ps1`, `thermoai/vlm_trainer.py`.
- **Change & rationale:** Updated `Install_VLM_LoRA_Components.bat` and `VLMTrainerService.install_lora_dependencies()` to provision `%INSTALL_DIR%\venv_vlm_lora` (`app_home / "venv_vlm_lora"`), updated `resolve_lora_trainer_command()` to search `venv_vlm_lora` first while retaining fallback lookup in the active `venv`/`PATH`, and excluded `venv_vlm_lora` from `Install_Application_Source.ps1` source-tree copies.
- **Rollback:** Remove `%INSTALL_DIR%\venv_vlm_lora` and restore `Install_VLM_LoRA_Components.bat` / `thermoai/vlm_trainer.py` from `HelioRise_v2.9.67.22-verification.zip`.

#### `HR-22-COL-01` — Single-ZIP Collation & Clean Version Naming (Low)
- **Change & rationale:** Promoted `HelioRise_v2.9.67.22/*` to archive root, collated `docs/Gemini_Carbon_Prompt.md` and `docs/HelioRise_Pending.md`, removed checkpoint suffixes from the archive name and all project files per user instruction, and generated all six root tracking files (`PROJECT_AUDIT.md`, `PROJECT_STATE.json`, `PENDING_TASKS.md`, `TEST_RESULTS.md`, `REGRESSION_REGISTER.md`, `FILE_MANIFEST.json`).
- **Next action:** Extract `HelioRise_v2.9.67.22.zip` on WS14, run `Launch_Solar_PV_Thermography_Detection_App.bat` to confirm clean startup past step `[4/6]`, then resume Priority 1 (`HR-P1`: M1 raw-frame registration rejected indices `0, 799, 899, 1099` in `thermoai/plugins/raw_frame_registration.py`).

## Cycle 109 — v2.9.67.90 (`cp0056`)
- Audited full `cp0052` → `cp0055` diff and resolved all user-reported issues/regressions: Make Dataset Build Output & Download Job Log immediate visibility + `tiles_written`/`label_instances_written` & completed/skipped/failed breakdown, 1 GiB Master GeoJSON discovery limit, hotspot mining default OFF, grayscale mirror discovery (direct, sibling tech mirror, nested `gray scale/`, co-located `_gray`), Batch Detect fast `batch_reuse_key` pre-filter, and 128 MiB per-handle GDAL cache cap.
- Added `tests/test_v2_9_67_90_makedata_ui_hotspot_gray_and_batch_perf.py`.

## Cycle 110 — v2.9.67.91 (`cp0057`)
- Full line-by-line webapp responsiveness & performance audit resolving Batch Detect N+1 SQLite storms (`HR-91-BATCH-HYDRATE-N1`), browser 6-socket polling saturation & SSE leaks (`HR-91-WEBAPP-RESPONSIVENESS`), 4-min training start & 5-min Epoch-1 cuDNN benchmark freezes (`HR-91-TRAIN-FAST-START`), 2× Scan & Prepare slowdown (`HR-91-FAST-SCAN-V3`), and blind console / missing error visibility (`HR-91-LIVE-SCAN-CONSOLE`).
- Added `tests/test_v2_9_67_91_responsiveness_fast_scan_and_live_console.py`.
