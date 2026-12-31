"""Start the local API on a safe loopback port and open the UI after readiness."""
from __future__ import annotations
import logging

import json
import multiprocessing
import os
import socket
import ipaddress
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

try:
    import uvicorn
except ImportError:  # pragma: no cover
    uvicorn = None  # type: ignore[assignment]

from thermoai import __version__

HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def _trusted_proxy_ips(value: str | None = None) -> str:
    """Return validated proxy IP/CIDR entries for Uvicorn's forwarded-header trust list.

    Never accept the wildcard `*`: forwarded scheme/client metadata must only be
    honored when the TCP peer is an explicitly trusted reverse proxy. An empty
    value deliberately disables forwarded-header trust.
    """
    raw = os.environ.get("SOLARPV_TRUSTED_PROXY_IPS", "127.0.0.1,::1") if value is None else value
    raw = str(raw).strip()
    if not raw:
        return ""
    entries = [item.strip() for item in raw.split(",")]
    if any(not item or item == "*" for item in entries):
        raise RuntimeError("SOLARPV_TRUSTED_PROXY_IPS must contain explicit IP addresses/CIDRs; wildcard trust is forbidden.")
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for item in entries:
        try:
            network = ipaddress.ip_network(item, strict=False)
        except ValueError as exc:
            raise RuntimeError(
                f"Invalid trusted proxy entry {item!r}; use an IP address or CIDR in SOLARPV_TRUSTED_PROXY_IPS."
            ) from exc
        if network.prefixlen == 0:
            raise RuntimeError("Default-route networks are not permitted in SOLARPV_TRUSTED_PROXY_IPS.")
        # Avoid redundant entries when a later CIDR already includes an earlier
        # host/network; this keeps Uvicorn's trust set minimal and deterministic.
        if any(network.version == existing.version and network.subnet_of(existing) for existing in networks):
            continue
        networks = [existing for existing in networks
                    if not (existing.version == network.version and existing.subnet_of(network))]
        networks.append(network)
    return ",".join(str(network) for network in networks)


def _urls(port: int) -> tuple[str, str]:
    """Build local UI and health URLs for the selected port."""
    base = f"http://{HOST}:{int(port)}"
    return f"{base}/", f"{base}/api/v1/health"


def _healthz_url(port: int) -> str:
    return f"http://{HOST}:{int(port)}/api/v1/healthz"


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
                and str(payload.get("profile") or "").startswith("solar_pv_qc_full_taxonomy_v")
                and payload.get("class_count") == 41 and payload.get("storage") == "sqlite"):
            return None
        reported_ver = payload.get("version")
        if reported_ver not in (None, "") and str(reported_ver).strip() != str(__version__):
            print(f"[startup] Existing HelioRise instance on port {port} is v{reported_ver} (current is v{__version__}); starting new server on a fresh port.", flush=True)
            return None
        with opener.open(urllib.request.Request(url, headers={"Cache-Control": "no-cache"}),
                         timeout=timeout) as response:
            if response.status != 200 or "text/html" not in response.headers.get("Content-Type", "").lower():
                return None
            html_head = response.read(262144).decode("utf-8", errors="ignore")
            if '"appVersion":' in html_head and f'"appVersion": "{__version__}"' not in html_head:
                print(f"[startup] Existing HelioRise UI on port {port} belongs to an older version; starting v{__version__} on a fresh port.", flush=True)
                return None
        return url
    except (OSError, ValueError, urllib.error.URLError, TimeoutError):
        return None


def _try_bind_ipv6_loopback_companion(port: int) -> list[socket.socket]:
    """Bind [::1]:port alongside 127.0.0.1:port so `localhost` IPv6 clients (e.g. cloudflared on Windows) connect cleanly."""
    if not getattr(socket, "has_ipv6", False):
        return []
    v6_sock: socket.socket | None = None
    try:
        v6_sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        if hasattr(socket, "IPPROTO_IPV6") and hasattr(socket, "IPV6_V6ONLY"):
            v6_sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        exclusive_address = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusive_address is not None:
            v6_sock.setsockopt(socket.SOL_SOCKET, exclusive_address, 1)
        v6_sock.bind(("::1", int(port)))
        v6_sock.listen(2048)
        v6_sock.setblocking(False)
        return [v6_sock]
    except OSError:
        if v6_sock is not None:
            try:
                v6_sock.close()
            except OSError:
                logging.getLogger(__name__).debug("IPv6 companion socket close skipped")
        return []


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



