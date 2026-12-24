# HelioRise 2.9.68.10 · Checkpoint cp0126

Current verified checkpoint: `HelioRise_v2.9.68.10_cp0126.zip` (parent `HelioRise_v2.9.68.10_cp0125.zip`, SHA-256 `a0e2661f72257636dc2b0164dfc1e92d732ff39e149bd84c4fc0998be010e305`).

Completed in `v2.9.68.10` (`cp0126` — Strict MCP Parent-Folder Localization & Self-Escalation Lock):
- **Direct Answer & Hardening (`HR-126`):** Before `cp0126`, `mcp_data_access.py` jailed data/source tools to `DataParentFolder` + `app_home` + `app_root`, **but** in desktop mode an MCP agent with `full` access could still pass outside paths to `/api/v1/dataset/inspect`, `/api/v1/train`, `/api/v1/detect`, `/api/v1/browse`, or call `solarpv_update_settings` to repoint `PATHS.DataParentFolder` outside the parent folder.
- **Now in `cp0126`, full MCP access is 100% hard-jailed (`validate_mcp_request_parent_folder_jail` + `X-SolarPV-MCP-Client: 1`):**
  1. Every path parameter across **all** `/api/v1/*` MCP requests (including `solarpv_api_request`, `inspect_dataset`, `start_training`, `start_inference`, `prepare_vlm_dataset`, `register_model`, etc.) is verified by server middleware to resolve strictly inside `PATHS.DataParentFolder` (plus configured SolarPV workspace folders & `SOLARPV_HOME`, and `app_root` solely for `mcp-source/*`). Any path outside returns `HTTP 403`.
  2. MCP clients cannot repoint `PATHS.*` or `TRAINING.RunsDir` outside the existing `DataParentFolder` / `SOLARPV_HOME`, cannot modify `AI_COPILOT.Mcp*` approval policy, and cannot invoke OS-wide `/api/v1/browse`, `/api/v1/workspace/browse`, `/api/v1/system/open-folder`, or `/api/v1/backup/restore`.
- Verified **`111/111` sandbox checks passed (`0` failed)**.
