# Solar PV Thermography AI v2.1.7 — startup correction

## Startup and folder path

- Removed the startup folder-selection flow. The launcher does not call a folder picker or ask for a path.
- Launcher reads the shared Global Settings path (`%LOCALAPPDATA%\SolarPV_Thermography_AI\last_installation_path.txt`) first, then legacy saved paths. If no path has ever been saved, it creates and uses `Files` beside the application folder so the web app can start.
- Global Settings → Folder Paths now accepts a manually entered absolute path and saves it for the next launch. The API no longer opens a native folder dialog for this action.
- The selected path is persisted in the v2.1.7 version state file and the shared path file, allowing later versions to reuse it.

## Runtime and web-app launch

- Launcher always prints `[4/6]`, whether runtime dependencies are already available or need installing.
- Removed the hidden PowerShell browser-waiter process. `run_api.py` waits for both `/api/v1/health` and `/` to return HTTP 200 with an HTML page, then opens the default browser (with a Windows `os.startfile` fallback).
- Startup phase messages and browser-open/readiness errors are written to `Files\logs\application.log` by the launcher redirection.
- The launcher and training installer avoid echoing the saved path from inside a parenthesized CMD block, preventing path parsing problems for folder names containing parentheses.

## Training dependencies

- PyTorch and Ultralytics remain an explicit optional install using `Install_Training_Components.bat`; they are not silently installed at every app startup.
- The installer now reads the shared saved path first and has no parenthesized block containing the expanded install path.

## Validation disclosure

No tests were written, changed, or run for this startup correction, per the user's instruction. This package is a source-level runtime correction and still requires a launch on the user's Windows machine to confirm its environment-specific behavior.