def _bind_hosted_socket(port: int) -> socket.socket:
    """Bind the hosted listener exactly; unlike desktop mode, never silently hop ports."""
    server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        # Do not enable SO_REUSEADDR for the public listener. On Windows it can
        # allow a second socket to bind an occupied port, violating the hosted
        # startup contract and making ingress ownership ambiguous.
        exclusive_address = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusive_address is not None:
            server_socket.setsockopt(socket.SOL_SOCKET, exclusive_address, 1)
        elif os.name == "posix":
            # Permit restart after closed connections enter TIME_WAIT, not concurrent listeners.
            server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_socket.bind(("0.0.0.0", int(port)))
        server_socket.listen(2048)
        server_socket.setblocking(False)
        return server_socket
    except OSError as exc:
        server_socket.close()
        raise RuntimeError(f"Hosted port {port} is unavailable; refusing to start on a different port: {exc}") from exc

def _resolve_probe_host_header(port: int) -> str:
    allowed = [h.strip() for h in os.environ.get("SOLARPV_ALLOWED_HOSTS", "").split(",") if h.strip()]
    for candidate in allowed:
        if not candidate.startswith("*.") and candidate != "*":
            return candidate if ":" in candidate else f"{candidate}:{int(port)}"
    return f"{HOST}:{int(port)}"


def _open_browser_after_health(port: int, timeout_seconds: int = 120) -> None:
    """Wait for Uvicorn liveness (/api/v1/healthz), then open the browser immediately."""
    url, _ = _urls(port)
    fast_health_url = _healthz_url(port)
    probe_host = _resolve_probe_host_header(port)
    deadline = time.monotonic() + timeout_seconds
    last_error = "The server did not become ready before the startup timeout."
    local_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while time.monotonic() < deadline:
        try:
            health_request = urllib.request.Request(
                fast_health_url,
                headers={"Cache-Control": "no-cache", "Host": probe_host},
            )
            with local_opener.open(health_request, timeout=1.5) as health_response:
                if health_response.status != 200:
                    raise OSError(f"Health endpoint returned HTTP {health_response.status}")
            launch_url = f"{url}?v={__version__}"
            print("[startup] API server reported healthy (/api/v1/healthz HTTP 200); opening the browser.", flush=True)
            opened = webbrowser.open(launch_url, new=2, autoraise=True)
            if not opened and os.name == "nt":
                try:
                    os.startfile(launch_url)  # type: ignore[attr-defined]
                    opened = True
                except OSError as exc:
                    last_error = f"Windows could not start the default browser: {exc}"
            if opened:
                print(f"[startup] Browser launch requested: {launch_url}", flush=True)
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
        time.sleep(0.04)
    print(f"[startup] ERROR: Web app did not become ready within {timeout_seconds} seconds. Last check: {last_error}", flush=True)
    print(f"[startup] Check the Uvicorn error immediately above this message. URL: {url}", flush=True)


