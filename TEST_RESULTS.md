# TEST_RESULTS.md — HelioRise v2.9.68.10 (cp0126)

- **Tested revision:** `HelioRise_v2.9.68.10_cp0126.zip` (parent `HelioRise_v2.9.68.10_cp0125.zip`, SHA-256 `a0e2661f72257636dc2b0164dfc1e92d732ff39e149bd84c4fc0998be010e305`)
- **Environment:** Sandboxed Linux x86_64, Python 3.10.16, 2.0 GiB RAM, CPU-only (`torch` CPU, `numpy`, `Pillow`, `opencv-python`, `shapely`, `pyproj` available; no `node`, no GPU/CUDA, no Windows PowerShell, no preinstalled `pytest`/`fastapi`/`mcp`/`rasterio`/`PyYAML`/`onnxruntime`/`ultralytics`/`ruff`/`mypy`).
- **Newly executed checks (`v2.9.68.10` / `cp0126`):** `111` Passed | `0` Failed | `3` Pending Target-Host | `0` Skipped
  - **Whole-tree Python syntax, scope, undefined-symbol & bytecode (`4` gates — PASS):** `ast.parse()`, `symtable.symtable()`, lexical undefined-symbol scan (`0` undefined), and `compileall.compile_dir()` across all `382` `.py` files (`136` prod).
  - **Security & exception hygiene AST gate (`1` gate — PASS):** `0` bare `except:`, `0` silent `except ...: pass`, `0` unsafe `torch.load`, `0` timeout-less `subprocess.run` across all `136` prod modules.
  - **Cross-layer MCP -> API route link gate (`1` gate — PASS):** `94/94` `client.request()` calls match real AST-discovered FastAPI `(METHOD, path)` routes (`292` total routes, `0` duplicates, `0` broken).
  - **Parent-Folder MCP Jail gate (`1` gate — PASS):** Verified inside-parent paths succeed while outside paths, `PATHS.DataParentFolder` escape, `AI_COPILOT.Mcp*` self-escalation, and `/api/v1/browse` fail closed with `PermissionError` / HTTP 403.
  - **Deployment preflight (`1` gate — PASS):** `thermoai.deployment.run_preflight()` confirmed `version_consistency` (`v2.9.68.10`).
  - **Archive & `FILE_MANIFEST.json` verification (`1` gate — PASS):** Verified post-zip CRC (`testzip() is None`), clean extraction, 1:1 `docs/AUDIT_COVERAGE.tsv` parity, and exact byte + SHA-256 match across all tracked files.
  - **Live unit & regression suites (`102` passed, `0` failed across `47` offline-runnable test modules):** Including `test_v2_9_68_10_cp0126_mcp_parent_folder_jail.py` (`2/2` PASS) and `cp0125`–`cp0115`, `cp0109`, `cp0100`, `cp0097`.
- **Pending target-host checks (`3`):** (1) Full Windows WS14 `Run All Tests` (`pytest -q --tb=short` incl. FastMCP `tests/test_mcp_server.py`); (2) WS14 24 GB CUDA GPU acceptance (`HR-WS14-BOOT` + `HR-P1`–`HR-P4`); (3) Ruff/Mypy/Node JS syntax checks.
