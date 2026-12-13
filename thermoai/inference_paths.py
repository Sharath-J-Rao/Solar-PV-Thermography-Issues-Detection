"""Safe input discovery helpers shared by API preflight and inference workers."""
from __future__ import annotations

import os
from pathlib import Path


SUPPORTED_RAW_IMAGE_SUFFIXES = {".tif", ".tiff", ".btf", ".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def discover_raw_image_paths(folder_value: str | Path | None) -> list[Path]:
    """Return sorted images below a user-selected folder without following links."""
    if not folder_value:
        raise ValueError("Select a folder containing raw thermal images.")
    folder = Path(folder_value).expanduser()
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(f"Raw-image folder does not exist or is a symbolic link: {folder}")
    if folder.name.casefold() == "images detected with anomaly":
        raise ValueError("Select the original raw-image folder, not the generated anomaly-output folder.")
    folder = folder.resolve(strict=True)
    files: list[Path] = []
    for current, directories, filenames in os.walk(folder, topdown=True, followlinks=False):
        current_path = Path(current)
        directories[:] = [
            name for name in directories
            if name.casefold() != "images detected with anomaly"
            and not (current_path / name).is_symlink()
        ]
        for filename in filenames:
            candidate = current_path / filename
            if candidate.is_symlink() or candidate.suffix.lower() not in SUPPORTED_RAW_IMAGE_SUFFIXES:
                continue
            try:
                resolved = candidate.resolve(strict=True)
                resolved.relative_to(folder)
            except (OSError, RuntimeError, ValueError):
                continue
            if resolved.is_file():
                files.append(resolved)
    files.sort(key=lambda item: str(item).casefold())
    if not files:
        raise ValueError(f"No supported thermal images were found in: {folder}")
    return files
