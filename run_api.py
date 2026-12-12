"""Start the local API on a safe loopback port and open the UI after readiness."""
from __future__ import annotations

import json
import os
import socket
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

from thermoai import __version__

HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def _urls(port: int) -> tuple[str, str]:
    """Build local UI and health URLs for the selected port."""
    base = f"http://{HOST}:{int(port)}"
    return f"{base}/", f"{base}/api/v1/health"


def _probe_existing_instance(port: int = DEFAULT_PORT, timeout: float = 1.5) -> str | None:
    """Return the existing SolarPV URL only when both health and UI routes match."""
    url, health_url = _urls(port)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        health_request = urllib.request.Request(health_url, headers={"Cache-Control": "no-cache"})
        with opener.open(health_request, timeout=timeout) as response:
            if response.status != 200:
                return None
            payload = json.loads(response.read(8192).decode("utf-8"))
        if not (isinstance(payload, dict) and payload.get("status") == "ok"
                and payload.get("profile") == "solar_pv_qc_full_taxonomy_v1"
                and payload.get("class_count") == 41 and payload.get("storage") == "sqlite"):
            return None
        with opener.open(urllib.request.Request(url, headers={"Cache-Control": "no-cache"}),
                         timeout=timeout) as response:
            if response.status != 200 or "text/html" not in response.headers.get("Content-Type", "").lower():
                return None
        return url
    except (OSError, ValueError, urllib.error.URLError, TimeoutError):
        return None


def _bind_loopback_socket(preferred_port: int = DEFAULT_PORT) -> tuple[socket.socket, int]:
    """Bind the preferred port, or safely ask the OS for a free loopback port."""
    server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        try:
            server_socket.bind((HOST, int(preferred_port)))
            chosen_port = int(server_socket.getsockname()[1])
        except OSError:
            server_socket.bind((HOST, 0))
            chosen_port = int(server_socket.getsockname()[1])
        server_socket.listen(2048)
        server_socket.setblocking(False)
        return server_socket, chosen_port
    except Exception:
        server_socket.close()
        raise


def _open_browser_after_health(port: int, timeout_seconds: int = 120) -> None:
    """Wait for the selected server to become healthy, then request the browser."""
    url, health_url = _urls(port)
    deadline = time.monotonic() + timeout_seconds
    last_error = "The server did not become ready before the startup timeout."
    local_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while time.monotonic() < deadline:
        try:
            health_request = urllib.request.Request(health_url, headers={"Cache-Control": "no-cache"})
            with local_opener.open(health_request, timeout=2) as health_response:
                if health_response.status != 200:
                    raise OSError(f"Health endpoint returned HTTP {health_response.status}")
            page_request = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
            with local_opener.open(page_request, timeout=5) as page_response:
                if page_response.status != 200:
                    raise OSError(f"Web-app page returned HTTP {page_response.status}")
                if "text/html" not in page_response.headers.get("Content-Type", "").lower():
                    raise OSError("Web-app root did not return an HTML page")
            print("[startup] API health and web-app page both returned HTTP 200; opening the browser.", flush=True)
            opened = webbrowser.open(url, new=2, autoraise=True)
            if not opened and os.name == "nt":
                try:
                    os.startfile(url)  # type: ignore[attr-defined]
                    opened = True
                except OSError as exc:
                    last_error = f"Windows could not start the default browser: {exc}"
            if opened:
                print(f"[startup] Browser launch requested: {url}", flush=True)
            else:
                print(f"[startup] Browser did not confirm launch. Open this URL manually: {url}", flush=True)
            return
        except urllib.error.HTTPError as exc:
            detail = exc.read(512).decode("utf-8", errors="replace").strip()
            last_error = f"HTTP {exc.code} from {exc.url}: {detail or exc.reason}"
            if exc.code >= 500:
                print(f"[startup] ERROR: The local UI route failed: {last_error}", flush=True)
                return
        except (OSError, urllib.error.URLError, TimeoutError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        time.sleep(1)
    print(f"[startup] ERROR: Web app did not become ready within {timeout_seconds} seconds. Last check: {last_error}", flush=True)
    print(f"[startup] Check the Uvicorn error immediately above this message. URL: {url}", flush=True)


def main() -> None:
    """Reuse a healthy instance or start a new server on a free loopback port."""
    data_root = Path(os.environ.get("DRONETHERMO_DATA", Path.home() / "DroneThermoAI" / "data"))
    data_root.mkdir(parents=True, exist_ok=True)
    print(f"[startup] Preparing Solar PV Thermography Detection App v{__version__}...", flush=True)
    print(f"[startup] Application data directory: {data_root}", flush=True)

    existing_url = _probe_existing_instance(DEFAULT_PORT)
    if existing_url:
        print(f"[startup] A healthy SolarPV instance is already running at {existing_url}; reusing it.", flush=True)
        webbrowser.open(existing_url, new=2, autoraise=True)
        return

    server_socket, port = _bind_loopback_socket(DEFAULT_PORT)
    url, _ = _urls(port)
    print(f"[startup] Starting the local API at {url}", flush=True)
    from thermoai.api import create_app

    app = create_app(data_root / "app.sqlite3")
    print("[startup] API application created. Waiting for Uvicorn readiness...", flush=True)
    threading.Thread(target=_open_browser_after_health, args=(port,),
                     name="web-ui-opener", daemon=True).start()
    try:
        server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=port, log_level="info"))
        server.run(sockets=[server_socket])
    finally:
        server_socket.close()


if __name__ == "__main__":
    main()
