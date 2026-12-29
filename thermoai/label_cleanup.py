"""One-time cleanup for YOLO-OBB labels whose corners fall outside the image.

The app's YOLO-OBB label format stores four normalized image-space corners.
Rows with non-finite coordinates or any corner outside [0, 1] are removed.
Original label files and any images removed because no valid boxes remain are
backed up under _label_backups so the migration is recoverable.
"""
from __future__ import annotations

import hashlib
import math
import shutil
from datetime import datetime
from pathlib import Path
from typing import Iterable

BACKUP_DIR = "_label_backups"
SIDECAR_SUFFIXES = (".pgw", ".wld", ".prj", ".tfw", ".jgw", ".aux.xml")


def _backup_destination(backup_root: Path, stamp: str, category: str, source: Path) -> Path:
    """Build a stable, traversal-safe backup destination for one source file."""
    resolved = source.resolve()
    try:
        relative = resolved.relative_to(backup_root.resolve())
    except ValueError:
        token = hashlib.sha256(str(resolved).encode("utf-8", errors="replace")).hexdigest()[:16]
        relative = Path("external") / token / source.name
    return backup_root / BACKUP_DIR / stamp / category / relative


def _copy_backup(backup_root: Path, stamp: str, category: str, source: Path) -> str:
    """Copy one existing file to the migration backup and return its relative path."""
    backup_root = backup_root.resolve()
    destination = _backup_destination(backup_root, stamp, category, source)
    resolved_destination = destination.resolve()
    if resolved_destination != backup_root and backup_root not in resolved_destination.parents:
        raise ValueError("Label backup destination resolves outside the selected dataset root")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.exists():
        shutil.copy2(source, destination)
    return destination.relative_to(backup_root).as_posix()


def clean_out_of_bounds_pairs(
    image_label_pairs: Iterable[tuple[Path, Path]],
    backup_root: Path,
) -> dict[str, object]:
    """Remove OOB OBB rows in-place, backing up originals and deleting empty images.

    Only syntactically recognizable nine-field OBB rows are considered for the
    boundary rule. Malformed rows are deliberately left untouched so the normal
    validator can report them rather than silently discarding unrelated errors.
    Images that originally had labels and lose every annotation to this cleanup
    are removed from the active dataset; pre-existing empty label files are kept.
    """
    backup_root = Path(backup_root).expanduser().resolve()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    rows_removed = 0
    files_modified = 0
    images_removed = 0
    labels_removed = 0
    backup_paths: list[str] = []
    removed_images: list[str] = []
    seen: set[tuple[str, str]] = set()

    for image_path, label_path in image_label_pairs:
        image_path = Path(image_path)
        label_path = Path(label_path)
        if not image_path.is_file() or not label_path.is_file():
            continue
        pair_key = (str(image_path.resolve()).casefold(), str(label_path.resolve()).casefold())
        if pair_key in seen:
            continue
        seen.add(pair_key)

        try:
            original_text = label_path.read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise ValueError(f"Cannot read label file {label_path}: {exc}") from exc
        original_lines = original_text.splitlines()
        retained_lines: list[str] = []
        removed_from_file = 0

        for line in original_lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                retained_lines.append(line)
                continue
            fields = stripped.split()
            if len(fields) != 9:
                retained_lines.append(line)
                continue
            from .dataset_stat_cache import parse_strict_yolo_class_id
            if parse_strict_yolo_class_id(fields[0], max_id=255) is None:
                retained_lines.append(line)
                continue
            try:
                coordinates = [float(value) for value in fields[1:]]
            except ValueError:
                retained_lines.append(line)
                continue
            outside = any(
                not math.isfinite(value) or value < 0.0 or value > 1.0
                for value in coordinates
            )
            if outside:
                removed_from_file += 1
            else:
                retained_lines.append(line)

        if not removed_from_file:
            continue

        label_backup = _copy_backup(backup_root, stamp, "labels", label_path)
        backup_paths.append(label_backup)
        rows_removed += removed_from_file
        files_modified += 1

        remaining_annotation_rows = [
            line for line in retained_lines
            if line.strip() and not line.lstrip().startswith("#")
        ]

        if not remaining_annotation_rows:
            # Preserve recoverability, but remove this image from the active dataset.
            image_backup = _copy_backup(backup_root, stamp, "removed_images", image_path)
            backup_paths.append(image_backup)
            if label_path.is_file():
                label_path.unlink()
                labels_removed += 1
            image_path.unlink()
            images_removed += 1
            removed_images.append(str(image_path.resolve()))
            sidecars = [image_path.with_suffix(suffix) for suffix in SIDECAR_SUFFIXES]
            # GDAL PAM sidecars append .aux.xml after the image extension (e.g. tile.png.aux.xml).
            sidecars.append(image_path.with_name(image_path.name + ".aux.xml"))
            for sidecar in dict.fromkeys(sidecars):
                if sidecar.is_file():
                    backup_paths.append(_copy_backup(backup_root, stamp, "removed_sidecars", sidecar))
                    sidecar.unlink()
        else:
            # SIM-03: Preserve all valid rows/comments and write via O_EXCL|O_NOFOLLOW atomic_write_bytes (no predictable .tmp symlink).
            from .core.filesystem import atomic_write_bytes
            body = "\n".join(retained_lines)
            payload_text = body + ("\n" if original_text.endswith(("\n", "\r")) else "")
            atomic_write_bytes(label_path, payload_text.encode("utf-8"))

    if files_modified > 0:
        try:
            from .dataset_stat_cache import invalidate_dataset_stat_cache
            invalidate_dataset_stat_cache(backup_root)
        except Exception:
            import logging
            logging.getLogger(__name__).warning("DatasetStatCache invalidation failed after label cleanup in %s", backup_root, exc_info=True)

    return {
        "rows_removed": rows_removed,
        "files_modified": files_modified,
        "images_removed": images_removed,
        "labels_removed": labels_removed,
        "removed_images": removed_images,
        "backups": backup_paths,
        "backup_directory": f"{BACKUP_DIR}/{stamp}" if backup_paths else None,
    }
