"""Create distinct, YOLO-ready grayscale mirrors of SolarPV datasets.

The mirror lives under ``<datasets root>/gray scale/<technology>/<dataset>_gray``.
Original datasets are never modified. Image and label stems receive the same
suffix so mirrored images cannot collide with or be de-duplicated against the
source dataset. Already-grayscale images are copied byte-for-byte.
"""
from __future__ import annotations
import logging

import hashlib
import json
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from .core.filesystem import atomic_replace_with_retry
from typing import Any

from PIL import Image
from .filesystem import is_link_or_reparse_point

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
IMAGE_LIST_FILENAMES = {
    "train.txt", "val.txt", "valid.txt", "test.txt",
    "autosplit_train.txt", "autosplit_val.txt",
}
MARKER_FILENAME = ".grayscale_done.json"
DEFAULT_SUFFIX = "_gray"


class GrayscaleDatasetError(ValueError):
    """Raised when a grayscale dataset mirror cannot be created safely."""


def normalize_suffix(raw_suffix: str | None = DEFAULT_SUFFIX) -> str:
    """Execute normalize suffix."""
    suffix = str(raw_suffix or "").strip() or DEFAULT_SUFFIX
    if not suffix.startswith(("_", "-")):
        suffix = "_" + suffix
    if any(char in suffix for char in ("/", "\\", "\0")):
        raise GrayscaleDatasetError("Grayscale suffix must be a filename suffix, not a path")
    return suffix


def _suffixed_stem(stem: str, suffix: str) -> str:
    # Always suffix source stems. A legitimate source image/folder may already end
    # with the text "_gray"; it still needs a second suffix to remain unambiguous.
    return f"{stem}{suffix}"


def map_relative_path(relative: Path, suffix: str) -> Path:
    """Map image, matching label and georeferencing sidecar names consistently."""
    name = relative.name
    lower = name.casefold()
    if lower.endswith(".aux.xml"):
        base = name[:-len(".aux.xml")]
        base_path = Path(base)
        return relative.with_name(f"{_suffixed_stem(base_path.stem, suffix)}{base_path.suffix}.aux.xml")
    if relative.suffix.casefold() in IMAGE_EXTENSIONS:
        return relative.with_name(f"{_suffixed_stem(relative.stem, suffix)}{relative.suffix}")
    if relative.suffix.casefold() in {".pgw", ".jgw", ".tfw", ".wld", ".prj"}:
        return relative.with_name(f"{_suffixed_stem(relative.stem, suffix)}{relative.suffix}")
    if relative.suffix.casefold() == ".txt" and lower not in IMAGE_LIST_FILENAMES:
        return relative.with_name(f"{_suffixed_stem(relative.stem, suffix)}{relative.suffix}")
    return relative


def _is_grayscale_image(image: Image.Image) -> bool:
    """Return true for grayscale modes and RGB/paletted images whose used pixels are gray."""
    if image.mode in {"1", "L", "I", "I;16", "I;16L", "I;16B", "F", "LA"}:
        return True
    import numpy as np

    arr = np.asarray(image.convert("RGB"))
    if arr.ndim != 3 or arr.shape[2] < 3:
        return True
    return bool(np.array_equal(arr[:, :, 0], arr[:, :, 1]) and np.array_equal(arr[:, :, 1], arr[:, :, 2]))


def _fast_image_dimensions(path: Path) -> tuple[int, int] | None:
    """Read (width, height) from a 24-byte PNG IHDR header in O(1) without opening Pillow codecs."""
    import struct
    try:
        with path.open("rb") as fh:
            hdr = fh.read(24)
        if len(hdr) >= 24 and hdr[:8] == b"\x89PNG\r\n\x1a\n" and hdr[12:16] == b"IHDR":
            w, h = struct.unpack(">II", hdr[16:24])
            if w > 0 and h > 0:
                return int(w), int(h)
    except OSError:
        return None
    return None


