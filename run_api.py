"""Start the local API and open the web UI only after it is healthy."""
from __future__ import annotations

import os
import threading
import time
import urllib.error
import urllib.request
import webbrowser

from thermoai import __version__
from pathlib import Path

import uvicorn


HOST = "127.0.0.1"
PORT = 8765
URL = f"http://{HOST}:{PORT}/"
HEALTH_URL = f"http://{HOST}:{PORT}/api/v1/health"


def _open_browser_after_health(timeout_seconds: int = 120) -> None:
    """Wait for this app's health endpoint, then request the default browser."""
    deadline = time.monotonic() + timeout_seconds
    last_error = "The server did not become ready before the startup timeout."
    # Bypass machine proxy settings for loopback traffic so localhost checks never go to a proxy.
    local_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while time.monotonic() < deadline:
        try:
            health_request = urllib.request.Request(HEALTH_URL, headers={"Cache-Control": "no-cache"})
            with local_opener.open(health_request, timeout=2) as health_response:
                if health_response.status != 200:
                    raise OSError(f"Health endpoint returned HTTP {health_response.status}")
            page_request = urllib.request.Request(URL, headers={"Cache-Control": "no-cache"})
            with local_opener.open(page_request, timeout=5) as page_response:
                if page_response.status != 200:
                    raise OSError(f"Web-app page returned HTTP {page_response.status}")
                if "text/html" not in page_response.headers.get("Content-Type", "").lower():
                    raise OSError("Web-app root did not return an HTML page")
            print("[startup] API health and web-app page both returned HTTP 200; opening the browser.", flush=True)
            opened = webbrowser.open(URL, new=2, autoraise=True)
            if not opened and os.name == "nt":
                try:
                    os.startfile(URL)  # type: ignore[attr-defined]
                    opened = True
                except OSError as exc:
                    last_error = f"Windows could not start the default browser: {exc}"
            if opened:
                print(f"[startup] Browser launch requested: {URL}", flush=True)
            else:
                print(f"[startup] ERROR: Windows did not confirm a browser launch. Open this URL manually: {URL}", flush=True)
            return
        except urllib.error.HTTPError as exc:
            detail = exc.read(512).decode("utf-8", errors="replace").strip()
            last_error = f"HTTP {exc.code} from {exc.url}: {detail or exc.reason}"
            if exc.code >= 500:
                print(f"[startup] ERROR: The local UI route failed: {last_error}", flush=True)
                print("[startup] Uvicorn should have logged the corresponding server exception above.", flush=True)
                return
        except (OSError, urllib.error.URLError, TimeoutError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        time.sleep(1)
    print(f"[startup] ERROR: Web app did not become ready within {timeout_seconds} seconds. Last check: {last_error}", flush=True)
    print(f"[startup] Check the Uvicorn error immediately above this message. URL: {URL}", flush=True)


def main() -> None:
    data_root = Path(os.environ.get("DRONETHERMO_DATA", Path.home() / "DroneThermoAI" / "data"))
    data_root.mkdir(parents=True, exist_ok=True)
    print(f"[startup] Preparing Solar PV Thermography Detection App v{__version__}...", flush=True)
    print(f"[startup] Application data directory: {data_root}", flush=True)
    print("[startup] Importing application modules...", flush=True)
    from thermoai.api import create_app

    app = create_app(data_root / "app.sqlite3")
    print("[startup] API application created. Waiting for Uvicorn readiness...", flush=True)
    threading.Thread(target=_open_browser_after_health, name="web-ui-opener", daemon=True).start()
    uvicorn.run(app, host=HOST, port=PORT, log_level="info")


if __name__ == "__main__":
    main()
