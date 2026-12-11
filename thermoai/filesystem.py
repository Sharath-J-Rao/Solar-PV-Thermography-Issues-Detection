"""Shared, deterministic filesystem identity and hashing helpers."""
from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path


def normalized_path_key(path: str | Path) -> str:
    """Return a stable case-insensitive absolute path key for manifest matching."""
    return os.path.normcase(os.path.abspath(os.path.expanduser(str(path)))).casefold()


def sha256_file(path: str | Path, chunk_size: int = 1024 * 1024) -> str:
    """Hash a file incrementally so large thermal images never need loading into RAM."""
    if chunk_size < 1:
        raise ValueError("chunk_size must be a positive integer")
    digest = hashlib.sha256()
    with Path(path).expanduser().open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


class PathBoundaryError(ValueError):
    """Raised when a resolved path escapes an explicitly selected root."""


def resolve_within_root(
    root: str | Path,
    candidate: str | Path,
    *,
    label: str = "Path",
    must_exist: bool = False,
) -> Path:
    """Resolve a path and enforce containment after symlink resolution.

    Relative candidates are rooted under ``root``; absolute candidates are
    accepted only when their resolved target remains inside that root.
    ``strict=False`` still resolves existing symlink prefixes, preventing a
    not-yet-created child under an escaping symlink from bypassing the check.
    """
    try:
        resolved_root = Path(root).expanduser().resolve(strict=True)
        if not resolved_root.is_dir():
            raise PathBoundaryError("Selected root is not a directory")
        candidate_path = Path(candidate).expanduser()
        target = (candidate_path if candidate_path.is_absolute() else resolved_root / candidate_path).resolve(
            strict=must_exist
        )
        target.relative_to(resolved_root)
        return target
    except PathBoundaryError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise PathBoundaryError(f"{label} cannot be resolved safely within the selected root: {exc}") from exc


def is_regular_nonsymlink_file(path: str | Path) -> bool:
    """Return True only for an existing regular file, without following symlinks."""
    try:
        return stat.S_ISREG(Path(path).lstat().st_mode)
    except (OSError, RuntimeError):
        return False
