"""Dataset discovery, virtual train/validation splitting and training metrics helpers.

The virtual merge writes path-list/YAML/manifest files. Existing source labels receive a
one-time cleanup of OBB rows outside normalized image bounds, with backups under
_label_backups. Images left with no valid boxes after that cleanup are removed from the
active source dataset and backed up, rather than converted to background samples.
"""
from __future__ import annotations

from .filesystem import is_link_or_reparse_point

import csv
from functools import lru_cache
import hashlib
import json
import math
import logging
import os
import random
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .filesystem import normalized_path_key as _path_key, open_regular_file_verified, is_regular_nonsymlink_file
from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, normalize_module_type


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "__pycache__", "runs", "models", "logs", "cache",
    "dist", "build", "node_modules", "gray scale", "grayscale", "gray_scale",
}


class TrainingDataError(ValueError):
    """Invalid or incompatible training datasets."""


def _safe_yaml_load(path: Path) -> dict[str, Any]:
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - installed by the app requirements
        raise TrainingDataError("PyYAML is missing. Re-run the launcher to install app requirements.") from exc
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        raise TrainingDataError(f"Cannot read dataset YAML {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise TrainingDataError(f"Dataset YAML must contain a mapping: {path}")
    return value


def _class_names(config: dict[str, Any], yaml_path: Path) -> list[str]:
    """Normalize dataset names through the shared configuration parser."""
    from .config import ConfigError, normalize_dataset_class_names

    try:
        return normalize_dataset_class_names(
            config.get("names"), source=f"dataset YAML {yaml_path}", declared_count=config.get("nc")
        )
    except ConfigError as exc:
        raise TrainingDataError(str(exc)) from exc


def _dataset_root(config: dict[str, Any], yaml_path: Path) -> Path:
    raw = config.get("path")
    if raw in (None, ""):
        return yaml_path.parent.resolve()
    value = Path(str(raw)).expanduser()
    return (value if value.is_absolute() else yaml_path.parent / value).resolve()


def _resolve_entry(entry: str, root: Path) -> Path:
    value = Path(entry).expanduser()
    return (value if value.is_absolute() else root / value).resolve()


def _fast_norm_path(candidate: Path, root: Path) -> Path:
    """Fast lexical path normalization avoiding thousands of Windows GetFinalPathNameByHandle syscalls."""
    if candidate.is_absolute():
        return Path(os.path.normpath(str(candidate)))
    return Path(os.path.normpath(os.path.join(str(root), str(candidate))))


def _scan_dir_images_fast(directory: Path) -> list[Path]:
    """Recursively collect supported images using os.scandir (reuses Windows FindNextFile metadata)."""
    found: list[Path] = []
    stack: list[str] = [str(directory)]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            dot = entry.name.rfind(".")
                            if dot != -1 and entry.name[dot:].lower() in IMAGE_EXTENSIONS:
                                found.append(Path(entry.path))
                    except OSError:
                        logging.getLogger(__name__).debug("Skipped unreadable directory entry during image scan", exc_info=True)
        except OSError:
            logging.getLogger(__name__).debug("Skipped unreadable directory during image scan: %s", cur, exc_info=True)
    return found


def _read_image_list_file(path: Path, root: Path) -> list[Path]:
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError as exc:
        raise TrainingDataError(f"Cannot read image-list file {path}: {exc}") from exc
    output: list[Path] = []
    root_resolved = root.resolve()
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        candidate = Path(line).expanduser()
        output.append(_fast_norm_path(candidate, root_resolved))
    return output


def _expand_image_entry(entry: Any, root: Path) -> list[Path]:
    if entry is None or entry == "":
        return []
    entries = entry if isinstance(entry, list) else [entry]
    result: list[Path] = []
    for raw in entries:
        path = _resolve_entry(str(raw), root)
        if path.is_file() and path.suffix.lower() == ".txt":
            result.extend(_read_image_list_file(path, root))
        elif path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS:
            result.append(path)
        elif path.is_dir():
            result.extend(_scan_dir_images_fast(path))
        else:
            raise TrainingDataError(f"Training image path does not exist or is unsupported: {path}")
    return result


@lru_cache(maxsize=4096)
def _cached_casefold_dir_map(dir_path_str: str, dir_mtime_ns: int) -> dict[str, str]:
    """Cache case-folded directory entries on POSIX so missing labels never trigger O(N^2) iterdir()."""
    out: dict[str, str] = {}
    try:
        with os.scandir(dir_path_str) as it:
            for entry in it:
                out[entry.name.casefold()] = entry.path
    except OSError:
        logging.getLogger(__name__).debug("Could not cache directory listing for %s", dir_path_str, exc_info=True)
    return out


def _image_label_path(image_path: Path) -> Path:
    parts = list(image_path.parts)
    indexes = [i for i, part in enumerate(parts) if part.lower() == "images"]
    if not indexes:
        raise TrainingDataError(
            f"Image path must be inside an 'images' directory so its paired YOLO label can be found: {image_path}"
        )
    idx = indexes[-1]
    parts[idx] = "labels"
    default_label = Path(*parts).with_suffix(".txt")
    if os.path.isfile(default_label):
        return default_label
    # Windows NTFS is already case-insensitive: skip expensive POSIX fallback directory scan.
    if os.name == "nt":
        return default_label
    # POSIX case-insensitive fallback for `Labels/` directories or `.TXT` extensions (BUG-12), O(1) via dir cache.
    try:
        parent_of_images = Path(*parts[:idx]) if idx > 0 else Path(".")
        p_st = parent_of_images.stat()
        p_map = _cached_casefold_dir_map(str(parent_of_images), int(p_st.st_mtime_ns))
        lbl_dir_str = p_map.get("labels")
        if lbl_dir_str and os.path.isdir(lbl_dir_str):
            cur_dir = Path(lbl_dir_str)
            for sp in parts[idx + 1:-1]:
                cand_sub = cur_dir / sp
                if os.path.isdir(cand_sub):
                    cur_dir = cand_sub
                else:
                    sub_st = cur_dir.stat()
                    sub_map = _cached_casefold_dir_map(str(cur_dir), int(sub_st.st_mtime_ns))
                    matched_sub = sub_map.get(sp.casefold())
                    if not matched_sub or not os.path.isdir(matched_sub):
                        return default_label
                    cur_dir = Path(matched_sub)
            c_st = cur_dir.stat()
            file_map = _cached_casefold_dir_map(str(cur_dir), int(c_st.st_mtime_ns))
            matched_file = file_map.get((image_path.stem + ".txt").casefold())
            if matched_file and os.path.isfile(matched_file):
                return Path(matched_file)
    except OSError:
        logging.getLogger(__name__).debug("POSIX case-insensitive label fallback skipped", exc_info=True)
    return default_label


@lru_cache(maxsize=65536)
def _validate_and_count_single_obb_label(
    label_path_str: str, mtime_ns: int, size_bytes: int, class_count: int
) -> tuple[tuple[int, int], ...]:
    """Validate one YOLO-OBB label file once per file stat and return ((class_idx, count), ...)."""
    label_path = Path(label_path_str)
    try:
        lines = label_path.read_text(encoding="utf-8-sig").splitlines()
    except OSError as exc:
        raise TrainingDataError(f"Cannot read label file {label_path}: {exc}") from exc
    counts: dict[int, int] = {}
    Polygon = None
    for line_no, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        fields = stripped.split()
        if len(fields) != 9:
            raise TrainingDataError(
                f"Expected YOLO-OBB rows with 9 values (class + 4 XY corners), found {len(fields)} "
                f"at {label_path}:{line_no}. This app expects oriented-box labels."
            )
        try:
            cls = int(fields[0])
            coords = [float(value) for value in fields[1:]]
        except ValueError as exc:
            raise TrainingDataError(f"Non-numeric YOLO-OBB label at {label_path}:{line_no}") from exc
        if not 0 <= cls < class_count:
            raise TrainingDataError(
                f"Class index {cls} is outside 0..{class_count - 1} at {label_path}:{line_no}"
            )
        if not all(math.isfinite(value) and 0.0 <= value <= 1.0 for value in coords):
            raise TrainingDataError(f"OBB coordinates must be finite and normalized to 0..1 at {label_path}:{line_no}")
        p0 = (coords[0], coords[1])
        p1 = (coords[2], coords[3])
        p2 = (coords[4], coords[5])
        p3 = (coords[6], coords[7])
        points = (p0, p1, p2, p3)
        if len(set(points)) != 4:
            raise TrainingDataError(f"OBB must contain four distinct corners at {label_path}:{line_no}")
        # Fast convex-quadrilateral shoelace & cross-product turn check; falls back to GEOS only on concave quads.
        area2 = (
            (p0[0] * p1[1] - p1[0] * p0[1])
            + (p1[0] * p2[1] - p2[0] * p1[1])
            + (p2[0] * p3[1] - p3[0] * p2[1])
            + (p3[0] * p0[1] - p0[0] * p3[1])
        )
        c0 = (p1[0] - p0[0]) * (p2[1] - p1[1]) - (p1[1] - p0[1]) * (p2[0] - p1[0])
        c1 = (p2[0] - p1[0]) * (p3[1] - p2[1]) - (p2[1] - p1[1]) * (p3[0] - p2[0])
        c2 = (p3[0] - p2[0]) * (p0[1] - p3[1]) - (p3[1] - p2[1]) * (p0[0] - p3[0])
        c3 = (p0[0] - p3[0]) * (p1[1] - p0[1]) - (p0[1] - p3[1]) * (p1[0] - p0[0])
        strictly_convex = (c0 > 1e-12 and c1 > 1e-12 and c2 > 1e-12 and c3 > 1e-12) or (
            c0 < -1e-12 and c1 < -1e-12 and c2 < -1e-12 and c3 < -1e-12
        )
        if strictly_convex:
            if 0.5 * abs(area2) <= 1e-8:
                raise TrainingDataError(f"OBB corners form an invalid or zero-area polygon at {label_path}:{line_no}")
        else:
            if Polygon is None:
                from shapely.geometry import Polygon as _ShapelyPolygon
                Polygon = _ShapelyPolygon
            polygon = Polygon(points)
            if not polygon.is_valid or polygon.area <= 1e-8:
                raise TrainingDataError(f"OBB corners form an invalid or zero-area polygon at {label_path}:{line_no}")
        counts[cls] = counts.get(cls, 0) + 1
    return tuple(sorted(counts.items()))


def _validate_obb_labels(label_paths: Iterable[Path], class_count: int, yaml_path: Path) -> tuple[int, int]:
    labelled = 0
    missing = 0
    for label_path in label_paths:
        if not label_path.is_file():
            missing += 1
            continue
        labelled += 1
        try:
            st = label_path.stat()
        except OSError as exc:
            raise TrainingDataError(f"Cannot read label file {label_path}: {exc}") from exc
        _validate_and_count_single_obb_label(str(label_path), int(st.st_mtime_ns), int(st.st_size), int(class_count))
    return labelled, missing


_LEAF_ASSET_DIRS: frozenset[str] = frozenset({
    "images", "labels", "masks", "crops", "overviews", "annotated_images", "issue_images", "__pycache__",
})


def _walk_dataset_branch_for_yamls(branch_root: Path) -> list[Path]:
    hits: list[Path] = []
    for cur, dirs, files in os.walk(branch_root, topdown=True, followlinks=False):
        cur_path = Path(cur)
        matched_yaml = next((fn for fn in files if fn.casefold() == "data.yaml"), None)
        if matched_yaml is not None:
            cand = cur_path / matched_yaml
            if cand.is_file():
                hits.append(cand.resolve())
        dirs[:] = [
            d for d in dirs
            if not d.startswith(".")
            and d.lower() not in EXCLUDED_DIRS
            and d.lower() not in _LEAF_ASSET_DIRS
        ]
    return hits


def discover_dataset_yamls(parent_dir: str | Path) -> list[Path]:
    """Find data.yaml files in parallel across subfolders while pruning leaf images/labels directories."""
    from concurrent.futures import ThreadPoolExecutor

    parent = Path(parent_dir).expanduser()
    if not parent.exists() or not parent.is_dir():
        raise TrainingDataError(f"Dataset parent folder does not exist: {parent}")
    direct = parent / "data.yaml"
    if direct.is_file():
        return [direct.resolve()]
    try:
        direct_ci = next((p for p in parent.iterdir() if p.is_file() and p.name.casefold() == "data.yaml"), None)
        if direct_ci is not None:
            return [direct_ci.resolve()]
    except OSError:
        logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 279")
    top_subdirs: list[Path] = []
    try:
        for entry in sorted(parent.iterdir(), key=lambda p: p.name.casefold()):
            if not entry.is_dir() or entry.is_symlink():
                continue
            if entry.name.startswith(".") or entry.name.lower() in EXCLUDED_DIRS or entry.name.lower() in _LEAF_ASSET_DIRS:
                continue
            top_subdirs.append(entry)
    except OSError as exc:
        raise TrainingDataError(f"Cannot scan dataset parent folder {parent}: {exc}") from exc
    if not top_subdirs:
        return []
    workers = min(len(top_subdirs), min(8, max(1, os.cpu_count() or 4)))
    found: list[Path] = []
    if workers <= 1:
        for sub in top_subdirs:
            found.extend(_walk_dataset_branch_for_yamls(sub))
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for sub_hits in pool.map(_walk_dataset_branch_for_yamls, top_subdirs):
                found.extend(sub_hits)
    unique_found = sorted(set(found), key=lambda p: str(p).casefold())
    parent_is_gray_root = parent.name.lower() in {"gray scale", "grayscale", "gray_scale"} or any(
        anc.name.lower() in {"gray scale", "grayscale", "gray_scale"} for anc in parent.parents
    )
    if not parent_is_gray_root and len(unique_found) > 1:
        found_dirs = {str(p.parent.resolve()).casefold() for p in unique_found}
        filtered_out_mirrors: list[Path] = []
        for yp in unique_found:
            marker_p = yp.parent / ".grayscale_done.json"
            src_ds: str | None = None
            if marker_p.is_file():
                try:
                    m_obj = json.loads(marker_p.read_text(encoding="utf-8"))
                    src_ds = str(m_obj.get("source_dataset") or "").strip() or None
                except Exception:
                    src_ds = None
            else:
                try:
                    raw_y = yp.read_text(encoding="utf-8-sig")
                    if "is_grayscale_mirror: true" in raw_y.lower():
                        mm = re.search(r"^\s*mirror_source_dataset\s*:\s*(.+)$", raw_y, flags=re.IGNORECASE | re.MULTILINE)
                        if mm:
                            src_ds = mm.group(1).strip().strip('"').strip("'") or None
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal fallback at line 325", exc_info=True)
            if src_ds:
                try:
                    src_key = str(Path(src_ds).expanduser().resolve()).casefold()
                except Exception:
                    src_key = src_ds.casefold()
                if src_key in found_dirs and src_key != str(yp.parent.resolve()).casefold():
                    continue  # Skip co-located grayscale mirror when its original color dataset is also discovered
            filtered_out_mirrors.append(yp)
        return filtered_out_mirrors
    return unique_found




def _grayscale_mirror_source_dir(yaml_path: Path) -> Path | None:
    """Return the resolved original color dataset folder for a grayscale mirror, if recorded."""
    ds_dir = yaml_path.parent
    marker_p = ds_dir / ".grayscale_done.json"
    src_ds: str | None = None
    if marker_p.is_file():
        try:
            m_obj = json.loads(marker_p.read_text(encoding="utf-8"))
            src_ds = str(m_obj.get("source_dataset") or "").strip() or None
        except Exception:
            src_ds = None
    if not src_ds:
        try:
            raw_y = yaml_path.read_text(encoding="utf-8-sig")
            if "is_grayscale_mirror: true" in raw_y.lower():
                mm = re.search(r"^\s*mirror_source_dataset\s*:\s*(.+)$", raw_y, flags=re.IGNORECASE | re.MULTILINE)
                if mm:
                    src_ds = mm.group(1).strip().strip('"').strip("'") or None
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback at line 359", exc_info=True)
    if not src_ds:
        return None
    try:
        return Path(src_ds).expanduser().resolve()
    except Exception:
        return None


def _discover_grayscale_mirror_yamls(parent_dir: Path) -> list[Path]:
    """Find grayscale mirror data.yaml files under <parent>/gray scale (or co-located _gray mirrors)."""
    parent = Path(parent_dir).expanduser().resolve()
    if parent.name.lower() in {"gray scale", "grayscale", "gray_scale"} or any(
        anc.name.lower() in {"gray scale", "grayscale", "gray_scale"} for anc in parent.parents
    ):
        return []
    found: list[Path] = []
    for gray_name in ("gray scale", "grayscale", "gray_scale"):
        gray_dir = parent / gray_name
        if gray_dir.is_dir() and not gray_dir.is_symlink():
            try:
                found.extend(discover_dataset_yamls(gray_dir))
            except TrainingDataError:
                logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 382")
    # Also detect co-located `_gray` mirrors inside normal branches that were skipped by discover_dataset_yamls
    for cur, dirs, files in os.walk(parent, topdown=True, followlinks=False):
        cur_p = Path(cur)
        dirs[:] = [
            d for d in dirs
            if not d.startswith(".")
            and d.lower() not in EXCLUDED_DIRS
            and d.lower() not in _LEAF_ASSET_DIRS
        ]
        if any(fn.casefold() == "data.yaml" for fn in files):
            yp = (cur_p / "data.yaml").resolve()
            if _grayscale_mirror_source_dir(yp) is not None:
                found.append(yp)
    return sorted(set(found), key=lambda p: str(p).casefold())


def infer_dataset_parent_from_prepared_summary(summary: dict[str, Any] | None) -> Path:
    """Recover the durable source parent from a legacy prepared-dataset response.

    Older GUI clients submitted a temporary ``virtual_merge_.../data.yaml`` path.
    When that cache has been cleaned, the source paths in the server-generated
    preparation summary allow us to rebuild a fresh merge without relying on the
    expired cache. Reviewer-only supplemental datasets are excluded from inference
    of the selected source parent because they live in a separate project folder.
    """
    summary = summary if isinstance(summary, dict) else {}
    declared_parent = str(summary.get("source_parent") or "").strip()
    if declared_parent:
        try:
            candidate = Path(declared_parent).expanduser().resolve(strict=True)
            if (candidate.is_dir() and not candidate.name.casefold().startswith("virtual_merge_")
                    and discover_dataset_yamls(candidate)):
                return candidate
        except (OSError, RuntimeError, ValueError):
            logging.debug("Could not use the declared source-parent path in the prepared dataset summary.", exc_info=True)

    source_dirs: list[Path] = []
    expected_yamls: list[Path] = []
    for record in summary.get("sources") or []:
        if not isinstance(record, dict):
            continue
        if record.get("reviewed_missed_issues") or record.get("training_only"):
            continue
        raw_dir = str(record.get("dataset") or "").strip()
        raw_yaml = str(record.get("yaml") or "").strip()
        if not raw_dir or not raw_yaml:
            continue
        try:
            source_dir = Path(raw_dir).expanduser().resolve(strict=True)
            source_yaml = Path(raw_yaml).expanduser().resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            continue
        if (not source_dir.is_dir() or not source_yaml.is_file()
                or source_yaml.name.casefold() != "data.yaml" or source_yaml.parent != source_dir):
            continue
        source_dirs.append(source_dir)
        expected_yamls.append(source_yaml)

    if not source_dirs:
        raise TrainingDataError(
            "The prepared virtual dataset cache has expired and its original dataset parent could not be recovered. "
            "In Train → Training, select the real Datasets parent folder (not Files\\cache\\datasets\\virtual_merge_...), "
            "click Scan & prepare, then start training again."
        )
    try:
        common = Path(os.path.commonpath([str(path) for path in source_dirs])).resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise TrainingDataError(
            "The original source dataset folders do not share a recoverable parent. Select their real common parent "
            "folder in Train → Training and scan again."
        ) from exc
    if (not common.is_dir() or common == Path(common.anchor)
            or common.name.casefold().startswith("virtual_merge_")):
        raise TrainingDataError(
            "The prepared summary does not identify a safe dataset parent. Select the real Datasets folder and scan again."
        )
    discovered = set(discover_dataset_yamls(common))
    if not set(expected_yamls).issubset(discovered):
        raise TrainingDataError(
            "The original source dataset YAMLs have changed or are no longer under their common parent. "
            "Select the real Datasets folder and click Scan & prepare again."
        )
    return common


def _remove_deleted_images_from_image_lists(
    config: dict[str, Any], root: Path, removed_images: Iterable[str], yaml_path: Path
) -> int:
    """Remove migrated-away image paths from train/val .txt lists, backing up each list."""
    removed = {str(Path(item).expanduser().resolve()).casefold() for item in removed_images}
    if not removed:
        return 0
    changed = 0
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    backup_root = yaml_path.parent / "_label_backups" / stamp / "image_lists"
    for key in ("train", "val"):
        entries = config.get(key)
        for raw in (entries if isinstance(entries, list) else [entries]):
            if raw in (None, ""):
                continue
            list_path = _resolve_entry(str(raw), root)
            if not list_path.is_file() or list_path.suffix.lower() != ".txt":
                continue
            try:
                original = list_path.read_text(encoding="utf-8-sig")
            except OSError as exc:
                raise TrainingDataError(f"Cannot update image-list file after boundary cleanup: {list_path}: {exc}") from exc
            kept: list[str] = []
            removed_any = False
            for line in original.splitlines():
                clean = line.strip()
                if not clean or clean.startswith("#"):
                    kept.append(line)
                    continue
                item = Path(clean).expanduser()
                image_path = (item if item.is_absolute() else root / item).resolve()
                if str(image_path).casefold() in removed:
                    removed_any = True
                else:
                    kept.append(line)
            if removed_any:
                try:
                    relative = list_path.resolve().relative_to(yaml_path.parent.resolve())
                except ValueError:
                    relative = Path("external") / list_path.name
                backup = backup_root / relative
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(list_path, backup)
                temporary = list_path.with_name(list_path.name + ".cleanup.tmp")
                body = "\n".join(kept)
                temporary.write_text(body + ("\n" if original.endswith(("\n", "\r")) else ""), encoding="utf-8")
                temporary.replace(list_path)
                changed += 1
    return changed


def _known_absent_indices(config: dict[str, Any], names: list[str], yaml_path: Path) -> list[int]:
    """Resolve optional folder-level confirmed-absence classes from data.yaml."""
    raw_primary = config.get("known_absent_classes", [])
    raw_remapped = config.get("remapped_absent_classes", [])
    values: list[Any] = []
    for part in (raw_primary, raw_remapped):
        if part in (None, ""):
            continue
        if isinstance(part, list):
            values.extend(part)
        else:
            values.append(part)
    if not values:
        return []
    name_lookup = {name.casefold(): index for index, name in enumerate(names)}
    try:
        from .config import canonical_class_taxonomy
        taxonomy = canonical_class_taxonomy()
        display_lookup = {str(item["display_name"]).casefold(): int(item["model_index"])
                          for item in taxonomy["classes"]}
        stable_id_lookup = {int(item["class_id"]): int(item["model_index"])
                            for item in taxonomy["classes"]}
    except Exception:
        display_lookup, stable_id_lookup = {}, {}

    resolved: set[int] = set()
    for value in values:
        if isinstance(value, bool):
            raise TrainingDataError(f"Invalid known_absent_classes value {value!r} in {yaml_path}")
        if isinstance(value, int) or (isinstance(value, str) and value.strip().isdigit()):
            number = int(value)
            if 0 <= number < len(names):
                resolved.add(number)
            elif number in stable_id_lookup:
                resolved.add(stable_id_lookup[number])
            else:
                raise TrainingDataError(
                    f"known_absent_classes entry {value!r} is neither a model index 0..{len(names)-1} "
                    f"nor a configured stable class_id in {yaml_path}"
                )
            continue
        text = str(value).strip().casefold()
        index = name_lookup.get(text, display_lookup.get(text))
        if index is None or index >= len(names):
            raise TrainingDataError(
                f"Unknown known_absent_classes entry {value!r} in {yaml_path}. "
                "Use a configured class name, display name, model index or stable class_id."
            )
        resolved.add(index)
    return sorted(resolved)


def _source_module_type(config: dict[str, Any], yaml_path: Path) -> str:
    """Read or safely infer module type from explicit metadata / technology folder ancestry."""
    explicit = config.get("module_type")
    inferred: set[str] = set()
    for parent in list(yaml_path.resolve().parents)[:8]:
        try:
            candidate = normalize_module_type(parent.name, allow_mixed=True)
        except ValueError:
            continue
        if candidate in {"crystalline_silicon", "thin_film", "mixed"}:
            inferred.add(candidate)
    if len(inferred) > 1:
        raise TrainingDataError(
            f"Dataset {yaml_path.parent} is nested under conflicting module-technology folders. "
            "Keep poly and thin-film datasets in separate subfolders."
        )
    folder_type = next(iter(inferred)) if inferred else None
    if folder_type == "mixed":
        raise TrainingDataError(
            f"Dataset {yaml_path.parent} is marked as mixed technology. Split its labels into separate poly "
            "and thin_film dataset folders before training; mixed is an inference-only selection."
        )
    if explicit not in (None, ""):
        try:
            module_type = normalize_module_type(str(explicit), allow_mixed=False)
        except ValueError as exc:
            raise TrainingDataError(f"Invalid module_type in {yaml_path}: {exc}") from exc
        if folder_type and module_type != folder_type:
            raise TrainingDataError(
                f"Dataset metadata in {yaml_path} declares {module_type}, but its parent folder identifies "
                f"{folder_type}. Move the dataset into the matching technology folder or correct its metadata."
            )
        return module_type
    if folder_type:
        return folder_type
    return "other"


def folder_supervision_group_id(module_type: str, active_classes: list[int] | tuple[int, ...], absent_classes: list[int] | tuple[int, ...] = (), negative_weight: float = 1.0) -> str:
    normalized_type = normalize_module_type(module_type, allow_mixed=False)
    material = f"{normalized_type}|" + ",".join(str(int(item)) for item in sorted(set(int(x) for x in active_classes)))
    if absent_classes:
        material += "|absent=" + ",".join(str(int(i)) for i in sorted(set(int(x) for x in absent_classes)))
    if abs(float(negative_weight) - 1.0) > 1e-6:
        material += f"|negw={float(negative_weight):.4f}"
    return f"{normalized_type}_mask_{hashlib.sha256(material.encode('ascii')).hexdigest()[:12]}"


@lru_cache(maxsize=65536)
def _cached_file_sha256(image_path_str: str, mtime_ns: int, size_bytes: int) -> str:
    hasher = hashlib.sha256()
    with open(image_path_str, "rb") as image_handle:
        for chunk in iter(lambda: image_handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


@lru_cache(maxsize=65536)
def _cached_image_mode_category(image_path_str: str, mtime_ns: int, size_bytes: int) -> str:
    # HR-81-FAST-SCAN-PREPARE: O(1) PNG IHDR+IEND trailer validation & JPEG SOI/EOI check avoids
    # decompressing gigabytes of IDAT payloads during Scan & Prepare while still rejecting truncated PNGs.
    # Opt into full zlib CRC verification via SOLARPV_FULL_PNG_VERIFY=1.
    full_verify = str(os.environ.get("SOLARPV_FULL_PNG_VERIFY", "")).strip().lower() in {"1", "true", "yes", "on"}
    low_path = image_path_str.lower()
    if not full_verify and low_path.endswith(".png"):
        import struct
        import zlib
        if size_bytes < 45:
            raise ValueError(f"Truncated PNG file ({size_bytes} bytes; missing IDAT/IEND)")
        with open(image_path_str, "rb") as fh:
            head = fh.read(33)
            if len(head) < 33 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
                raise ValueError("Invalid PNG signature or IHDR header")
            ihdr_len = struct.unpack(">I", head[8:12])[0]
            if ihdr_len != 13:
                raise ValueError(f"Invalid PNG IHDR length: {ihdr_len}")
            w_px, h_px, bit_depth, color_type = struct.unpack(">IIBB", head[16:26])
            if w_px <= 0 or h_px <= 0:
                raise ValueError(f"Invalid PNG dimensions: {w_px}x{h_px}")
            expected_crc = zlib.crc32(head[12:29]) & 0xFFFFFFFF
            actual_crc = struct.unpack(">I", head[29:33])[0]
            if expected_crc != actual_crc:
                raise ValueError("Corrupt PNG IHDR CRC")
            fh.seek(-12, os.SEEK_END)
            tail = fh.read(12)
            if tail != b"\x00\x00\x00\x00IEND\xaeB`\x82":
                raise ValueError("Truncated PNG file (missing valid IEND trailer)")
        if color_type in (0, 4):
            return "grayscale"
        if color_type == 3:
            return "paletted"
        if color_type in (2, 6):
            return "color"
        return f"other:png_ct{color_type}_bd{bit_depth}"

    from PIL import Image

    if not full_verify and (low_path.endswith(".jpg") or low_path.endswith(".jpeg")):
        if size_bytes < 4:
            raise ValueError("Truncated JPEG file")
        with open(image_path_str, "rb") as fh:
            soi = fh.read(2)
            if soi != b"\xff\xd8":
                raise ValueError("Invalid JPEG SOI marker")
            fh.seek(max(0, size_bytes - 64))
            tail_jpg = fh.read(64)
            if b"\xff\xd9" not in tail_jpg:
                raise ValueError("Truncated JPEG file (missing EOI marker)")

    with Image.open(image_path_str) as image:
        mode = str(image.mode or "unknown")
        if full_verify:
            image.verify()
    if mode in {"1", "L", "LA", "I", "I;16", "I;16L", "I;16B", "F"}:
        return "grayscale"
    if mode == "P":
        return "paletted"
    if mode in {"RGB", "RGBA", "RGBX"}:
        return "color"
    return f"other:{mode}"


def _inspect_training_image_modes(images: list[Path]) -> dict[str, int]:
    """Count source image modes without changing pixels or file formats (fast PNG header + parallel stat-cached)."""
    try:
        import PIL.Image  # noqa: F401
    except ImportError:
        return {"inspection_unavailable": len(images)}

    def _one_mode(image_path: Path) -> str:
        try:
            st = image_path.stat()
            return _cached_image_mode_category(str(image_path), int(st.st_mtime_ns), int(st.st_size))
        except Exception as exc:
            raise TrainingDataError(f"Training image cannot be inspected ({image_path}): {exc}") from exc

    counts: dict[str, int] = {}
    if len(images) >= 128:
        from concurrent.futures import ThreadPoolExecutor as _ModePool
        workers = min(8, max(2, os.cpu_count() or 4))
        with _ModePool(max_workers=workers) as pool:
            categories = list(pool.map(_one_mode, images))
    else:
        categories = [_one_mode(p) for p in images]
    for category in categories:
        counts[category] = counts.get(category, 0) + 1
    return counts


def _load_source(yaml_path: Path) -> dict[str, Any]:
    config = _safe_yaml_load(yaml_path)
    from .gsd import load_dataset_gsd
    source_gsd = load_dataset_gsd(yaml_path, config)
    names = _class_names(config, yaml_path)
    from .config import DEFAULT_CLASSES_PATH, load_class_map, canonical_class_entries
    legacy_map = load_class_map(DEFAULT_CLASSES_PATH.with_name("classes_v1.json"))
    legacy_names = [legacy_map.model_by_index[i]["name"] for i in range(len(legacy_map.model_by_index))]
    legacy_taxonomy = names == legacy_names
    module_type = _source_module_type(config, yaml_path)
    root = _dataset_root(config, yaml_path)
    paths = _expand_image_entry(config.get("train"), root) + _expand_image_entry(config.get("val"), root)
    if not paths and (root / "images").is_dir():
        paths = _expand_image_entry("images", root)
    # HR-87-FAST-SCAN-PREPARE-V2: Single-pass existence check + deduplication (eliminates 3x redundant stat/resolve).
    unique_by_key: dict[str, Path] = {}
    missing_count = 0
    first_missing = ""
    for p in paths:
        p_str = str(p)
        key = p_str.casefold()
        if key in unique_by_key:
            continue
        if not os.path.isfile(p_str):
            missing_count += 1
            if not first_missing:
                first_missing = p_str
            continue
        unique_by_key[key] = p
    if missing_count:
        raise TrainingDataError(f"{missing_count} image paths listed in {yaml_path} do not exist; first: {first_missing}")
    images = sorted(unique_by_key.values(), key=lambda p: str(p).casefold())
    if not images:
        raise TrainingDataError(f"No supported training images were found from train/val entries in {yaml_path}")

    # Scanning and preparing a dataset must never modify the user's source files.
    cleanup = {
        "rows_removed": 0, "files_modified": 0, "images_removed": 0,
        "image_list_files_updated": 0, "backup_directory": None,
    }
    if not images:
        raise TrainingDataError(
            f"No labelled positive images remain in {yaml_path}. Check the paired labels and image paths."
        )
    labelled_images: list[Path] = []
    missing_label_files = 0
    empty_label_files = 0
    classes_present: set[int] = set()
    per_image_class_counts: dict[Path, tuple[tuple[int, int], ...]] = {}
    nc_expected = len(names)

    def _check_one_image_label(image: Path) -> tuple[Path, str, tuple[tuple[int, int], ...]]:
        label_path = _image_label_path(image)
        if not label_path.is_file():
            return image, "missing", ()
        try:
            st = label_path.stat()
        except OSError as exc:
            raise TrainingDataError(f"Cannot read label file {label_path}: {exc}") from exc
        if st.st_size == 0:
            return image, "empty", ()
        cls_pairs = _validate_and_count_single_obb_label(
            str(label_path), int(st.st_mtime_ns), int(st.st_size), nc_expected
        )
        if not cls_pairs:
            return image, "empty", ()
        return image, "ok", cls_pairs

    if len(images) >= 256:
        from concurrent.futures import ThreadPoolExecutor as _ImgPool
        lbl_workers = min(8, max(2, os.cpu_count() or 4))
        with _ImgPool(max_workers=lbl_workers) as pool:
            checked_rows = list(pool.map(_check_one_image_label, images))
    else:
        checked_rows = [_check_one_image_label(img) for img in images]

    for image, state_tag, cls_pairs in checked_rows:
        if state_tag == "missing":
            missing_label_files += 1
        elif state_tag == "empty":
            empty_label_files += 1
        else:
            labelled_images.append(image)
            per_image_class_counts[image] = cls_pairs
            for c_idx, _cnt in cls_pairs:
                classes_present.add(c_idx)
    images = labelled_images
    if not images:
        raise TrainingDataError(
            f"No labelled positive images remain in {yaml_path}. Images with missing or empty labels are excluded. "
            "To use background images, add them explicitly under Train → Negative Samples."
        )
    labelled_count = len(images)
    missing_labels = 0
    image_mode_counts = _inspect_training_image_modes(images)
    if legacy_taxonomy and 33 in classes_present:
        raise TrainingDataError(
            f"Legacy dataset {yaml_path} contains Clip Boundary labels at index 33. "
            "Remove those preparation-marker labels before training; they are not Combiner Box Offline."
        )
    known_absent = set(_known_absent_indices(config, names, yaml_path))
    index_by_name = {name: index for index, name in enumerate(names)}
    technology_absent_names = MODULE_TYPE_EXCLUDED_CLASS_NAMES[module_type]
    missing_technology_names = technology_absent_names.difference(index_by_name)
    if missing_technology_names:
        raise TrainingDataError(
            f"The canonical training taxonomy is missing technology-inapplicable classes for {module_type}: "
            + ", ".join(sorted(missing_technology_names))
        )
    known_absent.update(index_by_name[name] for name in technology_absent_names)
    overlap = classes_present & known_absent
    if overlap:
        conflict_names = [names[index] for index in sorted(overlap)]
        raise TrainingDataError(
            f"Dataset folder {yaml_path.parent} ({module_type}) marks classes both present and confirmed absent: {conflict_names}. "
            "Check the selected module technology and source labels; do not combine technologies in one dataset folder."
        )
    # Annotation exports declare reviewed model indices, including classes with no positives.
    raw_active = config.get("known_active_classes", [])
    if not isinstance(raw_active, list) or any(
        isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(names)
        for index in raw_active
    ):
        raise TrainingDataError(f"Invalid known_active_classes model indices in {yaml_path}")
    if legacy_taxonomy:
        # Legacy review status for Clip Boundary says nothing about CB Offline.
        known_absent.discard(33)
        raw_active = [index for index in raw_active if index != 33]
        names = [item["name"] for item in canonical_class_entries()]
    folder_known_classes = sorted(classes_present | known_absent | set(raw_active))
    if not folder_known_classes:
        raise TrainingDataError(f"No supervised classes could be derived from labelled data in {yaml_path}")

    return {
        "yaml_path": yaml_path,
        "dataset_dir": yaml_path.parent,
        "gsd": source_gsd,
        "names": names,
        "images": images,
        "per_image_class_counts": per_image_class_counts,
        "image_mode_counts": image_mode_counts,
        "module_type": module_type,
        "training_only": bool(config.get("training_only", False)),
        "reviewed_missed_issues": bool(config.get("reviewed_missed_issues", False)),
        "confirmed_positive_feedback": bool(config.get("confirmed_positive_feedback", False)),
        "classes_present": sorted(classes_present),
        "known_absent_classes": sorted(known_absent),
        "folder_known_classes": folder_known_classes,
        "labelled_images": labelled_count,
        "missing_labels": missing_labels + missing_label_files,
        "empty_labels_excluded": empty_label_files,
        "unlabelled_images_excluded": missing_label_files + empty_label_files,
        "boundary_rows_removed": int(cleanup["rows_removed"]),
        "boundary_label_files_modified": int(cleanup["files_modified"]),
        "boundary_images_removed": int(cleanup["images_removed"]),
        "boundary_image_list_files_updated": int(cleanup.get("image_list_files_updated", 0)),
        "boundary_backup_directory": cleanup["backup_directory"],
    }


def _select_validation_source_folders(
    sources: list[dict[str, Any]],
    source_images: list[list[Path]],
    validation_fraction: float,
    seed: int,
) -> tuple[set[int], dict[str, Any]]:
    """Select whole validation folders independently within each module technology.

    Poly/crystalline-silicon and thin-film therefore receive the same requested
    holdout fraction (subject to whole-folder rounding and class-coverage safety).
    Class coverage is checked *within* a technology; a thin-film folder can never
    make a Poly-only class appear represented in Poly training data, or vice versa.
    Training-only reviewer datasets can support class coverage but are never held out.
    """
    import zlib

    available = [index for index, images in enumerate(source_images) if images]
    if not available:
        raise TrainingDataError("Source-folder holdout has no labelled source folders with unique images.")

    by_technology: dict[str, list[int]] = {}
    for index in available:
        technology = str(sources[index].get("module_type") or "other").strip().casefold() or "other"
        by_technology.setdefault(technology, []).append(index)

    selected_all: set[int] = set()
    technology_summaries: dict[str, dict[str, Any]] = {}
    blocked_reasons: list[str] = []
    total_candidates = 0
    total_requested = 0

    for technology in sorted(by_technology):
        technology_indices = by_technology[technology]
        candidates = [
            index for index in technology_indices
            if not sources[index].get("training_only", False)
        ]
        training_only_count = sum(1 for index in technology_indices if sources[index].get("training_only", False))
        candidate_count = len(candidates)
        total_candidates += candidate_count

        if candidate_count < 2:
            technology_summaries[technology] = {
                "available_source_folders": candidate_count,
                "training_only_source_folders": training_only_count,
                "requested_validation_folders": 0,
                "selected_validation_folders": 0,
                "actual_validation_folder_fraction": 0.0,
                "validation_folders": [],
                "training_folders": [str(sources[index]["dataset_dir"]) for index in technology_indices],
                "status": "kept_in_training",
                "reason": "At least two ordinary source folders of this module technology are required for a safe folder holdout.",
            }
            continue

        # Round independently per technology. At least one complete folder is held
        # out when possible, but at least one ordinary folder always remains in train.
        desired_count = min(
            candidate_count - 1,
            max(1, int(math.floor(candidate_count * float(validation_fraction) + 0.5))),
        )
        total_requested += desired_count

        # Only same-technology source folders can satisfy same-technology class coverage.
        class_sources: dict[int, set[int]] = {}
        for index in technology_indices:
            for class_index in sources[index]["folder_known_classes"]:
                class_sources.setdefault(int(class_index), set()).add(index)

        stable_seed = (int(seed) + zlib.crc32(technology.encode("utf-8"))) & 0xFFFFFFFF
        ordered_candidates = list(candidates)
        random.Random(stable_seed).shuffle(ordered_candidates)
        selected_technology: set[int] = set()
        blocked: list[dict[str, Any]] = []
        for candidate in ordered_candidates:
            if len(selected_technology) >= desired_count:
                break
            candidate_classes = [int(value) for value in sources[candidate]["folder_known_classes"]]
            uncovered = [
                class_index for class_index in candidate_classes
                if len(class_sources.get(class_index, set()) - selected_technology - {candidate}) < 1
            ]
            if uncovered:
                blocked.append({
                    "folder": str(sources[candidate]["dataset_dir"]),
                    "classes_without_remaining_training_source": uncovered,
                })
                continue
            selected_technology.add(candidate)

        selected_all.update(selected_technology)
        validation_images = sum(len(source_images[index]) for index in selected_technology)
        total_technology_images = sum(len(source_images[index]) for index in technology_indices)
        actual_fraction = len(selected_technology) / candidate_count if candidate_count else 0.0
        status = "balanced" if len(selected_technology) == desired_count else (
            "reduced_for_class_coverage" if selected_technology else "kept_in_training"
        )
        technology_summaries[technology] = {
            "available_source_folders": candidate_count,
            "training_only_source_folders": training_only_count,
            "requested_validation_folders": desired_count,
            "selected_validation_folders": len(selected_technology),
            "actual_validation_folder_fraction": actual_fraction,
            "actual_validation_image_fraction": validation_images / total_technology_images if total_technology_images else 0.0,
            "validation_folders": [str(sources[index]["dataset_dir"]) for index in sorted(selected_technology)],
            "training_folders": [
                str(sources[index]["dataset_dir"])
                for index in technology_indices if index not in selected_technology
            ],
            "status": status,
            "class_coverage_blocked_candidates": blocked,
        }
        if len(selected_technology) < desired_count:
            blocked_reasons.append(
                f"{technology}: selected {len(selected_technology)} of {desired_count} requested validation folders "
                "because the remaining training folders would lose class coverage."
            )

    if total_candidates < 2:
        raise TrainingDataError(
            "Source-folder holdout needs at least two ordinary dataset folders with unique images. "
            "Reviewer-created missed-issue samples remain training-only and cannot serve as validation. "
            "Choose Image-level split when fewer than two ordinary source folders are available."
        )
    if not selected_all:
        details = " ".join(blocked_reasons)
        raise TrainingDataError(
            "Source-folder holdout cannot be created safely: class-coverage protection leaves no eligible "
            "validation folder in any module technology. Add more source folders covering the same classes, "
            "or choose Image-level split. " + details
        )

    total_images = sum(len(source_images[index]) for index in available)
    validation_images = sum(len(source_images[index]) for index in selected_all)
    all_validation_folders = [str(sources[index]["dataset_dir"]) for index in sorted(selected_all)]
    all_training_folders = [
        str(sources[index]["dataset_dir"])
        for index in available if index not in selected_all
    ]
    return selected_all, {
        "stratification_policy": (
            "The requested validation fraction is applied independently to Poly/crystalline-silicon "
            "and Thin-film source folders. Whole-folder rounding may produce different counts when "
            "the technology folder totals differ; class coverage is protected within each technology."
        ),
        "available_source_folders": total_candidates,
        "training_only_source_folders": sum(
            1 for index in available if sources[index].get("training_only", False)
        ),
        "selected_validation_folders": len(selected_all),
        "requested_validation_folders": total_requested,
        "actual_validation_folder_fraction": len(selected_all) / total_candidates if total_candidates else 0.0,
        "actual_validation_image_fraction": validation_images / total_images if total_images else 0.0,
        "training_class_coverage_preserved": True,
        "validation_folders": all_validation_folders,
        "training_folders": all_training_folders,
        "training_only_folders": [
            str(sources[index]["dataset_dir"])
            for index in available if sources[index].get("training_only", False)
        ],
        "technology_breakdown": technology_summaries,
        "warnings": blocked_reasons + [
            f"{technology}: only {summary['available_source_folders']} ordinary source folder(s) were found; "
            "this technology remains in training because a within-technology holdout cannot be formed."
            for technology, summary in technology_summaries.items()
            if summary.get("status") == "kept_in_training"
        ],
    }


def validate_negative_scope(indices: Any, class_count: int) -> list[int] | None:
    """Only an omitted scope means all-class background. Never widen malformed feedback."""
    if indices is None:
        return None
    if not isinstance(indices, list) or not indices or any(
        type(i) is not int or not 0 <= i < class_count for i in indices
    ):
        raise TrainingDataError("Invalid negative_class_indices. Select valid model class indices.")
    return sorted(set(indices))


def _split_negative_records_by_source_folder(
    negative_records: list[dict[str, Any]],
    validation_fraction: float,
    seed: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Hold out registered negative-sample folders as groups, without category leakage."""
    source_groups: dict[str, list[dict[str, Any]]] = {}
    for record in negative_records:
        source_name = str(record.get("source", record["source_path"].parent))
        source_key = source_name.casefold()
        source_groups.setdefault(source_key, []).append(record)

    # A negative category needs at least one registered source folder left in training.
    category_sources: dict[str, set[str]] = {}
    for source_key, records in source_groups.items():
        for category in {str(record["category"]) for record in records}:
            category_sources.setdefault(category, set()).add(source_key)

    # A source is eligible only when its categories also exist in another source folder.
    candidates = [
        source_key for source_key, records in source_groups.items()
        if all(len(category_sources.get(category, set())) > 1
               for category in {str(record["category"]) for record in records})
    ]
    # Keep every negative source in training when there is no safe whole-folder validation source.
    if not candidates:
        return list(negative_records), [], [
            "Registered Negative Samples were kept in training because no negative source folder could be held out "
            "without removing a category completely from negative-sample training."
        ]

    # Select at least one but never all negative source folders for validation.
    desired_count = min(len(source_groups) - 1, max(1, int(round(len(source_groups) * validation_fraction))))
    random.Random(int(seed) + 991).shuffle(candidates)
    selected: set[str] = set()
    for candidate in candidates:
        if len(selected) >= desired_count:
            break
        candidate_categories = {
            str(record["category"]) for record in source_groups[candidate]
        }
        # Preserve at least one training source for every negative category.
        if all(len(category_sources[category] - selected - {candidate}) >= 1
               for category in candidate_categories):
            selected.add(candidate)

    # Partition by original registered folder so related crops cannot cross the split.
    training = [record for source_key, records in source_groups.items() if source_key not in selected for record in records]
    validation = [record for source_key, records in source_groups.items() if source_key in selected for record in records]
    warnings = []
    if len(selected) < desired_count:
        warnings.append(
            "Fewer negative-sample folders were held out than requested to preserve at least one training source "
            "for every negative category."
        )
    return training, validation, warnings

def prepare_virtual_dataset(
    parent_dir: str | Path,
    output_root: str | Path,
    *,
    validation_fraction: float = 0.2,
    seed: int = 42,
    split_strategy: str = "image",
    technology_filter: str = "all",
    validation_dataset_dir: str | Path | None = None,
    negative_samples: list[dict[str, str]] | None = None,
    training_only_yamls: list[str | Path] | None = None,
    expected_dataset_yamls: list[str] | None = None,
    include_grayscale_mirrors: bool = False,
) -> dict[str, Any]:
    """Create path lists and a YOLO YAML while preserving positive source datasets.

    ``image`` preserves the existing per-folder image split. ``source_folder`` assigns each
    entire dataset folder to train or validation and protects classes that have only one source.
    ``testing_dataset`` uses all datasets in ``parent_dir`` for training and all datasets in
    ``validation_dataset_dir`` for validation.
    Positive sources remain in place; curated negatives are staged into the temporary cache.
    """
    if not 0.05 <= float(validation_fraction) <= 0.5:
        raise TrainingDataError("Validation fraction must be between 0.05 and 0.50")
    if split_strategy not in {"image", "source_folder", "testing_dataset"}:
        raise TrainingDataError("Split strategy must be 'image', 'source_folder', or 'testing_dataset'")
    parent = Path(parent_dir).expanduser().resolve()
    yaml_files = discover_dataset_yamls(parent)
    if expected_dataset_yamls is not None:
        try:
            expected = {Path(value).expanduser().resolve(strict=True) for value in expected_dataset_yamls}
        except OSError as exc:
            raise TrainingDataError(f"Expected dataset YAML is missing or unreadable: {exc}") from exc
        if not expected or set(yaml_files) != expected:
            raise TrainingDataError("Dataset membership changed after Make Data completion.")
    extra_yaml_files: list[Path] = []
    for value in training_only_yamls or []:
        try:
            candidate = Path(value).expanduser().resolve(strict=True)
        except OSError as exc:
            raise TrainingDataError(f"Invalid additional training-only dataset YAML: {value}: {exc}") from exc
        if not candidate.is_file() or candidate.name.casefold() != "data.yaml":
            raise TrainingDataError(f"Invalid additional training-only dataset YAML: {candidate}")
        if candidate not in yaml_files and candidate not in extra_yaml_files:
            extra_yaml_files.append(candidate)
    yaml_files = list(yaml_files) + extra_yaml_files
    if not yaml_files:
        raise TrainingDataError(f"No data.yaml files were found inside: {parent}")

    validation_yaml_files: list[Path] = []
    if split_strategy == "testing_dataset":
        val_dir_text = str(validation_dataset_dir or "").strip()
        if not val_dir_text:
            raise TrainingDataError("Select a testing dataset folder to use for validation.")
        val_parent = Path(val_dir_text).expanduser().resolve()
        validation_yaml_files = discover_dataset_yamls(val_parent)
        if not validation_yaml_files:
            raise TrainingDataError(f"No data.yaml files were found inside testing dataset folder: {val_parent}")
        val_yaml_set = set(validation_yaml_files)
        # If the user placed the testing folder inside parent_dir, keep it validation-only.
        yaml_files = [path for path in yaml_files if path not in val_yaml_set]
        if not yaml_files:
            raise TrainingDataError(
                "No training data.yaml files remain after excluding the testing dataset folder."
            )
        all_yaml_files = list(yaml_files) + [path for path in validation_yaml_files if path not in set(yaml_files)]
    else:
        all_yaml_files = list(yaml_files)

    grayscale_mirror_yaml_set: set[Path] = set()
    if include_grayscale_mirrors:
        val_dir_names_cf = {vp.parent.name.casefold() for vp in validation_yaml_files}
        val_dir_paths_cf = {str(vp.parent.resolve()).casefold() for vp in validation_yaml_files}
        existing_yaml_set = set(all_yaml_files)
        for gm_yaml in _discover_grayscale_mirror_yamls(parent):
            if gm_yaml in existing_yaml_set:
                continue
            gm_src = _grayscale_mirror_source_dir(gm_yaml)
            # Never pull a grayscale mirror whose original dataset belongs to the validation holdout folder!
            if gm_src is not None and str(gm_src).casefold() in val_dir_paths_cf:
                continue
            gm_stem = gm_yaml.parent.name
            gm_base_name = gm_stem[:-5] if gm_stem.casefold().endswith("_gray") else gm_stem
            if split_strategy == "testing_dataset" and (
                gm_stem.casefold() in val_dir_names_cf or gm_base_name.casefold() in val_dir_names_cf
            ):
                continue
            grayscale_mirror_yaml_set.add(gm_yaml)
            all_yaml_files.append(gm_yaml)

    from concurrent.futures import ThreadPoolExecutor

    # Deduplicate all discovered + training-only YAMLs by canonical path so nested feedback folders never collide
    _dedup_yamls: list[Path] = []
    _seen_yaml_keys: set[str] = set()
    for _yp in all_yaml_files:
        _yk = _path_key(_yp)
        if _yk not in _seen_yaml_keys:
            _seen_yaml_keys.add(_yk)
            _dedup_yamls.append(_yp)
    all_yaml_files = _dedup_yamls

    extra_yaml_set = set(extra_yaml_files)
    candidate_yaml_files: list[Path] = []
    if technology_filter in {"crystalline_silicon", "thin_film"}:
        def _filter_tech_yaml(y_path: Path) -> Path | None:
            y_cfg = _safe_yaml_load(y_path)
            if y_path in extra_yaml_set and not bool(y_cfg.get("training_only", False)):
                raise TrainingDataError(
                    f"Additional source {y_path} is not marked training_only: true. "
                    "Only reviewer-derived training-only datasets can use this input."
                )
            return y_path if _source_module_type(y_cfg, y_path) == technology_filter else None

        filter_workers = min(len(all_yaml_files), min(8, max(1, os.cpu_count() or 4)))
        if filter_workers <= 1:
            candidate_yaml_files = [p for p in (_filter_tech_yaml(y) for y in all_yaml_files) if p is not None]
        else:
            with ThreadPoolExecutor(max_workers=filter_workers) as pool:
                candidate_yaml_files = [p for p in pool.map(_filter_tech_yaml, all_yaml_files) if p is not None]
        if not candidate_yaml_files:
            raise TrainingDataError(
                f"No source dataset folders matched module technology filter {technology_filter!r}."
            )
    else:
        candidate_yaml_files = list(all_yaml_files)

    load_workers = min(len(candidate_yaml_files), min(8, max(1, os.cpu_count() or 4)))
    if load_workers <= 1:
        sources = [_load_source(path) for path in candidate_yaml_files]
    else:
        with ThreadPoolExecutor(max_workers=load_workers) as pool:
            sources = list(pool.map(_load_source, candidate_yaml_files))
    explicit_validation_source_indices = {
        idx for idx, src in enumerate(sources)
        if split_strategy == "testing_dataset" and src["yaml_path"] in set(validation_yaml_files)
    }
    for src in sources:
        if src["yaml_path"] in grayscale_mirror_yaml_set:
            src["is_grayscale_mirror_source"] = True
            src["training_only"] = True
            src["mirror_source_dir"] = _grayscale_mirror_source_dir(src["yaml_path"])
    # Ensure primary colour/validation sources are processed before grayscale mirrors so image-level val splits are complete first
    sources.sort(key=lambda s: 1 if s.get("is_grayscale_mirror_source", False) else 0)
    explicit_validation_source_indices = {
        idx for idx, src in enumerate(sources)
        if split_strategy == "testing_dataset" and src["yaml_path"] in set(validation_yaml_files)
    }
    # Additional review-derived sources are explicitly training-only. Do not accept
    # arbitrary YAML files through this optional API parameter.
    extra_set = set(extra_yaml_files)
    for source in sources:
        if source["yaml_path"] in extra_set and not source.get("training_only", False):
            raise TrainingDataError(
                f"Additional source {source['yaml_path']} is not marked training_only: true. "
                "Only reviewer-derived training-only datasets can use this input."
            )
    from .config import validate_class_names
    for source in sources:
        try:
            validate_class_names(source["names"], source=f"dataset YAML {source['yaml_path']}")
        except Exception as exc:
            raise TrainingDataError(str(exc)) from exc
    canonical_names = sources[0]["names"]
    for source in sources[1:]:
        if source["names"] != canonical_names:
            raise TrainingDataError(
                "Cannot virtually merge these datasets because their class names or class-index order differ. "
                f"Expected {canonical_names} from {sources[0]['yaml_path']}, but found {source['names']} "
                f"in {source['yaml_path']}. Harmonize class mappings before training."
            )

    rng = random.Random(int(seed))
    train_images: list[Path] = []
    val_images: list[Path] = []
    source_summaries: list[dict[str, Any]] = []
    globally_seen: set[Path] = set()
    image_groups: dict[str, str] = {}
    group_masks: dict[str, list[int]] = {}
    group_absent_masks: dict[str, list[int]] = {}
    group_labels: dict[str, list[str]] = {}
    group_module_types: dict[str, str] = {}
    source_group_records: list[dict[str, Any]] = []

    # Resolve duplicate source-image paths once, before choosing a split strategy.
    unique_source_images: list[list[Path]] = []
    for source in sources:
        unique_images = [image for image in source["images"] if image not in globally_seen]
        globally_seen.update(unique_images)
        unique_source_images.append(unique_images)

    # Choose held-out folders only after all class occurrences are known.
    source_split_details: dict[str, Any] = {}
    validation_source_indices: set[int] = set()
    if split_strategy == "source_folder":
        validation_source_indices, source_split_details = _select_validation_source_folders(
            sources, unique_source_images, validation_fraction, int(seed)
        )

    held_out_assets: set[str] = set()
    for source_index, source in enumerate(sources):
        active_classes = list(source["folder_known_classes"])
        # Equal masks share an augmentation group; dissimilar masks never share Mosaic/MixUp sources.
        module_type = str(source.get("module_type") or "other")
        group_id = folder_supervision_group_id(module_type, active_classes, source["known_absent_classes"])
        group_masks[group_id] = active_classes
        group_absent_masks[group_id] = list(source.get("known_absent_classes") or [])
        group_labels[group_id] = [source["names"][index] for index in active_classes]
        group_module_types[group_id] = module_type
        for image in source["images"]:
            key = _path_key(image)
            existing = image_groups.get(key)
            if existing is not None and existing != group_id:
                raise TrainingDataError(
                    f"Image {image} appears in multiple source folders with conflicting folder-level class masks. "
                    "Separate the source datasets or make their supervision masks identical."
                )
            image_groups[key] = group_id

        images = unique_source_images[source_index]
        if not images:
            raise TrainingDataError(
                f"Dataset '{source['dataset_dir']}' contributes no unique images after duplicate-path removal. "
                "Remove duplicate dataset entries or consolidate the source folders."
            )
        if source.get("is_grayscale_mirror_source", False):
            # Keep grayscale mirrors strictly aligned with their color counterpart's training split
            # so a tile and its grayscale copy can never land on opposite sides of train/val!
            m_src = source.get("mirror_source_dir")
            m_name = source["dataset_dir"].name
            m_base_cf = (m_name[:-5] if m_name.casefold().endswith("_gray") else m_name).casefold()
            if split_strategy == "source_folder":
                val_dirs_cf = {str(sources[vi]["dataset_dir"].resolve()).casefold() for vi in validation_source_indices}
                val_names_cf = {sources[vi]["dataset_dir"].name.casefold() for vi in validation_source_indices}
                if (m_src is not None and str(m_src).casefold() in val_dirs_cf) or (m_base_cf in val_names_cf):
                    training, validation = [], []
                    split_label = "skipped (validation mirror)"
                else:
                    training, validation = list(images), []
                    split_label = "train (grayscale mirror)"
            elif split_strategy == "image":
                # Keep only mirror images whose original color tile (scoped to mirror_source_dir when known) was NOT assigned to validation!
                scoped_vals = [
                    vp for vp in val_images
                    if m_src is None or str(m_src).casefold() in str(vp.resolve()).casefold()
                ] if m_src is not None else val_images
                val_stems_by_dir: set[str] = {vp.stem.casefold() for vp in (scoped_vals or val_images)}
                kept_gray = []
                for g_img in images:
                    gs = g_img.stem.casefold()
                    orig_s = gs[:-5] if gs.endswith("_gray") else gs
                    if gs in val_stems_by_dir or orig_s in val_stems_by_dir:
                        continue
                    kept_gray.append(g_img)
                training, validation = kept_gray, []
                split_label = "train (grayscale mirror)"
            else:
                training, validation = list(images), []
                split_label = "train (grayscale mirror)"
        elif source.get("training_only", False):
            # Reviewer-created missed-issue crops are always supplemental training data.
            # They can never leak into validation metrics under either split strategy.
            training, validation = list(images), []
            split_label = "training-only"
        elif split_strategy == "image":
            # Preserve the original per-folder image-level split behaviour.
            if len(images) < 2:
                raise TrainingDataError(
                    f"Dataset '{source['dataset_dir']}' has only {len(images)} unique image(s). At least 2 are "
                    "required for Image-level splitting; choose Source-folder holdout when multiple folders exist."
                )
            shuffled = list(images)
            rng.shuffle(shuffled)
            validation_count = min(len(shuffled) - 1, max(1, int(round(len(shuffled) * validation_fraction))))
            validation = shuffled[:validation_count]
            training = shuffled[validation_count:]
            split_label = "image-level"
        elif split_strategy == "testing_dataset":
            is_val = source_index in explicit_validation_source_indices
            validation = list(images) if is_val else []
            training = [] if is_val else list(images)
            split_label = "validation (testing dataset)" if validation else "train"
        else:
            # Source-folder mode assigns each ordinary folder to exactly one split.
            validation = images if source_index in validation_source_indices else []
            training = [] if source_index in validation_source_indices else images
            split_label = "validation" if validation else "train"

        if validation and not training and negative_samples:
            export = source["dataset_dir"] / "export_manifest.json"
            if export.is_file():
                doc = json.loads(export.read_text(encoding="utf-8"))
                if doc.get("orthomosaic_path"):
                    held_out_assets.add(_path_key(doc["orthomosaic_path"]))
        train_images.extend(training)
        if training and bool(source.get("reviewed_missed_issues", False)):
            train_images.extend(training)
        val_images.extend(validation)
        source_summaries.append({
            "dataset": str(source["dataset_dir"]),
            "yaml": str(source["yaml_path"]),
            "module_type": module_type,
            "gsd": source.get("gsd"),
            "images": len(images),
            "image_modes": dict(source.get("image_mode_counts") or {}),
            "training_only": bool(source.get("training_only", False)),
            "reviewed_missed_issues": bool(source.get("reviewed_missed_issues", False)),
            "confirmed_positive_feedback": bool(source.get("confirmed_positive_feedback", False)),
            "labelled_images": source["labelled_images"],
            "missing_label_files": source["missing_labels"],
            "empty_label_images_excluded": source.get("empty_labels_excluded", 0),
            "unlabelled_images_excluded": source.get("unlabelled_images_excluded", 0),
            "out_of_bounds_label_rows_removed": source.get("boundary_rows_removed", 0),
            "out_of_bounds_label_files_modified": source.get("boundary_label_files_modified", 0),
            "images_removed_no_valid_boxes": source.get("boundary_images_removed", 0),
            "image_list_files_updated": source.get("boundary_image_list_files_updated", 0),
            "label_backup_directory": source.get("boundary_backup_directory"),
            "classes_present_indices": source["classes_present"],
            "classes_present": [source["names"][index] for index in source["classes_present"]],
            "known_absent_class_indices": source["known_absent_classes"],
            "known_absent_classes": [source["names"][index] for index in source["known_absent_classes"]],
            "active_class_indices": active_classes,
            "active_classes": [source["names"][index] for index in active_classes],
            "supervision_group": group_id,
            "split": split_label,
            "train_images": len(training),
            "val_images": len(validation),
        })
        source_group_records.append({
            "dataset": str(source["dataset_dir"]),
            "yaml": str(source["yaml_path"]),
            "supervision_group": group_id,
            "module_type": module_type,
            "active_class_indices": active_classes,
            "active_classes": [source["names"][index] for index in active_classes],
            "split": split_label,
            "training_only": bool(source.get("training_only", False)),
        })

    if not train_images or not val_images:
        raise TrainingDataError("The combined dataset did not produce both training and validation images")

    from .gsd import summarize_training_gsd
    training_gsd = summarize_training_gsd(sources)

    # Deduplicate curated background images by source path and content hash.
    negative_records: list[dict[str, Any]] = []
    negative_seen_paths: set[str] = set()
    negative_seen_hashes: set[str] = set()
    positive_paths = {str(item).casefold() for item in globally_seen}
    positive_hashes: set[str] = set()
    duplicate_negative_images_skipped = 0
    def _hash_image_file(img_p: Path) -> str:
        st = img_p.stat()
        return _cached_file_sha256(str(img_p), int(st.st_mtime_ns), int(st.st_size))

    def _negative_conflicts_technology(sample_dict: dict[str, str], active_filter: str) -> bool:
        if active_filter not in {"crystalline_silicon", "thin_film"}:
            return False
        for raw_p in (sample_dict.get("source"), sample_dict.get("path")):
            if not raw_p:
                continue
            for part in Path(str(raw_p)).parts:
                try:
                    part_tech = normalize_module_type(part, allow_mixed=False)
                except ValueError:
                    continue
                if part_tech in {"crystalline_silicon", "thin_film"} and part_tech != active_filter:
                    return True
        return False

    resolved_negative_candidates: list[tuple[dict[str, str], Path, int]] = []
    negative_candidate_sizes: set[int] = set()
    holdout_skips = 0
    for sample in negative_samples or []:
        if sample.get("asset_path") and _path_key(sample["asset_path"]) in held_out_assets:
            holdout_skips += 1
            continue
        if _negative_conflicts_technology(sample, technology_filter):
            continue
        try:
            source_image = Path(str(sample.get("path", ""))).expanduser().resolve(strict=True)
            st_size = int(source_image.stat().st_size)
        except (OSError, RuntimeError) as exc:
            raise TrainingDataError(f"A registered negative-sample image is unavailable: {sample.get('path')}: {exc}") from exc
        if not source_image.is_file() or source_image.suffix.lower() not in IMAGE_EXTENSIONS:
            raise TrainingDataError(f"Unsupported or missing negative-sample image: {source_image}")
        resolved_negative_candidates.append((sample, source_image, st_size))
        negative_candidate_sizes.add(st_size)

    if resolved_negative_candidates:
        size_matched_positives: list[Path] = []
        for positive_image in globally_seen:
            try:
                if int(positive_image.stat().st_size) in negative_candidate_sizes:
                    size_matched_positives.append(positive_image)
            except OSError as exc:
                raise TrainingDataError(f"Cannot read positive dataset image {positive_image}: {exc}") from exc
        if size_matched_positives:
            hash_workers = min(len(size_matched_positives), min(8, max(1, os.cpu_count() or 4)))
            try:
                if hash_workers <= 1:
                    positive_hashes.update(_hash_image_file(p) for p in size_matched_positives)
                else:
                    with ThreadPoolExecutor(max_workers=hash_workers) as pool:
                        positive_hashes.update(pool.map(_hash_image_file, size_matched_positives))
            except OSError as exc:
                raise TrainingDataError(f"Cannot read positive dataset image: {exc}") from exc

    # HR-87-FAST-SCAN-PREPARE-V2: Parallel negative-sample SHA-256 hashing.
    dedup_neg_candidates: list[tuple[dict[str, str], Path, str]] = []
    for sample, source_image, _st_size in resolved_negative_candidates:
        path_key = str(source_image).casefold()
        if path_key in positive_paths or path_key in negative_seen_paths:
            duplicate_negative_images_skipped += 1
            continue
        negative_seen_paths.add(path_key)
        dedup_neg_candidates.append((sample, source_image, path_key))
    neg_digests: list[str] = []
    if dedup_neg_candidates:
        neg_workers = min(len(dedup_neg_candidates), min(8, max(1, os.cpu_count() or 4)))
        try:
            if neg_workers <= 1:
                neg_digests = [_hash_image_file(src_img) for _, src_img, _ in dedup_neg_candidates]
            else:
                with ThreadPoolExecutor(max_workers=neg_workers) as pool:
                    neg_digests = list(pool.map(lambda row: _hash_image_file(row[1]), dedup_neg_candidates))
        except OSError as exc:
            raise TrainingDataError(f"Cannot read negative-sample image: {exc}") from exc
    for (sample, source_image, _neg_pkey), digest in zip(dedup_neg_candidates, neg_digests):
        if digest in negative_seen_hashes or digest in positive_hashes:
            duplicate_negative_images_skipped += 1
            continue
        negative_seen_hashes.add(digest)
        clean_neg_cls = validate_negative_scope(sample.get("negative_class_indices"), len(canonical_names))
        negative_records.append({
            "source_path": source_image,
            "category": str(sample.get("category", "other")),
            "hard_negative": bool(sample.get("hard_negative")) or "hard_negatives" in {
                p.casefold() for p in Path(str(sample.get("source", source_image.parent))).parts
            },
            "negative_class_indices": clean_neg_cls,
            "negative_weight": float(sample.get("negative_weight")) if sample.get("negative_weight") is not None else None,
            "source": str(sample.get("source", source_image.parent)),
            "sha256": digest,
        })

    out_base = Path(output_root).expanduser().resolve()
    # Curated negatives are copied into the temporary virtual dataset. Estimate
    # those copies before creating output folders so low-disk failures are early
    # and leave no half-built cache behind. Positive sources remain in place.
    staged_bytes = sum(int(record["source_path"].stat().st_size) for record in negative_records)
    metadata_overhead = 2 * 1024 * 1024 + 4096 * len(negative_records)
    required_stage_bytes = staged_bytes + metadata_overhead
    try:
        from .storage_guard import require_disk_space

        raw_reserve = os.environ.get("SOLARPV_TRAINING_DISK_RESERVE_BYTES", str(256 * 1024 * 1024))
        try:
            reserve_bytes = max(0, int(raw_reserve))
        except (TypeError, ValueError):
            reserve_bytes = 256 * 1024 * 1024
        disk_report = require_disk_space(
            out_base, required_bytes=required_stage_bytes, reserve_bytes=reserve_bytes,
            purpose="training dataset preparation",
        )
    except OSError as exc:
        raise TrainingDataError(str(exc)) from exc
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    safe_parent = re.sub(r"[^A-Za-z0-9._-]+", "_", parent.name) or "datasets"
    merged_dir = out_base / f"virtual_merge_{safe_parent}_{stamp}"
    merged_dir.mkdir(parents=True, exist_ok=False)
    negative_train_images: list[Path] = []
    negative_val_images: list[Path] = []
    negative_source_counts: dict[tuple[str, str], int] = {}
    negative_split_warnings: list[str] = []
    negative_category_splits: dict[str, dict[str, int]] = {}
    if negative_records:
        # Put copied negatives in a normal images/labels layout so Ultralytics resolves empty labels.
        negative_root = merged_dir / "negative_samples"
        negative_images_dir = negative_root / "images"
        negative_labels_dir = negative_root / "labels"
        negative_images_dir.mkdir(parents=True)
        negative_labels_dir.mkdir(parents=True)
        negative_training: list[dict[str, Any]] = []
        negative_validation: list[dict[str, Any]] = []
        class_only_neg_weights: dict[str, float] = {}
        # Reviewer feedback is supplemental training data. Split only ordinary background.
        ordinary = []
        for record in negative_records:
            if record["hard_negative"] or record["negative_class_indices"]:
                negative_training.append(record)
            else:
                ordinary.append(record)
        if split_strategy == "testing_dataset":
            negative_training.extend(ordinary)
        elif split_strategy == "source_folder" and ordinary:
            train_bg, negative_validation, negative_split_warnings = _split_negative_records_by_source_folder(
                ordinary, validation_fraction, int(seed)
            )
            negative_training.extend(train_bg)
        else:
            negative_groups: dict[str, list[dict[str, Any]]] = {}
            for record in ordinary:
                negative_groups.setdefault(record["category"], []).append(record)
            for category, category_records in sorted(negative_groups.items()):
                category_seed = int(seed) + int(hashlib.sha256(category.encode("utf-8")).hexdigest()[:8], 16)
                random.Random(category_seed).shuffle(category_records)
                val_count = min(len(category_records) - 1, max(1, int(round(len(category_records) * validation_fraction))))
                negative_training.extend(category_records[val_count:])
                negative_validation.extend(category_records[:val_count])
        for category in sorted({r["category"] for r in negative_records}):
            negative_category_splits[category] = {
                "train": sum(r["category"] == category for r in negative_training),
                "validation": sum(r["category"] == category for r in negative_validation),
            }
        for split_items, split_paths in ((negative_training, negative_train_images),
                                         (negative_validation, negative_val_images)):
            for record in split_items:
                source_image = record["source_path"]
                safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", source_image.stem)[:60] or "background"
                output_name = f"{record['sha256'][:16]}_{safe_stem}{source_image.suffix.lower()}"
                target_image = negative_images_dir / output_name
                # HR-87-FAST-SCAN-PREPARE-V2: Zero-copy hardlink on same filesystem, automatic copy2 fallback.
                if not os.path.exists(target_image):
                    try:
                        os.link(source_image, target_image)
                    except OSError:
                        shutil.copy2(source_image, target_image)
                # Empty YOLO-OBB label files mark the complete image as a background sample.
                (negative_labels_dir / f"{target_image.stem}.txt").write_text("", encoding="utf-8")
                split_paths.append(target_image)
                scoped_cls = record.get("negative_class_indices")
                if isinstance(scoped_cls, list) and scoped_cls:
                    scoped_gid = "class_only_neg_2x_" + "_".join(str(c) for c in scoped_cls)
                    weight = max(0.1, min(4.0, float(record.get("negative_weight") or 2.0)))
                    if weight != 2.0:
                        scoped_gid += f"_w{weight}"
                    image_groups[_path_key(target_image)] = scoped_gid
                    if scoped_gid not in group_masks:
                        group_masks[scoped_gid] = list(scoped_cls)
                        group_absent_masks[scoped_gid] = list(scoped_cls)
                        group_labels[scoped_gid] = [canonical_names[c] for c in scoped_cls]
                        group_module_types[scoped_gid] = "all"
                        class_only_neg_weights[scoped_gid] = weight
                else:
                    is_hard_neg_rec = bool(record.get("hard_negative")) or ("hard_negatives" in {p.casefold() for p in Path(str(record.get("source", ""))).parts})
                    image_groups[_path_key(target_image)] = "hard_negative_2x" if is_hard_neg_rec else "all_classes_negative"
                source_key = (record["source"], record["category"])
                negative_source_counts[source_key] = negative_source_counts.get(source_key, 0) + 1
        train_images.extend(negative_train_images)
        val_images.extend(negative_val_images)

    if holdout_skips:
        negative_split_warnings.append(f"Skipped {holdout_skips} negatives from held-out orthomosaics.")
    group_negative_weights: dict[str, float] = {}
    scoped_count = sum(bool(r["negative_class_indices"]) for r in negative_records)
    hard_negative_count = sum(
        1 for r in negative_records if r["hard_negative"] and not r["negative_class_indices"]
    )
    all_class_neg_count = len(negative_records) - scoped_count - hard_negative_count
    if negative_records:
        if all_class_neg_count > 0:
            group_masks["all_classes_negative"] = list(range(len(canonical_names)))
            group_absent_masks["all_classes_negative"] = list(range(len(canonical_names)))
            group_labels["all_classes_negative"] = list(canonical_names)
            group_module_types["all_classes_negative"] = "all"
            group_negative_weights["all_classes_negative"] = 1.0
        if hard_negative_count > 0:
            group_masks["hard_negative_2x"] = list(range(len(canonical_names)))
            group_absent_masks["hard_negative_2x"] = list(range(len(canonical_names)))
            group_labels["hard_negative_2x"] = list(canonical_names)
            group_module_types["hard_negative_2x"] = "all"
            group_negative_weights["hard_negative_2x"] = 2.0
        for sc_gid, sc_w in class_only_neg_weights.items():
            group_negative_weights[sc_gid] = float(sc_w)

    def _fast_cached_sha(img_p: Path, st_mtime_ns: int, st_size: int) -> tuple[Path, str]:
        return img_p, _cached_file_sha256(str(img_p), st_mtime_ns, st_size)

    # Size-first intersection: only compute SHA-256 for images whose exact byte size appears in BOTH splits!
    val_stat_rows: list[tuple[Path, int, int]] = []
    val_sizes: set[int] = set()
    for vp in dict.fromkeys(val_images):
        try:
            vst = vp.stat()
            val_stat_rows.append((vp, int(vst.st_mtime_ns), int(vst.st_size)))
            val_sizes.add(int(vst.st_size))
        except OSError:
            continue
    train_collision_candidates: list[tuple[Path, int, int]] = []
    shared_sizes: set[int] = set()
    for tp in dict.fromkeys(train_images):
        try:
            tst = tp.stat()
            tsize = int(tst.st_size)
            if tsize in val_sizes:
                train_collision_candidates.append((tp, int(tst.st_mtime_ns), tsize))
                shared_sizes.add(tsize)
        except OSError:
            continue
    if shared_sizes:
        val_collision_candidates = [row for row in val_stat_rows if row[2] in shared_sizes]
        hash_workers = min(
            max(len(val_collision_candidates), len(train_collision_candidates)),
            min(8, max(1, os.cpu_count() or 4)),
        )
        if hash_workers <= 1:
            val_hashed = [_fast_cached_sha(*r) for r in val_collision_candidates]
            train_hashed = [_fast_cached_sha(*r) for r in train_collision_candidates]
        else:
            with ThreadPoolExecutor(max_workers=hash_workers) as pool:
                val_hashed = list(pool.map(lambda r: _fast_cached_sha(*r), val_collision_candidates))
                train_hashed = list(pool.map(lambda r: _fast_cached_sha(*r), train_collision_candidates))
        val_shas = {digest: vp for vp, digest in val_hashed}
        for tp, ts in train_hashed:
            if ts in val_shas:
                _hint = " (One file appears to be a grayscale mirror copy; select either the normal datasets or the 'gray scale' folder, not both.)" if ("gray" in str(tp).lower() or "gray" in str(val_shas[ts]).lower()) else ""
                raise TrainingDataError(f"Train/validation SHA-256 duplicate content leakage detected: '{tp}' matches '{val_shas[ts]}'.{_hint}")
    hotspot_groups = {
        group for group, indices in group_absent_masks.items()
        if group != "hard_negative_2x" and any(canonical_names[i] == "hotspot" for i in indices)
    }
    eligible_hotspot_images = sum(
        source["train_images"] for source in source_summaries if source["supervision_group"] in hotspot_groups
    ) + sum(image_groups[_path_key(p)] in hotspot_groups for p in negative_train_images)

    # Deterministically interleave/shuffle train_images before writing train.txt so multi-class tiles,
    # single-class reviewed feedback tiles, and negative-sample tiles mix evenly even when Rect=True disables DataLoader shuffle (TRN-03).
    rng.shuffle(train_images)
    train_file = merged_dir / "train.txt"
    val_file = merged_dir / "val.txt"
    train_file.write_text("\n".join(p.as_posix() for p in train_images) + "\n", encoding="utf-8")
    val_file.write_text("\n".join(p.as_posix() for p in val_images) + "\n", encoding="utf-8")

    try:
        import yaml
    except ImportError as exc:  # pragma: no cover
        raise TrainingDataError("PyYAML is required to write the virtual dataset YAML") from exc
    data_yaml = merged_dir / "data.yaml"
    supervision_manifest_path = merged_dir / "supervision_manifest.json"
    supervision_manifest = {
        "schema_version": "1.0.0",
        "class_count": len(canonical_names),
        "classes": canonical_names,
        "group_masks": group_masks,
        "group_absent_masks": group_absent_masks,
        "group_negative_weights": group_negative_weights,
        "group_class_names": group_labels,
        "group_module_types": group_module_types,
        "image_groups": image_groups,
        "source_folders": source_group_records,
        "negative_group": "all_classes_negative" if all_class_neg_count else None,
        "split_strategy": split_strategy,
        "source_folder_split": source_split_details if split_strategy == "source_folder" else None,
        "policy": (
            "Known classes are derived automatically as the union of class indices annotated anywhere in each source "
            "dataset folder plus data.yaml known_absent_classes and module-technology exclusions. All images and tiles "
            "from a folder share that mask. Module technology is included in the augmentation group identity, so "
            "poly and thin-film sources never share Mosaic/MixUp/CutMix partners even when their masks match. "
            "Class-specific negatives activate only the selected classes. Unlisted classes remain unknown."
        ),
    }
    supervision_manifest_path.write_text(json.dumps(supervision_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    data_yaml.write_text(yaml.safe_dump({
        "path": "/",
        "train": train_file.as_posix(),
        "val": val_file.as_posix(),
        "nc": len(canonical_names),
        "names": {index: name for index, name in enumerate(canonical_names)},
        "supervision_manifest": supervision_manifest_path.resolve().as_posix(),
    }, sort_keys=False, allow_unicode=True), encoding="utf-8")

    manifest = {
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_parent": str(parent),
        "virtual_merge": True,
        "positive_source_images_copied": False,
        "training_gsd": training_gsd,
        "negative_samples_staged_to_cache": len(negative_records),
        "disk_space_preflight": {
            "path": disk_report.path, "free_bytes": disk_report.free_bytes,
            "estimated_required_bytes": disk_report.required_bytes,
            "safety_reserve_bytes": disk_report.reserve_bytes,
        },
        "validation_fraction": float(validation_fraction),
        "seed": int(seed),
        "split_strategy": split_strategy,
        "validation_dataset_dir": str(Path(validation_dataset_dir).expanduser().resolve()) if split_strategy == "testing_dataset" and validation_dataset_dir else None,
        "split_strategy_label": (
            "Image-level (within source folders)"
            if split_strategy == "image"
            else ("Testing dataset as validation" if split_strategy == "testing_dataset" else "Source-folder holdout")
        ),
        "include_grayscale_mirrors": bool(include_grayscale_mirrors),
        "grayscale_mirror_train_images": sum(int(item.get("train_images", 0)) for item in source_summaries if item.get("split") == "train (grayscale mirror)"),
        "training_only_images": sum(len(unique_source_images[index]) for index, source in enumerate(sources) if source.get("training_only", False)),
        "reviewed_missed_issues_images": sum(len(unique_source_images[index]) for index, source in enumerate(sources) if source.get("reviewed_missed_issues", False)),
        "confirmed_positive_feedback_images": sum(len(unique_source_images[index]) for index, source in enumerate(sources) if source.get("confirmed_positive_feedback", False)),
        "split_policy": (
            "deterministic, independently shuffled image-level split within each source dataset folder"
            if split_strategy == "image" else
            ("all training source folders are used for training and all testing dataset folders are used for validation"
             if split_strategy == "testing_dataset" else
             "deterministic whole-source-folder holdout; folders containing active classes with no other active source are kept in training")
        ),
        "source_folder_split": source_split_details if split_strategy == "source_folder" else None,
        "validation_warning": (
            "Validation images are split within each source dataset folder. Neighbouring tiles from an orthomosaic may "
            "therefore occur in both sets; use independent held-out orthomosaics or sites for final generalisation claims."
            if split_strategy == "image" else
            (None if split_strategy == "testing_dataset" else
             ("Source-folder holdout kept the complete folders separate. Some folders were retained in training because "
              "they contain active classes not represented in any other folder. A folder holdout is not necessarily a site holdout "
              "when multiple folders belong to the same site." if source_split_details.get("selected_validation_folders", 0) < source_split_details.get("requested_validation_folders", 0) else
              "Entire source folders are held out. Confirm that the selected folders represent independent sites or flight areas before treating the metrics as site-level generalisation."))
        ),
        "negative_split_warnings": negative_split_warnings,
        "classes": canonical_names,
        "supervision_manifest": str(supervision_manifest_path.resolve()),
        "folder_level_supervision": {
            "group_count": len(group_masks),
            "source_folders": source_group_records,
            "unknown_classes_are_masked": True,
            "registered_negative_samples_activate_all_classes": scoped_count == 0,
        },
        "boundary_cleanup": {
            "rows_removed": sum(int(source.get("boundary_rows_removed", 0)) for source in sources),
            "label_files_modified": sum(int(source.get("boundary_label_files_modified", 0)) for source in sources),
            "images_removed": sum(int(source.get("boundary_images_removed", 0)) for source in sources),
            "image_list_files_updated": sum(int(source.get("boundary_image_list_files_updated", 0)) for source in sources),
            "backup_directories": sorted({source.get("boundary_backup_directory") for source in sources if source.get("boundary_backup_directory")}),
        },
        "train_images": len(train_images),
        "val_images": len(val_images),
        "positive_train_images": len(train_images) - len(negative_train_images),
        "positive_val_images": len(val_images) - len(negative_val_images),
        "negative_train_images": len(negative_train_images),
        "negative_val_images": len(negative_val_images),
        "negative_images": len(negative_records),
        "hard_negative_2x_samples_staged": hard_negative_count + scoped_count,
        "hotspot_mining_eligible_images": eligible_hotspot_images,
        "class_scoped_negative_images": scoped_count,
        "held_out_negatives_skipped": holdout_skips,
        "negative_category_splits": negative_category_splits if negative_records else {},
        "negative_duplicate_images_skipped": duplicate_negative_images_skipped,
        "negative_sources": [
            {"folder": folder, "category": category, "category_label": category.replace("_", " "), "images": count}
            for (folder, category), count in sorted(negative_source_counts.items())
        ],
        "sources": source_summaries,
        "training_image_mode_counts": {
            mode: sum(int(source.get("image_mode_counts", {}).get(mode, 0)) for source in sources)
            for mode in sorted({
                mode for source in sources for mode in (source.get("image_mode_counts") or {})
            })
        },
        "training_image_loader_note": (
            "Grayscale (1/L/LA/I) and palette-indexed (P) inputs are retained as source files. "
            "The standard Ultralytics OpenCV dataset loader expands these images to three-channel "
            "BGR for the model; the model channel count remains three."
        ),
    }
    cached_counts_by_img: dict[Path, tuple[tuple[int, int], ...]] = {}
    for _src in sources:
        cached_counts_by_img.update(_src.get("per_image_class_counts") or {})

    def _accumulate_split_counts(split_imgs: list[Path]) -> dict[str, int]:
        acc: dict[str, int] = {}
        for _img_path in split_imgs:
            pairs = cached_counts_by_img.get(_img_path)
            if pairs is None:
                _lbl_path = _image_label_path(_img_path)
                if not _lbl_path.is_file():
                    continue
                try:
                    _st = _lbl_path.stat()
                    if _st.st_size == 0:
                        continue
                    pairs = _validate_and_count_single_obb_label(
                        str(_lbl_path), int(_st.st_mtime_ns), int(_st.st_size), len(canonical_names)
                    )
                except (OSError, ValueError, TrainingDataError):
                    continue
            for _cidx, _cnt in pairs:
                if 0 <= _cidx < len(canonical_names):
                    _cname = canonical_names[_cidx]
                    acc[_cname] = acc.get(_cname, 0) + int(_cnt)
        return acc

    class_counts = _accumulate_split_counts(train_images)
    val_class_counts = _accumulate_split_counts(val_images)
    total_images_count = len(train_images) + len(val_images)
    manifest["total_images"] = total_images_count
    manifest["technology_filter"] = technology_filter
    manifest["class_counts"] = class_counts
    manifest["val_class_counts"] = val_class_counts
    (merged_dir / "dataset_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {
        "source_parent": str(parent),
        "dataset_dir": str(merged_dir),
        "data_yaml": str(data_yaml),
        "train_list": str(train_file),
        "val_list": str(val_file),
        "classes": canonical_names,
        "total_images": total_images_count,
        "technology_filter": technology_filter,
        "class_counts": class_counts,
        "val_class_counts": val_class_counts,
        "supervision_manifest": str(supervision_manifest_path.resolve()),
        "folder_level_supervision": {
            "group_count": len(group_masks),
            "source_folders": source_group_records,
            "unknown_classes_are_masked": True,
            "registered_negative_samples_activate_all_classes": scoped_count == 0,
        },
        "boundary_cleanup": {
            "rows_removed": sum(int(source.get("boundary_rows_removed", 0)) for source in sources),
            "label_files_modified": sum(int(source.get("boundary_label_files_modified", 0)) for source in sources),
            "images_removed": sum(int(source.get("boundary_images_removed", 0)) for source in sources),
            "image_list_files_updated": sum(int(source.get("boundary_image_list_files_updated", 0)) for source in sources),
            "backup_directories": sorted({source.get("boundary_backup_directory") for source in sources if source.get("boundary_backup_directory")}),
        },
        "train_images": len(train_images),
        "val_images": len(val_images),
        "positive_train_images": len(train_images) - len(negative_train_images),
        "positive_val_images": len(val_images) - len(negative_val_images),
        "negative_images": len(negative_records),
        "hard_negative_2x_samples_staged": hard_negative_count + scoped_count,
        "hotspot_mining_eligible_images": eligible_hotspot_images,
        "class_scoped_negative_images": scoped_count,
        "held_out_negatives_skipped": holdout_skips,
        "negative_category_splits": negative_category_splits if negative_records else {},
        "negative_train_images": len(negative_train_images),
        "negative_val_images": len(negative_val_images),
        "negative_duplicate_images_skipped": duplicate_negative_images_skipped,
        "negative_split_warnings": negative_split_warnings,
        "negative_sources": [
            {"folder": folder, "category": category, "images": count}
            for (folder, category), count in sorted(negative_source_counts.items())
        ],
        "sources": source_summaries,
        "training_gsd": training_gsd,
        "seed": int(seed),
        "validation_fraction": float(validation_fraction),
        "split_strategy": split_strategy,
        "validation_dataset_dir": manifest["validation_dataset_dir"],
        "split_strategy_label": manifest["split_strategy_label"],
        "training_only_images": sum(len(unique_source_images[index]) for index, source in enumerate(sources) if source.get("training_only", False)),
        "reviewed_missed_issues_images": sum(len(unique_source_images[index]) for index, source in enumerate(sources) if source.get("reviewed_missed_issues", False)),
        "confirmed_positive_feedback_images": sum(len(unique_source_images[index]) for index, source in enumerate(sources) if source.get("confirmed_positive_feedback", False)),
        "include_grayscale_mirrors": bool(include_grayscale_mirrors),
        "grayscale_mirror_train_images": manifest["grayscale_mirror_train_images"],
        "source_folder_split": source_split_details if split_strategy == "source_folder" else None,
        "validation_warning": manifest["validation_warning"],
    }


def _classes_in_label_file(image_path: Path) -> set[int]:
    label_path = _image_label_path(image_path)
    if not label_path.is_file():
        return set()
    found: set[int] = set()
    try:
        for raw_line in label_path.read_text(encoding="utf-8-sig").splitlines():
            parts = raw_line.strip().split()
            if not parts:
                continue
            try:
                cls_idx = int(float(parts[0]))
            except ValueError:
                continue
            if 0 <= cls_idx <= 40:
                found.add(cls_idx)
    except OSError:
        return set()
    return found


def _read_split_image_paths(data_yaml: Path, key: str) -> list[Path]:
    import yaml

    cfg = yaml.safe_load(data_yaml.read_text(encoding="utf-8")) or {}
    raw_entry = cfg.get(key)
    if not raw_entry:
        return []
    base = _dataset_root(cfg, data_yaml)
    if isinstance(raw_entry, str):
        entry_path = Path(raw_entry)
        if not entry_path.is_absolute():
            entry_path = (base / entry_path).resolve()
        if entry_path.is_file() and entry_path.suffix.lower() == ".txt":
            resolved_items: list[Path] = []
            for line in entry_path.read_text(encoding="utf-8").splitlines():
                item = line.strip()
                if not item:
                    continue
                p = Path(item)
                resolved_items.append(p if p.is_absolute() else (entry_path.parent / p).resolve())
            return resolved_items
    return _expand_image_entry(raw_entry, base)


def discover_present_classes_in_dataset(data_yaml: str | Path) -> list[int]:
    """Return sorted canonical class indices (0..40) present in the training split of data_yaml."""
    yaml_path = Path(data_yaml).expanduser().resolve()
    train_paths = _read_split_image_paths(yaml_path, "train")
    present: set[int] = set()
    for img in train_paths:
        present.update(_classes_in_label_file(img))
    return sorted(present)


def stage_class_virtual_dataset(
    base_data_yaml: str | Path,
    target_class_index: int,
    output_dir: str | Path,
    *,
    replay_fraction: float = 0.15,
    seed: int = 42,
) -> dict[str, Any]:
    """Create a virtual class-filtered stage dataset with built-in replay, preserving canonical 0..40 indices."""
    import yaml

    base_yaml = Path(base_data_yaml).expanduser().resolve()
    cfg = yaml.safe_load(base_yaml.read_text(encoding="utf-8")) or {}
    names = cfg.get("names") or {}
    train_paths = _read_split_image_paths(base_yaml, "train")
    val_paths = _read_split_image_paths(base_yaml, "val")

    focus_train: list[Path] = []
    other_train: list[Path] = []
    for img in train_paths:
        if target_class_index in _classes_in_label_file(img):
            focus_train.append(img)
        else:
            other_train.append(img)

    if not focus_train:
        raise TrainingDataError(f"No training images contain class index {target_class_index}.")

    frac = max(0.0, min(0.5, float(replay_fraction)))
    replay_count = min(len(other_train), max(1, int(round(len(other_train) * frac)))) if (other_train and frac > 0.0) else 0
    rng = random.Random(int(seed) + int(target_class_index))
    replay_train = rng.sample(other_train, replay_count) if replay_count > 0 else []
    stage_train = focus_train + replay_train

    focus_val = [img for img in val_paths if target_class_index in _classes_in_label_file(img)]
    stage_val = focus_val if focus_val else list(val_paths)

    stage_dir = Path(output_dir).expanduser().resolve()
    stage_dir.mkdir(parents=True, exist_ok=True)
    train_txt = stage_dir / "train.txt"
    val_txt = stage_dir / "val.txt"
    train_txt.write_text("\n".join(p.as_posix() for p in stage_train) + "\n", encoding="utf-8")
    val_txt.write_text("\n".join(p.as_posix() for p in stage_val) + "\n", encoding="utf-8")

    stage_yaml = stage_dir / "data.yaml"
    stage_cfg = {
        "path": str(stage_dir),
        "train": "train.txt",
        "val": "val.txt",
        "nc": int(cfg.get("nc") or len(names)),
        "names": names,
    }
    raw_sup_m = cfg.get("supervision_manifest")
    base_manifest = (Path(str(raw_sup_m)).expanduser() if raw_sup_m else (base_yaml.parent / "supervision_manifest.json"))
    if not base_manifest.is_absolute():
        base_manifest = (base_yaml.parent / base_manifest).resolve()
    if base_manifest.is_file():
        stage_manifest = stage_dir / "supervision_manifest.json"
        shutil.copy2(base_manifest, stage_manifest)
        stage_cfg["supervision_manifest"] = str(stage_manifest)
    stage_yaml.write_text(yaml.safe_dump(stage_cfg, sort_keys=False), encoding="utf-8")

    class_label = names.get(target_class_index, f"class_{target_class_index}") if isinstance(names, dict) else f"class_{target_class_index}"
    return {
        "data_yaml": str(stage_yaml),
        "stage_dir": str(stage_dir),
        "target_class_index": int(target_class_index),
        "target_class_name": str(class_label),
        "focus_train_count": len(focus_train),
        "replay_train_count": len(replay_train),
        "train_count": len(stage_train),
        "val_count": len(stage_val),
    }


def stage_technology_virtual_dataset(
    base_data_yaml: str | Path,
    target_technology: str,
    output_dir: str | Path,
    *,
    replay_fraction: float = 0.15,
    seed: int = 42,
    class_index: int | None = None,
) -> dict[str, Any]:
    """Create a technology-filtered (Poly / Thin-Film) virtual stage dataset with replay, optionally scoped to one class."""
    import yaml

    norm_tech = normalize_module_type(str(target_technology or ""), allow_mixed=False)
    if norm_tech not in {"crystalline_silicon", "thin_film"}:
        raise TrainingDataError(f"Unsupported sequential technology stage: {target_technology!r}")

    base_yaml = Path(base_data_yaml).expanduser().resolve()
    cfg = yaml.safe_load(base_yaml.read_text(encoding="utf-8")) or {}
    names = cfg.get("names") or {}
    train_paths = _read_split_image_paths(base_yaml, "train")
    val_paths = _read_split_image_paths(base_yaml, "val")

    raw_sup_m = cfg.get("supervision_manifest")
    base_manifest = Path(str(raw_sup_m)).expanduser() if raw_sup_m else (base_yaml.parent / "supervision_manifest.json")
    if not base_manifest.is_absolute():
        base_manifest = (base_yaml.parent / base_manifest).resolve()
    manifest_doc: dict[str, Any] = {}
    if base_manifest.is_file():
        try:
            manifest_doc = json.loads(base_manifest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            manifest_doc = {}
    image_groups = manifest_doc.get("image_groups") if isinstance(manifest_doc.get("image_groups"), dict) else {}
    group_module_types = manifest_doc.get("group_module_types") if isinstance(manifest_doc.get("group_module_types"), dict) else {}

    def _img_tech(img_p: Path) -> str:
        for k in (
            str(img_p).replace("\\", "/").casefold(),
            str(img_p.resolve(strict=False)).replace("\\", "/").casefold(),
        ):
            gid = image_groups.get(k)
            if gid and gid in group_module_types:
                mt = str(group_module_types.get(gid) or "").strip().casefold()
                if mt in {"crystalline_silicon", "thin_film", "all"}:
                    return mt
        for part in reversed(img_p.parts):
            try:
                mt = normalize_module_type(part, allow_mixed=False)
                if mt in {"crystalline_silicon", "thin_film"}:
                    return mt
            except ValueError:
                continue
        return "all"

    focus_train: list[Path] = []
    other_train: list[Path] = []
    for img in train_paths:
        mt = _img_tech(img)
        tech_match = mt == norm_tech
        cls_match = True if class_index is None else (int(class_index) in _classes_in_label_file(img))
        if tech_match and cls_match:
            focus_train.append(img)
        else:
            other_train.append(img)

    if not focus_train:
        return {
            "empty": True,
            "target_technology": norm_tech,
            "target_class_index": (None if class_index is None else int(class_index)),
            "focus_train_count": 0,
            "replay_train_count": 0,
            "train_count": 0,
            "val_count": 0,
        }

    frac = max(0.0, min(0.5, float(replay_fraction)))
    replay_count = min(len(other_train), max(1, int(round(len(other_train) * frac)))) if (other_train and frac > 0.0) else 0
    rng = random.Random(int(seed) + (101 if norm_tech == "crystalline_silicon" else 202) + (int(class_index) if class_index is not None else 0))
    replay_train = rng.sample(other_train, replay_count) if replay_count > 0 else []
    stage_train = focus_train + replay_train
    rng.shuffle(stage_train)

    focus_val = [
        img for img in val_paths
        if (_img_tech(img) in {norm_tech, "all"})
        and (class_index is None or int(class_index) in _classes_in_label_file(img))
    ]
    stage_val = focus_val if focus_val else list(val_paths)

    stage_dir = Path(output_dir).expanduser().resolve()
    stage_dir.mkdir(parents=True, exist_ok=True)
    train_txt = stage_dir / "train.txt"
    val_txt = stage_dir / "val.txt"
    train_txt.write_text("\n".join(p.as_posix() for p in stage_train) + "\n", encoding="utf-8")
    val_txt.write_text("\n".join(p.as_posix() for p in stage_val) + "\n", encoding="utf-8")

    stage_yaml = stage_dir / "data.yaml"
    stage_cfg = {
        "path": str(stage_dir),
        "train": "train.txt",
        "val": "val.txt",
        "nc": int(cfg.get("nc") or len(names)),
        "names": names,
    }
    if base_manifest.is_file():
        stage_manifest = stage_dir / "supervision_manifest.json"
        shutil.copy2(base_manifest, stage_manifest)
        stage_cfg["supervision_manifest"] = str(stage_manifest)
    stage_yaml.write_text(yaml.safe_dump(stage_cfg, sort_keys=False), encoding="utf-8")

    tech_label = "Poly / Crystalline-Si" if norm_tech == "crystalline_silicon" else "Thin-Film"
    class_label = (
        names.get(int(class_index), f"class_{class_index}")
        if (class_index is not None and isinstance(names, dict))
        else (f"class_{class_index}" if class_index is not None else "all classes")
    )
    return {
        "empty": False,
        "data_yaml": str(stage_yaml),
        "stage_dir": str(stage_dir),
        "target_technology": norm_tech,
        "target_technology_label": tech_label,
        "target_class_index": (None if class_index is None else int(class_index)),
        "target_class_name": str(class_label),
        "focus_train_count": len(focus_train),
        "replay_train_count": len(replay_train),
        "train_count": len(stage_train),
        "val_count": len(stage_val),
    }


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _deduplicate_obb_label_lines(raw_text: str) -> tuple[str, bool]:
    """Remove exact duplicate OBB annotation lines in app-owned replay_bank label copies."""
    seen: set[str] = set()
    kept: list[str] = []
    changed = False
    for raw_ln in raw_text.splitlines():
        norm = " ".join(raw_ln.strip().split())
        if not norm:
            continue
        if norm in seen:
            changed = True
            continue
        seen.add(norm)
        kept.append(raw_ln.strip())
    out = ("\n".join(kept) + "\n") if kept else ""
    return out, changed


def update_replay_bank(
    replay_bank_dir: str | Path,
    data_yaml: str | Path,
    *,
    max_per_class: int = 24,
    seed: int = 42,
) -> dict[str, Any]:
    """Maintain a diverse reservoir of up to max_per_class hash-deduplicated exemplars per canonical class."""
    bank = Path(replay_bank_dir).expanduser().resolve()
    bank.mkdir(parents=True, exist_ok=True)
    resolved_yaml = Path(data_yaml).expanduser().resolve()
    train_paths = _read_split_image_paths(resolved_yaml, "train")
    protected_resolved: set[Path] = set()
    for _tp in train_paths:
        try:
            protected_resolved.add(_tp.resolve())
        except OSError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 2014")
    sup_manifest: dict[str, Any] = {}
    sup_path = resolved_yaml.parent / "supervision_manifest.json"
    if sup_path.is_file():
        try:
            from .supervision import validate_manifest_payload
            sup_manifest = validate_manifest_payload(json.loads(sup_path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            raise TrainingDataError(f"Cannot use replay supervision at {sup_path}: {exc}") from exc
    sup_img_groups = sup_manifest.get("image_groups") or {}
    sup_group_masks = sup_manifest.get("group_masks") or {}
    sup_group_types = sup_manifest.get("group_module_types") or {}
    sup_absent = sup_manifest.get("group_absent_masks") or {}
    rng = random.Random(int(seed))
    shuffled_paths = list(train_paths)
    rng.shuffle(shuffled_paths)
    if len(shuffled_paths) > 400:
        shuffled_paths = shuffled_paths[:400]
    added = 0
    for img in shuffled_paths:
        if not img.is_file() or img.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        lbl = _image_label_path(img)
        if not lbl.is_file():
            continue
        classes = _classes_in_label_file(img)
        if not classes:
            continue
        digest = _file_sha256(img)[:16]
        for cls_idx in sorted(classes):
            cls_img_dir = bank / f"class_{cls_idx:02d}" / "images"
            cls_lbl_dir = bank / f"class_{cls_idx:02d}" / "labels"
            cls_img_dir.mkdir(parents=True, exist_ok=True)
            cls_lbl_dir.mkdir(parents=True, exist_ok=True)
            existing = [p for p in cls_img_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS]
            if any(p.name.startswith(f"{digest}_") for p in existing):
                continue
            if len(existing) >= max_per_class:
                evictable = [p for p in existing if p.resolve() not in protected_resolved]
                if not evictable:
                    continue
                victim = rng.choice(evictable)
                victim_lbl = cls_lbl_dir / f"{victim.stem}.txt"
                victim_meta = cls_lbl_dir / f"{victim.stem}.meta.json"
                victim.unlink(missing_ok=True)
                victim_lbl.unlink(missing_ok=True)
                victim_meta.unlink(missing_ok=True)
            safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", img.stem)[:48] or "sample"
            dest_name = f"{digest}_{safe_stem}"
            shutil.copy2(img, cls_img_dir / f"{dest_name}{img.suffix.lower()}")
            clean_lbl_txt, _ = _deduplicate_obb_label_lines(lbl.read_text(encoding="utf-8", errors="replace"))
            (cls_lbl_dir / f"{dest_name}.txt").write_text(clean_lbl_txt, encoding="utf-8")
            grp_id = sup_img_groups.get(_path_key(img))
            mod_type = str(sup_group_types.get(grp_id) or "other")
            if mod_type not in {"crystalline_silicon", "thin_film", "other"}:
                mod_type = "other"
            absent_mask_list = sorted({int(x) for x in (sup_absent.get(grp_id) or [])})
            raw_act_mask = sup_group_masks.get(grp_id) or sorted(classes)
            active_mask = sorted({int(x) for x in raw_act_mask} | set(classes) | set(absent_mask_list))
            (cls_lbl_dir / f"{dest_name}.meta.json").write_text(
                json.dumps({"module_type": mod_type, "known_active_classes": active_mask, "known_absent_classes": absent_mask_list}),
                encoding="utf-8",
            )
            added += 1
    return {"replay_bank_dir": str(bank), "added_exemplars": added}


def _normalize_replay_base_stem(stem: str, *, strip_digest_prefix: bool = False) -> str:
    """Normalize an image stem across color and `_gray` mirror variants (and optional `<16-hex>_` replay prefix)."""
    s = str(stem or "").strip().casefold()
    if strip_digest_prefix and len(s) > 17 and s[16] == "_" and all(ch in "0123456789abcdef" for ch in s[:16]):
        s = s[17:]
    while s.endswith("_gray") and len(s) > 5:
        s = s[:-5]
    return s


def collect_replay_bank_yaml(
    replay_bank_dir: str | Path,
    output_dir: str | Path,
    canonical_names: list[str],
    *,
    exclude_sha256: set[str] | None = None,
    exclude_base_stems: set[str] | None = None,
    current_train_count: int = 0,
    max_total_ratio: float = 0.12,
    max_per_class_per_run: int = 3,
    seed: int = 42,
) -> Path | None:
    """Build a training-only, anti-overfitting replay data.yaml sampled freshly per run."""
    import yaml

    bank = Path(replay_bank_dir).expanduser().resolve()
    if not bank.is_dir():
        return None
    excluded = {str(h)[:16] for h in (exclude_sha256 or ()) if h}
    excluded_stems = {_normalize_replay_base_stem(st) for st in (exclude_base_stems or ()) if st}
    seen_hashes: set[str] = set()
    rng = random.Random(int(seed))
    exemplars: list[Path] = []
    for cls_dir in sorted(bank.glob("class_*")):
        img_dir = cls_dir / "images"
        if not img_dir.is_dir():
            continue
        candidates: list[Path] = []
        for img in sorted(img_dir.iterdir()):
            if not img.is_file() or img.suffix.lower() not in IMAGE_EXTENSIONS:
                continue
            lbl = _image_label_path(img)
            if not lbl.is_file():
                continue
            try:
                dedup_txt, was_dup = _deduplicate_obb_label_lines(lbl.read_text(encoding="utf-8", errors="replace"))
                if was_dup and dedup_txt:
                    lbl.write_text(dedup_txt, encoding="utf-8")
            except OSError:
                logging.getLogger(__name__).debug("Skipped in-place replay_bank label dedup for %s", lbl)
            digest = img.name.split("_", 1)[0]
            if digest in excluded or digest in seen_hashes:
                continue
            if excluded_stems and _normalize_replay_base_stem(img.stem, strip_digest_prefix=True) in excluded_stems:
                continue
            candidates.append(img)
        rng.shuffle(candidates)
        picked = 0
        for img in candidates:
            if picked >= max_per_class_per_run:
                break
            digest = img.name.split("_", 1)[0]
            if digest in seen_hashes:
                continue
            seen_hashes.add(digest)
            exemplars.append(img.resolve())
            picked += 1
    if not exemplars:
        return None
    if current_train_count > 0:
        cap = max(1, int(math.floor(float(current_train_count) * float(max_total_ratio))))
        if len(exemplars) > cap:
            exemplars = rng.sample(exemplars, cap)
    out = Path(output_dir).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    train_txt = out / "train.txt"
    val_txt = out / "val.txt"
    train_txt.write_text("\n".join(p.as_posix() for p in exemplars) + "\n", encoding="utf-8")
    val_txt.write_text("", encoding="utf-8")
    yaml_path = out / "data.yaml"
    cfg = {
        "path": str(out),
        "train": "train.txt",
        "val": "val.txt",
        "nc": len(canonical_names),
        "names": {i: name for i, name in enumerate(canonical_names)},
        "training_only": True,
    }
    yaml_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    return yaml_path


def collect_replay_bank_yamls(
    replay_bank_dir: str | Path,
    output_dir: str | Path,
    canonical_names: list[str],
    *,
    exclude_sha256: set[str] | None = None,
    exclude_base_stems: set[str] | None = None,
    current_train_count: int = 0,
    technology_filter: str = "all",
    max_total_ratio: float = 0.12,
    max_per_class_per_run: int = 3,
    seed: int = 42,
) -> list[Path]:
    """Emit per-(module_type, mask) replay YAMLs so partial folder masks never collapse."""
    import yaml

    first = collect_replay_bank_yaml(
        replay_bank_dir, Path(output_dir) / "_raw", canonical_names,
        exclude_sha256=exclude_sha256, exclude_base_stems=exclude_base_stems,
        current_train_count=current_train_count,
        max_total_ratio=max_total_ratio, max_per_class_per_run=max_per_class_per_run, seed=seed,
    )
    if first is None:
        return []
    selected = _read_split_image_paths(first, "train")
    grouped: dict[tuple[str, tuple[int, ...], tuple[int, ...]], list[Path]] = {}
    for img in selected:
        lbl = _image_label_path(img)
        meta_path = lbl.with_suffix(".meta.json")
        mod_type = "other"
        active_cls = sorted(_classes_in_label_file(img))
        absent_cls: list[int] = []
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                cand_mod = str(meta.get("module_type") or "other")
                if cand_mod in {"crystalline_silicon", "thin_film", "other"}:
                    mod_type = cand_mod
                if cand_mod != mod_type:
                    raise ValueError("Unsupported technology in replay metadata")
                cand_cls = meta.get("known_active_classes", [])
                absent_cls = meta.get("known_absent_classes", [])
                for mask in (cand_cls, absent_cls):
                    if not isinstance(mask, list) or any(type(x) is not int or not 0 <= x < len(canonical_names) for x in mask):
                        raise ValueError("Invalid replay class list")
                if set(active_cls).intersection(absent_cls) or not set(absent_cls).issubset(cand_cls):
                    raise ValueError("Contradictory replay supervision")
                active_cls = sorted(set(cand_cls).union(active_cls))
            except (OSError, ValueError, TypeError, AttributeError) as exc:
                raise TrainingDataError(f"Invalid replay metadata {meta_path}: {exc}") from exc
        if technology_filter in {"crystalline_silicon", "thin_film"} and mod_type != technology_filter:
            continue
        grouped.setdefault((mod_type, tuple(active_cls), tuple(sorted(absent_cls))), []).append(img)
    out_root = Path(output_dir).expanduser().resolve()
    yamls: list[Path] = []
    for idx, ((mod_type, mask_tuple, absent_tuple), imgs) in enumerate(sorted(grouped.items()), start=1):
        grp_dir = out_root / f"replay_grp_{idx:02d}"
        grp_dir.mkdir(parents=True, exist_ok=True)
        (grp_dir / "train.txt").write_text("\n".join(p.as_posix() for p in imgs) + "\n", encoding="utf-8")
        (grp_dir / "val.txt").write_text("", encoding="utf-8")
        grp_yaml = grp_dir / "data.yaml"
        grp_cfg: dict[str, Any] = {
            "path": str(grp_dir),
            "train": "train.txt",
            "val": "val.txt",
            "nc": len(canonical_names),
            "names": {i: name for i, name in enumerate(canonical_names)},
            "module_type": mod_type,
            "known_active_classes": list(mask_tuple),
            "known_absent_classes": list(absent_tuple),
            "training_only": True,
        }
        grp_yaml.write_text(yaml.safe_dump(grp_cfg, sort_keys=False), encoding="utf-8")
        yamls.append(grp_yaml)
    return yamls


def _numeric_row(row: dict[str, str]) -> dict[str, float | int | None]:
    output: dict[str, float | int | None] = {}
    for key, value in row.items():
        if key is None:
            continue  # Ignore surplus fields in an incomplete or malformed CSV row.
        clean = (value or "").strip()
        if not clean:
            output[key.strip()] = None
            continue
        try:
            number = float(clean)
            if not math.isfinite(number):
                output[key.strip()] = None
                continue
            output[key.strip()] = int(number) if key.strip().lower() == "epoch" and number.is_integer() else number
        except ValueError:
            output[key.strip()] = None
    return output


@lru_cache(maxsize=16)
def _read_epoch_csv(path: str, device: int, inode: int, size: int, modified: int, changed: int):
    """Cache bounded epoch histories by file identity and modification state."""
    if size > 8 * 1024 * 1024:
        raise TrainingDataError("Training metrics CSV exceeds 8 MiB.")
    import io
    with open_regular_file_verified(path) as raw:
        before = os.fstat(raw.fileno())
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (device, inode, size, modified, changed):
            raise OSError("Metrics CSV changed before reading; retry on the next refresh.")
        data = raw.read(size)
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), skipinitialspace=True)
    columns = tuple(str(column).strip() for column in (reader.fieldnames or []))
    rows = tuple(_numeric_row(row) for row in reader if None not in row and all(value is not None for value in row.values()))
    return columns, rows


def compute_class_subset_metrics(
    classwise_classes: list[dict[str, Any]],
    selected_classes: list[str] | set[str] | None = None,
) -> dict[str, Any]:
    """Compute mAP50, mAP50-95, precision, and recall over only the selected classes.

    When ``selected_classes`` is ``None``, defaults to classes with ``instances > 0`` so
    absent/unlabelled taxonomy classes never penalize classes with datasets.
    """
    from .training_live_metrics import summarize_classwise_rows

    if selected_classes is None:
        filtered = [row for row in classwise_classes if int(row.get("instances") or 0) > 0]
        if not filtered:
            filtered = [row for row in classwise_classes if row.get("present") and row.get("map50") is not None]
        return summarize_classwise_rows(filtered)
    wanted = {str(item).strip().casefold() for item in selected_classes if str(item).strip()}
    filtered = [
        row for row in classwise_classes
        if str(row.get("class_name") or "").strip().casefold() in wanted
        or str(row.get("class_index")) in wanted
    ]
    return summarize_classwise_rows(filtered)


def _ordered_sequential_stage_dirs(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    stage_dirs = [
        child for child in folder.iterdir()
        if child.is_dir() and not child.is_symlink() and child.name.startswith("stage_")
    ]
    stage_dirs.sort(key=lambda p: (1 if p.name == "stage_final_consolidation" else 0, p.name))
    return stage_dirs


def _read_classwise_json_file(classwise_path: Path, classes: list[str] | None = None) -> dict[str, Any] | None:
    if not is_regular_nonsymlink_file(classwise_path):
        return None
    try:
        with open_regular_file_verified(classwise_path) as stream:
            raw_classwise = json.loads(stream.read(2 * 1024 * 1024 + 1).decode("utf-8"))
        if isinstance(raw_classwise, dict) and isinstance(raw_classwise.get("classes"), list):
            cw_rows = [item for item in raw_classwise["classes"] if isinstance(item, dict)]
            summary_active = compute_class_subset_metrics(cw_rows, None)
            summary_selected = compute_class_subset_metrics(cw_rows, classes) if classes is not None else summary_active
            return {
                "epoch": raw_classwise.get("epoch"),
                "updated_utc": str(raw_classwise.get("updated_utc", ""))[:40],
                "classes": cw_rows,
                "summary_all": raw_classwise.get("summary_all") or compute_class_subset_metrics(cw_rows, [str(r.get("class_name") or "") for r in cw_rows]),
                "summary_active": summary_active,
                "summary_selected": summary_selected,
                "stage": raw_classwise.get("stage"),
                "validation_mask": raw_classwise.get("validation_mask"),
            }
    except (OSError, ValueError, TypeError, OverflowError):
        return None
    return None


def _resolve_stage_dir_identity(sd: Path, stage_pos: int, stage_meta: dict[str, Any] | None = None) -> tuple[int, str]:
    if isinstance(stage_meta, dict):
        raw_lbl = str(stage_meta.get("label") or "").strip()
        raw_cidx = stage_meta.get("class_index")
        if raw_lbl:
            try:
                return int(raw_cidx if raw_cidx is not None else -1), raw_lbl
            except (TypeError, ValueError):
                return -1, raw_lbl
    if sd.name == "stage_final_consolidation":
        return -1, "All-class consolidation"
    m = re.match(r"^stage_\d+_cls_(\d+)$", sd.name)
    if m:
        cls_idx = int(m.group(1))
        try:
            from .config import canonical_class_entries
            names_lookup = {int(item["model_index"]): str(item["name"]) for item in canonical_class_entries()}
            return cls_idx, names_lookup.get(cls_idx, f"class_{cls_idx}")
        except Exception:
            return cls_idx, f"class_{cls_idx}"
    return -1, f"Stage {stage_pos}"


def _read_single_csv_rows(csv_path: Path) -> tuple[list[str], list[dict[str, float | int | None]]]:
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            info = csv_path.lstat()
            cached_columns, cached_rows = _read_epoch_csv(
                str(csv_path.absolute()), info.st_dev, info.st_ino,
                info.st_size, info.st_mtime_ns, info.st_ctime_ns,
            )
            return list(cached_columns), [dict(row) for row in cached_rows]
        except OSError as exc:
            last_exc = exc
            if attempt == 2:
                raise TrainingDataError(f"Cannot read training metrics {csv_path}: {exc}") from exc
        except (UnicodeError, csv.Error) as exc:
            raise TrainingDataError(f"Cannot read training metrics {csv_path}: {exc}") from exc
    if last_exc is not None:
        raise TrainingDataError(f"Cannot read training metrics {csv_path}: {last_exc}") from last_exc
    return [], []


def read_run_metrics(
    run_dir: str | Path,
    *,
    summary_only: bool = False,
    classes: list[str] | None = None,
) -> dict[str, Any]:
    """Read Ultralytics results.csv and run metadata for the Metrics sub-tab."""
    folder = Path(run_dir)
    stage_dirs = _ordered_sequential_stage_dirs(folder)
    stage_csv_dirs = [sd for sd in stage_dirs if is_regular_nonsymlink_file(sd / "results.csv")]
    csv_path = folder / "results.csv"
    rows: list[dict[str, float | int | None]] = []
    columns: list[str] = []
    epoch_count = 0
    if stage_csv_dirs:
        cum_epoch = 0
        all_rows: list[dict[str, float | int | None]] = []
        for sd in stage_csv_dirs:
            s_cols, s_rows = _read_single_csv_rows(sd / "results.csv")
            if s_cols and not columns:
                columns = list(s_cols)
            for s_row in s_rows:
                cum_epoch += 1
                merged_row = dict(s_row)
                merged_row["epoch"] = cum_epoch
                all_rows.append(merged_row)
        epoch_count = len(all_rows)
        rows = [dict(all_rows[-1])] if summary_only and all_rows else all_rows
    elif is_regular_nonsymlink_file(csv_path):
        columns, full_rows = _read_single_csv_rows(csv_path)
        epoch_count = len(full_rows)
        rows = [dict(full_rows[-1])] if summary_only and full_rows else full_rows
    live_batch: dict[str, Any] = {}
    live_path = folder / "live_metrics.json"
    if not is_regular_nonsymlink_file(live_path) and stage_dirs:
        stage_live = [sd / "live_metrics.json" for sd in stage_dirs if is_regular_nonsymlink_file(sd / "live_metrics.json")]
        if stage_live:
            live_path = max(stage_live, key=lambda p: p.stat().st_mtime_ns)
    if not summary_only and is_regular_nonsymlink_file(live_path):
        try:
            with open_regular_file_verified(live_path) as stream:
                raw_live = json.loads(stream.read(1024 * 1024 + 1).decode("utf-8"))
            if isinstance(raw_live, dict):
                raw_losses = raw_live.get("losses") if isinstance(raw_live.get("losses"), dict) else {}
                raw_rates = raw_live.get("learning_rates") if isinstance(raw_live.get("learning_rates"), dict) else {}
                live_batch = {
                    "epoch": int(raw_live.get("epoch", 0) or 0),
                    "epochs": int(raw_live.get("epochs", 0) or 0),
                    "batch": int(raw_live.get("batch", 0) or 0),
                    "batches": int(raw_live.get("batches", 0) or 0),
                    "progress_percent": (raw_live.get("progress_percent") if isinstance(raw_live.get("progress_percent"), (int, float)) and math.isfinite(raw_live["progress_percent"]) else None),
                    "losses": {str(key)[:80]: float(value) for key, value in raw_losses.items()
                               if isinstance(value, (int, float)) and math.isfinite(float(value))},
                    "learning_rates": {str(key)[:80]: float(value) for key, value in raw_rates.items()
                                        if isinstance(value, (int, float)) and math.isfinite(float(value))},
                    "updated_utc": str(raw_live.get("updated_utc", ""))[:40],
                }
                if isinstance(raw_live.get("stage"), dict):
                    live_batch["stage"] = raw_live["stage"]
        except (OSError, ValueError, TypeError, OverflowError):
            live_batch = {}
    metadata_path = folder / "run_metadata.json"
    metadata: dict[str, Any] = {}
    if is_regular_nonsymlink_file(metadata_path):
        try:
            with open_regular_file_verified(metadata_path) as stream:
                parsed_metadata = json.loads(stream.read(8 * 1024 * 1024 + 1).decode("utf-8"))
            metadata = parsed_metadata if isinstance(parsed_metadata, dict) else {}
        except (OSError, ValueError):
            metadata = {}
    run_tech_filter = str((metadata or {}).get("technology_filter") or "all")
    classwise: dict[str, Any] | None = None
    classwise_path = folder / "classwise_metrics.json"
    if not is_regular_nonsymlink_file(classwise_path) and stage_dirs:
        stage_cw = [sd / "classwise_metrics.json" for sd in stage_dirs if is_regular_nonsymlink_file(sd / "classwise_metrics.json")]
        if stage_cw:
            classwise_path = max(stage_cw, key=lambda p: p.stat().st_mtime_ns)
    def _read_consolidated_classwise(cw_file: Path) -> dict[str, Any] | None:
        report = _read_classwise_json_file(cw_file, classes=classes)
        if report and isinstance(report.get("classes"), list):
            from .module_types import consolidate_classwise_rows_for_technology
            c_rows = consolidate_classwise_rows_for_technology(report["classes"], run_tech_filter)
            report["classes"] = c_rows
            report["summary_active"] = compute_class_subset_metrics(c_rows, None)
            report["summary_selected"] = compute_class_subset_metrics(c_rows, classes)
            non_donor_names = [str(r.get("class_name") or "") for r in c_rows if not r.get("consolidated_into")]
            report["summary_all"] = compute_class_subset_metrics(c_rows, non_donor_names)
        return report

    if not summary_only and is_regular_nonsymlink_file(classwise_path):
        classwise = _read_consolidated_classwise(classwise_path)
    is_sequential = bool(stage_dirs or metadata.get("sequential_class_finetuning"))
    stages_payload: list[dict[str, Any]] = []
    if not summary_only and stage_dirs:
        declared_total = int(
            ((live_batch.get("stage") or {}).get("total") if isinstance(live_batch.get("stage"), dict) else 0)
            or (((classwise or {}).get("stage") or {}).get("total") if isinstance((classwise or {}).get("stage"), dict) else 0)
            or len(stage_dirs)
        )
        for pos_idx, sd in enumerate(stage_dirs, start=1):
            sd_cols: list[str] = []
            sd_rows: list[dict[str, float | int | None]] = []
            if is_regular_nonsymlink_file(sd / "results.csv"):
                sd_cols, raw_sd_rows = _read_single_csv_rows(sd / "results.csv")
                for ep_pos, r_item in enumerate(raw_sd_rows, start=1):
                    row_copy = dict(r_item)
                    if not isinstance(row_copy.get("epoch"), (int, float)):
                        row_copy["epoch"] = ep_pos
                    sd_rows.append(row_copy)
            sd_cw = _read_consolidated_classwise(sd / "classwise_metrics.json")
            sd_stage_meta = (sd_cw.get("stage") if isinstance(sd_cw, dict) and isinstance(sd_cw.get("stage"), dict) else None)
            if sd_stage_meta is None and is_regular_nonsymlink_file(sd / "live_metrics.json"):
                try:
                    with open_regular_file_verified(sd / "live_metrics.json") as l_stream:
                        sd_live_raw = json.loads(l_stream.read(1024 * 1024 + 1).decode("utf-8"))
                    if isinstance(sd_live_raw, dict) and isinstance(sd_live_raw.get("stage"), dict):
                        sd_stage_meta = sd_live_raw["stage"]
                except Exception:
                    sd_stage_meta = None
            cls_idx, stage_lbl = _resolve_stage_dir_identity(sd, pos_idx, sd_stage_meta)
            stage_num = int(sd_stage_meta.get("index") or pos_idx) if isinstance(sd_stage_meta, dict) else pos_idx
            stages_payload.append({
                "stage_id": sd.name,
                "index": stage_num,
                "total": max(declared_total, len(stage_dirs)),
                "class_index": cls_idx,
                "label": stage_lbl,
                "columns": sd_cols or columns,
                "rows": sd_rows,
                "epochs_recorded": len(sd_rows),
                "final": dict(sd_rows[-1]) if sd_rows else {},
                "classwise": sd_cw,
            })
    log_available = is_regular_nonsymlink_file(folder / "training.log")
    if not log_available and metadata.get("log_file"):
        _meta_install = Path(str(metadata.get("install_folder") or ""))
        _cand_log = (_meta_install / "logs" / Path(str(metadata["log_file"])).name) if str(_meta_install) else None
        if _cand_log is not None and is_regular_nonsymlink_file(_cand_log):
            log_available = True
    resolved_app_version = str(metadata.get("app_version") or metadata.get("version") or "").strip()
    if not resolved_app_version:
        cfg_file = folder / "resolved_run_config.json"
        if cfg_file.is_file() and not is_link_or_reparse_point(cfg_file):
            try:
                cfg_doc = json.loads(cfg_file.read_text(encoding="utf-8"))
                if isinstance(cfg_doc, dict):
                    resolved_app_version = str(cfg_doc.get("app_version") or cfg_doc.get("version") or "").strip()
            except (OSError, json.JSONDecodeError, TypeError, ValueError):
                logging.getLogger(__name__).debug("Could not read resolved_run_config.json for %s", folder.name, exc_info=True)
    if resolved_app_version and "app_version" not in metadata:
        metadata["app_version"] = resolved_app_version
    return {
        "run_name": folder.name,
        "run_dir": str(folder.resolve()),
        "app_version": resolved_app_version or None,
        "is_sequential": is_sequential,
        "stage_count": len(stage_dirs),
        "stages": stages_payload,
        "columns": columns,
        "rows": [] if summary_only else rows,
        "epochs_recorded": epoch_count,
        "final": rows[-1] if rows else {},
        "metadata": metadata,
        "metrics_available": bool(rows or live_batch or classwise or stages_payload),
        "log_available": log_available,
        "live_batch": live_batch,
        "classwise": classwise,
    }


def _parse_iso_utc_timestamp(raw_value: Any) -> float | None:
    text = str(raw_value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _run_folder_last_activity(folder: Path, metadata: dict[str, Any] | None = None) -> tuple[float, str]:
    """Resolve the best last-activity epoch seconds and ISO-8601 UTC string for a run folder."""
    candidates: list[float] = []
    meta = metadata if isinstance(metadata, dict) else {}
    for key in ("ended_utc", "updated_utc", "started_utc"):
        ts = _parse_iso_utc_timestamp(meta.get(key))
        if ts is not None:
            candidates.append(ts)
    for probe in (
        folder / "live_metrics.json",
        folder / "results.csv",
        folder / "classwise_metrics.json",
        folder / "run_metadata.json",
    ):
        try:
            if is_regular_nonsymlink_file(probe):
                candidates.append(float(probe.stat().st_mtime))
        except OSError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 2558")
    for sd in _ordered_sequential_stage_dirs(folder):
        for s_probe in (sd / "live_metrics.json", sd / "results.csv", sd / "classwise_metrics.json"):
            try:
                if is_regular_nonsymlink_file(s_probe):
                    candidates.append(float(s_probe.stat().st_mtime))
            except OSError:
                logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 2565")
    if not candidates:
        try:
            candidates.append(float(folder.stat().st_mtime))
        except OSError:
            candidates.append(datetime.now(timezone.utc).timestamp())
    best_ts = max(candidates)
    iso_utc = datetime.fromtimestamp(best_ts, tz=timezone.utc).isoformat(timespec="seconds")
    return best_ts, iso_utc


def _is_recognized_training_run_dir(folder: Path) -> bool:
    if not folder.is_dir() or is_link_or_reparse_point(folder):
        return False
    markers = ("results.csv", "run_metadata.json", "live_metrics.json", "args.yaml", "classwise_metrics.json")
    if any((folder / m).is_file() for m in markers):
        return True
    if (folder / "weights").is_dir():
        return True
    return any((sd / "results.csv").is_file() or (sd / "live_metrics.json").is_file() for sd in _ordered_sequential_stage_dirs(folder))


def list_training_runs(
    runs_root: str | Path,
    limit: int = 50,
    *,
    max_age_hours: float | None = None,
    active_run_name: str | None = None,
    active_status: str | None = None,
) -> list[dict[str, Any]]:
    root = Path(runs_root)
    if not root.is_dir():
        return []
    active_name = str(active_run_name or "").strip() or None
    folders = [
        p for p in root.iterdir()
        if p.is_dir() and not is_link_or_reparse_point(p) and (
            (p / "results.csv").is_file()
            or any((sd / "results.csv").is_file() for sd in _ordered_sequential_stage_dirs(p))
            or (active_name is not None and p.name == active_name and _is_recognized_training_run_dir(p))
        )
    ]
    now_ts = datetime.now(timezone.utc).timestamp()
    age_limit = float(max_age_hours) if (max_age_hours is not None and float(max_age_hours) > 0) else None
    enriched: list[tuple[bool, float, dict[str, Any]]] = []
    for folder in folders:
        is_live = bool(active_name and folder.name == active_name)
        metrics = read_run_metrics(folder, summary_only=True)
        meta = metrics.get("metadata") if isinstance(metrics.get("metadata"), dict) else {}
        updated_ts, updated_utc = _run_folder_last_activity(folder, meta)
        age_hours = round(max(0.0, (now_ts - updated_ts) / 3600.0), 3)
        if age_limit is not None and not is_live and age_hours > age_limit:
            continue
        meta_status = str(meta.get("status") or "").strip().lower()
        resolved_status = (
            str(active_status or "running").strip().lower()
            if is_live
            else (meta_status if meta_status in {"completed", "failed", "cancelled", "interrupted"} else "completed")
        )
        enriched.append((
            is_live,
            updated_ts,
            {
                "run_name": metrics["run_name"],
                "run_dir": metrics["run_dir"],
                "app_version": metrics.get("app_version") or meta.get("app_version") or meta.get("version") or None,
                "is_sequential": bool(metrics.get("is_sequential")),
                "stage_count": int(metrics.get("stage_count") or 0),
                "epochs_recorded": metrics["epochs_recorded"],
                "final": metrics["final"],
                "metadata": meta,
                "is_live": is_live,
                "status": resolved_status,
                "updated_utc": updated_utc,
                "age_hours": age_hours,
            },
        ))
    enriched.sort(key=lambda item: (1 if item[0] else 0, item[1]), reverse=True)
    bounded = max(1, min(int(limit), 200))
    return [item[2] for item in enriched[:bounded]]


def prune_training_runs(
    runs_root: str | Path,
    *,
    older_than_hours: float | None = 12.0,
    clear_all: bool = False,
    run_names: list[str] | None = None,
    active_run_name: str | None = None,
    active_run_dir: str | Path | None = None,
    logs_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Safely delete historical training run folders without touching active runs or promoted models."""
    root = Path(runs_root).expanduser()
    if not root.is_dir():
        return {
            "removed_runs": [],
            "removed_count": 0,
            "removed_logs": 0,
            "retained_count": 0,
            "skipped_active": [],
        }
    if is_link_or_reparse_point(root):
        raise TrainingDataError("Configured training runs directory cannot be a symbolic link or reparse point.")
    resolved_root = root.resolve(strict=True)
    protected_names: set[str] = set()
    if active_run_name and str(active_run_name).strip():
        protected_names.add(str(active_run_name).strip())
    protected_dirs: set[Path] = set()
    if active_run_dir:
        try:
            protected_dirs.add(Path(active_run_dir).expanduser().resolve(strict=False))
        except OSError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 2677")

    target_name_set: set[str] | None = None
    if run_names is not None:
        target_name_set = {str(name).strip() for name in run_names if str(name).strip()}
        if not target_name_set:
            return {
                "removed_runs": [],
                "removed_count": 0,
                "removed_logs": 0,
                "retained_count": 0,
                "skipped_active": [],
            }
    elif not clear_all and (older_than_hours is None or float(older_than_hours) < 0):
        raise TrainingDataError("Specify older_than_hours >= 0, clear_all=True, or explicit run_names.")

    threshold_hours = float(older_than_hours) if (older_than_hours is not None and not clear_all and target_name_set is None) else None
    now_ts = datetime.now(timezone.utc).timestamp()

    removed_runs: list[str] = []
    skipped_active: list[str] = []
    retained_count = 0
    removed_logs = 0

    resolved_logs_dir: Path | None = None
    if logs_dir is not None:
        candidate_logs = Path(logs_dir).expanduser()
        if candidate_logs.is_dir() and not is_link_or_reparse_point(candidate_logs):
            try:
                resolved_logs_dir = candidate_logs.resolve(strict=True)
            except OSError:
                resolved_logs_dir = None

    for child in sorted(resolved_root.iterdir(), key=lambda p: p.name):
        if not _is_recognized_training_run_dir(child):
            continue
        try:
            resolved_child = child.resolve(strict=True)
        except OSError:
            continue
        if resolved_child.parent != resolved_root:
            continue
        if child.name in protected_names or resolved_child in protected_dirs:
            skipped_active.append(child.name)
            retained_count += 1
            continue
        if target_name_set is not None:
            if child.name not in target_name_set:
                retained_count += 1
                continue
        elif not clear_all and threshold_hours is not None:
            meta: dict[str, Any] = {}
            meta_path = child / "run_metadata.json"
            if is_regular_nonsymlink_file(meta_path):
                try:
                    with open_regular_file_verified(meta_path) as mstream:
                        parsed = json.loads(mstream.read(2 * 1024 * 1024 + 1).decode("utf-8"))
                    if isinstance(parsed, dict):
                        meta = parsed
                except (OSError, ValueError):
                    meta = {}
            updated_ts, _ = _run_folder_last_activity(child, meta)
            age_hours = max(0.0, (now_ts - updated_ts) / 3600.0)
            if age_hours < threshold_hours:
                retained_count += 1
                continue

        shutil.rmtree(resolved_child)
        removed_runs.append(child.name)
        if resolved_logs_dir is not None:
            prefix = f"training_{child.name}_"
            for log_file in list(resolved_logs_dir.iterdir()):
                if (
                    is_regular_nonsymlink_file(log_file)
                    and log_file.name.startswith(prefix)
                    and log_file.suffix.lower() == ".log"
                ):
                    try:
                        log_file.unlink(missing_ok=True)
                        removed_logs += 1
                    except OSError:
                        logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 2758")

    return {
        "removed_runs": removed_runs,
        "removed_count": len(removed_runs),
        "removed_logs": removed_logs,
        "retained_count": retained_count,
        "skipped_active": skipped_active,
    }


def split_datasets_three_parts(
    source_dir: str | Path,
    output_dir: str | Path,
    *,
    ratios: tuple[float, float, float] = (0.4, 0.4, 0.2),
    seed: int = 42,
    mode: str = "link",
) -> dict[str, Any]:
    """Deterministically split dataset folders into part1_train, part2_train, and part3_finetune."""
    src = Path(source_dir).expanduser().resolve()
    out = Path(output_dir).expanduser().resolve()
    if not src.is_dir():
        raise TrainingDataError(f"Source dataset folder does not exist: {src}")
    if src == out or src in out.parents:
        raise TrainingDataError("Choose an output folder outside the source dataset folder.")
    r1, r2, r3 = (float(ratios[0]), float(ratios[1]), float(ratios[2]))
    total = r1 + r2 + r3
    if total <= 0 or min(r1, r2, r3) < 0:
        raise TrainingDataError("Split ratios must be non-negative and sum to > 0.")
    c1, c2 = r1 / total, (r1 + r2) / total
    yamls = discover_dataset_yamls(src)
    if not yamls:
        raise TrainingDataError(f"No dataset folders containing data.yaml were found in: {src}")
    buckets: dict[str, list[Path]] = {"part1_train": [], "part2_train": [], "part3_finetune": []}
    for y_path in yamls:
        folder = y_path.parent
        rel = folder.relative_to(src) if folder != src else Path(folder.name)
        digest = hashlib.sha256(f"{seed}:{rel.as_posix()}".encode("utf-8")).hexdigest()
        u = int(digest[:16], 16) / float(1 << 64)
        part_key = "part1_train" if u < c1 else ("part2_train" if u < c2 else "part3_finetune")
        buckets[part_key].append(folder)
    summary_parts: dict[str, Any] = {}
    for part_name, folders in buckets.items():
        part_root = out / part_name
        part_root.mkdir(parents=True, exist_ok=True)
        part_imgs = 0
        part_lbls = 0
        for folder in folders:
            rel = folder.relative_to(src) if folder != src else Path(folder.name)
            dst = part_root / rel
            if mode == "move":
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(folder), str(dst))
            elif mode == "copy":
                shutil.copytree(folder, dst, dirs_exist_ok=True)
            else:
                dst.mkdir(parents=True, exist_ok=True)
                for item in folder.rglob("*"):
                    if item.is_file():
                        target = dst / item.relative_to(folder)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        if not target.exists():
                            try:
                                os.link(item, target)
                            except OSError:
                                shutil.copy2(item, target)
            inspected = dst if dst.exists() else folder
            for f in inspected.rglob("*"):
                if f.is_file():
                    if f.suffix.lower() in IMAGE_EXTENSIONS:
                        part_imgs += 1
                    elif f.suffix.lower() == ".txt" and f.parent.name.lower() == "labels":
                        part_lbls += 1
        summary_parts[part_name] = {
            "path": str(part_root),
            "folders": len(folders),
            "images": part_imgs,
            "labels": part_lbls,
        }
    return {
        "source_dir": str(src),
        "output_dir": str(out),
        "ratios": [r1, r2, r3],
        "seed": int(seed),
        "mode": mode,
        "parts": summary_parts,
    }
