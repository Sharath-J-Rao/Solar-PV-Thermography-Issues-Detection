"""Frozen-executable (PyInstaller) and source-tree resource resolution helpers."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def is_frozen_exe() -> bool:
    """Return True when running inside a PyInstaller or frozen Windows executable."""
    return bool(getattr(sys, "frozen", False))


def executable_dir() -> Path:
    """Return the directory containing the frozen .exe, or the repository root in source mode."""
    if is_frozen_exe():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def bundle_root() -> Path:
    """Return PyInstaller's unpacked bundle root (_MEIPASS) or the repository root."""
    if is_frozen_exe():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidate = Path(str(meipass)).resolve()
            if candidate.is_dir():
                return candidate
        exe_parent = Path(sys.executable).resolve().parent
        internal = exe_parent / "_internal"
        if internal.is_dir():
            return internal
        return exe_parent
    return Path(__file__).resolve().parents[1]


def resolve_bundled_path(*parts: str) -> Path:
    """Locate a packaged resource across _MEIPASS, executable directory, and module ancestry."""
    rel = Path(*parts)
    candidates = [
        bundle_root() / rel,
        executable_dir() / rel,
        Path(__file__).resolve().parents[1] / rel,
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def windows_no_window_flags() -> int:
    """Return CREATE_NO_WINDOW on Windows so child CLI tools do not flash console windows."""
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) if os.name == "nt" else 0
