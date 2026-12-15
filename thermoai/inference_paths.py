"""Safe input discovery helpers shared by API preflight and inference workers."""
from __future__ import annotations

import os
import zipfile
from pathlib import Path

from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file, reject_linked_path_components


SUPPORTED_RAW_IMAGE_SUFFIXES = {".tif", ".tiff", ".btf", ".jpg", ".jpeg", ".png", ".bmp", ".webp"}
MAX_RAW_ARCHIVE_MEMBERS = 10000
MAX_RAW_MEMBER_BYTES = 512 * 1024 * 1024
MAX_RAW_ARCHIVE_TOTAL_BYTES = 16 * 1024 * 1024 * 1024


def discover_raw_image_paths(folder_value: str | Path | None) -> list[Path]:
    """Return sorted images below a user-selected folder or uploaded .zip archive without following links."""
    if not folder_value:
        raise ValueError("Select a folder containing raw thermal images.")
    folder = Path(folder_value).expanduser()
    if is_link_or_reparse_point(folder):
        raise ValueError(f"Raw-image folder does not exist or is a symbolic link: {folder}")
    if is_regular_nonsymlink_file(folder) and folder.suffix.lower() == ".zip":
        extract_dir = folder.parent / f"{folder.stem}_extracted"
        if is_link_or_reparse_point(extract_dir):
            raise ValueError(f"Extraction directory cannot be a symbolic link: {extract_dir}")
        extract_dir.mkdir(parents=True, exist_ok=True)
        extract_root = extract_dir.resolve(strict=True)
        extracted_members = 0
        extracted_total = 0
        try:
            with zipfile.ZipFile(folder, "r") as zin:
                for member in zin.infolist():
                    if member.is_dir():
                        continue
                    if member.flag_bits & 0x1:
                        raise ValueError("Encrypted raw-image ZIP archives are not supported.")
                    unix_mode = (member.external_attr >> 16) & 0o170000
                    if unix_mode == 0o120000:
                        continue
                    rel = Path(member.filename.replace("\\", "/"))
                    if rel.is_absolute() or ".." in rel.parts or rel.suffix.lower() not in SUPPORTED_RAW_IMAGE_SUFFIXES:
                        continue
                    extracted_members += 1
                    if extracted_members > MAX_RAW_ARCHIVE_MEMBERS:
                        raise ValueError(f"Raw-image ZIP exceeds maximum image count ({MAX_RAW_ARCHIVE_MEMBERS}).")
                    if member.file_size > MAX_RAW_MEMBER_BYTES:
                        raise ValueError(f"Raw-image ZIP member '{rel.name}' exceeds 512 MiB limit.")
                    extracted_total += int(member.file_size)
                    if extracted_total > MAX_RAW_ARCHIVE_TOTAL_BYTES:
                        raise ValueError("Raw-image ZIP expands beyond the 16 GiB safety limit.")
                    dest = (extract_root / rel).resolve(strict=False)
                    dest.relative_to(extract_root)
                    reject_linked_path_components(extract_root, dest, label="Extracted raw thermal image")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if not dest.exists():
                        written = 0
                        with zin.open(member, "r") as src_f, dest.open("xb") as dst_f:
                            while chunk := src_f.read(1024 * 1024):
                                written += len(chunk)
                                if written > MAX_RAW_MEMBER_BYTES:
                                    raise ValueError(f"Raw-image ZIP member '{rel.name}' exceeded declared size bound.")
                                dst_f.write(chunk)
        except zipfile.BadZipFile as exc:
            raise ValueError(f"Invalid raw-image ZIP archive: {folder.name}") from exc
        folder = extract_root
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