def _ensure_standard_streams() -> None:
    """Attach valid file-backed streams when launched as a Windows --noconsole .exe."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    fallback_home = Path(
        os.environ.get("SOLARPV_HOME")
        or os.environ.get("DRONETHERMO_DATA")
        or (Path(os.environ.get("LOCALAPPDATA", "")) / "SolarPV_Thermography_AI" if os.environ.get("LOCALAPPDATA") else Path.home() / "DroneThermoAI")
    ).expanduser()
    stream = None
    try:
        log_dir = fallback_home / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        stream = (log_dir / "exe_console.log").open("a", encoding="utf-8", buffering=1)
    except OSError:
        stream = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


def _run_tk_dialog_inline(kind: str, title: str, initial: str = "") -> int:
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:
        logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 226")
    root.update()
    opts: dict[str, str] = {"title": title}
    if initial:
        opts["initialdir"] = initial
    if kind == "zip":
        opts["filetypes"] = [("ZIP archives", "*.zip"), ("All files", "*.*")]
    elif kind == "files":
        opts["filetypes"] = [("Orthomosaic / Raster", "*.tif *.tiff *.btf *.mbtiles"), ("All files", "*.*")]
    if kind == "dir":
        sel = filedialog.askdirectory(**opts)
    elif kind == "files":
        picked = filedialog.askopenfilenames(**opts) if hasattr(filedialog, "askopenfilenames") else filedialog.askopenfilename(**opts)
        sel = "\n".join(str(x) for x in picked if x) if isinstance(picked, (list, tuple)) else str(picked or "")
    else:
        sel = filedialog.askopenfilename(**opts)
    root.destroy()
    if sys.stdout is not None:
        sys.stdout.write("\n" + json.dumps({"path": sel or ""}) + "\n")
        sys.stdout.flush()
    return 0


def _dispatch_internal_subcommand(argv: list[str] | None = None) -> int | None:
    """Dispatch child-process roles when SolarPV is packaged as a single frozen .exe."""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        return None
    flag = args[0]
    rest = args[1:]
    if flag == "--internal-dialog":
        kind = rest[0] if len(rest) > 0 else "file"
        title = rest[1] if len(rest) > 1 else "Select"
        initial = rest[2] if len(rest) > 2 else ""
        return _run_tk_dialog_inline(kind, title, initial)
    if flag == "--internal-training-worker":
        import run_training_worker

        sys.argv = ["run_training_worker.py", *rest]
        return int(run_training_worker.main())
    if flag == "--internal-inference-worker":
        from thermoai import inference_worker

        sys.argv = ["thermoai.inference_worker", *rest]
        return int(inference_worker.main())
    if flag == "--internal-mcp-server":
        from thermoai import mcp_server

        sys.argv = ["thermoai.mcp_server", *rest]
        return int(mcp_server.main())
    if flag == "--internal-preflight":
        from thermoai import deployment

        return int(deployment.main(rest))
    if flag == "--internal-onnx-parity":
        import onnx_provider_parity

        sys.argv = ["onnx_provider_parity.py", *rest]
        return int(onnx_provider_parity.main())
    return None


def main() -> int | None:
    """Start the selected runtime; desktop defaults remain the original loopback flow."""
    multiprocessing.freeze_support()
    sub_rc = _dispatch_internal_subcommand()
    if sub_rc is not None:
        raise SystemExit(sub_rc)
    _ensure_standard_streams()
    if uvicorn is None:
        raise RuntimeError("uvicorn is required to start the HelioRise API server. Run the application launcher or install runtime extras.")
    if getattr(sys, "frozen", False) and not os.environ.get("SOLARPV_HOME") and not os.environ.get("DRONETHERMO_DATA"):
        default_exe_home = (
            Path(os.environ["LOCALAPPDATA"]) / "SolarPV_Thermography_AI"
            if os.name == "nt" and os.environ.get("LOCALAPPDATA")
            else Path.home() / "SolarPV_Thermography_AI"
        )
        default_exe_home.mkdir(parents=True, exist_ok=True)
        (default_exe_home / "data").mkdir(parents=True, exist_ok=True)
        os.environ["SOLARPV_HOME"] = str(default_exe_home)
        os.environ["DRONETHERMO_DATA"] = str(default_exe_home / "data")
    # The application emits structured, redacted request logs; avoid duplicate raw URL logs.
    deploy_mode = os.environ.get("SOLARPV_DEPLOY_MODE", "desktop").strip().casefold()
    if deploy_mode not in {"desktop", "hosted"}:
        raise RuntimeError("SOLARPV_DEPLOY_MODE must be 'desktop' or 'hosted'.")

    if deploy_mode == "hosted":
        # Prefer the existing desktop database directory when hosting is enabled.
        # SOLARPV_HOME remains the application home, not a second database location.
        data_root = Path(os.environ.get("DRONETHERMO_DATA") or os.environ.get("SOLARPV_HOME") or
                         Path.home() / "DroneThermoAI" / "data").expanduser()
        data_root.mkdir(parents=True, exist_ok=True)
        raw_port = os.environ.get("PORT", "").strip()
        try:
            port = int(raw_port) if raw_port else int(DEFAULT_PORT)
        except ValueError as exc:
            raise RuntimeError(f"PORT must be a valid integer between 1 and 65535 in hosted mode (got {raw_port!r}).") from exc
        if not 1 <= port <= 65535:
            raise RuntimeError("PORT must be between 1 and 65535 in hosted mode.")
        print(f"[startup] Preparing HelioRise hosted API v{__version__} on 0.0.0.0:{port}...", flush=True)
        print(f"[startup] Application data directory: {data_root}", flush=True)
        # Full hosted profiles must pass dependency, storage and accelerator checks.
        if os.environ.get("SOLARPV_TORCH_CHANNEL", "").strip():
            from thermoai.bundle_paths import bundle_root
            from thermoai.deployment import run_preflight
            report = run_preflight(bundle_root(), data_root)
            failures = [check for check in report["checks"] if check["required"] and check["status"] == "failed"]
            if failures:
                raise RuntimeError("Hosted preflight failed: " + "; ".join(
                    f"{check['name']}: {check['detail']}" for check in failures))
        # The API itself validates token, host allowlist and data-root configuration.
        from thermoai.api import create_app
        app = create_app(data_root / "app.sqlite3")
        app.state.local_port = int(port)
        server_socket = _bind_hosted_socket(port)
        # Local browser and remote clients share the same authenticated backend.
        if os.environ.get("SOLARPV_OPEN_LOCAL_UI", "").strip().casefold() in {"1", "true", "yes"}:
            threading.Thread(target=_open_browser_after_health, args=(port,),
                             name="hosted-local-ui-opener", daemon=True).start()
        try:
            limit_concurrency = max(16, min(4096, int(os.environ.get("SOLARPV_UVICORN_LIMIT_CONCURRENCY", "256") or 256)))
            timeout_keep_alive = max(2, min(120, int(os.environ.get("SOLARPV_UVICORN_TIMEOUT_KEEP_ALIVE", "75") or 75)))
            server = uvicorn.Server(uvicorn.Config(
                app, host="0.0.0.0", port=port, log_level="info", access_log=False,
                proxy_headers=True, forwarded_allow_ips=_trusted_proxy_ips(),
                limit_concurrency=limit_concurrency, timeout_keep_alive=timeout_keep_alive,
            ))
            server.run(sockets=[server_socket])
        finally:
            server_socket.close()
        return

    # Desktop mode: preserve the existing Windows-friendly loopback startup behavior.
    data_root = Path(os.environ.get("DRONETHERMO_DATA", Path.home() / "DroneThermoAI" / "data"))
    data_root.mkdir(parents=True, exist_ok=True)
    print(f"[startup] Preparing HelioRise — Solar PV Thermography Workstation v{__version__}...", flush=True)
    print(f"[startup] Application data directory: {data_root}", flush=True)

    # Bind DEFAULT_PORT directly first (~0.05ms) to avoid a 2s Windows TCP SYN timeout when closed.
    # Only probe HTTP on DEFAULT_PORT if that port is actually occupied.
    server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        server_socket.bind((HOST, int(DEFAULT_PORT)))
        port = int(server_socket.getsockname()[1])
        server_socket.listen(2048)
        server_socket.setblocking(False)
    except OSError:
        server_socket.close()
        existing_url = _probe_existing_instance(DEFAULT_PORT, timeout=1.0)
        if existing_url:
            reuse_url = f"{existing_url}?v={__version__}"
            print(f"[startup] A healthy HelioRise v{__version__} instance is already running at {existing_url}; reusing it.", flush=True)
            webbrowser.open(reuse_url, new=2, autoraise=True)
            return
        if os.environ.get("SOLARPV_BACKEND_RESTART_EXPECTED_PORT") == str(DEFAULT_PORT):
            # Never move a supervised restart to an unadvertised port: the tunnel targets DEFAULT_PORT.
            for attempt in range(30):
                candidate = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                try:
                    candidate.bind((HOST, DEFAULT_PORT))
                    candidate.listen(2048)
                    candidate.setblocking(False)
                    server_socket, port = candidate, DEFAULT_PORT
                    break
                except OSError:
                    candidate.close()
                    time.sleep(1)
            else:
                raise RuntimeError(f"Supervised restart could not recover port {DEFAULT_PORT}; refusing to switch ports.")
        else:
            server_socket, port = _bind_loopback_socket(0)

    url, _ = _urls(port)
    print(f"[startup] Starting the local API at {url}", flush=True)
    from thermoai.api import create_app
    from thermoai.ui import render_ui_html

    app = create_app(data_root / "app.sqlite3")
    app.state.local_port = int(port)
    threading.Thread(
        target=lambda: render_ui_html(ai_copilot_enabled=bool(getattr(app.state, "ai_copilot_enabled", True))),
        name="ui-html-prewarm",
        daemon=True,
    ).start()
    print("[startup] API application created. Waiting for Uvicorn readiness...", flush=True)
    threading.Thread(target=_open_browser_after_health, args=(port,),
                     name="web-ui-opener", daemon=True).start()
    v6_companions = _try_bind_ipv6_loopback_companion(port)
    try:
        limit_concurrency = max(16, min(4096, int(os.environ.get("SOLARPV_UVICORN_LIMIT_CONCURRENCY", "128") or 128)))
        timeout_keep_alive = max(2, min(120, int(os.environ.get("SOLARPV_UVICORN_TIMEOUT_KEEP_ALIVE", "75") or 75)))
        server = uvicorn.Server(uvicorn.Config(
            app, host=HOST, port=port, log_level="info", access_log=False, proxy_headers=False, forwarded_allow_ips="",
            limit_concurrency=limit_concurrency, timeout_keep_alive=timeout_keep_alive,
        ))
        restart_requested = threading.Event()
        # Only the trusted launcher supervises the reserved restart exit code; keep its port stable.
        if os.environ.get("SOLARPV_BACKEND_RESTART_SUPERVISED") == "1" and port == DEFAULT_PORT:
            def request_backend_restart():
                restart_requested.set()
                server.should_exit = True
            app.state.backend_restart_callback = request_backend_restart
        server.run(sockets=[server_socket, *v6_companions])
    finally:
        server_socket.close()
        for _s6 in v6_companions:
            try:
                _s6.close()
            except OSError:
                logging.getLogger(__name__).debug("IPv6 companion socket shutdown close skipped")
    return 75 if restart_requested.is_set() else None


if __name__ == "__main__":
    multiprocessing.freeze_support()
    from thermoai.windows_desktop_startup import desktop_entry

    desktop_rc = desktop_entry(Path(__file__).resolve(), sys.argv[1:])
    raise SystemExit(main() if desktop_rc is None else desktop_rc)
