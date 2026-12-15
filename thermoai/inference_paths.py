"""Safe input discovery helpers shared by API preflight and inference workers."""
from __future__ import annotations

import os
from pathlib import Path

from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file


SUPPORTED_RAW_IMAGE_SUFFIXES = {".tif", ".tiff", ".btf", ".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def discover_raw_image_paths(folder_value: str | Path | None) -> list[Path]:
    """Return sorted images below a user-selected folder or uploaded .zip archive without following links."""
    if not folder_value:
        raise ValueError("Select a folder containing raw thermal images.")
    folder = Path(folder_value).expanduser()
    if is_link_or_reparse_point(folder):
        raise ValueError(f"Raw-image folder does not exist or is a symbolic link: {folder}")
    if folder.is_file() and folder.suffix.lower() == ".zip":
        import zipfile

        extract_dir = folder.parent / f"{folder.stem}_extracted"
        extract_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(folder, "r") as zin:
            for member in zin.infolist():
                if member.is_dir():
                    continue
                rel = Path(member.filename)
                if rel.is_absolute() or ".." in rel.parts or rel.suffix.lower() not in SUPPORTED_RAW_IMAGE_SUFFIXES:
                    continue
                dest = (extract_dir / rel).resolve()
                dest.relative_to(extract_dir.resolve())
                dest.parent.mkdir(parents=True, exist_ok=True)
                if not dest.exists():
                    with zin.open(member, "r") as src_f, open(dest, "wb") as dst_f:
                        dst_f.write(src_f.read())
        folder = extract_dir
    elif not folder.is_dir():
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
            and not is_link_or_reparse_point(current_path / name)
        ]
        for filename in filenames:
            candidate = current_path / filename
            if candidate.suffix.lower() not in SUPPORTED_RAW_IMAGE_SUFFIXES or not is_regular_nonsymlink_file(candidate):
                continue
            try:
                resolved = candidate.resolve(strict=True)
                resolved.relative_to(folder)
            except (OSError, RuntimeError, ValueError):
                continue
            if is_regular_nonsymlink_file(resolved):
                files.append(resolved)
    files.sort(key=lambda item: (str(item).casefold(), str(item)))
    if not files:
        raise ValueError(f"No supported thermal images were found in: {folder}")
    return files
