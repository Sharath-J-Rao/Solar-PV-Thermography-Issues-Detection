"""Unprivileged Windows-safe symlink / NTFS junction test helper (`HR-116`).

On Windows accounts without Developer Mode or Administrator `SeCreateSymbolicLinkPrivilege`,
`os.symlink` / `Path.symlink_to` fails with `OSError: [WinError 1314] A required privilege is not held by the client`.
`_winapi.CreateJunction` creates a genuine NTFS `IO_REPARSE_TAG_MOUNT_POINT` (`0xA0000003`) reparse point without
special privileges, which `thermoai.filesystem.is_link_or_reparse_point()` detects identically to a symbolic link.
"""
from __future__ import annotations

import os
from pathlib import Path


def _is_windows_host() -> bool:
    return os.name == "nt"


def plant_link_or_win_junction(
    link_path: str | Path,
    target_path: str | Path,
    *,
    target_is_directory: bool = False,
) -> Path:
    """Create a symbolic link at `link_path`, falling back to an NTFS junction on Windows `WinError 1314`."""
    lp = link_path if isinstance(link_path, Path) else Path(link_path)
    tp = target_path if isinstance(target_path, Path) else Path(target_path)
    try:
        lp.symlink_to(tp, target_is_directory=target_is_directory)
        return lp
    except OSError as exc:
        if not _is_windows_host() or getattr(exc, "winerror", None) != 1314:
            raise
        import _winapi

        if tp.is_dir():
            junc_target = tp.resolve()
        else:
            junc_target = (lp.parent / f".junction_target_{lp.name}").resolve()
            junc_target.mkdir(parents=True, exist_ok=True)
        _winapi.CreateJunction(str(junc_target), str(lp))
        return lp
