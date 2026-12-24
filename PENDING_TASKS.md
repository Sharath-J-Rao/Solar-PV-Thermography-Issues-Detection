# PENDING_TASKS.md — HelioRise (`v2.9.68.10` / `cp0126`)

## Active Sequential Implementation Queue

- **Strict MCP Parent-Folder Localization (`cp0126` / `HR-126`) is COMPLETE & OFFLINE-VERIFIED (`111/111` checks PASS, `0` failed)! Even when `Auto-approve all tools (full)` is enabled, all MCP filesystem & API access (`X-SolarPV-MCP-Client: 1`) is strictly localized to `PATHS.DataParentFolder` (+ configured SolarPV workspace `SOLARPV_HOME` and `app_root` source), blocking any outside host paths, `/api/v1/browse`, `PATHS.DataParentFolder` repointing outside the parent folder, and MCP policy self-escalation!**

1. **`HR-127-CONSECUTIVE-CLEAN-AUDIT-PASS-1` | Independent Whole-Codebase Clean Verification Sweep #1 (Priority 1)**
   - **Scope:** Because `cp0126` closed the desktop MCP parent-folder escape vector, clean-pass counter resets to `0`. Execute an independent full sweep across launchers/Docker/routes/training/inference/exports/UI/MCP toward the 2-consecutive-clean-pass completion gate.
   - **First action to resume:** Reply `continue` to run `HR-127` (`cp0127`).

2. **`HR-WS14-BOOT` & `HR-P1`–`HR-P4` | Target-Host Verification on Windows WS14 & 24 GB CUDA GPU (Priority 0 on Target Hardware)**
   - **Blockers / Environment:** Offline Linux sandbox is CPU-only (2 GiB RAM), has no `node`, no Windows PowerShell, no NVIDIA CUDA GPU, and lacks preinstalled `pytest`/`fastapi`/`mcp`/`rasterio`/`onnxruntime`/`ultralytics`/`ruff`/`mypy`.
   - **Acceptance Criteria:**
     1. Extract `HelioRise_v2.9.68.10_cp0126.zip` on WS14, set `DataParentFolder` in **Settings → General & Paths**, lock **Auto-approve all tools (full)**, and click **Run Tests → Run All Tests** (`0` failed / `0` errors across full wheelhouse + `tests/test_mcp_server.py` 98 tools).
     2. Run Ruff/Mypy/Node JS syntax checks and 24 GB CUDA GPU acceptance (`GPU / CUDA, Preflight & Training Acceptance`).

---

## Deferred Future-Version Tasks (Explicitly Excluded From This Build)

- **`HR-98` (`HR-98-DEFER-VLM-MACRO-SCANNER`) | String / Tracker / Combiner-Box Offline VLM Macro Scanner — `DEFERRED (Future Version — Keep Out of This Build)`**
