"""Safe input discovery helpers shared by API preflight and inference workers."""
from __future__ import annotations
from thermoai.core.typing_utils import dict_or_empty
import logging

import json
import os
import shutil
import zipfile
from pathlib import Path
from typing import Any

from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file, reject_linked_path_components


SUPPORTED_RAW_IMAGE_SUFFIXES = {".tif", ".tiff", ".btf", ".jpg", ".jpeg", ".png", ".bmp", ".webp", ".fff", ".seq"}
SUPPORTED_CALIBRATION_SIDECAR_SUFFIXES = {".csv", ".txt", ".xml", ".xmp", ".pos"}
SUPPORTED_ORTHOMOSAIC_SUFFIXES = {".tif", ".tiff", ".btf", ".mbtiles"}
MAX_RAW_ARCHIVE_MEMBERS = 10000
MAX_RAW_MEMBER_BYTES = 512 * 1024 * 1024
MAX_ORTHO_MEMBER_BYTES = 32 * 1024 * 1024 * 1024
MAX_RAW_ARCHIVE_TOTAL_BYTES = 32 * 1024 * 1024 * 1024


def _clean_archive_member_relpath(raw_name: str) -> Path | None:
    """Validate a ZIP member path and reject Zip-Slip, macOS resource forks, and reserved names."""
    norm = str(raw_name or "").replace("\\", "/")
    if not norm or "\x00" in norm or ":" in norm:
        return None
    parts = norm.split("/")
    if any(p in {"", ".", "..", "__MACOSX"} or p.startswith("._") for p in parts):
        return None
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
    if any(p.upper().split(".", 1)[0] in reserved for p in parts):
        return None
    rel = Path(*parts)
    if rel.is_absolute() or ".." in rel.parts:
        return None
    return rel


def extract_zip_raw_images_folder(zip_path_input: str | Path) -> Path:
    """Safely unpack a .zip archive of raw thermal images (plus optional XMP/POS sidecars) and return its folder."""
    archive = Path(zip_path_input).expanduser()
    if is_link_or_reparse_point(archive) or not is_regular_nonsymlink_file(archive):
        raise ValueError(f"Raw-image ZIP archive does not exist or is a symbolic link: {archive}")
    st = archive.stat()
    stamp_payload = {"zip_name": archive.name, "size": int(st.st_size), "mtime_ns": int(st.st_mtime_ns)}
    extract_dir = archive.parent / f"{archive.stem}_extracted"
    if is_link_or_reparse_point(extract_dir):
        raise ValueError(f"Extraction directory cannot be a symbolic link: {extract_dir}")

    stamp_file = extract_dir / ".solarpv_zip_stamp.json"
    if extract_dir.is_dir() and stamp_file.is_file():
        try:
            old_stamp = json.loads(stamp_file.read_text(encoding="utf-8"))
            if (
                old_stamp.get("size") == stamp_payload["size"]
                and old_stamp.get("mtime_ns") == stamp_payload["mtime_ns"]
                and isinstance(old_stamp.get("members"), dict)
            ):
                return extract_dir.resolve(strict=True)
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback at line 57", exc_info=True)
        shutil.rmtree(extract_dir, ignore_errors=True)

    extract_dir.mkdir(parents=True, exist_ok=True)
    extract_root = extract_dir.resolve(strict=True)
    allowed_member_exts = SUPPORTED_RAW_IMAGE_SUFFIXES | SUPPORTED_CALIBRATION_SIDECAR_SUFFIXES
    extracted_images = 0
    extracted_members = 0
    extracted_total = 0
    member_manifest: dict[str, dict[str, Any]] = {}
    try:
        with zipfile.ZipFile(archive, "r") as zin:
            for member in zin.infolist():
                if member.is_dir():
                    continue
                if member.flag_bits & 0x1:
                    raise ValueError("Encrypted raw-image ZIP archives are not supported.")
                unix_mode = (member.external_attr >> 16) & 0o170000
                if unix_mode == 0o120000:
                    continue
                rel = _clean_archive_member_relpath(member.filename)
                if rel is None or rel.suffix.lower() not in allowed_member_exts:
                    continue
                extracted_members += 1
                if extracted_members > MAX_RAW_ARCHIVE_MEMBERS:
                    raise ValueError(f"Raw-image ZIP exceeds maximum file count ({MAX_RAW_ARCHIVE_MEMBERS}).")
                if member.file_size > MAX_RAW_MEMBER_BYTES:
                    raise ValueError(f"Raw-image ZIP member '{rel.name}' exceeds 512 MiB limit.")
                dest = (extract_root / rel).resolve(strict=False)
                dest.relative_to(extract_root)
                reject_linked_path_components(extract_root, dest, label="Extracted raw thermal image")
                dest.parent.mkdir(parents=True, exist_ok=True)
                if not dest.exists():
                    written = 0
                    with zin.open(member, "r") as src_f, dest.open("xb") as dst_f:
                        while chunk := src_f.read(1024 * 1024):
                            written += len(chunk)
                            extracted_total += len(chunk)
                            if written > MAX_RAW_MEMBER_BYTES:
                                raise ValueError(f"Raw-image ZIP member '{rel.name}' exceeded 512 MiB runtime bound.")
                            if extracted_total > MAX_RAW_ARCHIVE_TOTAL_BYTES:
                                raise ValueError("Raw-image ZIP expands beyond the 32 GiB safety limit.")
                            dst_f.write(chunk)
                rel_posix = rel.as_posix()
                member_manifest[rel_posix] = {
                    "archive_member": str(member.filename or rel_posix).replace("\\", "/"),
                    "extracted_relpath": rel_posix,
                    "crc32": f"{int(getattr(member, 'CRC', 0)) & 0xFFFFFFFF:08x}",
                    "size_bytes": int(member.file_size),
                }
                if rel.suffix.lower() in SUPPORTED_RAW_IMAGE_SUFFIXES:
                    extracted_images += 1
    except zipfile.BadZipFile as exc:
        raise ValueError(f"Invalid raw-image ZIP archive: {archive.name}") from exc
    if extracted_images == 0:
        raise ValueError(f"The ZIP archive '{archive.name}' contains no supported thermal images (TIFF, JPG, PNG, BMP, WEBP, FFF).")
    try:
        stamp_file.write_text(json.dumps({**stamp_payload, "members": member_manifest}), encoding="utf-8")
        if archive.parent.name == "complete" and archive.parent.parent.name == "uploads":
            marker = extract_root / ".solarpv-completed-upload"
            if not marker.exists() and not is_link_or_reparse_point(marker):
                marker.write_bytes(b"SolarPV completed browser-folder upload v1\n")
    except OSError:
        logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 113")
    return extract_root


