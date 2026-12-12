# SolarPV v2.1.10.49 — AI Co-Pilot UI and review workspace cleanup

- Added a dedicated AI Co-Pilot workspace tab with text chat, provider status, and an explicit notice that typed chat is sent to the configured AI provider. The chat has no tools and cannot start, stop, or modify jobs.
- Added an in-app training recommendation flow over the existing bounded recommendation API. Dataset advice uses aggregate counts; starting a run requires a separate confirmation.
- Added MCP connector setup UI that reports whether the SDK is installed and provides the MCP host JSON plus install command. MCP still runs as a separate stdio process controlled by the external host; the app does not report host connection state.
- Reduced app-title text size and moved the YOLO-OBB badge below the title. Workspace navigation now has a visible horizontal scroll bar when needed.
- Grouped secondary detection review, edit, view, overlay, and export controls into labeled menus to give primary actions more space.

No tests were run for this UI increment, as requested earlier. The .48 baseline remains 312 passed and 6 skipped; that is not validation of the .49 UI or new chat endpoint.