def _save_grayscale(source: Path, destination: Path) -> str:
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.tmp")
    suffix = destination.suffix.casefold()
    try:
        # Fast C++ OpenCV decode/encode path for standard 8-bit PNG/JPEG tiles (3x-5x faster than Pillow).
        if suffix in {".png", ".jpg", ".jpeg"}:
            try:
                import cv2 as _cv2_g
                import numpy as _np_g
                raw_bytes = source.read_bytes()
                # Check PNG colour_type byte (offset 25) to delegate palette/alpha/16-bit PNGs to Pillow
                use_cv2 = True
                if suffix == ".png" and len(raw_bytes) >= 26 and raw_bytes[:8] == b"\x89PNG\r\n\x1a\n":
                    bit_depth = raw_bytes[24]
                    color_type = raw_bytes[25]
                    if bit_depth != 8 or color_type not in (0, 2):
                        use_cv2 = False
                if use_cv2:
                    arr = _cv2_g.imdecode(_np_g.frombuffer(raw_bytes, dtype=_np_g.uint8), _cv2_g.IMREAD_UNCHANGED)
                    if arr is not None:
                        if arr.ndim == 2 or (
                            arr.ndim == 3 and arr.shape[2] == 3
                            and _np_g.array_equal(arr[:, :, 0], arr[:, :, 1])
                            and _np_g.array_equal(arr[:, :, 1], arr[:, :, 2])
                        ):
                            with tmp.open("wb") as fh:
                                fh.write(raw_bytes)
                            atomic_replace_with_retry(tmp, destination)
                            return "copied_already_grayscale"
                        if arr.ndim == 3 and arr.shape[2] == 3 and arr.dtype == _np_g.uint8:
                            gray = _cv2_g.cvtColor(arr, _cv2_g.COLOR_BGR2GRAY)
                            params = (
                                [_cv2_g.IMWRITE_PNG_COMPRESSION, 1]
                                if suffix == ".png"
                                else [_cv2_g.IMWRITE_JPEG_QUALITY, 98]
                            )
                            ok_e, enc_buf = _cv2_g.imencode(suffix, gray, params)
                            if ok_e:
                                with tmp.open("wb") as fh:
                                    fh.write(memoryview(enc_buf))
                                atomic_replace_with_retry(tmp, destination)
                                return "converted_to_grayscale"
            except ImportError:
                logging.getLogger(__name__).debug("OpenCV unavailable; using Pillow grayscale path")
            except Exception:
                logging.getLogger(__name__).debug("OpenCV grayscale fast-path fell back to Pillow for %s", source, exc_info=True)

        with Image.open(source) as image:
            image.load()
            if _is_grayscale_image(image):
                shutil.copy2(source, tmp)
                atomic_replace_with_retry(tmp, destination)
                return "copied_already_grayscale"
            if image.mode in {"RGBA", "LA"} or (image.mode == "P" and "transparency" in image.info):
                rgba = image.convert("RGBA")
                black_bg = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
                grayscale = Image.alpha_composite(black_bg, rgba).convert("L")
            else:
                grayscale = image.convert("L")
            if suffix in {".jpg", ".jpeg"}:
                grayscale.save(tmp, format="JPEG", quality=98, subsampling=0)
            elif suffix == ".png":
                grayscale.save(tmp, format="PNG", compress_level=1)
            elif suffix == ".webp":
                grayscale.save(tmp, format="WEBP", quality=98, method=4)
            else:
                grayscale.save(tmp, format=image.format or None)
            atomic_replace_with_retry(tmp, destination)
            return "converted_to_grayscale"
    except Exception as exc:
        raise GrayscaleDatasetError(f"Could not convert image '{source}': {exc}") from exc
    finally:
        tmp.unlink(missing_ok=True)


def _source_signature(source_dir: Path, files: list[Path]) -> str:
    digest = hashlib.sha256()
    digest.update(str(source_dir.resolve()).encode("utf-8", "surrogatepass"))
    for path in files:
        stat = path.stat()
        relative = path.relative_to(source_dir).as_posix()
        digest.update(relative.encode("utf-8", "surrogatepass"))
        digest.update(f"\0{stat.st_size}\0{stat.st_mtime_ns}\n".encode("ascii"))
    return digest.hexdigest()


