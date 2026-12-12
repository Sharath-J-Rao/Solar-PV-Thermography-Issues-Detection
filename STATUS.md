# SolarPV status — v2.1.10.60

This release carries forward permanent package/MCP installation and Metrics-tab reconnection, and adds three implementation slices:

- Cooperative training pause/resume at batch boundaries, with cancellation-aware waits and approval-gated API, Co-Pilot, and MCP actions.
- Per-batch live training telemetry for epoch/batch position, progress, loss fields, and learning rate; the Metrics tab displays it alongside the epoch CSV history.
- Bounded SQLite-backed Co-Pilot conversation history with a browser-local conversation ID, a 100-message cap, and 90-day expiry.

Package installation continues to target `<application-folder>\venv`; pip cache/download files are stored in `<application-folder>\cache\pip`. `Install_MCP_Components.bat` targets that same persistent environment.

Validation details and limitations are recorded in `VALIDATION_v2.1.10.60.md`. Windows installers, external MCP client handshake, GPU training, and large-site acceptance remain unverified in this Linux build environment.