def resolve_orthomosaic_or_zip_path(asset_value: str | Path | None) -> Path:
    """Resolve a direct GeoTIFF path OR extract the primary GeoTIFF (.tif/.tiff/.btf + .tfw/.prj sidecars) from a .zip archive."""
    if not asset_value:
        raise ValueError("Select one orthomosaic GeoTIFF or .zip file.")
    candidate = Path(asset_value).expanduser()
    if is_link_or_reparse_point(candidate):
        raise ValueError(f"Orthomosaic path cannot be a symbolic link: {candidate}")
    if not candidate.is_file():
        raise ValueError(f"Orthomosaic file not found: {candidate}")
    if candidate.suffix.lower() != ".zip":
        return candidate

    st = candidate.stat()
    stamp_payload = {"zip_name": candidate.name, "size": int(st.st_size), "mtime_ns": int(st.st_mtime_ns)}
    extract_dir = candidate.parent / f"{candidate.stem}_ortho_extracted"
    if is_link_or_reparse_point(extract_dir):
        raise ValueError(f"Orthomosaic extraction directory cannot be a symbolic link: {extract_dir}")

    stamp_file = extract_dir / ".solarpv_ortho_zip_stamp.json"
    if extract_dir.is_dir() and stamp_file.is_file():
        try:
            old_stamp = json.loads(stamp_file.read_text(encoding="utf-8"))
            cached_tif = Path(str(old_stamp.get("primary_tiff") or ""))
            if (
                old_stamp.get("size") == stamp_payload["size"]
                and old_stamp.get("mtime_ns") == stamp_payload["mtime_ns"]
                and cached_tif.is_file()
            ):
                return cached_tif.resolve(strict=True)
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback at line 146", exc_info=True)
        shutil.rmtree(extract_dir, ignore_errors=True)

    extract_dir.mkdir(parents=True, exist_ok=True)
    extract_root = extract_dir.resolve(strict=True)
    ortho_sidecars = SUPPORTED_ORTHOMOSAIC_SUFFIXES | {".tfw", ".wld", ".prj", ".aux", ".xml", ".ovr"}
    extracted_tiffs: list[Path] = []
    total_written = 0
    try:
        with zipfile.ZipFile(candidate, "r") as zin:
            for member in zin.infolist():
                if member.is_dir():
                    continue
                if member.flag_bits & 0x1:
                    raise ValueError("Encrypted orthomosaic ZIP archives are not supported.")
                unix_mode = (member.external_attr >> 16) & 0o170000
                if unix_mode == 0o120000:
                    continue
                rel = _clean_archive_member_relpath(member.filename)
                if rel is None:
                    continue
                low_name = rel.name.lower()
                if rel.suffix.lower() not in ortho_sidecars and not low_name.endswith(".aux.xml"):
                    continue
                if member.file_size > MAX_ORTHO_MEMBER_BYTES:
                    raise ValueError(f"Orthomosaic ZIP member '{rel.name}' exceeds 32 GiB limit.")
                dest = (extract_root / rel).resolve(strict=False)
                dest.relative_to(extract_root)
                reject_linked_path_components(extract_root, dest, label="Extracted orthomosaic")
                dest.parent.mkdir(parents=True, exist_ok=True)
                if not dest.exists():
                    written = 0
                    with zin.open(member, "r") as src_f, dest.open("xb") as dst_f:
                        while chunk := src_f.read(2 * 1024 * 1024):
                            written += len(chunk)
                            total_written += len(chunk)
                            if written > MAX_ORTHO_MEMBER_BYTES or total_written > MAX_ORTHO_MEMBER_BYTES:
                                raise ValueError("Orthomosaic ZIP exceeded the 32 GiB extraction safety limit.")
                            dst_f.write(chunk)
                if rel.suffix.lower() in SUPPORTED_ORTHOMOSAIC_SUFFIXES:
                    extracted_tiffs.append(dest)
    except zipfile.BadZipFile as exc:
        raise ValueError(f"Invalid orthomosaic ZIP archive: {candidate.name}") from exc
    if not extracted_tiffs:
        raise ValueError(f"The ZIP archive '{candidate.name}' does not contain a supported orthomosaic (.tif / .tiff / .btf / .mbtiles) file.")
    extracted_tiffs.sort(key=lambda p: (-p.stat().st_size, p.name.casefold()))
    primary = extracted_tiffs[0].resolve(strict=True)
    try:
        stamp_file.write_text(json.dumps({**stamp_payload, "primary_tiff": str(primary)}), encoding="utf-8")
        if candidate.parent.name == "complete" and candidate.parent.parent.name == "uploads":
            marker = extract_root / ".solarpv-completed-upload"
            if not marker.exists() and not is_link_or_reparse_point(marker):
                marker.write_bytes(b"SolarPV completed browser-folder upload v1\n")
    except OSError:
        logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 201")
    return primary