def _collect_files(source_dir: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(source_dir.rglob("*"), key=lambda item: item.as_posix().casefold()):
        if path.name == MARKER_FILENAME:
            continue
        if is_link_or_reparse_point(path):
            raise GrayscaleDatasetError(f"Dataset mirrors do not follow symbolic links: {path}")
        if path.is_file():
            files.append(path)
    return files


def _rewrite_yaml(
    source: Path,
    destination: Path,
    target_dir: Path,
    *,
    source_dir: Path | None = None,
    consolidate_module_type: str | None = None,
) -> None:
    try:
        content = source.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise GrayscaleDatasetError(f"Cannot read dataset YAML '{source}': {exc}") from exc
    path_line = re.compile(r"^(\s*path\s*:\s*)(.*)$", re.IGNORECASE | re.MULTILINE)
    target = json.dumps(target_dir.resolve().as_posix(), ensure_ascii=False)
    if path_line.search(content):
        content = path_line.sub(lambda match: f"{match.group(1)}{target}", content, count=1)
    else:
        content = f"path: {target}\n{content}"
    content = re.sub(r"^\s*(?:is_grayscale_mirror|mirror_source_dataset)\s*:.*\r?\n?", "", content, flags=re.IGNORECASE | re.MULTILINE)
    extra_consolidate_lines = ""
    if consolidate_module_type and str(consolidate_module_type).strip():
        try:
            from .config import load_class_map
            from .module_types import (
                MODULE_TYPE_EXCLUDED_CLASS_NAMES,
                consolidate_class_index_for_technology,
                normalize_module_type,
                resolve_technology_class_consolidation,
            )
            norm_cmt = normalize_module_type(str(consolidate_module_type), allow_mixed=False)
            if norm_cmt in {"crystalline_silicon", "thin_film"}:
                excl_c = sorted(MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(norm_cmt, frozenset()))
                _tc, rem_src_c = resolve_technology_class_consolidation(norm_cmt)
                rem_abs_c = sorted(set(rem_src_c) - set(excl_c))
                content = re.sub(
                    r"^\s*(?:module_type|known_absent_classes|remapped_absent_classes)\s*:.*\r?\n?",
                    "",
                    content,
                    flags=re.IGNORECASE | re.MULTILINE,
                )
                ka_match = re.search(r"^\s*known_active_classes\s*:\s*\[([^\]]*)\]", content, flags=re.IGNORECASE | re.MULTILINE)
                if ka_match:
                    cmap_g = load_class_map()
                    raw_ints = [int(tok.strip()) for tok in ka_match.group(1).split(",") if tok.strip().isdigit()]
                    mapped_ints = sorted({
                        consolidate_class_index_for_technology(iv, norm_cmt, consolidate=True, class_map=cmap_g)
                        for iv in raw_ints
                        if iv in cmap_g.model_by_index and str(cmap_g.model_by_index[iv]["name"]) not in excl_c
                    })
                    content = re.sub(
                        r"^\s*known_active_classes\s*:\s*\[[^\]]*\]",
                        f"known_active_classes: {json.dumps(mapped_ints)}",
                        content,
                        count=1,
                        flags=re.IGNORECASE | re.MULTILINE,
                    )
                extra_consolidate_lines = (
                    f"module_type: {json.dumps(norm_cmt)}\n"
                    f"known_absent_classes: {json.dumps(excl_c)}\n"
                    f"remapped_absent_classes: {json.dumps(rem_abs_c)}\n"
                )
        except ValueError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 198")
    mirror_lines = extra_consolidate_lines + "is_grayscale_mirror: true\n"
    if source_dir is not None:
        mirror_lines += f"mirror_source_dataset: {json.dumps(source_dir.resolve().as_posix(), ensure_ascii=False)}\n"
    content = content.rstrip("\n") + "\n" + mirror_lines
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")


def _rewrite_image_list(source: Path, destination: Path, source_dir: Path, target_dir: Path, suffix: str) -> None:
    try:
        lines = source.read_text(encoding="utf-8-sig").splitlines()
    except OSError as exc:
        raise GrayscaleDatasetError(f"Cannot read image-list file '{source}': {exc}") from exc
    output: list[str] = []
    source_root = source_dir.resolve()
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            output.append(line)
            continue
        candidate = Path(stripped)
        relative: Path | None = None
        if candidate.is_absolute():
            try:
                relative = candidate.resolve().relative_to(source_root)
            except (ValueError, OSError):
                # Preserve deliberate external entries; dataset-local entries are remapped.
                output.append(line)
                continue
        else:
            relative = Path(stripped.replace("\\", "/"))
            while relative.parts and relative.parts[0] in {".", "./"}:
                relative = Path(*relative.parts[1:])
        mapped = map_relative_path(relative, suffix)
        output.append((target_dir / mapped).resolve().as_posix() if candidate.is_absolute() else mapped.as_posix())
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(output) + ("\n" if output else ""), encoding="utf-8")


