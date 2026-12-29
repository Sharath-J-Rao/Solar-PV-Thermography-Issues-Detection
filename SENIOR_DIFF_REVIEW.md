# Senior Code Review & Diff Audit: `v2.9.68.10-Working` (OLD) vs `v2.10.0.0` (`cp0252` -> `cp0253`)

**Reviewer Scope:** Direct file-by-file, AST, signature, complexity, runtime-reproduction, and behavioral diff comparing:
- **OLD:** `HelioRise_v2.9.68.10-Working.zip` (`870` entries, SHA-256 `9514a62520985008c9619090f1686f560ea8dbec76c9e41150872c8e204a9e9b`, `89,658` LOC across `thermoai/*.py`)
- **NEW (audited):** `HelioRise_v2.10.0.0_cp0252.zip` (`901` entries, SHA-256 `4acc256a48d79651d75f35abea25a7083c5a318c7a75548fb753e0824012332a`, `99,161` LOC across `thermoai/*.py`)
- **Delivered Fixed Checkpoint:** `HelioRise_v2.10.0.0_cp0253.zip` (remediating all 3 newly discovered High-severity correctness/resource-leak defects below)

**Diff Inventory:** `+52` files added (`+23` production modules/scripts, `+26` tests), `-21` obsolete historical files removed, `~120` production files modified (`+9,503` net LOC in `thermoai/*.py`).

---

## 1. Findings Ranked by Severity (Every Bug Reproduced Before Fixing)

### [HIGH] `BUG-253-01` — `thermoai/standalone_runner.py:142`: `run_standalone_detection()` Crashes Immediately Against Real `SQLiteStore`
- **Code in `cp0252` (`thermoai/standalone_runner.py:142`):**
  - `run_id = persistence.create_run(proj["id"], "inference", {"standalone": True, "module_type": module_type})`
- **Actual Callee Definition (`thermoai/store.py`::`create_run`):**
  - `allowed = {"ortho_only", "hybrid_ortho_frames", "images_only_batch", "training"}`
  - Passing `"inference"` raises `ValueError: Unsupported run mode: inference`.
- **Concrete Failure Scenario:** Calling `run_standalone_detection(assets=..., store=SQLiteStore(db_path))` (explicitly advertised by `PersistencePort` at `standalone_runner.py:21`) crashed immediately with `ValueError: Unsupported run mode: inference` before executing inference or persisting results.
- **Status (`cp0253`):** **FIXED & VERIFIED.** Selects valid mode `"ortho_only"` (for georeferenced/empty assets) or `"images_only_batch"` (for pixel-space assets); verified end-to-end against both real `SQLiteStore` and `InMemoryPersistenceAdapter`.

### [HIGH] `BUG-253-02` — `thermoai/store.py:324-398`: Unbounded Dead-Thread SQLite Connection, FD & Page-Cache Leak
- **Code in `cp0252` (`thermoai/store.py:392-397`):**
  - `self._pooled_conns.add(conn)` stored a strong reference to every thread-local `sqlite3.Connection` (configured with `PRAGMA cache_size=-65536` = 64 MiB cache + `PRAGMA mmap_size=268435456` = 256 MiB mmap).
- **Concrete Failure Scenario:** Whenever a short-lived worker thread (backup, installer, training supervisor, or FastAPI threadpool turnover) called `store.connect()` and later exited, Python cleared `self._pool_local` but `self._pooled_conns` kept a strong reference to `conn` forever. Reproduced directly: 5 exited worker threads left **6 open SQLite connections** permanently pinned, leaking FDs, WAL reader locks, and page caches until `close_pooled_connections()` or process exit.
- **Status (`cp0253`):** **FIXED & VERIFIED.** Added `_ThreadSQLiteConnHolder` with `weakref.finalize(..., _evict_single_pooled_conn, ...)` on `self._pool_local` AND dead-thread reaping (`not owner_th.is_alive()`) inside `connect()`. Verified 8 short-lived threads leave `0` dead connections pinned (`1` live main-thread connection only).

