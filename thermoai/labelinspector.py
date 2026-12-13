"""Label Inspector backend: browse a YOLO-OBB dataset and edit its label files safely.

Label lines are ``class x1 y1 x2 y2 x3 y3 x4 y4`` with every coordinate normalised to 0..1.
Opening a dataset is read-only. Explicit label edits retain the existing backup policy.
"""
from __future__ import annotations

import math
import re
import shutil
import threading
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field

from .filesystem import PathBoundaryError, resolve_within_root

IMG_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
BACKUP_DIR = "_label_backups"
_SESSION_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
_backed_up: set[tuple[str, str]] = set()
_BACKUP_LOCK = threading.RLock()


class LabelError(ValueError):
    pass


def parse_label_text(text: str, nc: int | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """Return (boxes, errors). A box is {line, cls, points:[[x,y]*4]}; blank lines are skipped."""
    boxes: list[dict[str, Any]] = []
    errors: list[str] = []
    for n, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        tok = line.split()
        if len(tok) != 9:
            errors.append(f"Line {n}: expected 9 values (class + 4 corner points), found {len(tok)}")
            continue
        try:
            cls = int(tok[0])
            vals = [float(t) for t in tok[1:]]
        except ValueError:
            errors.append(f"Line {n}: class must be an integer and corners must be numbers")
            continue
        if cls < 0 or (nc is not None and cls >= nc):
            errors.append(f"Line {n}: class {cls} is outside the dataset's classes (0..{(nc or 1) - 1})")
            continue
        if any(not math.isfinite(v) or v < 0.0 or v > 1.0 for v in vals):
            errors.append(f"Line {n}: coordinates must be between 0 and 1")
            continue
        pts = [[vals[i], vals[i + 1]] for i in range(0, 8, 2)]
        area = 0.5 * abs(sum(pts[k][0] * pts[(k + 1) % 4][1] - pts[(k + 1) % 4][0] * pts[k][1] for k in range(4)))
        if area <= 0.0:
            errors.append(f"Line {n}: degenerate box (zero area)")
            continue
        boxes.append({"line": n, "cls": cls, "points": pts})
    return boxes, errors


def _read_class_labels(root: Path) -> tuple[dict[int, str], dict[int, str], dict[int, str]]:
    """Resolve every YOLO index directly from config/classes.json; ignore all legacy sidecars."""
    from .config import DEFAULT_CLASSES_PATH, load_class_map
    import yaml

    try:
        class_map = load_class_map(DEFAULT_CLASSES_PATH)
    except Exception as exc:
        raise LabelError(f"Cannot load the canonical 41-class taxonomy: {exc}") from exc

    ordered = [class_map.model_by_index[index] for index in range(len(class_map.model_by_index))]
    canonical_names = [str(item["name"]) for item in ordered]
    names = {index: str(item["name"]) for index, item in enumerate(ordered)}
    display_names = {index: str(item["display_name"]) for index, item in enumerate(ordered)}
    colors = {index: str(item["color"]) for index, item in enumerate(ordered)}

    # A dataset YAML is allowed to describe the canonical class order, never override it.
    for yaml_path in (root / "data.yaml", root.parent / "data.yaml"):
        if not yaml_path.is_file():
            continue
        try:
            data = yaml.safe_load(yaml_path.read_text(encoding="utf-8-sig")) or {}
            raw_names = data.get("names")
            if isinstance(raw_names, dict):
                parsed_names = [str(value) for _, value in sorted(raw_names.items(), key=lambda pair: int(pair[0]))]
            elif isinstance(raw_names, (list, tuple)):
                parsed_names = [str(value) for value in raw_names]
            else:
                raise LabelError(f"{yaml_path} does not contain the required canonical 'names' list.")
            if data.get("nc") is not None and int(data["nc"]) != len(parsed_names):
                raise LabelError(f"Dataset nc in {yaml_path} does not match its names list.")
            if parsed_names != canonical_names:
                # Label inspection is deliberately read/edit compatible with legacy datasets.
                # Training and inference still enforce the canonical 41-class taxonomy at
                # their own validation boundaries; this compatibility does not remap classes.
                names = {index: value for index, value in enumerate(parsed_names)}
                display_names = dict(names)
                colors = {index: "#00adb5" for index in range(len(parsed_names))}
            break
        except LabelError:
            raise
        except Exception as exc:
            raise LabelError(f"Cannot validate dataset class list in {yaml_path}: {exc}") from exc

    return names, display_names, colors


def _read_names(root: Path) -> dict[int, str]:
    return _read_class_labels(root)[0]


def _read_display_names(root: Path, names: dict[int, str] | None = None) -> dict[int, str]:
    return _read_class_labels(root)[1]


def _read_colors(root: Path) -> dict[int, str]:
    return _read_class_labels(root)[2]


def _label_path_for(root: Path, image: Path) -> Path:
    rel = image.relative_to(root)
    parts = list(rel.parts)
    for i, p in enumerate(parts[:-1]):
        if p.lower() == "images":
            parts[i] = "labels"
            break
    else:
        parts = ["labels", *parts]
    return (root / Path(*parts)).with_suffix(".txt")


def _ensure_within_root(root: Path, path: Path, *, label: str = "Path") -> Path:
    """Resolve a path and reject symlink escapes from the selected dataset root."""
    try:
        return resolve_within_root(root, path, label=label, must_exist=False)
    except PathBoundaryError as exc:
        detail = str(exc)
        if label == "Label path" and "not in the subpath" in detail:
            detail = f"{label} is outside the dataset root: {detail}"
        raise LabelError(detail) from exc


def _safe_label_path(root: Path, image: Path) -> Path:
    """Resolve the paired label path without following a dataset symlink outside root."""
    return _ensure_within_root(root, _label_path_for(root, image), label="Label path")


def scan_dataset(root: Path) -> list[tuple[Path, Path]]:
    root = root.expanduser().resolve()
    img_root = root / "images" if (root / "images").is_dir() else root
    pairs: list[tuple[Path, Path]] = []
    for image in sorted(p for p in img_root.rglob("*") if p.suffix.lower() in IMG_EXTS and BACKUP_DIR not in p.parts):
        # Do not ingest symlinked files or directories: cleanup can edit labels in place.
        if image.is_symlink():
            continue
        _ensure_within_root(root, image, label="Image path")
        pairs.append((image, _safe_label_path(root, image)))
    return pairs


def _safe(root: str, rel: str, *, allowed_root: Path | None = None) -> tuple[Path, Path]:
    try:
        r = Path(root).expanduser().resolve(strict=True)
        if not r.is_dir():
            raise LabelError(f"Dataset root not found: {r}")
        if allowed_root is not None:
            boundary = allowed_root.expanduser().resolve(strict=True)
            try:
                r.relative_to(boundary)
            except ValueError as exc:
                raise LabelError("Hosted Label Inspector roots must remain inside SOLARPV_DATA_ROOT") from exc
        p = resolve_within_root(r, rel, label="Dataset path", must_exist=False)
        return r, p
    except PathBoundaryError as exc:
        raise LabelError(str(exc)) from exc
    except (OSError, RuntimeError) as exc:
        raise LabelError(f"Dataset root cannot be resolved: {exc}") from exc


class OpenRequest(BaseModel):
    root: str = Field(min_length=1)


class SaveRequest(BaseModel):
    root: str = Field(min_length=1)
    image: str = Field(min_length=1, description="Image path relative to root")
    text: str = Field(max_length=2_000_000)


def build_router(*, allowed_root: str | Path | None = None) -> APIRouter:
    """Build Label Inspector routes; hosted deployments may enforce a fixed data-root jail."""
    router = APIRouter(prefix="/api/v1/labels")
    boundary = Path(allowed_root).expanduser().resolve(strict=True) if allowed_root is not None else None

    def safe(root: str, rel: str) -> tuple[Path, Path]:
        return _safe(root, rel, allowed_root=boundary)

    def fail(exc: Exception, code: int = 422) -> HTTPException:
        return HTTPException(status_code=code, detail=str(exc))

    @router.post("/open")
    def open_dataset(req: OpenRequest) -> dict[str, Any]:
        try:
            root, _ = safe(req.root, ".")
            names = _read_names(root)
            display_names = _read_display_names(root, names)
            nc = len(names) or None
            # Inspect invalid labels without modifying any source files.
            pairs = scan_dataset(root)
            cleanup = {}
            items = []
            for i, (img, lab) in enumerate(pairs):
                n_box = 0
                bad = False
                if lab.is_file():
                    boxes, errs = parse_label_text(lab.read_text(encoding="utf-8", errors="replace"), nc)
                    n_box, bad = len(boxes), bool(errs)
                items.append({"i": i, "image": img.relative_to(root).as_posix(), "has_label": lab.is_file(),
                              "boxes": n_box, "invalid": bad})
            colors = _read_colors(root)
            return {"root": str(root), "count": len(items), "names": {str(k): v for k, v in names.items()},
                    "display_names": {str(k): v for k, v in display_names.items()},
                    "colors": {str(k): v for k, v in colors.items()}, "items": items,
                    "boundary_cleanup": {key: value for key, value in cleanup.items() if key != "removed_images" and key != "backups"}}
        except LabelError as exc:
            raise fail(exc) from exc

    @router.get("/image")
    def image(root: str = Query(...), rel: str = Query(...)) -> Response:
        try:
            _, p = safe(root, rel)
            if p.suffix.lower() not in IMG_EXTS or not p.is_file():
                raise LabelError("Not an image file in the dataset")
            from PIL import Image

            with Image.open(p) as im:
                buf = BytesIO()
                if im.mode in {"I", "F"} or im.mode.startswith("I;16"):
                    import numpy as np
                    from .thermal_contrast import estimate_value_range
                    values = np.asarray(im, dtype=np.float32)
                    valid = np.isfinite(values)
                    limits = estimate_value_range(values[valid]) if valid.any() else None
                    pixels = np.zeros(values.shape, dtype=np.uint8)
                    if limits is not None and limits[1] > limits[0]:
                        pixels[valid] = np.clip((values[valid] - limits[0]) * 255.0 / (limits[1] - limits[0]), 0, 255).astype(np.uint8)
                    Image.fromarray(pixels).convert("RGB").save(buf, format="PNG")
                else:
                    im.convert("RGB").save(buf, format="PNG")
            return Response(content=buf.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})
        except LabelError as exc:
            raise fail(exc) from exc
        except Exception as exc:
            raise fail(exc) from exc

    @router.get("/label")
    def get_label(root: str = Query(...), rel: str = Query(...)) -> dict[str, Any]:
        try:
            r, p = safe(root, rel)
            lab = _safe_label_path(r, p)
            names = _read_names(r)
            text = lab.read_text(encoding="utf-8", errors="replace") if lab.is_file() else ""
            boxes, errors = parse_label_text(text, len(names) or None)
            return {"image": rel, "label_path": lab.relative_to(r).as_posix(), "exists": lab.is_file(),
                    "text": text, "boxes": boxes, "errors": errors,
                    "display_names": {str(k): v for k, v in _read_display_names(r, names).items()}}
        except LabelError as exc:
            raise fail(exc) from exc

    @router.put("/label")
    def save_label(req: SaveRequest) -> dict[str, Any]:
        try:
            r, p = safe(req.root, req.image)
            names = _read_names(r)
            boxes, errors = parse_label_text(req.text, len(names) or None)
            if errors:
                raise LabelError("Not saved. " + "; ".join(errors[:5]) + (" ..." if len(errors) > 5 else ""))
            if p.suffix.lower() not in IMG_EXTS or not p.is_file():
                raise LabelError("The selected image no longer exists in the dataset")
            lab = _safe_label_path(r, p)
            backup = None
            key = (str(r), lab.relative_to(r).as_posix())
            # Protect the check-copy-register sequence from concurrent reviewer requests.
            with _BACKUP_LOCK:
                if lab.is_file() and key not in _backed_up:
                    backup_root = _ensure_within_root(r, r / BACKUP_DIR, label="Label backup path")
                    dest = backup_root / _SESSION_TS / lab.relative_to(r)
                    _ensure_within_root(r, dest.parent, label="Label backup destination")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(lab, dest)
                    _backed_up.add(key)
                    backup = dest.relative_to(r).as_posix()

            if not boxes:
                # An intentionally cleared annotation is not a background training example.
                # Remove the image, its label and associated georeferencing sidecars.
                lab_removed = lab.is_file()
                if lab_removed:
                    lab.unlink()
                image_rel = p.relative_to(r).as_posix()
                p.unlink()
                removed_sidecars = []
                for suffix in (".pgw", ".wld", ".prj", ".tfw", ".jgw", ".aux.xml"):
                    sidecar = p.with_suffix(suffix)
                    if sidecar.is_file():
                        sidecar.unlink()
                        removed_sidecars.append(sidecar.relative_to(r).as_posix())
                return {"saved": True, "deleted": True, "deleted_image": image_rel,
                        "label_path": lab.relative_to(r).as_posix(), "label_removed": lab_removed,
                        "boxes": 0, "backup": backup, "deleted_sidecars": removed_sidecars}

            lab.parent.mkdir(parents=True, exist_ok=True)
            body = "\n".join(f"{b['cls']} " + " ".join(f"{c:.6f}" for pt in b["points"] for c in pt) for b in boxes)
            lab.write_text(body + "\n", encoding="utf-8")
            return {"saved": True, "deleted": False, "label_path": lab.relative_to(r).as_posix(),
                    "boxes": len(boxes), "backup": backup}
        except LabelError as exc:
            raise fail(exc) from exc

    return router
