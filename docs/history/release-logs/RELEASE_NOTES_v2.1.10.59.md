# SolarPV v2.1.10.59 — Persistent Dependencies and Live Training Metrics

## Included

- **Persistent package environment:** All Windows setup/optional installers continue to install packages into the permanent application's `venv`; `PIP_CACHE_DIR` now points at the permanent `<application-folder>/cache/pip` folder.
- **MCP installer:** Added `Install_MCP_Components.bat`. It resolves the same saved application folder as the launcher, installs the official MCP SDK extra into that app's private venv, runs `pip check`, verifies `import mcp`, and writes its log under the permanent application folder.
- **MCP integration status:** The AI Co-Pilot integration endpoint now provides the MCP installer command on Windows and reports the persistent pip cache path. The MCP host configuration continues to use the app's own Python executable.
- **Metrics-tab recovery:** Added a guarded four-second Metrics-view poll that reconnects to an active persistent training job if the page-level monitor is absent, including after page reload or a job started through AI Co-Pilot/MCP. The existing job monitor remains the main poll path while attached.
- **Documentation and tests:** Updated MCP install instructions and added focused tests for pip/venv locations, MCP setup, live CSV growth, the active metrics API and tab-level reconnect behavior.

## Important scope

The MCP SDK remains an optional installation. This release adds a permanent-environment installer; it does not silently install MCP on every startup. The Metrics UI displays epoch rows when Ultralytics flushes them to `results.csv`; it is not per-batch telemetry.
