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
import copy
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence, Iterable

from .filesystem import normalized_path_key as _path_key, open_regular_file_verified, is_regular_nonsymlink_file
from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, normalize_module_type


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "__pycache__", "runs", "models", "logs", "cache",
    "dist", "build", "node_modules", "gray scale", "grayscale", "gray_scale",
}


class TrainingDataError(ValueError):
    """Invalid or incompatible training datasets."""


def _parse_minimal_dataset_yaml(raw_text: str) -> dict[str, Any]:
    """Pure-Python dataset YAML parser fallback for standard YOLO/HelioRise data.yaml mappings."""
    out: dict[str, Any] = {}
    cur_key: str | None = None
    cur_map: dict[Any, Any] | None = None
    cur_list: list[Any] | None = None

    def _parse_scalar(tok: str) -> Any:
        s = tok.strip()
        if not s:
            return ""
        if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
            return s[1:-1]
        low = s.casefold()
        if low in {"true", "yes"}:
            return True
        if low in {"false", "no"}:
            return False
        if low in {"null", "none", "~"}:
            return None
        if s.startswith("[") and s.endswith("]"):
            inner = s[1:-1].strip()
            if not inner:
                return []
            try:
                return json.loads(s.replace("'", '"'))
            except ValueError:
                return [_parse_scalar(part) for part in inner.split(",") if part.strip()]
        try:
            if "." not in s and "e" not in low:
                return int(s)
            return float(s)
        except ValueError:
            return s

    for raw_ln in raw_text.splitlines():
        if not raw_ln.strip() or raw_ln.lstrip().startswith("#"):
            continue
        # Strip trailing comment outside quotes
        ln = raw_ln
        if " #" in ln and not any(q in ln for q in ('"', "'")):
            ln = ln.split(" #", 1)[0]
        indent = len(ln) - len(ln.lstrip(" "))
        s = ln.strip()
        if indent == 0:
            if cur_key is not None:
                out[cur_key] = cur_map if cur_map is not None else (cur_list if cur_list is not None else "")
                cur_key = None
                cur_map = None
                cur_list = None
            if ":" not in s:
                continue
            k_part, v_part = s.split(":", 1)
            k_clean = k_part.strip().strip('"').strip("'")
            v_clean = v_part.strip()
            if not v_clean:
                cur_key = k_clean
            else:
                out[k_clean] = _parse_scalar(v_clean)
        elif cur_key is not None:
            if s.startswith("- "):
                if cur_list is None:
                    cur_list = []
                cur_list.append(_parse_scalar(s[2:]))
            elif ":" in s:
                if cur_map is None:
                    cur_map = {}
                mk, mv = s.split(":", 1)
                mk_s = mk.strip().strip('"').strip("'")
                mk_parsed: Any = int(mk_s) if mk_s.isdigit() else mk_s
                cur_map[mk_parsed] = _parse_scalar(mv)
    if cur_key is not None:
        out[cur_key] = cur_map if cur_map is not None else (cur_list if cur_list is not None else "")
    return out


def _dump_minimal_dataset_yaml(payload: dict[str, Any]) -> str:
    try:
        import yaml
        return str(yaml.safe_dump(payload, sort_keys=False, allow_unicode=True))
    except ImportError:
        lines: list[str] = []
        for k, v in payload.items():
            if isinstance(v, dict):
                lines.append(f"{k}:")
                for mk, mv in v.items():
                    lines.append(f"  {mk}: {json.dumps(str(mv), ensure_ascii=False)}")
            elif isinstance(v, (list, tuple)):
                lines.append(f"{k}: {json.dumps(list(v), ensure_ascii=False)}")
            elif isinstance(v, bool):
                lines.append(f"{k}: {'true' if v else 'false'}")
            elif v is None:
                lines.append(f"{k}: null")
            elif isinstance(v, (int, float)):
                lines.append(f"{k}: {v}")
            else:
                lines.append(f"{k}: {json.dumps(str(v), ensure_ascii=False)}")
        return "\n".join(lines) + "\n"


@lru_cache(maxsize=1)
def _get_fast_yaml_loader() -> tuple[Any, Any]:
    """Return (yaml_module, CSafeLoader-or-SafeLoader) once in a thread-safe cached lookup."""
    try:
        import yaml as _ym
        return (_ym, getattr(_ym, "CSafeLoader", _ym.SafeLoader))
    except ImportError:
        return (None, None)


_RE_YAML_MODULE_TYPE = re.compile(r"^[ \t]*module_type[ \t]*:[ \t]*(.*)$", flags=re.MULTILINE)
_RE_YAML_TRAINING_ONLY = re.compile(r"^[ \t]*training_only[ \t]*:[ \t]*(.*)$", flags=re.MULTILINE)
_RE_YAML_IS_GRAY_MIRROR = re.compile(r"^[ \t]*is_grayscale_mirror[ \t]*:[ \t]*(true|yes|1)\b", flags=re.IGNORECASE | re.MULTILINE)
_RE_YAML_MIRROR_SRC = re.compile(r"^[ \t]*mirror_source_dataset[ \t]*:[ \t]*(.+)$", flags=re.IGNORECASE | re.MULTILINE)


def _strip_yaml_inline_scalar(raw_val: str) -> tuple[str | None, bool]:
    """Parse a simple single-line YAML scalar; returns (value_or_None, is_complex)."""
    s = raw_val.strip()
    if not s:
        return None, True  # Could be null or multiline block; let full parser decide
    if s[0] in {"|", ">", "[", "{", "&", "*"}:
        return None, True
    if s[0] in {'"', "'"}:
        q = s[0]
        if q == '"' and "\\" in s:
            return None, True
        end_q = s.find(q, 1)
        if end_q == -1:
            return None, True
        val = s[1:end_q]
        tail = s[end_q + 1:].strip()
        if tail and not tail.startswith("#"):
            return None, True
        return val, False
    if " #" in s or "\t#" in s:
        s = re.split(r"[ \t]+#", s, maxsplit=1)[0].strip()
    if s.lower() in {"null", "~"}:
        return None, False
    return s, False


@lru_cache(maxsize=32768)
def _cached_peek_yaml_metadata(path_str: str, mtime_ns: int, size_bytes: int) -> dict[str, Any]:
    """HR-95: Fast single-read metadata peek (avoids 8,500+ pure-Python PyYAML parses under GIL)."""
    raw_txt = Path(path_str).read_text(encoding="utf-8-sig")
    is_gray_mirror = bool(_RE_YAML_IS_GRAY_MIRROR.search(raw_txt))
    mirror_src: str | None = None
    if is_gray_mirror:
        mm = _RE_YAML_MIRROR_SRC.search(raw_txt)
        if mm:
            ms_val, ms_complex = _strip_yaml_inline_scalar(mm.group(1))
            if not ms_complex and ms_val:
                mirror_src = ms_val.strip() or None
    mt_val: str | None = None
    mt_complex = False
    mt_m = _RE_YAML_MODULE_TYPE.search(raw_txt)
    if mt_m:
        mt_val, mt_complex = _strip_yaml_inline_scalar(mt_m.group(1))
    to_val = False
    to_complex = False
    to_m = _RE_YAML_TRAINING_ONLY.search(raw_txt)
    if to_m:
        t_s, to_complex = _strip_yaml_inline_scalar(to_m.group(1))
        if not to_complex and t_s is not None:
            to_val = t_s.strip().lower() in {"true", "yes", "1", "on"}
    return {
        "is_grayscale_mirror": is_gray_mirror,
        "mirror_source_dataset": mirror_src,
        "module_type": mt_val,
        "module_type_complex": mt_complex,
        "training_only": to_val,
        "training_only_complex": to_complex,
    }