def discover_raw_image_paths(folder_value: str | Path | None) -> list[Path]:
    """Return sorted images below a user-selected folder or uploaded .zip archive without following links."""
    if not folder_value:
        raise ValueError("Select a folder or .zip archive containing raw thermal images.")
    folder = Path(folder_value).expanduser()
    if is_link_or_reparse_point(folder):
        raise ValueError(f"Raw-image folder or ZIP does not exist or is a symbolic link: {folder}")
    if is_regular_nonsymlink_file(folder) and folder.suffix.lower() == ".zip":
        folder = extract_zip_raw_images_folder(folder)
    elif not folder.is_dir():
        raise ValueError(f"Raw-image folder or .zip archive does not exist or is a symbolic link: {folder}")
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
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/inference_paths.py:235", exc_info=True)
                continue
            if is_regular_nonsymlink_file(resolved):
                if resolved.suffix.lower() == ".seq":
                    from .flir_radiometry import split_flir_seq_frames
                    seq_out = resolved.parent / f"{resolved.stem}_seq_frames"
                    split_frames = split_flir_seq_frames(resolved, seq_out)
                    files.extend(f.resolve(strict=True) for f in split_frames if is_regular_nonsymlink_file(f))
                else:
                    files.append(resolved)
    files = list(dict.fromkeys(files))
    files.sort(key=lambda item: (str(item).casefold(), str(item)))
    if not files:
        raise ValueError(f"No supported thermal images were found in: {folder}")
    return files


_ARCHIVE_STAMP_CACHE: dict[tuple[str, int], dict[str, Any]] = {}


def resolve_extracted_archive_member_lineage(image_path: str | Path) -> dict[str, Any]:
    """Resolve original Images ZIP archive name, member path, and CRC32 for an extracted thermal frame."""
    try:
        target = Path(image_path).expanduser().resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        return {}
    for parent in target.parents:
        stamp_p = parent / ".solarpv_zip_stamp.json"
        if not stamp_p.is_file() or is_link_or_reparse_point(stamp_p):
            continue
        try:
            mtime_ns = int(stamp_p.stat().st_mtime_ns)
            cache_k = (str(stamp_p), mtime_ns)
            stamp_doc = _ARCHIVE_STAMP_CACHE.get(cache_k)
            if stamp_doc is None:
                loaded = json.loads(stamp_p.read_text(encoding="utf-8"))
                if not isinstance(loaded, dict):
                    return {}
                if len(_ARCHIVE_STAMP_CACHE) >= 64:
                    _ARCHIVE_STAMP_CACHE.clear()
                _ARCHIVE_STAMP_CACHE[cache_k] = loaded
                stamp_doc = loaded
            rel_key = target.relative_to(parent.resolve(strict=False)).as_posix()
            members = dict_or_empty(stamp_doc.get("members"))
            m_info = members.get(rel_key) or {}
            return {
                "source_archive_name": str(stamp_doc.get("zip_name") or ""),
                "source_archive_member": str(m_info.get("archive_member") or rel_key),
                "source_member_crc32": m_info.get("crc32"),
                "source_member_size_bytes": m_info.get("size_bytes"),
            }
        except (OSError, ValueError):
            return {}
    return {}