### [HIGH] `BUG-253-03` — `thermoai/auto_vlm_review.py:344, 355, 368-370`: `NaN` Confidence Bypasses Auto-Apply Gate & Out-of-Range `target_class_index` Crashes Batch
- **Code in `cp0252` (`thermoai/auto_vlm_review.py:344, 355, 368-370`):**
  - `v_conf = float(verdict.get("confidence") or verdict.get("vlm_confidence") or 0.0)`
  - `if v_uncertain or v_conf < float(min_apply_conf):`
  - `tgt_idx = int(verdict["target_class_index"]); tgt_info = cmap.model_class(tgt_idx)`
- **Concrete Failure Scenarios (both reproduced):**
  1. A VLM verdict `{"vlm_action": "rejected_fp", "confidence": float("nan")}` caused `nan < 0.80` to evaluate `False`, **bypassing the confidence gate** and marking a valid PV defect `excluded=True` / `review_status="rejected"`.
  2. A VLM verdict `{"vlm_action": "reclassified", "confidence": 0.95, "target_class_index": 999}` (or boolean `True` / non-int string) raised an unhandled `ConfigError: Unknown model class index: 999` **outside `_eval_one`'s `try/except`**, crashing the entire `run_automated_vlm_review_on_assets()` loop and discarding all subsequent detections' verdicts.
- **Status (`cp0253`):** **FIXED & VERIFIED.** Non-finite / non-numeric / boolean confidences coerce to `0.0` + `v_uncertain=True`; invalid/boolean/out-of-taxonomy `target_class_index` routes that detection safely to `uncertain`/`needs_review` without aborting the batch. Removed unused `load_legacy_v1_class_map` import at `L231`.

### [MEDIUM] Honest Complexity & Refactoring Audit: Relocation vs. Simplification (OLD `v2.9.68.10` vs NEW `cp0252`)
Direct diff metrics show clearly where refactoring was true module extraction vs. in-file relocation:

| File & Tracked Hotspot | OLD fn LOC | NEW fn LOC | Delta fn LOC | OLD File LOC | NEW File LOC | Delta File LOC | Honest Verdict |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `thermoai/api.py::create_app` | 5,425 | 5,458 | **+33** | 5,551 | 5,586 | **+35** | **NOT refactored** — still a 5,458-LOC monolith. |
| `thermoai/store.py` (whole file) | — | — | — | 5,583 | 6,054 | **+471** | **GREW (+124 CC)** from pooling, VLM audit columns, and bulk APIs; repository split still open. |
| `thermoai/training_job_runner.py::execute_training_job` | 2,066 | 1,805 | -261 | 2,410 | 2,626 | **+216** | **Relocation (Wave 1):** Cut function CC `663 -> 556` and unlocked unit tests on 6 helpers, but added delegation boilerplate (`+25` total file CC). |
| `thermoai/training.py::prepare_virtual_dataset` | 1,376 | 1,250 | -126 | 4,749 | 4,866 | **+117** | **Relocation (Wave 2):** Cut function CC `504 -> 407` and unlocked unit tests on 6 helpers, but net file LOC grew. |
| `thermoai/radiometry.py::measure_reflectance_map_temperatures` | 350 | 272 | -78 | 1,334 | 1,511 | **+177** | **Relocation (Wave 4):** Cut function CC `163 -> 115`, net file LOC grew (`+50` total file CC including cancellation/fallback code). |
| `thermoai/vlm_service.py::handle_standalone_vlm_chat` | 434 | 293 | -141 | 1,626 | 1,771 | **+145** | **Relocation (Wave 4):** Cut function CC `152 -> 94`, net file LOC grew (`+27` total file CC). |
| `thermoai/missed_geojson_import.py::import_missed_issues_from_geojson` | 1,152 | 648 | **-504** | 1,616 | 1,373 | **-243** | **Real module reduction** (split `geojson_import_helpers.py` + Wave 3 stages, CC `439 -> 221`). |
| `export.py` / `dataset_builder.py` / `folder_supervision.py` | — | — | — | 7,461 | 6,538 | **-923** | **Real module extraction** into `export_metadata.py`, `dataset_discovery.py`, `training_math.py`. |