def _fast_peek_yaml_metadata(path: Path) -> dict[str, Any]:
    try:
        st = os.stat(path)
        return _cached_peek_yaml_metadata(str(path), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return {
            "is_grayscale_mirror": False,
            "mirror_source_dataset": None,
            "module_type": None,
            "module_type_complex": True,
            "training_only": False,
            "training_only_complex": True,
        }


def _safe_yaml_load(path: Path) -> dict[str, Any]:
    try:
        raw_txt = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise TrainingDataError(f"Cannot read dataset YAML {path}: {exc}") from exc
    yaml_mod, loader_cls = _get_fast_yaml_loader()
    if yaml_mod is not None and loader_cls is not None:
        try:
            value = yaml_mod.load(raw_txt, Loader=loader_cls)
        except Exception as exc:
            raise TrainingDataError(f"Cannot read dataset YAML {path}: {exc}") from exc
    else:
        try:
            value = _parse_minimal_dataset_yaml(raw_txt)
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


def _scan_dir_images_with_stats_fast(directory: Path) -> list[tuple[Path, int, int]]:
    """Recursively collect (Path, mtime_ns, size) using os.scandir (reuses Windows FindNextFile metadata)."""
    found: list[tuple[Path, int, int]] = []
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
                            name = entry.name
                            dot = name.rfind(".")
                            if dot != -1 and name[dot:].lower() in IMAGE_EXTENSIONS:
                                st = entry.stat(follow_symlinks=False)
                                found.append((Path(entry.path), int(st.st_mtime_ns), int(st.st_size)))
                    except OSError:
                        logging.getLogger(__name__).debug("Skipped unreadable directory entry during image scan", exc_info=True)
        except OSError:
            logging.getLogger(__name__).debug("Skipped unreadable directory during image scan: %s", cur, exc_info=True)
    return found


def _scan_dir_images_fast(directory: Path) -> list[Path]:
    """Recursively collect supported images using os.scandir (reuses Windows FindNextFile metadata)."""
    return [row[0] for row in _scan_dir_images_with_stats_fast(directory)]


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


def _expand_image_entry(
    entry: Any,
    root: Path,
    *,
    stat_map: dict[str, tuple[int, int]] | None = None,
    seen_targets: set[str] | None = None,
) -> list[Path]:
    if entry is None or entry == "":
        return []
    entries = entry if isinstance(entry, list) else [entry]
    result: list[Path] = []
    for raw in entries:
        path = _resolve_entry(str(raw), root)
        if seen_targets is not None:
            tkey = str(path).casefold()
            if tkey in seen_targets:
                continue
            seen_targets.add(tkey)
        if path.is_dir():
            if stat_map is not None:
                for img_p, mtime_ns, size_b in _scan_dir_images_with_stats_fast(path):
                    stat_map[str(img_p).casefold()] = (mtime_ns, size_b)
                    result.append(img_p)
            else:
                result.extend(_scan_dir_images_fast(path))
        elif path.is_file() and path.suffix.lower() == ".txt":
            result.extend(_read_image_list_file(path, root))
        elif path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS:
            if stat_map is not None:
                try:
                    st = path.stat()
                    stat_map[str(path).casefold()] = (int(st.st_mtime_ns), int(st.st_size))
                except OSError:
                    logging.getLogger(__name__).debug("Filesystem stat/iterdir skipped during dataset scan", exc_info=True)
            result.append(path)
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
        found_dirs = {str(p.parent).casefold() for p in unique_found}

        def _check_not_colocated_mirror(yp: Path) -> Path | None:
            is_mir, src_dir = _inspect_grayscale_mirror_once(yp)
            if is_mir and src_dir is not None:
                src_key = str(src_dir).casefold()
                if src_key in found_dirs and src_key != str(yp.parent).casefold():
                    return None
            return yp

        check_workers = min(len(unique_found), min(8, max(1, os.cpu_count() or 4)))
        if check_workers <= 1 or len(unique_found) < 32:
            return [p for p in (_check_not_colocated_mirror(y) for y in unique_found) if p is not None]
        with ThreadPoolExecutor(max_workers=check_workers) as pool:
            return [p for p in pool.map(_check_not_colocated_mirror, unique_found) if p is not None]
    return unique_found




def _inspect_grayscale_mirror_once(yaml_path: Path) -> tuple[bool, Path | None]:
    """HR-95: Single-pass check returning (is_grayscale_mirror, resolved_source_dir_or_None) with zero redundant I/O."""
    ds_dir = yaml_path.parent
    marker_p = ds_dir / ".grayscale_done.json"
    has_marker = False
    src_ds: str | None = None
    try:
        if marker_p.is_file():
            has_marker = True
            try:
                m_obj = json.loads(marker_p.read_text(encoding="utf-8"))
                src_ds = str(m_obj.get("source_dataset") or "").strip() or None
            except Exception:
                src_ds = None
    except OSError:
        has_marker = False
    peek = _fast_peek_yaml_metadata(yaml_path)
    is_mirror = has_marker or bool(peek.get("is_grayscale_mirror"))
    if not src_ds and peek.get("mirror_source_dataset"):
        src_ds = str(peek["mirror_source_dataset"])
    resolved_src: Path | None = None
    if src_ds:
        try:
            resolved_src = Path(src_ds).expanduser().resolve()
        except Exception:
            resolved_src = None
    return is_mirror, resolved_src


def _grayscale_mirror_source_dir(yaml_path: Path) -> Path | None:
    """Return the resolved original color dataset folder for a grayscale mirror, if recorded."""
    _, src_dir = _inspect_grayscale_mirror_once(yaml_path)
    return src_dir


_GRAY_MIRROR_DIR_NAMES = frozenset({"gray scale", "grayscale", "gray_scale"})


def _is_grayscale_mirror_yaml(yaml_path: Path) -> bool:
    """Return True if yaml_path belongs to a generated grayscale mirror dataset."""
    is_mir, _ = _inspect_grayscale_mirror_once(yaml_path)
    return is_mir


def _discover_grayscale_mirror_yamls(parent_dir: Path) -> list[Path]:
    """Find grayscale mirror data.yaml files under <parent>/gray scale, sibling ../gray scale/<tech>, nested gray scale/, or co-located _gray mirrors."""
    parent = Path(parent_dir).expanduser().resolve()
    if parent.name.lower() in _GRAY_MIRROR_DIR_NAMES or any(
        anc.name.lower() in _GRAY_MIRROR_DIR_NAMES for anc in parent.parents
    ):
        return []
    found: list[Path] = []
    seen_gray_roots: set[str] = set()

    def _scan_gray_root(gray_root: Path) -> None:
        if not gray_root.is_dir() or gray_root.is_symlink():
            return
        rk = str(gray_root.resolve()).casefold()
        if rk in seen_gray_roots:
            return
        seen_gray_roots.add(rk)
        try:
            found.extend(discover_dataset_yamls(gray_root))
        except TrainingDataError:
            logging.getLogger(__name__).debug("Skipped unreadable grayscale mirror root: %s", gray_root)

    # 1. Direct child: <parent>/gray scale (case-insensitive on POSIX/Windows)
    try:
        for entry in sorted(parent.iterdir(), key=lambda p: p.name.casefold()):
            if entry.is_dir() and not entry.is_symlink() and entry.name.lower() in _GRAY_MIRROR_DIR_NAMES:
                _scan_gray_root(entry)
    except OSError:
        logging.getLogger(__name__).debug("Could not scan direct children of %s for grayscale mirrors", parent)

    # 2. Sibling technology mirror: when user selects <datasets_root>/poly (or thin_film),
    # Make Dataset writes mirrors to <datasets_root>/gray scale/poly/<site>_gray.
    grandparent = parent.parent
    if grandparent != parent and grandparent.is_dir():
        parent_name_cf = parent.name.casefold()
        try:
            for sib in sorted(grandparent.iterdir(), key=lambda p: p.name.casefold()):
                if not sib.is_dir() or sib.is_symlink() or sib.name.lower() not in _GRAY_MIRROR_DIR_NAMES:
                    continue
                for sub in sorted(sib.iterdir(), key=lambda p: p.name.casefold()):
                    if sub.is_dir() and not sub.is_symlink() and sub.name.casefold() == parent_name_cf:
                        _scan_gray_root(sub)
        except OSError:
            logging.getLogger(__name__).debug("Could not scan sibling grayscale folder under %s", grandparent)

    # 3. Walk normal branches IN PARALLEL to detect nested `gray scale/` directories and co-located `_gray` mirrors.
    non_gray_excluded = EXCLUDED_DIRS - _GRAY_MIRROR_DIR_NAMES

    def _walk_mirror_branch(branch_root: Path) -> list[Path]:
        branch_hits: list[Path] = []
        for cur, dirs, files in os.walk(branch_root, topdown=True, followlinks=False):
            cur_p = Path(cur)
            next_dirs: list[str] = []
            for d in dirs:
                if d.startswith("."):
                    continue
                d_low = d.lower()
                if d_low in _GRAY_MIRROR_DIR_NAMES:
                    g_sub = cur_p / d
                    if g_sub.is_dir() and not g_sub.is_symlink():
                        try:
                            branch_hits.extend(discover_dataset_yamls(g_sub))
                        except TrainingDataError:
                            logging.getLogger(__name__).debug("Empty grayscale mirror branch skipped during discovery")
                    continue
                if d_low in non_gray_excluded or d_low in _LEAF_ASSET_DIRS:
                    continue
                next_dirs.append(d)
            dirs[:] = next_dirs
            matched_yaml = next((fn for fn in files if fn.casefold() == "data.yaml"), None)
            if matched_yaml is not None:
                yp = (cur_p / matched_yaml).resolve()
                if _is_grayscale_mirror_yaml(yp):
                    branch_hits.append(yp)
        return branch_hits

    try:
        direct_yaml = next((p for p in parent.iterdir() if p.is_file() and p.name.casefold() == "data.yaml"), None)
        if direct_yaml is not None and _is_grayscale_mirror_yaml(direct_yaml.resolve()):
            found.append(direct_yaml.resolve())
        top_normal: list[Path] = [
            e for e in sorted(parent.iterdir(), key=lambda p: p.name.casefold())
            if e.is_dir() and not e.is_symlink()
            and not e.name.startswith(".")
            and e.name.lower() not in EXCLUDED_DIRS
            and e.name.lower() not in _LEAF_ASSET_DIRS
        ]
    except OSError:
        top_normal = []
    if top_normal:
        from concurrent.futures import ThreadPoolExecutor
        workers = min(len(top_normal), min(8, max(1, os.cpu_count() or 4)))
        if workers <= 1:
            for sub in top_normal:
                found.extend(_walk_mirror_branch(sub))
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for hits in pool.map(_walk_mirror_branch, top_normal):
                    found.extend(hits)
    return sorted(set(found), key=lambda p: str(p).casefold())


def _discover_dataset_and_mirror_yamls(parent_dir: str | Path) -> tuple[list[Path], list[Path]]:
    """Single-pass parallel walk finding both normal dataset YAMLs and grayscale mirror YAMLs."""
    from concurrent.futures import ThreadPoolExecutor

    parent = Path(parent_dir).expanduser()
    if not parent.exists() or not parent.is_dir():
        raise TrainingDataError(f"Dataset parent folder does not exist: {parent}")
    parent_resolved = parent.resolve()
    parent_is_gray_root = parent_resolved.name.lower() in _GRAY_MIRROR_DIR_NAMES or any(
        anc.name.lower() in _GRAY_MIRROR_DIR_NAMES for anc in parent_resolved.parents
    )
    if parent_is_gray_root:
        return discover_dataset_yamls(parent_resolved), []

    try:
        direct_ci = next((p for p in parent_resolved.iterdir() if p.is_file() and p.name.casefold() == "data.yaml"), None)
        if direct_ci is not None:
            return [direct_ci.resolve()], []
    except OSError:
        logging.getLogger(__name__).debug("Filesystem stat/iterdir skipped during dataset scan", exc_info=True)

    normal_all: list[Path] = []
    mirror_all: list[Path] = []
    top_normal: list[Path] = []
    direct_gray_roots: list[Path] = []
    try:
        for entry in sorted(parent_resolved.iterdir(), key=lambda p: p.name.casefold()):
            if not entry.is_dir() or entry.is_symlink() or entry.name.startswith("."):
                continue
            low = entry.name.lower()
            if low in _GRAY_MIRROR_DIR_NAMES:
                direct_gray_roots.append(entry)
                continue
            if low in EXCLUDED_DIRS or low in _LEAF_ASSET_DIRS:
                continue
            top_normal.append(entry)
    except OSError as exc:
        raise TrainingDataError(f"Cannot scan dataset parent folder {parent}: {exc}") from exc

    grandparent = parent_resolved.parent
    if grandparent != parent_resolved and grandparent.is_dir():
        pname_cf = parent_resolved.name.casefold()
        try:
            for sib in sorted(grandparent.iterdir(), key=lambda p: p.name.casefold()):
                if not sib.is_dir() or sib.is_symlink() or sib.name.lower() not in _GRAY_MIRROR_DIR_NAMES:
                    continue
                for sub in sorted(sib.iterdir(), key=lambda p: p.name.casefold()):
                    if sub.is_dir() and not sub.is_symlink() and sub.name.casefold() == pname_cf:
                        direct_gray_roots.append(sub)
        except OSError:
            logging.getLogger(__name__).debug("Filesystem stat/iterdir skipped during dataset scan", exc_info=True)

    non_gray_excluded = EXCLUDED_DIRS - _GRAY_MIRROR_DIR_NAMES

    def _walk_both(branch: Path) -> tuple[list[Path], list[Path]]:
        n_hits: list[Path] = []
        m_hits: list[Path] = []
        for cur, dirs, files in os.walk(branch, topdown=True, followlinks=False):
            cur_p = Path(cur)
            next_dirs: list[str] = []
            for d in dirs:
                if d.startswith("."):
                    continue
                d_low = d.lower()
                if d_low in _GRAY_MIRROR_DIR_NAMES:
                    g_sub = cur_p / d
                    if g_sub.is_dir() and not g_sub.is_symlink():
                        try:
                            m_hits.extend(discover_dataset_yamls(g_sub))
                        except TrainingDataError:
                            logging.getLogger(__name__).debug("Empty grayscale mirror branch skipped during discovery")
                    continue
                if d_low in non_gray_excluded or d_low in _LEAF_ASSET_DIRS:
                    continue
                next_dirs.append(d)
            dirs[:] = next_dirs
            matched_yaml = next((fn for fn in files if fn.casefold() == "data.yaml"), None)
            if matched_yaml is not None:
                cand = (cur_p / matched_yaml).resolve()
                if cand.is_file():
                    n_hits.append(cand)
        return n_hits, m_hits

    def _scan_gray(g_root: Path) -> list[Path]:
        try:
            return discover_dataset_yamls(g_root)
        except TrainingDataError:
            return []

    total_tasks = len(top_normal) + len(direct_gray_roots)
    workers = min(total_tasks, min(8, max(1, os.cpu_count() or 4))) if total_tasks else 1
    if workers <= 1:
        for b in top_normal:
            nh, mh = _walk_both(b)
            normal_all.extend(nh)
            mirror_all.extend(mh)
        for g in direct_gray_roots:
            mirror_all.extend(_scan_gray(g))
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            f_norm = [pool.submit(_walk_both, b) for b in top_normal]
            f_gray = [pool.submit(_scan_gray, g) for g in direct_gray_roots]
            for fut in f_norm:
                nh, mh = fut.result()
                normal_all.extend(nh)
                mirror_all.extend(mh)
            for fut in f_gray:
                mirror_all.extend(fut.result())

    unique_normal = sorted(set(normal_all), key=lambda p: str(p).casefold())
    if len(unique_normal) > 1:
        found_dirs = {str(p.parent).casefold() for p in unique_normal}

        def _classify_one(yp: Path) -> tuple[Path, bool, bool]:
            # Returns (yp, keep_in_normal, add_to_mirrors)
            is_mir, src_dir = _inspect_grayscale_mirror_once(yp)
            if src_dir is not None:
                src_key = str(src_dir).casefold()
                if src_key in found_dirs and src_key != str(yp.parent).casefold():
                    return yp, False, True
            if is_mir:
                return yp, True, True
            return yp, True, False

        cls_workers = min(len(unique_normal), min(8, max(1, os.cpu_count() or 4)))
        if cls_workers <= 1 or len(unique_normal) < 32:
            classified = [_classify_one(y) for y in unique_normal]
        else:
            with ThreadPoolExecutor(max_workers=cls_workers) as pool:
                classified = list(pool.map(_classify_one, unique_normal))
        filtered_normal: list[Path] = []
        for yp, keep_norm, add_mir in classified:
            if add_mir:
                mirror_all.append(yp)
            if keep_norm:
                filtered_normal.append(yp)
        unique_normal = filtered_normal
    unique_mirrors = sorted(set(mirror_all), key=lambda p: str(p).casefold())
    return unique_normal, unique_mirrors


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
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/training.py:921", exc_info=True)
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
    norm_yp = yaml_path if (yaml_path.is_absolute() and ".." not in yaml_path.parts) else yaml_path.resolve()
    for parent in list(norm_yp.parents)[:8]:
        try:
            candidate = normalize_module_type(parent.name, allow_mixed=True)
        except ValueError:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/training.py:1067", exc_info=True)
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
    """Execute folder supervision group id."""
    normalized_type = normalize_module_type(module_type, allow_mixed=False)
    material = f"{normalized_type}|" + ",".join(str(int(item)) for item in sorted(set(int(x) for x in active_classes)))
    if absent_classes:
        material += "|absent=" + ",".join(str(int(i)) for i in sorted(set(int(x) for x in absent_classes)))
    if abs(float(negative_weight) - 1.0) > 1e-6:
        material += f"|negw={float(negative_weight):.4f}"
    return f"{normalized_type}_mask_{hashlib.sha256(material.encode('ascii')).hexdigest()[:12]}"


@lru_cache(maxsize=65536)
def _cached_quick_fingerprint(image_path_str: str, mtime_ns: int, size_bytes: int) -> str:
    """Fast 8 KiB head+tail SHA-256 pre-filter before full-file hashing (avoids gigabytes of PNG reads)."""
    hasher = hashlib.sha256()
    hasher.update(f"{size_bytes}:".encode("ascii"))
    with open(image_path_str, "rb") as fh:
        if size_bytes <= 8192:
            hasher.update(fh.read())
        else:
            hasher.update(fh.read(4096))
            fh.seek(size_bytes - 4096)
            hasher.update(fh.read(4096))
    return hasher.hexdigest()


@lru_cache(maxsize=65536)
def _cached_file_sha256(image_path_str: str, mtime_ns: int, size_bytes: int) -> str:
    from .core.hashing import sha256_file
    return sha256_file(image_path_str)


@lru_cache(maxsize=65536)
def _cached_is_all_zero_blank_image(image_path_str: str, mtime_ns: int, size_bytes: int) -> bool:
    """Return True when an image is 100% solid-black all-zero NoData (e.g. collar-only edge tiles that collide across sites)."""
    if size_bytes <= 0:
        return True
    ext_low = os.path.splitext(image_path_str)[1].lower()
    # A 1024x1024 all-zero compressed PNG/JPG/WEBP is typically <16 KiB; uncompressed TIFF/BMP may exceed 96 KiB.
    max_probe_bytes = (16 * 1024 * 1024) if ext_low in {".tif", ".tiff", ".bmp"} else (96 * 1024)
    if size_bytes > max_probe_bytes:
        return False
    try:
        from PIL import Image
        with Image.open(image_path_str) as im:
            ext = im.getextrema()
            if ext is None:
                return False
            if isinstance(ext[0], tuple):
                # Multi-band (RGB/RGBA/LA): check RGB/luminance bands (ignore alpha=255 on RGBA)
                n_check = 3 if len(ext) == 4 else (1 if len(ext) == 2 else len(ext))
                return all(int(lo) == 0 and int(hi) == 0 for lo, hi in ext[:n_check])
            return int(ext[0]) == 0 and int(ext[1]) == 0
    except Exception:
        logging.getLogger(__name__).debug("Blank-tile extrema check skipped for %s", image_path_str, exc_info=True)
        return False


def _canonical_obb_box_signature(raw_line: str) -> tuple[str, str] | None:
    """Return (canonical_signature_5dp, clean_line_6dp) for a 9-token YOLO-OBB row so distinct boxes never collide."""
    stripped = raw_line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    parts = stripped.split()
    if len(parts) != 9:
        return None
    try:
        cls_i = int(parts[0])
        coords = [float(v) for v in parts[1:]]
    except ValueError:
        return None
    # Canonicalize cyclic vertex rotation & winding so identical 4-corner OBBs match while distinct boxes stay separate
    pts_5 = [(round(coords[i], 5), round(coords[i + 1], 5)) for i in range(0, 8, 2)]
    fwd = min(pts_5[k:] + pts_5[:k] for k in range(4))
    rev_pts = list(reversed(pts_5))
    bwd = min(rev_pts[k:] + rev_pts[:k] for k in range(4))
    canon_pts = min(fwd, bwd)
    sig = f"{cls_i}:" + ",".join(f"{px:.5f}:{py:.5f}" for px, py in canon_pts)
    clean_ln = f"{cls_i} " + " ".join(f"{v:.6f}" for v in coords)
    return sig, clean_ln


@lru_cache(maxsize=1)
def _cached_legacy_class_names() -> list[str]:
    """Load legacy v1 taxonomy names once per process instead of re-reading classes_v1.json per folder."""
    from .config import DEFAULT_CLASSES_PATH, load_class_map, load_legacy_v1_class_map
    legacy_map = load_legacy_v1_class_map()
    return [legacy_map.model_by_index[i]["name"] for i in range(len(legacy_map.model_by_index))]


def compute_negative_inventory_sha256(negative_samples: Sequence[dict[str, Any]] | None) -> str:
    """Deterministic fingerprint of all registered negative-sample files, mtimes, sizes, scopes and weights."""
    rows: list[tuple[Any, ...]] = []
    for sample in negative_samples or []:
        raw_p = str(sample.get("path") or "").strip()
        if not raw_p:
            continue
        p = Path(raw_p).expanduser()
        try:
            st = os.stat(p)
            mtime_ns, size_b = int(st.st_mtime_ns), int(st.st_size)
        except OSError:
            mtime_ns, size_b = -1, -1
        cls_scope = sample.get("negative_class_indices")
        scope_key = tuple(sorted(int(c) for c in cls_scope)) if isinstance(cls_scope, list) else None
        rows.append((
            str(p).replace("\\", "/").casefold(),
            mtime_ns,
            size_b,
            str(sample.get("category") or ""),
            bool(sample.get("hard_negative")),
            scope_key,
            sample.get("negative_weight"),
            str(sample.get("asset_path") or "").replace("\\", "/").casefold(),
        ))
    rows.sort()
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode("utf-8")).hexdigest()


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