def _rewrite_manifest(
    source: Path,
    destination: Path,
    suffix: str,
    *,
    source_dir: Path | None = None,
    target_dir: Path | None = None,
) -> None:
    """Keep export-manifest image/label relative and dataset-local absolute paths aligned with renamed files."""
    try:
        data = json.loads(source.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        return

    src_root = source_dir.resolve() if source_dir is not None else None
    dst_root = target_dir.resolve() if target_dir is not None else None
    remap_keys = {"image", "label", "image_path", "label_path", "image_paths", "label_paths"}

    def visit(value: Any, key: str = "") -> Any:
        if isinstance(value, dict):
            return {child_key: visit(child, str(child_key)) for child_key, child in value.items()}
        if isinstance(value, list):
            return [visit(child, key) for child in value]
        if isinstance(value, str) and key.casefold() in remap_keys:
            raw = Path(value)
            if not raw.is_absolute():
                return map_relative_path(raw, suffix).as_posix()
            if src_root is not None and dst_root is not None:
                try:
                    rel = raw.resolve(strict=False).relative_to(src_root)
                    return str((dst_root / map_relative_path(rel, suffix)).resolve(strict=False))
                except (ValueError, OSError):
                    return value
        return value

    rewritten = visit(data)
    if isinstance(rewritten, dict):
        rewritten["is_grayscale_mirror"] = True
        if src_root is not None:
            rewritten["mirror_source_dataset"] = str(src_root)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(rewritten, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _mirror_complete(source_dir: Path, target_dir: Path, files: list[Path], signature: str, suffix: str) -> bool:
    marker = target_dir / MARKER_FILENAME
    if not marker.is_file():
        return False
    try:
        metadata = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if metadata.get("source_signature") != signature or metadata.get("suffix") != suffix:
        return False
    for file_path in files:
        relative = file_path.relative_to(source_dir)
        mapped = map_relative_path(relative, suffix)
        if not (target_dir / mapped).is_file():
            return False
    return True


def create_grayscale_dataset_mirror(
    source_dataset_dir: str | Path,
    mirror_parent: str | Path,
    *,
    suffix: str = DEFAULT_SUFFIX,
    consolidate_module_type: str | None = None,
    max_workers: int | None = None,
    prewritten_gray_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Create or repair one grayscale dataset mirror using an atomic directory swap.

    ``mirror_parent`` is the technology directory inside the ``gray scale`` root,
    e.g. ``Training Datasets/gray scale/poly``. Repeated calls skip a complete,
    unchanged mirror and rebuild an incomplete or stale one.
    """
    raw_source = Path(source_dataset_dir).expanduser()
    if is_link_or_reparse_point(raw_source):
        raise GrayscaleDatasetError("Source dataset must not be a symbolic link")
    source_dir = raw_source.resolve(strict=True)
    raw_mirror_root = Path(mirror_parent).expanduser()
    if is_link_or_reparse_point(raw_mirror_root):
        raise GrayscaleDatasetError("Grayscale mirror folder must not be a symbolic link")
    mirror_root = raw_mirror_root.resolve()
    if not source_dir.is_dir():
        raise GrayscaleDatasetError(f"Source dataset is not a directory: {source_dir}")
    try:
        mirror_root.relative_to(source_dir)
    except ValueError:
        logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 328")
    else:
        raise GrayscaleDatasetError("Grayscale mirror output cannot be inside the source dataset")
    suffix = normalize_suffix(suffix)
    target_dir = mirror_root / _suffixed_stem(source_dir.name, suffix)
    if is_link_or_reparse_point(target_dir):
        raise GrayscaleDatasetError("Grayscale destination cannot be a link")
    files = _collect_files(source_dir)
    if not files:
        raise GrayscaleDatasetError(f"Source dataset contains no files: {source_dir}")
    signature = _source_signature(source_dir, files) + (f"|{consolidate_module_type}" if consolidate_module_type else "")
    if _mirror_complete(source_dir, target_dir, files, signature, suffix):
        marker_data = json.loads((target_dir / MARKER_FILENAME).read_text(encoding="utf-8"))
        return {
            "status": "skipped", "reason": "complete_and_unchanged", "dataset_dir": str(target_dir),
            "images_total": int(marker_data.get("images_total", 0)),
            "images_converted": int(marker_data.get("images_converted", 0)),
            "images_copied_already_grayscale": int(marker_data.get("images_copied_already_grayscale", 0)),
        }

    mirror_root.mkdir(parents=True, exist_ok=True)
    # Budget a complete staging copy while retaining any existing mirror.
    # Compressed source sizes alone underestimate re-encoded grayscale images.
    reserve_bytes = 64 * 1024 * 1024
    estimated_bytes = reserve_bytes
    for source_file in files:
        size = source_file.stat().st_size
        if source_file.suffix.casefold() in IMAGE_EXTENSIONS:
            fast_wh = _fast_image_dimensions(source_file)
            if fast_wh is not None:
                size = max(size, fast_wh[0] * fast_wh[1] * 2)
            else:
                with Image.open(source_file) as image:
                    size = max(size, image.width * image.height * 2)
        # Allow for rewritten metadata, filesystem allocation and encoding overhead.
        estimated_bytes += size * 2 + 8192
    free_bytes = shutil.disk_usage(mirror_root).free
    if free_bytes < estimated_bytes:
        raise GrayscaleDatasetError(
            f"Insufficient free space for grayscale mirror: estimated "
            f"{estimated_bytes / 1024**2:.1f} MiB required, "
            f"{free_bytes / 1024**2:.1f} MiB available."
        )
    staging = mirror_root / f".{target_dir.name}.{uuid.uuid4().hex}.building"
    backup = mirror_root / f".{target_dir.name}.{uuid.uuid4().hex}.old"
    converted = copied_grayscale = 0
    target_existed = target_dir.exists()
    try:
        import os as _os
        from concurrent.futures import ThreadPoolExecutor

        staging.mkdir(mode=0o700, parents=False, exist_ok=False)
        fused_root: Path | None = None
        if prewritten_gray_dir is not None:
            cand_fused = Path(prewritten_gray_dir).expanduser()
            if cand_fused.is_dir() and not is_link_or_reparse_point(cand_fused):
                fused_root = cand_fused.resolve()
        fused_reused = 0
        image_tasks: list[tuple[Path, Path]] = []
        for source_file in files:
            relative = source_file.relative_to(source_dir)
            mapped = map_relative_path(relative, suffix)
            destination = staging / mapped
            lower_name = source_file.name.casefold()
            if source_file.suffix.casefold() in IMAGE_EXTENSIONS:
                destination.parent.mkdir(parents=True, exist_ok=True)
                prewritten_src = (fused_root / relative) if fused_root is not None else None
                if (
                    prewritten_src is not None
                    and prewritten_src.is_file()
                    and not is_link_or_reparse_point(prewritten_src)
                ):
                    try:
                        from .core.filesystem import atomic_replace_with_retry
                        atomic_replace_with_retry(prewritten_src, destination)
                    except OSError:
                        shutil.copy2(prewritten_src, destination)
                    fused_reused += 1
                else:
                    image_tasks.append((source_file, destination))
            elif lower_name in {"data.yaml", "dataset.yaml"}:
                _rewrite_yaml(
                    source_file, destination, target_dir,
                    source_dir=source_dir, consolidate_module_type=consolidate_module_type,
                )
            elif lower_name in IMAGE_LIST_FILENAMES:
                _rewrite_image_list(source_file, destination, source_dir, target_dir, suffix)
            elif lower_name == "export_manifest.json":
                _rewrite_manifest(source_file, destination, suffix, source_dir=source_dir, target_dir=target_dir)
            elif consolidate_module_type and source_file.suffix.casefold() == ".txt" and lower_name not in IMAGE_LIST_FILENAMES:
                from .config import load_class_map
                from .module_types import consolidate_class_index_for_technology
                _cm_g = load_class_map()
                destination.parent.mkdir(parents=True, exist_ok=True)
                out_lines: list[str] = []
                for raw_ln in source_file.read_text(encoding="utf-8", errors="replace").splitlines():
                    parts = raw_ln.strip().split()
                    if len(parts) == 9 and parts[0].isdigit():
                        parts[0] = str(consolidate_class_index_for_technology(int(parts[0]), consolidate_module_type, consolidate=True, class_map=_cm_g))
                        out_lines.append(" ".join(parts))
                    elif raw_ln.strip():
                        out_lines.append(raw_ln)
                destination.write_text("\n".join(out_lines) + ("\n" if out_lines else ""), encoding="utf-8")
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source_file, destination)
        if shutil.disk_usage(mirror_root).free < reserve_bytes:
            raise GrayscaleDatasetError("Free space fell below the 64 MiB grayscale mirror reserve.")
        if image_tasks:
            cpu_n = getattr(_os, "process_cpu_count", _os.cpu_count)() or 4
            worker_cap = max(1, int(max_workers)) if max_workers is not None else min(24, max(2, cpu_n))
            workers = min(len(image_tasks), worker_cap)
            if workers <= 1:
                modes = [_save_grayscale(src_img, dst_img) for src_img, dst_img in image_tasks]
            else:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    modes = list(pool.map(lambda pair: _save_grayscale(pair[0], pair[1]), image_tasks))
            if shutil.disk_usage(mirror_root).free < reserve_bytes:
                raise GrayscaleDatasetError("Free space fell below the 64 MiB grayscale mirror reserve.")
            conv_fallback = sum(1 for m in modes if m == "converted_to_grayscale")
            converted = fused_reused + conv_fallback
            copied_grayscale = len(modes) - conv_fallback
        else:
            converted = fused_reused
        marker = {
            "schema_version": 1,
            "source_dataset": str(source_dir),
            "target_dataset": str(target_dir),
            "suffix": suffix,
            "source_signature": signature,
            "completed_utc": datetime.now(timezone.utc).isoformat(),
            "images_total": sum(1 for path in files if path.suffix.casefold() in IMAGE_EXTENSIONS),
            "images_converted": converted,
            "images_copied_already_grayscale": copied_grayscale,
            "files_total": len(files),
        }
        (staging / MARKER_FILENAME).write_text(json.dumps(marker, indent=2) + "\n", encoding="utf-8")

        # Check that all required mapped outputs were produced before replacing a prior mirror.
        for source_file in files:
            mapped = map_relative_path(source_file.relative_to(source_dir), suffix)
            if not (staging / mapped).is_file():
                raise GrayscaleDatasetError(f"Grayscale mirror is incomplete; missing {mapped}")
        if target_dir.exists():
            target_dir.replace(backup)
        staging.replace(target_dir)
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        return {
            "status": "repaired" if target_existed else "created",
            "dataset_dir": str(target_dir),
            "images_total": marker["images_total"],
            "images_converted": converted,
            "images_copied_already_grayscale": copied_grayscale,
            "files_total": len(files),
        }
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        if backup.exists() and not target_dir.exists():
            try:
                backup.replace(target_dir)
            except OSError:
                logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 462")
        raise


def create_grayscale_mirror_parent(dataset_root: str | Path, technology_folder: str) -> Path:
    """Return the canonical technology folder inside dataset_root/gray scale."""
    root = Path(dataset_root).expanduser().resolve()
    technology = re.sub(r"[^A-Za-z0-9._-]+", "_", str(technology_folder).strip())
    if not technology or technology in {".", ".."}:
        raise GrayscaleDatasetError("A valid technology folder name is required for the grayscale mirror")
    return root / "gray scale" / technology
