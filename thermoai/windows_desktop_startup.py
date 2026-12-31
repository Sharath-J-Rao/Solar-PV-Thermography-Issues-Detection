"""Windows desktop supervision and opt-in sign-in autostart."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

STARTUP_NAME = "HelioRiseDesktop.cmd"
OPT_IN_NAME = "windows_autostart.enabled.txt"
RESTART_EXIT = 75


def supervise(entry: Path) -> int:
    """Keep a real parent alive even when an older launcher starts Python directly."""
    env = dict(os.environ)
    env["SOLARPV_BACKEND_RESTART_SUPERVISED"] = "1"  # Child may request graceful restart.
    command = [sys.executable, str(entry)]  # Re-import current source on each restart.
    while True:
        code = subprocess.call(command, cwd=str(entry.parent), env=env)
        if code != RESTART_EXIT:
            return code  # Never restart after a normal stop or unrelated crash.
        env["SOLARPV_BACKEND_RESTART_EXPECTED_PORT"] = "8765"  # Keep the tunnel target.
        time.sleep(2)


def _startup_file() -> Path:
    """Use Windows' actual per-user Startup folder, including redirected profiles."""
    import ctypes

    buffer = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 7, None, 0, buffer) != 0:
        raise OSError("Could not resolve the Windows Startup folder.")
    return Path(buffer.value) / STARTUP_NAME


def _startup_command(entry: Path, home: Path) -> str:
    """Quote paths and protect percent signs from CMD expansion."""
    def quote(path: Path) -> str:
        return '"' + str(path).replace("%", "%%") + '"'
    return (
        "@echo off\nsetlocal DisableDelayedExpansion\nchcp 65001 >nul\n"
        + quote(home / "venv" / "Scripts" / "python.exe") + " "
        + quote(entry) + " --windows-autostart " + quote(home) + "\n"
    )


def configure_windows_autostart(entry: Path, home: Path, enabled: bool) -> None:
    """Register a per-user sign-in launch without administrative permissions."""
    startup_file = _startup_file()
    marker = home / OPT_IN_NAME
    if enabled:
        if not (home / "venv" / "Scripts" / "python.exe").is_file():
            raise RuntimeError("The installed private Python environment is missing.")
        body = _startup_command(entry, home)
        if not startup_file.exists() or startup_file.read_text(encoding="utf-8") != body:
            temporary = startup_file.with_suffix(".tmp")
            temporary.write_text(body, encoding="utf-8")
            temporary.replace(startup_file)
        marker.write_text("1\n", encoding="utf-8")
    else:
        startup_file.unlink(missing_ok=True)
        marker.unlink(missing_ok=True)


def refresh_windows_autostart(entry: Path, home: Path) -> None:
    """Refresh an explicitly opted-in startup entry when a new version launches."""
    marker = home / OPT_IN_NAME
    if marker.is_file() and marker.read_text(encoding="utf-8").strip() == "1":
        configure_windows_autostart(entry, home, True)


def prepare_autostart_environment(home: Path, entry: Path) -> None:
    """Restore the same persistent directories as the normal desktop launcher."""
    home = home.resolve(strict=True)
    if not (home / "venv" / "Scripts" / "python.exe").is_file():
        raise RuntimeError("Cannot locate the installed HelioRise environment.")
    os.environ.update({
        "SOLARPV_HOME": str(home),
        "DRONETHERMO_DATA": str(home / "data"),
        "YOLO_CONFIG_DIR": str(home / ".ultralytics"),
        "MPLCONFIGDIR": str(home / ".matplotlib"),
        "PIP_CACHE_DIR": str(home / "cache" / "pip"),
        "PYTHONPATH": str(entry.parent),
        "SOLARPV_BACKEND_RESTART_EXPECTED_PORT": "8765",
    })
    os.chdir(entry.parent)


def desktop_entry(entry: Path, args: list[str]) -> int | None:
    """Handle desktop-only startup flags and supervise ordinary direct launches."""
    if os.name != "nt" or getattr(sys, "frozen", False):
        return None
    if args and args[0] in {"--enable-windows-autostart", "--disable-windows-autostart", "--windows-autostart"}:
        if len(args) != 2:
            raise SystemExit("Supply the permanent HelioRise Files folder.")
        home = Path(args[1]).resolve(strict=True)
        if args[0] == "--windows-autostart":
            prepare_autostart_environment(home, entry)
            return supervise(entry)
        configure_windows_autostart(entry, home, args[0] == "--enable-windows-autostart")
        print("HelioRise Windows sign-in startup updated.", flush=True)
        return 0
    if args or os.environ.get("SOLARPV_DEPLOY_MODE", "desktop").strip().casefold() != "desktop":
        return None  # Preserve internal worker and hosted entrypoints.
    home = os.environ.get("SOLARPV_HOME")
    if home:
        try:
            refresh_windows_autostart(entry, Path(home))
        except (OSError, RuntimeError) as exc:
            print(f"[startup] Could not refresh Windows sign-in startup: {exc}", flush=True)
    if os.environ.get("SOLARPV_BACKEND_RESTART_SUPERVISED") == "1":
        return None  # Existing launcher or Python parent already supervises this child.
    return supervise(entry)