def _inspect_training_image_modes(
    images: list[Path],
    *,
    stat_map: dict[str, tuple[int, int]] | None = None,
) -> dict[str, int]:
    """Count source image modes without changing pixels or file formats (fast PNG header + parallel stat-cached)."""
    try:
        import PIL.Image  # noqa: F401
    except ImportError:
        return {"inspection_unavailable": len(images)}

    def _one_mode(image_path: Path) -> str:
        try:
            p_str = str(image_path)
            cached_st = stat_map.get(p_str.casefold()) if stat_map is not None else None
            if cached_st is not None:
                mtime_ns, size_b = cached_st
            else:
                st = image_path.stat()
                mtime_ns, size_b = int(st.st_mtime_ns), int(st.st_size)
                if stat_map is not None:
                    stat_map[p_str.casefold()] = (mtime_ns, size_b)
            return _cached_image_mode_category(p_str, mtime_ns, size_b)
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
    from .config import canonical_class_entries
    legacy_names = _cached_legacy_class_names()
    legacy_taxonomy = names == legacy_names
    module_type = _source_module_type(config, yaml_path)
    root = _dataset_root(config, yaml_path)
    # HR-91-FAST-SCAN-V3: Deduplicate identical train/val targets and capture DirEntry.stat() in one pass.
    image_stats: dict[str, tuple[int, int]] = {}
    seen_targets: set[str] = set()
    paths = _expand_image_entry(config.get("train"), root, stat_map=image_stats, seen_targets=seen_targets)
    paths.extend(_expand_image_entry(config.get("val"), root, stat_map=image_stats, seen_targets=seen_targets))
    if not paths and (root / "images").is_dir():
        paths = _expand_image_entry("images", root, stat_map=image_stats, seen_targets=seen_targets)
    unique_by_key: dict[str, Path] = {}
    missing_count = 0
    first_missing = ""
    import stat as _stat_mod
    for p in paths:
        p_str = str(p)
        key = p_str.casefold()
        if key in unique_by_key:
            continue
        if key not in image_stats:
            try:
                st_p = os.stat(p_str)
            except OSError:
                missing_count += 1
                if not first_missing:
                    first_missing = p_str
                continue
            if not _stat_mod.S_ISREG(st_p.st_mode):
                missing_count += 1
                if not first_missing:
                    first_missing = p_str
                continue
            image_stats[key] = (int(st_p.st_mtime_ns), int(st_p.st_size))
        unique_by_key[key] = p
    if missing_count:
        raise TrainingDataError(f"{missing_count} image paths listed in {yaml_path} do not exist; first: {first_missing}")
    images = sorted(unique_by_key.values(), key=lambda p: str(p).casefold())
    if not images:
        raise TrainingDataError(f"No supported training images were found from train/val entries in {yaml_path}")

    cleanup = {
        "rows_removed": 0, "files_modified": 0, "images_removed": 0,
        "image_list_files_updated": 0, "backup_directory": None,
    }
    labelled_images: list[Path] = []
    missing_label_files = 0
    empty_label_files = 0
    classes_present: set[int] = set()
    per_image_class_counts: dict[Path, tuple[tuple[int, int], ...]] = {}
    nc_expected = len(names)

    def _check_one_image_label(image: Path) -> tuple[Path, str, tuple[tuple[int, int], ...]]:
        parts = list(image.parts)
        img_idx = -1
        for i in range(len(parts) - 1, -1, -1):
            if parts[i].lower() == "images":
                img_idx = i
                break
        if img_idx < 0:
            raise TrainingDataError(
                f"Image path must be inside an 'images' directory so its paired YOLO label can be found: {image}"
            )
        parts[img_idx] = "labels"
        label_path = Path(*parts).with_suffix(".txt")
        st = None
        try:
            st = os.stat(label_path)
        except FileNotFoundError:
            if os.name != "nt":
                label_path = _image_label_path(image)
                try:
                    st = os.stat(label_path)
                except FileNotFoundError:
                    return image, "missing", ()
            else:
                return image, "missing", ()
        except OSError as exc:
            raise TrainingDataError(f"Cannot read label file {label_path}: {exc}") from exc
        if not _stat_mod.S_ISREG(st.st_mode):
            return image, "missing", ()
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
    image_mode_counts = _inspect_training_image_modes(images, stat_map=image_stats)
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
        "image_stats": image_stats,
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

def _filter_tech_yaml_stage(
    y_path: Path,
    *,
    extra_yaml_set: set[Path],
    technology_filter: str,
) -> Path | None:
    """Filter a candidate dataset YAML by technology using fast scalar header peeking."""
    peek = _fast_peek_yaml_metadata(y_path)
    is_extra = y_path in extra_yaml_set
    need_full = bool(peek.get("module_type_complex")) or (is_extra and bool(peek.get("training_only_complex")))
    if need_full:
        y_cfg = _safe_yaml_load(y_path)
    else:
        y_cfg = {
            "module_type": peek.get("module_type"),
            "training_only": bool(peek.get("training_only")),
        }
    if is_extra and not bool(y_cfg.get("training_only", False)):
        raise TrainingDataError(
            f"Additional source {y_path} is not marked training_only: true. "
            "Only reviewer-derived training-only datasets can use this input."
        )
    return y_path if _source_module_type(y_cfg, y_path) == technology_filter else None


def _negative_conflicts_technology_stage(sample_dict: dict[str, str], active_filter: str) -> bool:
    """Return True when a negative sample's path ancestry explicitly belongs to the opposite PV technology."""
    if active_filter not in {"crystalline_silicon", "thin_film"}:
        return False
    for raw_p in (sample_dict.get("source"), sample_dict.get("path")):
        if not raw_p:
            continue
        for part in Path(str(raw_p)).parts:
            try:
                part_tech = normalize_module_type(part, allow_mixed=False)
            except ValueError:
                logging.getLogger(__name__).debug("Non-technology path token skipped during negative filter", exc_info=True)
                continue
            if part_tech in {"crystalline_silicon", "thin_film"} and part_tech != active_filter:
                return True
    return False


def _run_parallel_stat_hash_stage(
    fn: Callable[[str, int, int], str],
    rows: list[tuple[Path, int, int]],
) -> list[tuple[Path, int, int, str]]:
    """Run a stat-keyed fingerprint or SHA-256 helper across file rows using a bounded thread pool."""
    if not rows:
        return []
    workers = min(len(rows), min(8, max(1, os.cpu_count() or 4)))
    if workers <= 1:
        return [(r[0], r[1], r[2], fn(str(r[0]), r[1], r[2])) for r in rows]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda r: (r[0], r[1], r[2], fn(str(r[0]), r[1], r[2])), rows))


def _read_canonical_box_map_stage(img_p: Path) -> dict[str, str]:
    """Parse canonical OBB box signatures for an image's paired label file."""
    lbl_p = _image_label_path(img_p)
    if not lbl_p.is_file():
        return {}
    out_boxes: dict[str, str] = {}
    try:
        for raw_ln in lbl_p.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            parsed = _canonical_obb_box_signature(raw_ln)
            if parsed is not None and parsed[0] not in out_boxes:
                out_boxes[parsed[0]] = parsed[1]
    except OSError:
        logging.getLogger(__name__).debug("Could not read label file during content dedup: %s", lbl_p)
    return out_boxes


