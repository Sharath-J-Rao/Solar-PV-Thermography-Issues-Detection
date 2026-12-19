# SolarPV v2.1.10.60 — Cooperative Training Control, Live Batch Metrics, and Persistent Co-Pilot History

## Included

- **Cooperative training pause/resume:** Added pause and resume API actions that take effect at safe batch boundaries. Cancellation remains responsive while a job is paused. Co-Pilot and MCP expose approval-gated pause/resume actions; no operating-system process suspension is used.
- **Per-batch training telemetry:** The trainer publishes validated, atomic `live_metrics.json` snapshots containing current epoch/batch progress, loss fields, and learning rate. The Metrics view shows the live batch snapshot while the existing epoch history continues to come from `results.csv`.
- **Metrics reconnection:** The Metrics sub-tab retains its independent guarded polling/reconnect behavior, so it can reattach to a persistent active job after reload or when the page-level monitor is absent.
- **Persistent Co-Pilot conversation:** Added SQLite-backed text history with a browser-local UUID, API restoration, a 100-message rolling limit per conversation, and 90-day expiry. Uploaded image bytes are not copied into chat-history rows.
- **Persistent package and MCP setup:** The Windows installers use the application's private `venv` and permanent `<application-folder>\cache\pip` cache. `Install_MCP_Components.bat` installs and validates the MCP SDK in that same environment.
- **Database migration:** Schema migration 12 adds the Co-Pilot message table and indexes without changing existing project, job, or detection records.

## Operational boundaries

- Pause is cooperative and becomes effective at the next trainer batch boundary; it is not an immediate hard process freeze.
- Per-batch metrics depend on the trainer callback and are not fabricated when the trainer has not emitted a value.
- The MCP package is optional and must be installed in the target app environment. This build environment did not have the MCP SDK or Ultralytics installed, so those integration tests were skipped here.
- Windows installer execution, external MCP client handshake, GPU training, CUDA performance, and large-site acceptance still require testing on the target machine.