### [MEDIUM] Intentional & Silent Behavioral Changes (OLD `v2.9.68.10` -> NEW `cp0252`)
1. **`thermoai/auth.py::required_role_for_request` (`cp0239`):** Unmatched non-GET routes now default **fail-closed to `"admin"`** (was `"operator"` in `v2.9.68.10`). Intentional hardening, but any unmapped future route called with an `"operator"` token now returns `403` until explicitly registered.
2. **`thermoai/mcp_server.py:30` (`DECISION-01`):** `_MAX_RESPONSE_BYTES` was raised from `2 MiB` to `8 MiB`, conflicting with frozen `tests/test_mcp_server.py:160`. Needs explicit user decision.
3. **`thermoai/web/index.html` (`DECISION-02`):** `useActionJobs` migrated from `setInterval` polling to SSE-first `subscribeJobLifecycle`, breaking frozen `tests/test_vlm_review_ui.py` under Node 20+ (single-watcher dedup verified intact via `watchers.current.has(jobId)`).
4. **`thermoai/settings.py:167-174` & `thermoai/inference_job_runner.py:1051-1052`:** `AutoYoloePass2` and `YoloeAutoDownload` now default to `True` (absent in `v2.9.68.10`). First detection run on an internet-connected machine will attempt to auto-download `yoloe-26s-seg.pt` into `models/yoloe/` unless disabled or `SOLARPV_OFFLINE_MODE=1`.
5. **`thermoai/ai_provider.py:104` (`_validated_provider_base_url`):** Added `resolve_dns: bool = True` by default—blocks DNS-rebinding SSRF, but offline hosts without DNS will reject domain-name provider URLs unless `resolve_dns=False` or an IP/loopback URL is configured.
6. **`thermoai/export.py:317` (`build_inference_geojson`):** Added `include_excluded: bool = False` — VLM-rejected false positives (`excluded=True`) are omitted from exported GeoJSON by default.

### [LOW] Efficiency & Minor Observations
- **`thermoai/core/http_client.py:111`:** Hardcoded `User-Agent: HelioRise/2.9` (stale minor version) and standard `urllib` DNS-check-then-connect TOCTOU window (mitigated by HTTPS TLS hostname verification + host allowlist + redirect re-validation).
- **`thermoai/dataset_stat_cache.py:105-117`:** Full JSON rewrite of up to 200,000 entries on `flush()` — fine for medium datasets, but for >100k tiles a SQLite table would avoid multi-MB JSON serialization spikes.
- **`thermoai/routes/workspace.py:31-62` (`/api/v1/hosted/files`):** Still exposes absolute server paths (`"path": str(child)`) in hosted mode, whereas `/api/v1/workspace/browse` was hardened; verify whether hosted UI relies on absolute paths before narrowing.

---

## 2. What Was Checked and Found Genuinely Fine
- **Whole-repo interprocedural function call signatures (`160` prod Python files):** `0` wrong positional-arg counts, `0` unknown keyword arguments, `0` missing required kwonly arguments (previously broken `training_job_runner.py:744`, `yoloe_pass2.py:216`, `missed_diagnostics.py:240`, and now `standalone_runner.py:142` are all fixed).
- **Previously-fixed changelog bugs (regression check):** Verified none of `BUG-239-01..04`, `BUG-240-01..03`, `BUG-241-01..04`, `BUG-242-01..02` were reintroduced:
  - `sha256_file` remains unified on 1 TOCTOU-safe implementation in `thermoai/core/hashing.py` / `filesystem.py`.
  - IPv6 loopback `http://[::1]:8080/v1` remains accepted while link-local/unspecified/multicast/metadata IPs stay blocked.
  - All `7` `InferenceCancelled` propagation sites remain intact (`0` cancel-swallow blocks repo-wide).
  - MCP parent-folder jail (`16` attack vectors), Docker tunnel port (`1..65535`), `.env` CR/LF/NUL guard, and VLM action validation remain intact.
  - `0` first-party XSS sinks (`dangerouslySetInnerHTML`/`innerHTML`/`eval`/`document.write`/`javascript:`) in `thermoai/web/index.html`; `0` missing CSS classes; `12/12` visibility-gated timers.
- **Static & Contract Integrity:** `154/154` `thermoai/*.py` pass strict AST Ruff `E4/E7/E9/F`, `589/589` read-only static test contracts pass, `318` unique FastAPI routes maintain 100% baseline parity, and all `274` `tests/` files remain 100% untouched per Section 19.
- **Unrun / Honest Environment Limits:** Full `271`-suite pytest, live 24 GB CUDA GPU/YOLOE-26 download, and official `mypy`/`ruff`/`bandit`/`radon` remain unrun in this offline CPU-only Linux sandbox (pending WS14 `PEND-08`).