def _dedup_or_merge_split_by_content_stage(
    split_list: list[Path],
    stat_rows: list[tuple[Path, int, int]],
    split_name: str,
    *,
    neg_staged_set: set[Path],
    merged_dir: Path,
    canonical_names: list[str],
    image_groups: dict[str, str],
    group_masks: dict[str, list[int]],
    group_absent_masks: dict[str, list[int]],
    group_labels: dict[str, list[str]],
    group_module_types: dict[str, str],
    skipped_duplicate_images: list[dict[str, str]],
    consolidated_per_image_counts: dict[Path, tuple[tuple[int, int], ...]],
) -> tuple[list[Path], int, int, int, int]:
    """Deduplicate byte-identical split images (keep latest) or merge distinct reviewed OBB labels on shared tiles."""
    by_size: dict[int, list[tuple[Path, int, int]]] = {}
    for row in stat_rows:
        by_size.setdefault(row[2], []).append(row)
    multi_size_rows = [row for grp in by_size.values() if len(grp) > 1 for row in grp]
    if not multi_size_rows:
        return split_list, 0, 0, 0, 0
    fp_rows = _run_parallel_stat_hash_stage(_cached_quick_fingerprint, multi_size_rows)
    by_fp: dict[str, list[tuple[Path, int, int]]] = {}
    for p_item, m_ns, sz_b, fp in fp_rows:
        by_fp.setdefault(fp, []).append((p_item, m_ns, sz_b))
    multi_fp_rows = [row for grp in by_fp.values() if len(grp) > 1 for row in grp]
    if not multi_fp_rows:
        return split_list, 0, 0, 0, 0
    hashed_rows = _run_parallel_stat_hash_stage(_cached_file_sha256, multi_fp_rows)
    by_digest: dict[str, list[Path]] = {}
    mtime_by_path: dict[Path, int] = {}
    for p_item, m_ns, _s, dig in hashed_rows:
        eff_mtime = int(m_ns)
        try:
            lbl_c = _image_label_path(p_item)
            if lbl_c.is_file():
                eff_mtime = max(eff_mtime, int(lbl_c.stat().st_mtime_ns))
        except OSError:
            logging.getLogger(__name__).debug("Label mtime stat skipped for %s", p_item)
        mtime_by_path[p_item] = eff_mtime
        lst = by_digest.setdefault(dig, [])
        if p_item not in lst:
            lst.append(p_item)

    multiplicity_by_path: dict[Path, int] = {}
    for p_orig in split_list:
        multiplicity_by_path[p_orig] = multiplicity_by_path.get(p_orig, 0) + 1

    replacement_for_primary: dict[Path, tuple[Path, int]] = {}
    drop_paths: set[Path] = set()
    true_duplicates_dropped = 0
    neg_dups_skipped = 0
    multibox_tiles_added = 0
    feedback_boxes_merged_added = 0

    for dig, group_paths in by_digest.items():
        if len(group_paths) <= 1:
            continue
        pos_paths = [gp for gp in group_paths if gp not in neg_staged_set]
        neg_paths_in_grp = [gp for gp in group_paths if gp in neg_staged_set]
        if pos_paths and neg_paths_in_grp:
            # Positive annotations always win over contradictory empty negative copies of the exact same image bytes
            for np_drop in neg_paths_in_grp:
                drop_paths.add(np_drop)
                neg_dups_skipped += 1
            if len(pos_paths) == 1:
                continue
            group_paths = pos_paths

        # HR-98-DEDUP-KEEP-LATEST: Prefer non-grayscale mirror, then keep the LATEST copy (highest mtime_ns)
        # when exact identical duplicates exist across folders.
        ordered_grp = sorted(
            group_paths,
            key=lambda gp: (
                1 if gp.stem.casefold().endswith("_gray") else 0,
                -mtime_by_path.get(gp, 0),
                str(gp).casefold(),
            ),
        )
        primary_path = ordered_grp[0]
        box_maps = {gp: _read_canonical_box_map_stage(gp) for gp in ordered_grp}
        primary_sigs = set(box_maps[primary_path].keys())
        merged_boxes: dict[str, str] = {}
        for gp in ordered_grp:
            for b_sig, b_line in box_maps[gp].items():
                if b_sig not in merged_boxes:
                    merged_boxes[b_sig] = b_line

        primary_gid = image_groups.get(_path_key(primary_path))
        primary_act = tuple(sorted(int(x) for x in group_masks.get(primary_gid, ()))) if primary_gid else ()
        primary_abs = tuple(sorted(int(x) for x in group_absent_masks.get(primary_gid, ()))) if primary_gid else ()
        all_identical_labels = all(set(box_maps[gp].keys()) == primary_sigs for gp in ordered_grp[1:])
        all_identical_masks = all(
            (
                tuple(sorted(int(x) for x in group_masks.get(image_groups.get(_path_key(gp), ""), ()))) == primary_act
                and tuple(sorted(int(x) for x in group_absent_masks.get(image_groups.get(_path_key(gp), ""), ()))) == primary_abs
            )
            for gp in ordered_grp[1:]
        )
        max_mult = max(multiplicity_by_path.get(gp, 1) for gp in ordered_grp)

        if all_identical_labels and all_identical_masks:
            for gp in ordered_grp[1:]:
                drop_paths.add(gp)
                true_duplicates_dropped += 1
                if len(skipped_duplicate_images) < 50:
                    skipped_duplicate_images.append({
                        "skipped_path": str(gp),
                        "kept_path": str(primary_path),
                        "reason": f"duplicate_content_in_{split_name}_split",
                    })
            if max_mult > multiplicity_by_path.get(primary_path, 1):
                replacement_for_primary[primary_path] = (primary_path, max_mult)
            continue

        # HR-79-DEDUP-FEEDBACK-MERGE: Stage consolidated image + unioned OBB label file + unioned supervision mask.
        cons_root = merged_dir / "consolidated_feedback" / split_name
        cons_img_dir = cons_root / "images"
        cons_lbl_dir = cons_root / "labels"
        cons_img_dir.mkdir(parents=True, exist_ok=True)
        cons_lbl_dir.mkdir(parents=True, exist_ok=True)
        safe_st = re.sub(r"[^A-Za-z0-9._-]+", "_", primary_path.stem)[:64] or "tile"
        cons_stem = f"{dig[:16]}_{safe_st}"
        cons_img_path = cons_img_dir / f"{cons_stem}{primary_path.suffix.lower()}"
        cons_lbl_path = cons_lbl_dir / f"{cons_stem}.txt"
        if not cons_img_path.exists():
            try:
                os.link(primary_path, cons_img_path)
            except OSError:
                shutil.copy2(primary_path, cons_img_path)
        merged_lines_list = list(merged_boxes.values())
        cons_lbl_path.write_text(("\n".join(merged_lines_list) + "\n") if merged_lines_list else "", encoding="utf-8")

        cls_hist: dict[int, int] = {}
        for ln_m in merged_lines_list:
            c_i = int(ln_m.split()[0])
            cls_hist[c_i] = cls_hist.get(c_i, 0) + 1
        consolidated_per_image_counts[cons_img_path] = tuple(sorted(cls_hist.items()))

        union_active: set[int] = set(cls_hist.keys())
        contrib_absent_sets: list[set[int]] = []
        resolved_mod_type = "other"
        for gp in ordered_grp:
            gid_g = image_groups.get(_path_key(gp))
            if gid_g:
                union_active.update(int(x) for x in group_masks.get(gid_g, ()))
                contrib_absent_sets.append({int(x) for x in group_absent_masks.get(gid_g, ())})
                mt_g = str(group_module_types.get(gid_g) or "other")
                if mt_g in {"crystalline_silicon", "thin_film"} and resolved_mod_type == "other":
                    resolved_mod_type = mt_g
        inter_absent = sorted((set.intersection(*contrib_absent_sets) if contrib_absent_sets else set()) - set(cls_hist.keys()))
        active_sorted = sorted(union_active | set(inter_absent))
        merged_gid = folder_supervision_group_id(resolved_mod_type, active_sorted, inter_absent)
        group_masks[merged_gid] = active_sorted
        group_absent_masks[merged_gid] = inter_absent
        group_labels[merged_gid] = [canonical_names[idx_c] for idx_c in active_sorted if 0 <= idx_c < len(canonical_names)]
        group_module_types[merged_gid] = resolved_mod_type
        image_groups[_path_key(cons_img_path)] = merged_gid

        for gp in ordered_grp[1:]:
            drop_paths.add(gp)
        replacement_for_primary[primary_path] = (cons_img_path, max_mult)
        multibox_tiles_added += 1
        feedback_boxes_merged_added += len(merged_lines_list)

    if not drop_paths and not replacement_for_primary:
        return split_list, 0, neg_dups_skipped, multibox_tiles_added, feedback_boxes_merged_added
    rebuilt: list[Path] = []
    emitted_primaries: set[Path] = set()
    for p_orig in split_list:
        if p_orig in drop_paths:
            continue
        if p_orig in replacement_for_primary:
            if p_orig not in emitted_primaries:
                emitted_primaries.add(p_orig)
                rep_path, rep_mult = replacement_for_primary[p_orig]
                rebuilt.extend([rep_path] * rep_mult)
            continue
        rebuilt.append(p_orig)
    return rebuilt, true_duplicates_dropped, neg_dups_skipped, multibox_tiles_added, feedback_boxes_merged_added


def _accumulate_split_counts_stage(
    split_imgs: list[Path],
    *,
    cached_counts_by_img: dict[Path, tuple[tuple[int, int], ...]],
    canonical_names: list[str],
) -> tuple[dict[str, int], dict[str, int]]:
    """Aggregate per-class instance counts by class name and numeric index for a prepared split."""
    acc_by_name: dict[str, int] = {}
    acc_by_id: dict[str, int] = {}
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
                logging.getLogger(__name__).debug("Skipped unreadable label file during split count accumulation", exc_info=True)
                continue
        for _cidx, _cnt in pairs:
            if 0 <= _cidx < len(canonical_names):
                _cname = canonical_names[_cidx]
                _cid_key = str(int(_cidx))
                acc_by_name[_cname] = acc_by_name.get(_cname, 0) + int(_cnt)
                acc_by_id[_cid_key] = acc_by_id.get(_cid_key, 0) + int(_cnt)
    return acc_by_name, acc_by_id


def prepare_virtual_dataset(
    parent_dir: str | Path | None,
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
    feedback_only_training: bool = False,
    progress_callback: Callable[[str, str], None] | None = None,
) -> dict[str, Any]:
    """Create path lists and a YOLO YAML while preserving positive source datasets.

    ``image`` preserves the existing per-folder image split. ``source_folder`` assigns each
    entire dataset folder to train or validation and protects classes that have only one source.
    ``testing_dataset`` uses all datasets in ``parent_dir`` for training and all datasets in
    ``validation_dataset_dir`` for validation.
    Positive sources remain in place; curated negatives are staged into the temporary cache.
    """
    import time as _time_mod
    scan_t0 = _time_mod.monotonic()

    def _emit_progress(phase: str, msg: str) -> None:
        if progress_callback is None:
            return
        try:
            progress_callback(phase, msg)
        except Exception:
            logging.getLogger(__name__).debug("Scan progress callback failed", exc_info=True)

    if not 0.05 <= float(validation_fraction) <= 0.5:
        raise TrainingDataError("Validation fraction must be between 0.05 and 0.50")
    if split_strategy not in {"image", "source_folder", "testing_dataset"}:
        raise TrainingDataError("Split strategy must be 'image', 'source_folder', or 'testing_dataset'")
    if feedback_only_training:
        parent = (
            Path(parent_dir).expanduser().resolve()
            if (parent_dir is not None and str(parent_dir).strip())
            else (Path(output_root).expanduser().resolve() / "_harvested_feedback_only")
        )
        _emit_progress("discover", "Preparing harvested-feedback-only training dataset (no parent dataset folder scan)…")
        yaml_files = []
        discovered_mirror_yamls = []
    else:
        if parent_dir is None or not str(parent_dir).strip():
            raise TrainingDataError("Provide a dataset parent folder or enable feedback_only_training.")
        parent = Path(parent_dir).expanduser().resolve()
        _emit_progress("discover", f"Discovering dataset folders under {parent}…")
        if include_grayscale_mirrors:
            yaml_files, discovered_mirror_yamls = _discover_dataset_and_mirror_yamls(parent)
        else:
            yaml_files = discover_dataset_yamls(parent)
            discovered_mirror_yamls = []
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
        if feedback_only_training:
            raise TrainingDataError(
                "Train with ONLY Harvested Feedback is enabled, but no harvested feedback datasets "
                "(1.0× Confirmed TP or 2.0× Missed Issues) have been saved yet. "
                "Harvest feedback from Detect & Review or Batch GeoJSON comparison first."
            )
        raise TrainingDataError(f"No data.yaml files were found inside: {parent}")

    validation_yaml_files: list[Path] = []
    if split_strategy == "testing_dataset":
        val_dir_text = str(validation_dataset_dir or "").strip()
        if not val_dir_text:
            raise TrainingDataError("Select a testing dataset folder to use for validation.")
        val_parent = Path(val_dir_text).expanduser().resolve()
        _emit_progress("discover", f"Discovering validation dataset folders under {val_parent}…")
        validation_yaml_files = discover_dataset_yamls(val_parent)
        if not validation_yaml_files:
            raise TrainingDataError(f"No data.yaml files were found inside testing dataset folder: {val_parent}")
        val_yaml_set = set(validation_yaml_files)
        yaml_files = [path for path in yaml_files if path not in val_yaml_set]
        if not yaml_files:
            raise TrainingDataError(
                "No training data.yaml files remain after excluding the testing dataset folder."
            )
        all_yaml_files = list(yaml_files) + [path for path in validation_yaml_files if path not in set(yaml_files)]
    else:
        all_yaml_files = list(yaml_files)

    grayscale_mirror_yaml_set: set[Path] = set()
    grayscale_val_mirror_yaml_set: set[Path] = set()
    if include_grayscale_mirrors:
        val_dir_names_cf = {vp.parent.name.casefold() for vp in validation_yaml_files}
        val_dir_paths_cf = {str(vp.parent.resolve()).casefold() for vp in validation_yaml_files}
        existing_yaml_set = set(all_yaml_files)
        # HR-89-GRAYSCALE-VALIDATION-AND-FALLBACK-PARITY:
        # Under testing_dataset, also discover grayscale mirrors for the validation dataset folder
        # so validation evaluates on BOTH paletted and grayscale imagery with zero train/val leakage.
        val_discovered_mirror_yamls: list[Path] = []
        if split_strategy == "testing_dataset" and validation_dataset_dir:
            val_discovered_mirror_yamls = _discover_grayscale_mirror_yamls(
                Path(str(validation_dataset_dir).strip()).expanduser().resolve()
            )
        val_discovered_set = set(val_discovered_mirror_yamls)
        for gm_yaml in [*discovered_mirror_yamls, *val_discovered_mirror_yamls]:
            if gm_yaml in existing_yaml_set:
                continue
            existing_yaml_set.add(gm_yaml)
            gm_src = _grayscale_mirror_source_dir(gm_yaml)
            gm_stem = gm_yaml.parent.name
            gm_base_name = gm_stem[:-5] if gm_stem.casefold().endswith("_gray") else gm_stem
            is_val_mirror = bool(
                split_strategy == "testing_dataset"
                and (
                    gm_yaml in val_discovered_set
                    or (gm_src is not None and str(gm_src).casefold() in val_dir_paths_cf)
                    or gm_stem.casefold() in val_dir_names_cf
                    or gm_base_name.casefold() in val_dir_names_cf
                )
            )
            grayscale_mirror_yaml_set.add(gm_yaml)
            if is_val_mirror:
                grayscale_val_mirror_yaml_set.add(gm_yaml)
            all_yaml_files.append(gm_yaml)

    from concurrent.futures import ThreadPoolExecutor

    _dedup_yamls: list[Path] = []
    _seen_yaml_keys: set[str] = set()
    for _yp in all_yaml_files:
        _yk = _path_key(_yp)
        if _yk not in _seen_yaml_keys:
            _seen_yaml_keys.add(_yk)
            _dedup_yamls.append(_yp)
    all_yaml_files = _dedup_yamls
    _emit_progress(
        "discover",
        f"Discovered {len(yaml_files)} training, {len(validation_yaml_files)} validation, and {len(grayscale_mirror_yaml_set)} grayscale mirror dataset(s) ({_time_mod.monotonic() - scan_t0:.2f}s).",
    )

    extra_yaml_set = set(extra_yaml_files)
    candidate_yaml_files: list[Path] = []
    if technology_filter in {"crystalline_silicon", "thin_film"}:
        total_filter_n = len(all_yaml_files)
        _emit_progress("filter_tech", f"Filtering {total_filter_n:,} dataset(s) for technology '{technology_filter}'…")

        def _filter_tech_yaml(y_path: Path) -> Path | None:
            return _filter_tech_yaml_stage(
                y_path, extra_yaml_set=extra_yaml_set, technology_filter=technology_filter
            )

        filter_workers = min(total_filter_n, min(8, max(1, os.cpu_count() or 4)))
        last_ft_emit = _time_mod.monotonic()
        if filter_workers <= 1 or total_filter_n < 32:
            matched_list: list[Path] = []
            for f_i, y_p in enumerate(all_yaml_files, 1):
                res_p = _filter_tech_yaml(y_p)
                if res_p is not None:
                    matched_list.append(res_p)
                now_ft = _time_mod.monotonic()
                if progress_callback is not None and (f_i == total_filter_n or now_ft - last_ft_emit >= 0.45):
                    last_ft_emit = now_ft
                    _emit_progress(
                        "filter_tech",
                        f"Filtered {f_i:,}/{total_filter_n:,} dataset(s) · {len(matched_list):,} matched '{technology_filter}' ({now_ft - scan_t0:.2f}s)…",
                    )
            candidate_yaml_files = matched_list
        else:
            from concurrent.futures import as_completed as _ft_as_completed
            # Process in chunks of 128 per future so 8,505 datasets don't allocate 8,505 Future objects!
            chunk_sz = max(32, min(256, total_filter_n // (filter_workers * 4) or 32))
            chunks = [
                (c_idx, all_yaml_files[c_off:c_off + chunk_sz])
                for c_idx, c_off in enumerate(range(0, total_filter_n, chunk_sz))
            ]

            def _filter_chunk(chunk_paths: list[Path]) -> tuple[int, list[Path]]:
                hits = [p for p in (_filter_tech_yaml(y) for y in chunk_paths) if p is not None]
                return len(chunk_paths), hits

            chunk_results: list[list[Path] | None] = [None] * len(chunks)
            checked_n = 0
            matched_n = 0
            with ThreadPoolExecutor(max_workers=filter_workers) as pool:
                fut_map = {pool.submit(_filter_chunk, c_paths): c_idx for c_idx, c_paths in chunks}
                for fut in _ft_as_completed(fut_map):
                    c_idx = fut_map[fut]
                    c_cnt, c_hits = fut.result()
                    chunk_results[c_idx] = c_hits
                    checked_n += c_cnt
                    matched_n += len(c_hits)
                    now_ft = _time_mod.monotonic()
                    if progress_callback is not None and (checked_n == total_filter_n or now_ft - last_ft_emit >= 0.45):
                        last_ft_emit = now_ft
                        _emit_progress(
                            "filter_tech",
                            f"Filtered {checked_n:,}/{total_filter_n:,} dataset(s) · {matched_n:,} matched '{technology_filter}' ({now_ft - scan_t0:.2f}s)…",
                        )
            candidate_yaml_files = [p for sub in chunk_results if sub for p in sub]
        if not candidate_yaml_files:
            raise TrainingDataError(
                f"No source dataset folders matched module technology filter {technology_filter!r}."
            )
    else:
        candidate_yaml_files = list(all_yaml_files)

    total_cands = len(candidate_yaml_files)
    _emit_progress("load_sources", f"Loading & validating labels/images across {total_cands} dataset folder(s)…")
    load_workers = min(total_cands, min(8, max(1, os.cpu_count() or 4)))
    if load_workers <= 1:
        sources = []
        for idx_s, path in enumerate(candidate_yaml_files, 1):
            sources.append(_load_source(path))
            if progress_callback is not None and (idx_s == total_cands or idx_s % 10 == 0):
                _emit_progress("load_sources", f"Loaded {idx_s}/{total_cands} folder(s) ({_time_mod.monotonic() - scan_t0:.2f}s)…")
    else:
        from concurrent.futures import as_completed
        sources_by_idx: list[dict[str, Any] | None] = [None] * total_cands
        loaded_n = 0
        loaded_imgs = 0
        last_emit = _time_mod.monotonic()
        with ThreadPoolExecutor(max_workers=load_workers) as pool:
            fut_to_idx = {pool.submit(_load_source, path): idx_s for idx_s, path in enumerate(candidate_yaml_files)}
            for fut in as_completed(fut_to_idx):
                idx_s = fut_to_idx[fut]
                src_doc = fut.result()
                sources_by_idx[idx_s] = src_doc
                loaded_n += 1
                loaded_imgs += len(src_doc.get("images") or ())
                now_t = _time_mod.monotonic()
                if progress_callback is not None and (loaded_n == total_cands or now_t - last_emit >= 0.45):
                    last_emit = now_t
                    _emit_progress(
                        "load_sources",
                        f"Loaded {loaded_n}/{total_cands} folder(s) · {loaded_imgs:,} labelled image(s) ({now_t - scan_t0:.2f}s)…",
                    )
        sources = [s for s in sources_by_idx if s is not None]
    _emit_progress("split", f"Assigning {split_strategy} train/validation splits across {len(sources)} dataset(s)…")
    explicit_validation_source_indices = {
        idx for idx, src in enumerate(sources)
        if split_strategy == "testing_dataset" and src["yaml_path"] in set(validation_yaml_files)
    }
    for src in sources:
        if src["yaml_path"] in grayscale_mirror_yaml_set:
            src["is_grayscale_mirror_source"] = True
            src["is_grayscale_val_mirror"] = src["yaml_path"] in grayscale_val_mirror_yaml_set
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
    if feedback_only_training and split_strategy != "testing_dataset":
        for source in sources:
            if source["yaml_path"] in extra_set:
                source["_feedback_only_splittable"] = True
                source["training_only"] = False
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

    # Build stat cache once from os.scandir metadata for fast blank-tile filtering and 3-stage SHA-256 dedup.
    all_image_stats: dict[str, tuple[int, int]] = {}
    for src_item in sources:
        s_stats = src_item.get("image_stats")
        if isinstance(s_stats, dict):
            all_image_stats.update(s_stats)

    def _get_stat_row(img_p: Path) -> tuple[Path, int, int] | None:
        key = str(img_p).casefold()
        cached_st = all_image_stats.get(key)
        if cached_st is not None:
            return img_p, cached_st[0], cached_st[1]
        try:
            st = img_p.stat()
            row = (int(st.st_mtime_ns), int(st.st_size))
            all_image_stats[key] = row
            return img_p, row[0], row[1]
        except OSError:
            return None

    # Resolve duplicate source-image paths once and exclude 100% solid-black all-zero NoData tiles
    # BEFORE split assignment, grayscale-mirror pairing, or cross-site/cross-split leakage comparison (HR-89).
    blank_nodata_images_skipped = 0
    skipped_blank_nodata_images: list[str] = []
    blank_paths_set: set[Path] = set()
    source_blank_counts: list[int] = []
    source_raw_unique_counts: list[int] = []
    unique_source_images: list[list[Path]] = []
    raw_unique_per_source: list[list[Path]] = []
    flat_check_items: list[tuple[Path, int, int]] = []
    for source in sources:
        unique_images = [image for image in source["images"] if image not in globally_seen]
        globally_seen.update(unique_images)
        source_raw_unique_counts.append(len(unique_images))
        raw_unique_per_source.append(unique_images)
        for cand_img in unique_images:
            st_r = _get_stat_row(cand_img)
            if st_r is not None:
                flat_check_items.append(st_r)

    if len(flat_check_items) >= 256:
        _emit_progress("check_blanks", f"Screening {len(flat_check_items):,} image(s) for solid-black NoData tiles…")
        blk_workers = min(8, max(2, os.cpu_count() or 4))
        with ThreadPoolExecutor(max_workers=blk_workers) as blk_pool:
            blk_flags = list(blk_pool.map(
                lambda row: _cached_is_all_zero_blank_image(str(row[0]), row[1], row[2]),
                flat_check_items,
            ))
        for row, is_blk in zip(flat_check_items, blk_flags):
            if is_blk:
                blank_paths_set.add(row[0])
    else:
        for row in flat_check_items:
            if _cached_is_all_zero_blank_image(str(row[0]), row[1], row[2]):
                blank_paths_set.add(row[0])

    for unique_images in raw_unique_per_source:
        non_blank_images: list[Path] = []
        src_blanks = 0
        for cand_img in unique_images:
            if cand_img in blank_paths_set:
                blank_nodata_images_skipped += 1
                src_blanks += 1
                if len(skipped_blank_nodata_images) < 50:
                    skipped_blank_nodata_images.append(str(cand_img))
            else:
                non_blank_images.append(cand_img)
        source_blank_counts.append(src_blanks)
        unique_source_images.append(non_blank_images)
    if blank_paths_set:
        logging.getLogger(__name__).warning(
            "HR-79-BLANK-NODATA-SKIP: Excluded %d solid-black all-zero NoData tile(s) before split & SHA-256 leakage checks.",
            len(blank_paths_set),
        )

    # Choose held-out folders only after all class occurrences are known.
    source_split_details: dict[str, Any] = {}
    validation_source_indices: set[int] = set()
    feedback_only_pooled_val_paths: set[Path] = set()
    feedback_only_single_image_fallback = False
    if feedback_only_training and split_strategy != "testing_dataset":
        if split_strategy == "source_folder":
            try:
                validation_source_indices, source_split_details = _select_validation_source_folders(
                    sources, unique_source_images, validation_fraction, int(seed)
                )
            except TrainingDataError:
                validation_source_indices, source_split_details = set(), {
                    "selected_validation_folders": 0,
                    "requested_validation_folders": 0,
                    "warnings": ["Harvested feedback folders could not form a whole-folder holdout; falling back to pooled image-level split."],
                }
        if split_strategy == "image" or not validation_source_indices:
            pooled_fb_imgs = [
                img
                for idx_fb, src_fb in enumerate(sources)
                if src_fb.get("_feedback_only_splittable", False)
                for img in unique_source_images[idx_fb]
            ]
            if len(pooled_fb_imgs) >= 2:
                shuf_fb = list(pooled_fb_imgs)
                rng.shuffle(shuf_fb)
                fb_val_n = min(len(shuf_fb) - 1, max(1, int(round(len(shuf_fb) * validation_fraction))))
                feedback_only_pooled_val_paths = set(shuf_fb[:fb_val_n])
            elif len(pooled_fb_imgs) == 1:
                feedback_only_single_image_fallback = True
    elif split_strategy == "source_folder":
        validation_source_indices, source_split_details = _select_validation_source_folders(
            sources, unique_source_images, validation_fraction, int(seed)
        )

    # HR-89-SCAN-SKIP-DUPLICATES: Skip duplicate folders/images instead of halting Scan & Prepare.
    skipped_duplicate_folders: list[dict[str, Any]] = []
    skipped_duplicate_images: list[dict[str, str]] = []
    duplicate_path_images_skipped = 0

    held_out_assets: set[str] = set()
    _val_stems_cache_all: set[str] | None = None
    _val_stems_cache_by_dir: dict[str, set[str]] = {}
    for source_index, source in enumerate(sources):
        images = unique_source_images[source_index]
        src_blanks = source_blank_counts[source_index]
        dup_in_src = len(source["images"]) - source_raw_unique_counts[source_index]
        if dup_in_src > 0:
            duplicate_path_images_skipped += dup_in_src
        if not images:
            if src_blanks > 0 and source_raw_unique_counts[source_index] == src_blanks:
                logging.getLogger(__name__).warning(
                    "HR-79-BLANK-NODATA-SKIP: Skipping dataset folder '%s' (all %d image(s) were solid-black NoData tiles).",
                    source["dataset_dir"],
                    src_blanks,
                )
            else:
                logging.getLogger(__name__).warning(
                    "HR-89-SCAN-SKIP-DUPLICATES: Skipping duplicate dataset folder '%s' (0 unique images after deduplication).",
                    source["dataset_dir"],
                )
                skipped_duplicate_folders.append({
                    "dataset": str(source["dataset_dir"]),
                    "yaml": str(source["yaml_path"]),
                    "reason": "all_images_already_included_by_earlier_folder",
                    "duplicate_images": dup_in_src,
                })
            continue

        active_classes = list(source["folder_known_classes"])
        # Equal masks share an augmentation group; dissimilar masks never share Mosaic/MixUp sources.
        module_type = str(source.get("module_type") or "other")
        group_id = folder_supervision_group_id(module_type, active_classes, source["known_absent_classes"])
        group_masks[group_id] = active_classes
        group_absent_masks[group_id] = list(source.get("known_absent_classes") or [])
        group_labels[group_id] = [source["names"][index] for index in active_classes]
        group_module_types[group_id] = module_type
        for image in images:
            key = _path_key(image)
            if key not in image_groups:
                image_groups[key] = group_id
        if source.get("is_grayscale_mirror_source", False):
            # HR-89-GRAYSCALE-VALIDATION-AND-FALLBACK-PARITY:
            # Keep every grayscale mirror tile strictly on the SAME side (train or val) as its color
            # counterpart so validation evaluates on grayscale data too with ZERO train-vs-val leakage!
            m_src = source.get("mirror_source_dir")
            m_name = source["dataset_dir"].name
            m_base_cf = (m_name[:-5] if m_name.casefold().endswith("_gray") else m_name).casefold()
            if split_strategy == "source_folder":
                val_dirs_cf = {str(sources[vi]["dataset_dir"].resolve()).casefold() for vi in validation_source_indices}
                val_names_cf = {sources[vi]["dataset_dir"].name.casefold() for vi in validation_source_indices}
                if (m_src is not None and str(m_src).casefold() in val_dirs_cf) or (m_base_cf in val_names_cf):
                    training, validation = [], list(images)
                    split_label = "val (grayscale mirror)"
                else:
                    training, validation = list(images), []
                    split_label = "train (grayscale mirror)"
            elif split_strategy == "image":
                if _val_stems_cache_all is None:
                    _val_stems_cache_all = {vp.stem.casefold() for vp in val_images}
                    _val_stems_cache_by_dir = {}
                    for vp in val_images:
                        v_parent = str(vp.parent.parent if vp.parent.name.lower() == "images" else vp.parent).casefold()
                        _val_stems_cache_by_dir.setdefault(v_parent, set()).add(vp.stem.casefold())
                m_src_cf = str(m_src).casefold() if m_src is not None else None
                val_stems_by_dir = (
                    _val_stems_cache_by_dir.get(m_src_cf) or _val_stems_cache_all
                    if m_src_cf is not None
                    else _val_stems_cache_all
                )
                kept_gray: list[Path] = []
                val_gray: list[Path] = []
                for g_img in images:
                    gs = g_img.stem.casefold()
                    orig_s = gs[:-5] if gs.endswith("_gray") else gs
                    if gs in val_stems_by_dir or orig_s in val_stems_by_dir:
                        val_gray.append(g_img)
                    else:
                        kept_gray.append(g_img)
                training, validation = kept_gray, val_gray
                split_label = "image-level (grayscale mirror)" if val_gray else "train (grayscale mirror)"
            elif source.get("is_grayscale_val_mirror", False):
                training, validation = [], list(images)
                split_label = "val (grayscale mirror)"
            else:
                training, validation = list(images), []
                split_label = "train (grayscale mirror)"
        elif source.get("training_only", False):
            # Reviewer-created missed-issue crops are always supplemental training data.
            # They can never leak into validation metrics under either split strategy.
            training, validation = list(images), []
            split_label = "training-only"
        elif feedback_only_training and source.get("_feedback_only_splittable", False) and (feedback_only_pooled_val_paths or feedback_only_single_image_fallback):
            if feedback_only_single_image_fallback:
                training = list(images)
                validation = list(images)
                split_label = "feedback-only (single-tile self-val)"
            else:
                validation = [img for img in images if img in feedback_only_pooled_val_paths]
                training = [img for img in images if img not in feedback_only_pooled_val_paths]
                split_label = "feedback-only (pooled split)"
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
            "blank_nodata_images_skipped": src_blanks,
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
    from .dataset_stat_cache import get_shared_dataset_stat_cache
    _stat_cache_home = Path(os.environ.get("SOLARPV_APP_HOME") or Path(output_root).expanduser().resolve())
    _shared_stat_cache = get_shared_dataset_stat_cache(_stat_cache_home)

    def _hash_image_file(img_p: Path) -> str:
        try:
            return _shared_stat_cache.get_or_compute_sha256(img_p)
        except OSError:
            st = img_p.stat()
            return _cached_file_sha256(str(img_p), int(st.st_mtime_ns), int(st.st_size))

    def _negative_conflicts_technology(sample_dict: dict[str, str], active_filter: str) -> bool:
        return _negative_conflicts_technology_stage(sample_dict, active_filter)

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
        try:
            neg_mtime = int(source_image.stat().st_mtime_ns)
        except OSError:
            neg_mtime = 0
        if _cached_is_all_zero_blank_image(str(source_image), neg_mtime, st_size):
            if source_image not in blank_paths_set:
                blank_paths_set.add(source_image)
                blank_nodata_images_skipped += 1
                if len(skipped_blank_nodata_images) < 50:
                    skipped_blank_nodata_images.append(str(source_image))
            continue
        resolved_negative_candidates.append((sample, source_image, st_size))
        negative_candidate_sizes.add(st_size)

    if resolved_negative_candidates:
        _emit_progress("negatives", f"Checking {len(resolved_negative_candidates):,} registered negative sample(s)…")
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

    # Section 15.2 recall-recovery guard: cap pure-background/hard-negative tiles at <=10% on full training runs (>=50 positive tiles)
    # unless overridden via SOLARPV_MAX_NEG_TILE_FRACTION (0 disables cap). Small unit fixtures (<50 positives) remain unaffected.
    negative_cap_trimmed_count = 0
    if negative_records and len(train_images) >= 50:
        raw_cap_frac = os.environ.get("SOLARPV_MAX_NEG_TILE_FRACTION", "0.10").strip()
        try:
            cap_frac = float(raw_cap_frac) if raw_cap_frac else 0.10
        except ValueError:
            cap_frac = 0.10
        if cap_frac > 0.0:
            from .recall_recovery import cap_hard_negative_tile_count
            allowed_neg = cap_hard_negative_tile_count(len(train_images), len(negative_records), max_fraction=cap_frac)
            if 0 < allowed_neg < len(negative_records):
                negative_cap_trimmed_count = len(negative_records) - allowed_neg
                negative_records = negative_records[:allowed_neg]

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
    # Persist cached hashes only after the disk guard approves output creation.
    _shared_stat_cache.flush()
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

    _emit_progress("dedup", f"Checking cross-split & within-split duplicates ({len(train_images):,} train / {len(val_images):,} val)…")
    # HR-91-FAST-SCAN-V3: Run 3-stage content dedup cascade
    # (exact byte size -> 8 KiB head+tail fingerprint -> full SHA-256 only on true fingerprint matches).
    _run_parallel = _run_parallel_stat_hash_stage

    # Defensive sweep for any newly staged image so zero blank NoData tiles ever reach SHA-256 comparison.
    late_blank_paths: set[Path] = set()
    for _cand_p in list(dict.fromkeys([*val_images, *train_images])):
        if _cand_p in blank_paths_set:
            late_blank_paths.add(_cand_p)
            continue
        _st_r = _get_stat_row(_cand_p)
        if _st_r is not None and _cached_is_all_zero_blank_image(str(_st_r[0]), _st_r[1], _st_r[2]):
            blank_paths_set.add(_cand_p)
            late_blank_paths.add(_cand_p)
            blank_nodata_images_skipped += 1
            if len(skipped_blank_nodata_images) < 50:
                skipped_blank_nodata_images.append(str(_cand_p))
    if late_blank_paths:
        train_images = [p for p in train_images if p not in late_blank_paths]
        val_images = [p for p in val_images if p not in late_blank_paths]
        negative_train_images = [p for p in negative_train_images if p not in late_blank_paths]
        negative_val_images = [p for p in negative_val_images if p not in late_blank_paths]

    val_stat_rows: list[tuple[Path, int, int]] = []
    val_sizes: set[int] = set()
    for vp in dict.fromkeys(val_images):
        row = _get_stat_row(vp)
        if row is not None:
            val_stat_rows.append(row)
            val_sizes.add(row[2])

    train_stat_rows: list[tuple[Path, int, int]] = []
    train_collision_candidates: list[tuple[Path, int, int]] = []
    shared_sizes: set[int] = set()
    for tp in dict.fromkeys(train_images):
        row = _get_stat_row(tp)
        if row is not None:
            train_stat_rows.append(row)
            if row[2] in val_sizes:
                train_collision_candidates.append(row)
                shared_sizes.add(row[2])

    leaked_train_paths: set[Path] = set()
    if shared_sizes and not feedback_only_single_image_fallback:
        val_collision_candidates = [row for row in val_stat_rows if row[2] in shared_sizes]
        val_fps = _run_parallel(_cached_quick_fingerprint, val_collision_candidates)
        train_fps = _run_parallel(_cached_quick_fingerprint, train_collision_candidates)
        val_fp_set = {fp for _p, _m, _s, fp in val_fps}
        train_sha_cands = [(p, m, s) for p, m, s, fp in train_fps if fp in val_fp_set]
        if train_sha_cands:
            shared_fps = {fp for _p, _m, _s, fp in train_fps if fp in val_fp_set}
            val_sha_cands = [(p, m, s) for p, m, s, fp in val_fps if fp in shared_fps]
            val_hashed = _run_parallel(_cached_file_sha256, val_sha_cands)
            train_hashed = _run_parallel(_cached_file_sha256, train_sha_cands)
            val_shas = {digest: vp for vp, _m, _s, digest in val_hashed}
            for tp, _m, _s, ts in train_hashed:
                if ts in val_shas:
                    leaked_train_paths.add(tp)
                    if len(skipped_duplicate_images) < 50:
                        skipped_duplicate_images.append({
                            "skipped_path": str(tp),
                            "kept_path": str(val_shas[ts]),
                            "reason": "duplicate_content_in_validation_split",
                        })
        if leaked_train_paths:
            logging.getLogger(__name__).warning(
                "HR-89-SCAN-SKIP-DUPLICATES: Skipped %d duplicate training image(s) whose SHA-256 matched held-out validation images.",
                len(leaked_train_paths),
            )
            train_images = [p for p in train_images if p not in leaked_train_paths]
            negative_train_images = [p for p in negative_train_images if p not in leaked_train_paths]
            train_stat_rows = [row for row in train_stat_rows if row[0] not in leaked_train_paths]

    consolidated_multibox_tiles = 0
    consolidated_feedback_boxes_merged = 0
    consolidated_per_image_counts: dict[Path, tuple[tuple[int, int], ...]] = {}
    neg_staged_set = set(negative_train_images) | set(negative_val_images)

    def _dedup_or_merge_split_by_content(
        split_list: list[Path],
        stat_rows: list[tuple[Path, int, int]],
        split_name: str,
    ) -> tuple[list[Path], int]:
        nonlocal consolidated_multibox_tiles, consolidated_feedback_boxes_merged, duplicate_negative_images_skipped
        rebuilt, dropped, neg_sk, mb_t, fb_m = _dedup_or_merge_split_by_content_stage(
            split_list,
            stat_rows,
            split_name,
            neg_staged_set=neg_staged_set,
            merged_dir=merged_dir,
            canonical_names=canonical_names,
            image_groups=image_groups,
            group_masks=group_masks,
            group_absent_masks=group_absent_masks,
            group_labels=group_labels,
            group_module_types=group_module_types,
            skipped_duplicate_images=skipped_duplicate_images,
            consolidated_per_image_counts=consolidated_per_image_counts,
        )
        duplicate_negative_images_skipped += neg_sk
        consolidated_multibox_tiles += mb_t
        consolidated_feedback_boxes_merged += fb_m
        return rebuilt, dropped

    train_images, dup_train_within = _dedup_or_merge_split_by_content(train_images, train_stat_rows, "train")
    val_images, dup_val_within = _dedup_or_merge_split_by_content(val_images, val_stat_rows, "val")
    _final_train_set = set(train_images)
    _final_val_set = set(val_images)
    negative_train_images = [p for p in negative_train_images if p in _final_train_set]
    negative_val_images = [p for p in negative_val_images if p in _final_val_set]
    cross_split_leakage_skipped = len(leaked_train_paths)
    within_split_duplicate_images_skipped = dup_train_within + dup_val_within
    duplicate_content_images_skipped = cross_split_leakage_skipped + within_split_duplicate_images_skipped
    total_duplicate_images_skipped = duplicate_path_images_skipped + duplicate_content_images_skipped
    if duplicate_content_images_skipped > 0:
        logging.getLogger(__name__).info(
            "HR-89-SCAN-SKIP-DUPLICATES: Skipped %d duplicate content image(s) (cross-split=%d, train=%d, val=%d) and %d duplicate folder(s).",
            duplicate_content_images_skipped,
            len(leaked_train_paths) if shared_sizes else 0,
            dup_train_within,
            dup_val_within,
            len(skipped_duplicate_folders),
        )
    if not train_images:
        raise TrainingDataError(
            "No unique training images remain after skipping duplicate files. "
            "Add non-duplicate training datasets or check your validation folder."
        )
    hotspot_groups = {
        group for group, indices in group_absent_masks.items()
        if group != "hard_negative_2x" and any(canonical_names[i] == "hotspot" for i in indices)
    }
    eligible_hotspot_images = sum(
        source["train_images"] for source in source_summaries if source["supervision_group"] in hotspot_groups
    ) + sum(image_groups[_path_key(p)] in hotspot_groups for p in negative_train_images)

    # Deterministically interleave/shuffle train_images before writing train.txt so multi-class tiles,
    # single-class reviewed feedback tiles, and negative-sample tiles mix evenly even when Rect=True disables DataLoader shuffle (TRN-03).
    _emit_progress("write_manifest", f"Writing virtual dataset manifest ({len(train_images):,} train · {len(val_images):,} val images)…")
    rng.shuffle(train_images)
    train_file = merged_dir / "train.txt"
    val_file = merged_dir / "val.txt"
    train_file.write_text("\n".join(p.as_posix() for p in train_images) + "\n", encoding="utf-8")
    val_file.write_text("\n".join(p.as_posix() for p in val_images) + "\n", encoding="utf-8")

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
    data_yaml.write_text(_dump_minimal_dataset_yaml({
        "path": "/",
        "train": train_file.as_posix(),
        "val": val_file.as_posix(),
        "nc": len(canonical_names),
        "names": {index: name for index, name in enumerate(canonical_names)},
        "supervision_manifest": supervision_manifest_path.resolve().as_posix(),
    }), encoding="utf-8")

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
        "feedback_only_training": bool(feedback_only_training),
        "include_grayscale_mirrors": bool(include_grayscale_mirrors),
        "grayscale_mirror_train_images": sum(
            int(item.get("train_images", 0))
            for item in source_summaries
            if "(grayscale mirror)" in str(item.get("split") or "")
        ),
        "grayscale_mirror_val_images": sum(
            int(item.get("val_images", 0))
            for item in source_summaries
            if "(grayscale mirror)" in str(item.get("split") or "")
        ),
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
        "negative_cap_trimmed_count": negative_cap_trimmed_count,
        "duplicate_images_skipped": total_duplicate_images_skipped,
        "cross_split_leakage_skipped": cross_split_leakage_skipped,
        "within_split_duplicate_images_skipped": within_split_duplicate_images_skipped,
        "blank_nodata_images_skipped": blank_nodata_images_skipped,
        "skipped_blank_nodata_images": skipped_blank_nodata_images,
        "consolidated_multibox_tiles": consolidated_multibox_tiles,
        "consolidated_feedback_boxes_merged": consolidated_feedback_boxes_merged,
        "skipped_duplicate_folders": skipped_duplicate_folders,
        "skipped_duplicate_images": skipped_duplicate_images,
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
    cached_counts_by_img: dict[Path, tuple[tuple[int, int], ...]] = dict(consolidated_per_image_counts)
    for _src in sources:
        cached_counts_by_img.update(_src.get("per_image_class_counts") or {})

    def _accumulate_split_counts(split_imgs: list[Path]) -> tuple[dict[str, int], dict[str, int]]:
        return _accumulate_split_counts_stage(
            split_imgs, cached_counts_by_img=cached_counts_by_img, canonical_names=canonical_names
        )

    class_counts, train_class_counts_by_id = _accumulate_split_counts(train_images)
    val_class_counts, val_class_counts_by_id = _accumulate_split_counts(val_images)
    total_images_count = len(train_images) + len(val_images)
    manifest["total_images"] = total_images_count
    manifest["technology_filter"] = technology_filter
    manifest["class_counts"] = class_counts
    manifest["val_class_counts"] = val_class_counts
    manifest["train_class_counts_by_id"] = train_class_counts_by_id
    manifest["val_class_counts_by_id"] = val_class_counts_by_id
    manifest["negative_inventory_sha256"] = compute_negative_inventory_sha256(negative_samples)
    (merged_dir / "dataset_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _emit_progress("completed", f"Scan & Prepare complete: {len(train_images):,} train · {len(val_images):,} val image(s) ({_time_mod.monotonic() - scan_t0:.2f}s).")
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
        "train_class_counts_by_id": train_class_counts_by_id,
        "val_class_counts_by_id": val_class_counts_by_id,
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
        "negative_cap_trimmed_count": negative_cap_trimmed_count,
        "duplicate_images_skipped": total_duplicate_images_skipped,
        "cross_split_leakage_skipped": cross_split_leakage_skipped,
        "within_split_duplicate_images_skipped": within_split_duplicate_images_skipped,
        "blank_nodata_images_skipped": blank_nodata_images_skipped,
        "skipped_blank_nodata_images": skipped_blank_nodata_images,
        "consolidated_multibox_tiles": consolidated_multibox_tiles,
        "consolidated_feedback_boxes_merged": consolidated_feedback_boxes_merged,
        "skipped_duplicate_folders": skipped_duplicate_folders,
        "skipped_duplicate_images": skipped_duplicate_images,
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
        "feedback_only_training": bool(feedback_only_training),
        "include_grayscale_mirrors": bool(include_grayscale_mirrors),
        "grayscale_mirror_train_images": manifest["grayscale_mirror_train_images"],
        "grayscale_mirror_val_images": manifest["grayscale_mirror_val_images"],
        "source_folder_split": source_split_details if split_strategy == "source_folder" else None,
        "validation_warning": manifest["validation_warning"],
        "scan_elapsed_seconds": round(_time_mod.monotonic() - scan_t0, 2),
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
            from .dataset_stat_cache import parse_strict_yolo_class_id
            cls_idx = parse_strict_yolo_class_id(parts[0], max_id=40)
            if cls_idx is None:
                continue
            found.add(cls_idx)
    except OSError:
        return set()
    return found


def _read_split_image_paths(data_yaml: Path, key: str) -> list[Path]:
    cfg = _safe_yaml_load(data_yaml) or {}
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
    return sorted(c for c, cnt in count_split_class_instances(data_yaml, "train").items() if cnt > 0)


def count_split_class_instances(data_yaml: str | Path, split_key: str) -> dict[int, int]:
    """Count exact per-class OBB label instances across all images in the requested split ('train' or 'val')."""
    yaml_path = Path(data_yaml).expanduser().resolve()
    split_paths = _read_split_image_paths(yaml_path, split_key)
    counts: dict[int, int] = {}
    for img in split_paths:
        lbl = _image_label_path(img)
        if not lbl.is_file():
            continue
        try:
            for raw_ln in lbl.read_text(encoding="utf-8-sig", errors="replace").splitlines():
                parts = raw_ln.strip().split()
                if len(parts) < 5:
                    continue
                from .dataset_stat_cache import parse_strict_yolo_class_id
                c_i = parse_strict_yolo_class_id(parts[0], max_id=255)
                if c_i is None:
                    continue
                counts[c_i] = counts.get(c_i, 0) + 1
        except OSError:
            logging.getLogger(__name__).debug("Skipped unreadable label file during split count: %s", lbl)
    return counts


def plan_sequential_focus_stages(
    data_yaml: str | Path,
    focus_classes: Sequence[int] | None,
    dataset_class_names: Sequence[str],
    *,
    tech_sequence: Sequence[str | None] = (None,),
    require_val_instances: bool = True,
) -> dict[str, Any]:
    """HR-85 & HR-86: Plan sequential stages strictly for user-selected focus classes with >0 val instances.

    - Never auto-schedules unselected classes, never falls back to all dataset classes when
      focus_classes is empty/None, and preserves the user's exact selected focus class IDs.
    - Before staging, verifies validation instance counts for every selected focus class; skips any
      selected class with 0 validation instances and returns explicit warning metadata naming them.
    """
    from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, resolve_technology_class_consolidation

    if not focus_classes:
        raise TrainingDataError(
            "Sequential class fine-tuning requires selecting at least one Focus Class; "
            "unselected classes are never auto-scheduled."
        )

    num_classes = len(dataset_class_names)
    exact_selected: list[int] = []
    invalid_selected: list[int] = []
    for raw_c in focus_classes:
        try:
            c_idx = int(raw_c)
        except (TypeError, ValueError) as exc:
            raise TrainingDataError(f"Invalid focus class index: {raw_c!r}") from exc
        if not (0 <= c_idx < num_classes):
            invalid_selected.append(c_idx)
            continue
        if c_idx not in exact_selected:
            exact_selected.append(c_idx)

    if invalid_selected:
        raise TrainingDataError(
            f"Focus class index out of canonical 0..{num_classes - 1} range: {invalid_selected}"
        )
    if not exact_selected:
        raise TrainingDataError(
            "Sequential class fine-tuning requires at least one valid Focus Class; "
            "unselected classes are never auto-scheduled."
        )

    train_counts_by_id = count_split_class_instances(data_yaml, "train")
    val_counts_by_id = count_split_class_instances(data_yaml, "val")

    active_train_selected = [c for c in exact_selected if train_counts_by_id.get(c, 0) > 0]
    missing_train_classes = [c for c in exact_selected if train_counts_by_id.get(c, 0) <= 0]

    if not active_train_selected:
        missing_names = [
            f"{dataset_class_names[c]} (#{c})" for c in missing_train_classes if 0 <= c < num_classes
        ]
        raise TrainingDataError(
            "None of the selected focus class(es) have labelled training instances in the prepared dataset: "
            f"{', '.join(missing_names)}. Unselected classes will not be auto-scheduled."
        )

    skipped_zero_val_classes: list[int] = []
    skipped_zero_val_details: list[dict[str, Any]] = []
    if require_val_instances:
        eligible_selected: list[int] = []
        for c in active_train_selected:
            v_cnt = int(val_counts_by_id.get(c, 0))
            if v_cnt <= 0:
                skipped_zero_val_classes.append(c)
                skipped_zero_val_details.append({
                    "class_id": int(c),
                    "class_name": str(dataset_class_names[c]),
                    "train_instances": int(train_counts_by_id.get(c, 0)),
                    "val_instances": 0,
                })
            else:
                eligible_selected.append(c)
    else:
        eligible_selected = list(active_train_selected)

    zero_val_warning: str | None = None
    if skipped_zero_val_details:
        skipped_desc = ", ".join(
            f"{d['class_name']} (#{d['class_id']}: {d['train_instances']} train, 0 val)"
            for d in skipped_zero_val_details
        )
        zero_val_warning = (
            f"Skipped {len(skipped_zero_val_details)} focus class(es) with 0 validation instances: {skipped_desc}."
        )

    if not eligible_selected:
        raise TrainingDataError(
            f"Cannot stage sequential training — {zero_val_warning or 'all selected focus classes have 0 validation instances.'} "
            "Add validation labels for these class(es) or choose focus classes with validation instances. "
            "Unselected classes will not be auto-scheduled."
        )

    exact_selected_set = set(exact_selected)
    planned_stages: list[dict[str, Any]] = []
    scheduled_classes: list[int] = []
    steps = list(tech_sequence) if tech_sequence else [None]
    for tech_step in steps:
        t_excl_step = (
            (MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(tech_step, frozenset())
             | resolve_technology_class_consolidation(tech_step)[1])
            if tech_step in {"crystalline_silicon", "thin_film"}
            else frozenset()
        )
        for cls_idx in eligible_selected:
            if tech_step in {"crystalline_silicon", "thin_film"} and dataset_class_names[cls_idx] in t_excl_step:
                continue
            if cls_idx not in exact_selected_set:
                continue
            planned_stages.append({"tech": tech_step, "cls_idx": int(cls_idx)})
            if int(cls_idx) not in scheduled_classes:
                scheduled_classes.append(int(cls_idx))

    if not planned_stages:
        raise TrainingDataError(
            "Selected focus class(es) produced no eligible stages for the requested technology sequence. "
            "Unselected classes will not be auto-scheduled."
        )

    return {
        "planned_stages": planned_stages,
        "selected_focus_classes": exact_selected,
        "scheduled_focus_classes": scheduled_classes,
        "missing_train_classes": missing_train_classes,
        "skipped_zero_val_classes": skipped_zero_val_classes,
        "skipped_zero_val_details": skipped_zero_val_details,
        "zero_val_warning": zero_val_warning,
        "train_class_counts_by_id": {str(k): int(v) for k, v in sorted(train_counts_by_id.items())},
        "val_class_counts_by_id": {str(k): int(v) for k, v in sorted(val_counts_by_id.items())},
    }


def _isolate_focus_tile_copy(
    img_path: Path,
    target_class_index: int,
    stage_dir: Path,
    split_name: str,
    tile_ordinal: int,
) -> tuple[Path, bool]:
    """Return (effective_image_path, was_label_isolated) with non-target boxes stripped for focus tiles."""
    present_cls = _classes_in_label_file(img_path)
    if present_cls == {int(target_class_index)}:
        return img_path, False
    lbl_src = _image_label_path(img_path)
    kept_lines: list[str] = []
    if lbl_src.is_file():
        for raw_ln in lbl_src.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            parts = raw_ln.strip().split()
            if len(parts) < 5:
                continue
            from .dataset_stat_cache import parse_strict_yolo_class_id
            c_i = parse_strict_yolo_class_id(parts[0], max_id=255)
            if c_i is None:
                continue
            if c_i == int(target_class_index):
                kept_lines.append(raw_ln.strip())
    iso_root = stage_dir / "focus_isolated" / split_name
    iso_img_dir = iso_root / "images"
    iso_lbl_dir = iso_root / "labels"
    iso_img_dir.mkdir(parents=True, exist_ok=True)
    iso_lbl_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", img_path.stem)[:48] or "tile"
    out_stem = f"f{tile_ordinal:06d}_{safe_stem}"
    out_img = iso_img_dir / f"{out_stem}{img_path.suffix.lower()}"
    out_lbl = iso_lbl_dir / f"{out_stem}.txt"
    if not out_img.exists():
        try:
            os.link(img_path, out_img)
        except OSError:
            shutil.copy2(img_path, out_img)
    out_lbl.write_text(("\n".join(kept_lines) + "\n") if kept_lines else "", encoding="utf-8")
    return out_img.resolve(), True


def _write_isolated_stage_supervision_manifest(
    base_manifest: Path,
    stage_manifest: Path,
    *,
    target_class_index: int,
    focus_pairs: Sequence[tuple[Path, Path]],
    replay_images: Sequence[Path],
    extra_val_images: Sequence[Path] = (),
) -> dict[str, Any]:
    """HR-87-STAGE-FOCUS-ISOLATION-AND-LOSS-MASK: Emit a stage supervision manifest that isolates focus tiles.

    - Every focus tile (train or val) is assigned to a dedicated stage_focus_cls_<id>_<mod> group whose
      group_masks entry is STRICTLY [target_class_index] and group_absent_masks is [].
    - Replay tiles retain their original folder supervision groups (distinct from focus groups so
      Mosaic/MixUp/CutMix never mix focus and replay tiles) for recall retention.
    - Unreferenced groups and stale whole-dataset source_folders are pruned so unselected/absent classes
      cannot leak into stage training or wake up dormant classifier rows.
    """
    base_doc = json.loads(base_manifest.read_text(encoding="utf-8-sig"))
    classes = list(base_doc.get("classes") or [])
    class_count = int(base_doc.get("class_count") or len(classes))
    base_img_groups = base_doc.get("image_groups") or {}
    base_group_masks = base_doc.get("group_masks") or {}
    base_group_absent = base_doc.get("group_absent_masks") or {}
    base_group_names = base_doc.get("group_class_names") or {}
    base_group_types = base_doc.get("group_module_types") or {}
    base_group_neg_w = base_doc.get("group_negative_weights") or {}

    new_img_groups: dict[str, str] = {}
    new_group_masks: dict[str, list[int]] = {}
    new_group_absent: dict[str, list[int]] = {}
    new_group_names: dict[str, list[str]] = {}
    new_group_types: dict[str, str] = {}
    new_group_neg_w: dict[str, float] = {}
    focus_group_ids: list[str] = []

    def _lookup_orig_gid(p: Path) -> str | None:
        for cand_k in (_path_key(p), str(p).replace("\\", "/").casefold()):
            gid = base_img_groups.get(cand_k)
            if gid:
                return str(gid)
        return None

    t_idx = int(target_class_index)
    t_name = str(classes[t_idx]) if 0 <= t_idx < len(classes) else f"class_{t_idx}"

    for orig_p, staged_p in focus_pairs:
        orig_gid = _lookup_orig_gid(orig_p)
        mod_type = str(base_group_types.get(orig_gid, "other") if orig_gid else "other")
        if mod_type not in {"crystalline_silicon", "thin_film", "other", "all"}:
            mod_type = "other"
        neg_w = float(base_group_neg_w.get(orig_gid, 1.0) if orig_gid else 1.0)
        w_tag = f"w{int(round(neg_w * 100))}"
        fg_id = f"stage_focus_cls_{t_idx:02d}_{mod_type}_{w_tag}"
        if fg_id not in new_group_masks:
            new_group_masks[fg_id] = [t_idx]
            new_group_absent[fg_id] = []
            new_group_names[fg_id] = [t_name]
            new_group_types[fg_id] = mod_type
            if abs(neg_w - 1.0) > 1e-6:
                new_group_neg_w[fg_id] = neg_w
            focus_group_ids.append(fg_id)
        new_img_groups[_path_key(staged_p)] = fg_id

    for rp in [*replay_images, *extra_val_images]:
        rk = _path_key(rp)
        if rk in new_img_groups:
            continue
        orig_gid = _lookup_orig_gid(rp)
        if orig_gid and orig_gid in base_group_masks:
            # Prefix replay group ID so it can never collide with a focus group ID
            rg_id = orig_gid if not orig_gid.startswith("stage_focus_cls_") else f"replay_{orig_gid}"
            if rg_id not in new_group_masks:
                new_group_masks[rg_id] = [int(x) for x in base_group_masks[orig_gid]]
                new_group_absent[rg_id] = [int(x) for x in (base_group_absent.get(orig_gid) or [])]
                if orig_gid in base_group_names:
                    new_group_names[rg_id] = list(base_group_names[orig_gid])
                else:
                    new_group_names[rg_id] = [classes[i] for i in new_group_masks[rg_id] if 0 <= i < len(classes)]
                if orig_gid in base_group_types:
                    new_group_types[rg_id] = str(base_group_types[orig_gid])
                else:
                    new_group_types[rg_id] = "other"
                if orig_gid in base_group_neg_w:
                    new_group_neg_w[rg_id] = float(base_group_neg_w[orig_gid])
            new_img_groups[rk] = rg_id
        else:
            fallback_cls = sorted(_classes_in_label_file(rp)) or [t_idx]
            rg_id = f"replay_auto_{'_'.join(str(c) for c in fallback_cls)}"
            if rg_id not in new_group_masks:
                new_group_masks[rg_id] = fallback_cls
                new_group_absent[rg_id] = []
                new_group_names[rg_id] = [classes[i] for i in fallback_cls if 0 <= i < len(classes)]
                new_group_types[rg_id] = "other"
            new_img_groups[rk] = rg_id

    stage_doc: dict[str, Any] = {
        "schema_version": str(base_doc.get("schema_version") or "1.0.0"),
        "class_count": class_count,
        "classes": classes,
        "image_groups": new_img_groups,
        "group_masks": new_group_masks,
        "group_absent_masks": new_group_absent,
        "group_class_names": new_group_names,
        "group_module_types": new_group_types,
        "stage_focus_class": t_idx,
        "stage_focus_groups": sorted(focus_group_ids),
    }
    if new_group_neg_w:
        stage_doc["group_negative_weights"] = new_group_neg_w
    stage_manifest.write_text(json.dumps(stage_doc, indent=2), encoding="utf-8")
    return stage_doc


def stage_class_virtual_dataset(
    base_data_yaml: str | Path,
    target_class_index: int,
    output_dir: str | Path,
    *,
    replay_fraction: float = 0.15,
    seed: int = 42,
) -> dict[str, Any]:
    """Create a focus-isolated class stage dataset with configured replay, preserving canonical 0..40 indices."""
    base_yaml = Path(base_data_yaml).expanduser().resolve()
    cfg = _safe_yaml_load(base_yaml) or {}
    names = cfg.get("names") or {}
    train_paths = _read_split_image_paths(base_yaml, "train")
    val_paths = _read_split_image_paths(base_yaml, "val")

    focus_train_orig: list[Path] = []
    other_train: list[Path] = []
    for img in train_paths:
        if target_class_index in _classes_in_label_file(img):
            focus_train_orig.append(img)
        else:
            other_train.append(img)

    if not focus_train_orig:
        raise TrainingDataError(f"No training images contain class index {target_class_index}.")

    frac = max(0.0, min(0.5, float(replay_fraction)))
    replay_count = min(len(other_train), max(1, int(round(len(other_train) * frac)))) if (other_train and frac > 0.0) else 0
    rng = random.Random(int(seed) + int(target_class_index))
    replay_train = rng.sample(other_train, replay_count) if replay_count > 0 else []

    stage_dir = Path(output_dir).expanduser().resolve()
    stage_dir.mkdir(parents=True, exist_ok=True)

    # HR-87-STAGE-FOCUS-ISOLATION-AND-LOSS-MASK: Strip co-occurring non-target boxes on focus tiles
    # so unselected classes never train or drift on target focus tiles.
    focus_train_pairs: list[tuple[Path, Path]] = []
    isolated_focus_tile_count = 0
    for idx_f, orig_img in enumerate(focus_train_orig):
        eff_img, was_iso = _isolate_focus_tile_copy(orig_img, int(target_class_index), stage_dir, "train", idx_f)
        focus_train_pairs.append((orig_img, eff_img))
        if was_iso:
            isolated_focus_tile_count += 1
    focus_train = [eff for _, eff in focus_train_pairs]
    stage_train = focus_train + replay_train

    focus_val_orig = [img for img in val_paths if target_class_index in _classes_in_label_file(img)]
    focus_val_pairs: list[tuple[Path, Path]] = []
    extra_val_imgs: list[Path] = []
    if focus_val_orig:
        for idx_v, orig_v in enumerate(focus_val_orig):
            eff_v, _ = _isolate_focus_tile_copy(orig_v, int(target_class_index), stage_dir, "val", idx_v)
            focus_val_pairs.append((orig_v, eff_v))
        stage_val = [eff for _, eff in focus_val_pairs]
    else:
        stage_val = list(val_paths)
        extra_val_imgs = list(val_paths)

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
    stage_focus_groups: list[str] = []
    if base_manifest.is_file():
        stage_manifest = stage_dir / "supervision_manifest.json"
        m_written = _write_isolated_stage_supervision_manifest(
            base_manifest,
            stage_manifest,
            target_class_index=int(target_class_index),
            focus_pairs=[*focus_train_pairs, *focus_val_pairs],
            replay_images=replay_train,
            extra_val_images=extra_val_imgs,
        )
        stage_focus_groups = list(m_written.get("stage_focus_groups") or [])
        stage_cfg["supervision_manifest"] = str(stage_manifest)
    stage_yaml.write_text(_dump_minimal_dataset_yaml(stage_cfg), encoding="utf-8")

    class_label = names.get(target_class_index, f"class_{target_class_index}") if isinstance(names, dict) else f"class_{target_class_index}"
    return {
        "data_yaml": str(stage_yaml),
        "stage_dir": str(stage_dir),
        "target_class_index": int(target_class_index),
        "target_class_name": str(class_label),
        "focus_train_count": len(focus_train),
        "replay_train_count": len(replay_train),
        "isolated_focus_tiles": isolated_focus_tile_count,
        "stage_focus_groups": stage_focus_groups,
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
    norm_tech = normalize_module_type(str(target_technology or ""), allow_mixed=False)
    if norm_tech not in {"crystalline_silicon", "thin_film"}:
        raise TrainingDataError(f"Unsupported sequential technology stage: {target_technology!r}")

    base_yaml = Path(base_data_yaml).expanduser().resolve()
    cfg = _safe_yaml_load(base_yaml) or {}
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
                logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/training.py:3665", exc_info=True)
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

    stage_dir = Path(output_dir).expanduser().resolve()
    stage_dir.mkdir(parents=True, exist_ok=True)

    focus_train_pairs: list[tuple[Path, Path]] = []
    focus_val_pairs: list[tuple[Path, Path]] = []
    extra_val_imgs: list[Path] = []
    if class_index is not None:
        for idx_f, orig_img in enumerate(focus_train):
            eff_img, _ = _isolate_focus_tile_copy(orig_img, int(class_index), stage_dir, "train", idx_f)
            focus_train_pairs.append((orig_img, eff_img))
        eff_focus_train = [eff for _, eff in focus_train_pairs]
    else:
        eff_focus_train = list(focus_train)

    stage_train = eff_focus_train + replay_train
    rng.shuffle(stage_train)

    focus_val = [
        img for img in val_paths
        if (_img_tech(img) in {norm_tech, "all"})
        and (class_index is None or int(class_index) in _classes_in_label_file(img))
    ]
    if focus_val and class_index is not None:
        for idx_v, orig_v in enumerate(focus_val):
            eff_v, _ = _isolate_focus_tile_copy(orig_v, int(class_index), stage_dir, "val", idx_v)
            focus_val_pairs.append((orig_v, eff_v))
        stage_val = [eff for _, eff in focus_val_pairs]
    else:
        stage_val = focus_val if focus_val else list(val_paths)
        extra_val_imgs = list(stage_val)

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
        if class_index is not None:
            _write_isolated_stage_supervision_manifest(
                base_manifest,
                stage_manifest,
                target_class_index=int(class_index),
                focus_pairs=[*focus_train_pairs, *focus_val_pairs],
                replay_images=replay_train,
                extra_val_images=extra_val_imgs,
            )
        else:
            shutil.copy2(base_manifest, stage_manifest)
        stage_cfg["supervision_manifest"] = str(stage_manifest)
    stage_yaml.write_text(_dump_minimal_dataset_yaml(stage_cfg), encoding="utf-8")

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
        try:
            _img_st = img.stat()
            if _cached_is_all_zero_blank_image(str(img), int(_img_st.st_mtime_ns), int(_img_st.st_size)):
                continue
        except OSError:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/training.py:3846", exc_info=True)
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
            matched_existing = next((p for p in existing if p.name.startswith(f"{digest}_")), None)
            if matched_existing is not None:
                ex_lbl = cls_lbl_dir / f"{matched_existing.stem}.txt"
                ex_meta = cls_lbl_dir / f"{matched_existing.stem}.meta.json"
                try:
                    prev_txt = ex_lbl.read_text(encoding="utf-8", errors="replace") if ex_lbl.is_file() else ""
                    new_txt = lbl.read_text(encoding="utf-8", errors="replace")
                    merged_sigs: dict[str, str] = {}
                    for raw_l in (prev_txt + "\n" + new_txt).splitlines():
                        p_sig = _canonical_obb_box_signature(raw_l)
                        if p_sig is not None and p_sig[0] not in merged_sigs:
                            merged_sigs[p_sig[0]] = p_sig[1]
                    prev_count = sum(1 for rl in prev_txt.splitlines() if _canonical_obb_box_signature(rl) is not None)
                    if len(merged_sigs) > prev_count:
                        ex_lbl.write_text("\n".join(merged_sigs.values()) + "\n", encoding="utf-8")
                    if ex_meta.is_file():
                        m_doc = json.loads(ex_meta.read_text(encoding="utf-8"))
                        if isinstance(m_doc, dict):
                            cur_act = {int(x) for x in (m_doc.get("known_active_classes") or [])}
                            grp_id_m = sup_img_groups.get(_path_key(img))
                            new_act = {int(x) for x in (sup_group_masks.get(grp_id_m) or sorted(classes))}
                            unioned_act = sorted(cur_act | new_act | set(classes))
                            if unioned_act != sorted(cur_act):
                                m_doc["known_active_classes"] = unioned_act
                                ex_meta.write_text(json.dumps(m_doc), encoding="utf-8")
                except (OSError, ValueError):
                    logging.getLogger(__name__).debug("Skipped replay_bank multi-box merge for %s", matched_existing)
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


_RUN_METRICS_CACHE_LOCK = threading.Lock()
_RUN_METRICS_CACHE: dict[tuple[str, bool, tuple[str, ...] | None], tuple[tuple[Any, ...], dict[str, Any]]] = {}


def _run_metrics_fingerprint(folder: Path, stage_dirs: list[Path], *, summary_only: bool) -> tuple[Any, ...]:
    """Build a cheap (mtime_ns, size) signature for a run folder so unchanged live polls skip disk JSON/CSV parsing."""
    targets = [folder / "results.csv", folder / "run_metadata.json"]
    if not summary_only:
        targets.extend([folder / "live_metrics.json", folder / "classwise_metrics.json"])
    for sd in stage_dirs:
        targets.append(sd / "results.csv")
        if not summary_only:
            targets.extend([sd / "live_metrics.json", sd / "classwise_metrics.json"])
    sig: list[tuple[str, int, int]] = []
    for p in targets:
        try:
            st = os.stat(p)
            sig.append((p.name if p.parent == folder else f"{p.parent.name}/{p.name}", int(st.st_mtime_ns), int(st.st_size)))
        except OSError:
            logging.getLogger(__name__).debug("Filesystem stat/iterdir skipped during dataset scan", exc_info=True)
    return tuple(sig)


def read_run_metrics(
    run_dir: str | Path,
    *,
    summary_only: bool = False,
    classes: list[str] | None = None,
) -> dict[str, Any]:
    """Read Ultralytics results.csv and run metadata for the Metrics sub-tab (with mutation-safe mtime cache)."""
    folder = Path(run_dir)
    stage_dirs_sig = _ordered_sequential_stage_dirs(folder)
    cls_key = tuple(classes) if classes is not None else None
    cache_key = (str(folder.resolve(strict=False)).casefold(), bool(summary_only), cls_key)
    fp_now = _run_metrics_fingerprint(folder, stage_dirs_sig, summary_only=bool(summary_only))
    with _RUN_METRICS_CACHE_LOCK:
        hit = _RUN_METRICS_CACHE.get(cache_key)
        if hit is not None and hit[0] == fp_now:
            return copy.deepcopy(hit[1])
    result = _read_run_metrics_uncached(folder, summary_only=summary_only, classes=classes)
    with _RUN_METRICS_CACHE_LOCK:
        if len(_RUN_METRICS_CACHE) >= 64:
            _RUN_METRICS_CACHE.pop(next(iter(_RUN_METRICS_CACHE)))
        _RUN_METRICS_CACHE[cache_key] = (fp_now, copy.deepcopy(result))
    return result


def _read_run_metrics_uncached(
    run_dir: str | Path,
    *,
    summary_only: bool = False,
    classes: list[str] | None = None,
) -> dict[str, Any]:
    """Uncached implementation of read_run_metrics."""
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
    """Execute list training runs."""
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
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/training.py:4638", exc_info=True)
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
