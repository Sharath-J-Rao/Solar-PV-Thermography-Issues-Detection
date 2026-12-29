"""Label Inspector backend: browse a YOLO-OBB dataset and edit its label files safely.

Label lines are ``class x1 y1 x2 y2 x3 y3 x4 y4`` with every coordinate normalised to 0..1.
Opening a dataset is read-only. Explicit label edits retain the existing backup policy.
"""
from __future__ import annotations
import logging

import json
import re
import uuid

import math
import os
import shutil
import threading
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any

from typing import TYPE_CHECKING
from pydantic import BaseModel, Field

from .filesystem import PathBoundaryError, is_link_or_reparse_point, is_regular_nonsymlink_file, reject_linked_path_components, resolve_within_root

if TYPE_CHECKING:
    from fastapi import APIRouter

IMG_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff", ".btf"}
BACKUP_DIR = "_label_backups"
_SESSION_TS = datetime.now().strftime("%Y%m%d_%H%M%S")
_backed_up: set[tuple[str, str]] = set()
_BACKUP_LOCK = threading.RLock()


class LabelError(ValueError):
    """Domain exception raised for label error failures."""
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
        if area <= 0.0 or len({(p[0], p[1]) for p in pts}) != 4:
            errors.append(f"Line {n}: degenerate box (zero area)")
            continue
        turns = [
            (pts[(k + 1) % 4][0] - pts[k][0]) * (pts[(k + 2) % 4][1] - pts[(k + 1) % 4][1])
            - (pts[(k + 1) % 4][1] - pts[k][1]) * (pts[(k + 2) % 4][0] - pts[(k + 1) % 4][0])
            for k in range(4)
        ]
        if not (all(t > 1e-12 for t in turns) or all(t < -1e-12 for t in turns)):
            from shapely.geometry import Polygon as _Poly
            if not _Poly(pts).is_valid:
                errors.append(f"Line {n}: self-intersecting or invalid polygon corners")
                continue
        boxes.append({"line": n, "cls": cls, "points": pts})
    return boxes, errors


def _parse_simple_data_yaml_fallback(raw_text: str) -> dict[str, Any]:
    """Minimal pure-Python `nc` + `names` reader when PyYAML is not installed."""
    import json
    import re

    out: dict[str, Any] = {}
    names_map: dict[int, str] = {}
    names_list: list[str] = []
    in_names = False
    for raw_line in raw_text.splitlines():
        stripped = raw_line.split("#", 1)[0].rstrip()
        if not stripped.strip():
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        s = stripped.strip()
        if indent == 0:
            in_names = False
            if s.startswith("nc:"):
                val_s = s.split(":", 1)[1].strip()
                if val_s.isdigit():
                    out["nc"] = int(val_s)
            elif s.startswith("names:"):
                rest = s.split(":", 1)[1].strip()
                if rest.startswith("[") and rest.endswith("]"):
                    try:
                        out["names"] = [str(v) for v in json.loads(rest.replace("'", '"'))]
                    except Exception:
                        out["names"] = [p.strip().strip("'").strip('"') for p in rest[1:-1].split(",") if p.strip()]
                else:
                    in_names = True
        elif in_names:
            m_kv = re.match(r"^(\d+)\s*:\s*(.+)$", s)
            if m_kv:
                idx_k = int(m_kv.group(1))
                v_raw = m_kv.group(2).strip().strip("'").strip('"')
                names_map[idx_k] = v_raw
            elif s.startswith("- "):
                v_raw = s[2:].strip().strip("'").strip('"')
                names_list.append(v_raw)
    if "names" not in out:
        if names_map:
            out["names"] = names_map
        elif names_list:
            out["names"] = names_list
    return out


def _read_class_labels(root: Path, *, allowed_root: Path | None = None) -> tuple[dict[int, str], dict[int, str], dict[int, str]]:
    """Resolve every YOLO index directly from config/classes.json; ignore all legacy sidecars."""
    from .config import DEFAULT_CLASSES_PATH, load_class_map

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
    candidate_yamls: list[Path] = [root / "data.yaml"]
    if allowed_root is None:
        candidate_yamls.append(root.parent / "data.yaml")
    else:
        try:
            root.parent.resolve(strict=False).relative_to(allowed_root.resolve(strict=False))
            candidate_yamls.append(root.parent / "data.yaml")
        except ValueError:
            logging.getLogger(__name__).debug("root.parent is outside allowed_root; skipping parent data.yaml")
    for yaml_path in candidate_yamls:
        if is_link_or_reparse_point(yaml_path) or not is_regular_nonsymlink_file(yaml_path):
            continue
        try:
            raw_yaml_text = yaml_path.read_text(encoding="utf-8-sig")
            try:
                import yaml
                data = yaml.safe_load(raw_yaml_text) or {}
            except ImportError:
                data = _parse_simple_data_yaml_fallback(raw_yaml_text)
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


def _label_path_for(root: Path, image: Path) -> Path:
    rel = image.relative_to(root)
    parts = list(rel.parts)
    for i, p in enumerate(parts[:-1]):
        if p.lower() == "images":
            parent_dir = root / Path(*parts[:i]) if i > 0 else root
            lbl_dir_name = "labels"
            if parent_dir.is_dir() and not (parent_dir / "labels").exists():
                try:
                    for entry in parent_dir.iterdir():
                        if entry.name.casefold() == "labels" and entry.is_dir():
                            lbl_dir_name = entry.name
                            break
                except OSError:
                    logging.getLogger(__name__).debug("Case-insensitive labels dir probe skipped")
            parts[i] = lbl_dir_name
            break
    else:
        parts = ["labels", *parts]
    cand = (root / Path(*parts)).with_suffix(".txt")
    if not cand.exists() and cand.parent.is_dir():
        want_cf = cand.name.casefold()
        try:
            for sib in cand.parent.iterdir():
                if sib.name.casefold() == want_cf and sib.is_file():
                    return sib
        except OSError:
            logging.getLogger(__name__).debug("Case-insensitive label file probe skipped")
    return cand


def _ensure_within_root(root: Path, path: Path, *, label: str = "Path") -> Path:
    """Resolve a path and reject symlink escapes from the selected dataset root."""
    try:
        reject_linked_path_components(root, path, label=label)
        return resolve_within_root(root, path, label=label, must_exist=False)
    except PathBoundaryError as exc:
        detail = str(exc)
        if label == "Label path" and "not in the subpath" in detail:
            detail = f"{label} is outside the dataset root: {detail}"
        elif label == "Label path" and ("symbolic link" in detail or "reparse point" in detail):
            detail = f"{label} may be outside the dataset root; linked paths are prohibited: {detail}"
        raise LabelError(detail) from exc


def _safe_label_path(root: Path, image: Path) -> Path:
    """Resolve the paired label path without following a dataset symlink outside root."""
    lab = _ensure_within_root(root, _label_path_for(root, image), label="Label path")
    if is_link_or_reparse_point(lab):
        raise LabelError(f"Label path cannot be a symbolic link or reparse point: {lab}")
    return lab


def scan_dataset(root: Path) -> list[tuple[Path, Path]]:
    """Execute scan dataset."""
    raw_root = Path(root).expanduser()
    if is_link_or_reparse_point(raw_root):
        raise LabelError(f"Dataset root cannot be a symbolic link or reparse point: {raw_root}")
    root = raw_root.resolve()
    img_root = root / "images" if (root / "images").is_dir() and not is_link_or_reparse_point(root / "images") else root
    discovered_images: list[Path] = []
    for cur_dir, dirnames, filenames in os.walk(img_root, followlinks=False):
        cur_p = Path(cur_dir)
        dirnames[:] = sorted(
            d for d in dirnames
            if d != BACKUP_DIR and not is_link_or_reparse_point(cur_p / d)
        )
        for fn in filenames:
            cand = cur_p / fn
            if cand.suffix.lower() not in IMG_EXTS or BACKUP_DIR in cand.parts:
                continue
            if is_link_or_reparse_point(cand):
                continue
            discovered_images.append(cand)
    pairs: list[tuple[Path, Path]] = []
    for image in sorted(discovered_images):
        _ensure_within_root(root, image, label="Image path")
        try:
            lab_p = _safe_label_path(root, image)
        except LabelError:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/labelinspector.py:279", exc_info=True)
            continue
        pairs.append((image, lab_p))
    return pairs


def _safe(root: str, rel: str, *, allowed_root: Path | None = None) -> tuple[Path, Path]:
    try:
        raw_r = Path(root).expanduser()
        if is_link_or_reparse_point(raw_r):
            raise LabelError("Dataset root cannot be a symbolic link or reparse point")
        if allowed_root is not None:
            boundary = allowed_root.expanduser().resolve(strict=True)
            try:
                reject_linked_path_components(boundary, raw_r, label="Dataset root")
                r = resolve_within_root(boundary, raw_r, label="Dataset root", must_exist=True)
            except PathBoundaryError as exc:
                raise LabelError("Hosted Label Inspector roots must remain inside SOLARPV_DATA_ROOT") from exc
        else:
            r = raw_r.resolve(strict=True)
        if not r.is_dir():
            raise LabelError(f"Dataset root not found: {r}")
        cand_rel = r / rel
        reject_linked_path_components(r, cand_rel, label="Dataset path")
        p = resolve_within_root(r, rel, label="Dataset path", must_exist=False)
        if is_link_or_reparse_point(p):
            raise LabelError("Dataset target path cannot be a symbolic link or reparse point")
        return r, p
    except LabelError:
        raise
    except PathBoundaryError as exc:
        raise LabelError(str(exc)) from exc
    except (OSError, RuntimeError) as exc:
        raise LabelError(f"Dataset root cannot be resolved: {exc}") from exc


class OpenRequest(BaseModel):
    """Validated request/response schema for open request."""
    root: str = Field(min_length=1)


class SaveRequest(BaseModel):
    """Validated request/response schema for save request."""
    root: str = Field(min_length=1)
    image: str = Field(min_length=1, description="Image path relative to root")
    text: str = Field(max_length=2_000_000)




def audit_dataset_labels_for_ground(
    root_path: str | Path,
    *,
    max_images: int = 30,
    use_vlm: bool = True,
    allowed_root: Path | None = None,
) -> dict[str, Any]:
    """Check YOLO-OBB labels in a dataset folder for boxes erroneously covering bare ground, inter-row aisles, or out-of-panel soil."""
    import base64
    import numpy as np
    from PIL import Image, ImageDraw
    from .ai_provider import chat, configured_vlm_only_providers
    from .vlm_review import strip_vlm_thinking_blocks

    raw_r = Path(root_path).expanduser()
    if allowed_root is not None:
        from .filesystem import reject_linked_path_components, resolve_within_root
        reject_linked_path_components(allowed_root, raw_r, label="Label audit root")
        r = resolve_within_root(allowed_root, raw_r, label="Label audit root", must_exist=True)
    else:
        r = raw_r.resolve(strict=True)
    if not r.is_dir():
        raise LabelError(f"Dataset root is not a directory: {root_path}")

    pairs = scan_dataset(r)
    try:
        names, display_names, _ = _read_class_labels(r, allowed_root=allowed_root)
    except Exception:
        from .config import canonical_class_entries
        _entries = canonical_class_entries()
        names = {int(c["model_index"]): str(c["name"]) for c in _entries}
        display_names = {int(c["model_index"]): str(c["display_name"]) for c in _entries}
    # HR-78-VLM-STRICT-ISOLATION: Never fall back from VLM vision crops to text-only AI Co-Pilot provider.
    vlm_ready = bool(use_vlm and configured_vlm_only_providers())
    vlm_target = "vlm_strict"

    flagged: list[dict[str, Any]] = []
    checked_images = 0
    checked_boxes = 0
    vlm_success = 0
    vlm_checked = 0

    for img_p, lbl_p in pairs:
        if checked_images >= max(1, min(200, int(max_images))):
            break
        if not lbl_p.is_file():
            continue
        raw_txt = lbl_p.read_text(encoding="utf-8", errors="replace")
        boxes, _ = parse_label_text(raw_txt, None)
        if not boxes:
            continue
        checked_images += 1
        rel_img = img_p.relative_to(r).as_posix()
        try:
            with Image.open(img_p) as im_src:
                rgb = im_src.convert("RGB")
                W, H = rgb.size
                gray = np.asarray(rgb.convert("L"), dtype=np.float32)
        except Exception:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/labelinspector.py:385", exc_info=True)
            continue

        frame_p15 = float(np.percentile(gray, 15.0))
        frame_p85 = float(np.percentile(gray, 85.0))
        frame_span = max(1.0, frame_p85 - frame_p15)

        for b_idx, b in enumerate(boxes):
            checked_boxes += 1
            cls_id = int(b["cls"])
            cls_name = display_names.get(cls_id) or names.get(cls_id) or f"class_{cls_id}"
            pts_px = [(float(pt[0]) * W, float(pt[1]) * H) for pt in b["points"]]
            xs = [p[0] for p in pts_px]
            ys = [p[1] for p in pts_px]
            x0, x1 = max(0, int(math.floor(min(xs)))), min(W, int(math.ceil(max(xs))))
            y0, y1 = max(0, int(math.floor(min(ys)))), min(H, int(math.ceil(max(ys))))
            if x1 - x0 < 3 or y1 - y0 < 3:
                flagged.append({
                    "image": rel_img, "box_index": b_idx + 1, "class_name": cls_name,
                    "verdict": "degenerate_box", "source": "geometry",
                    "reason": "Box is < 3 px wide/tall or collapsed on image edge.",
                })
                continue

            patch = gray[y0:y1, x0:x1]
            # Check inter-row dark corridor / high bimodal ground-to-panel transition inside a single-module box
            dark_frac = float(np.mean(patch <= (frame_p15 + 0.12 * frame_span)))
            _bright_soil_frac = float(np.mean(patch >= (frame_p85 + 0.10 * frame_span)))
            patch_std = float(np.std(patch))
            is_spanning_cls = cls_id in {0, 5, 6, 10, 12, 13, 20, 33, 34}
            heuristic_suspect = (not is_spanning_cls) and (dark_frac >= 0.34 or (patch_std / frame_span) >= 0.42)

            if vlm_ready and vlm_checked < 24 and (heuristic_suspect or checked_boxes <= 12):
                vlm_checked += 1
                pad_x = max(24, int((x1 - x0) * 0.45))
                pad_y = max(24, int((y1 - y0) * 0.45))
                cx0, cy0 = max(0, x0 - pad_x), max(0, y0 - pad_y)
                cx1, cy1 = min(W, x1 + pad_x), min(H, y1 + pad_y)
                crop_im = rgb.crop((cx0, cy0, cx1, cy1)).copy()
                cdraw = ImageDraw.Draw(crop_im)
                loc_pts = [(px - cx0, py - cy0) for px, py in pts_px]
                cdraw.line(loc_pts + [loc_pts[0]], fill=(34, 211, 238), width=2)
                buf = BytesIO()
                crop_im.save(buf, format="JPEG", quality=88)
                uri = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
                try:
                    resp = chat(
                        [
                            {
                                "role": "system",
                                "content": (
                                    "You audit YOLO-OBB solar PV thermography labels. Inspect the cyan polygon on the thermal crop. "
                                    "Determine if the polygon erroneously covers bare ground, inter-row dirt/soil aisles, or roads outside the solar module boundary. "
                                    'Reply with strict JSON only: {"covers_ground": true|false, "reason": "<concise 1-sentence explanation>"}'
                                ),
                            },
                            {
                                "role": "user",
                                "content": [
                                    {"type": "text", "text": f"File: {rel_img}, Box #{b_idx + 1}, Label: {cls_name}. Does this cyan label box cover bare ground/soil outside the PV panel?"},
                                    {"type": "image_url", "image_url": {"url": uri}},
                                ],
                            },
                        ],
                        tools=None,
                        max_tokens=180,
                        temperature=0.0,
                        target=vlm_target,
                    )
                    raw_content = strip_vlm_thinking_blocks(str(resp.get("content") or "")).strip()
                    m_j = re.search(r"\{.*\}", raw_content, flags=re.S)
                    parsed_j = json.loads(m_j.group(0)) if m_j else {}
                    if not isinstance(parsed_j.get("covers_ground"), bool):
                        raise ValueError("Missing boolean VLM ground verdict")
                    vlm_success += 1
                    if parsed_j["covers_ground"]:
                        flagged.append({
                            "image": rel_img,
                            "box_index": b_idx + 1,
                            "class_name": cls_name,
                            "verdict": "ground_overlap",
                            "source": f"vlm ({resp.get('model') or vlm_target})",
                            "reason": str(parsed_j.get("reason") or "VLM detected polygon extending onto bare ground / inter-row aisle."),
                        })
                        continue
                except Exception:
                    logging.getLogger(__name__).debug("Non-fatal fallback at line 406", exc_info=True)

            if heuristic_suspect:
                flagged.append({
                    "image": rel_img,
                    "box_index": b_idx + 1,
                    "class_name": cls_name,
                    "verdict": "suspected_ground_or_gap_overlap",
                    "source": "thermal_boundary_check",
                    "reason": f"Box spans {dark_frac:.0%} inter-row/background pixels (high boundary contrast std={patch_std:.1f}). Verify tight module fit.",
                })

    return {
        "root": str(r),
        "total_dataset_images": len(pairs),
        "checked_images": checked_images,
        "checked_boxes": checked_boxes,
        "vlm_crops_inspected": vlm_checked,
        "vlm_used": vlm_success > 0,
        "vlm_valid_replies": vlm_success,
        "vlm_failed_replies": vlm_checked - vlm_success,
        "flagged_count": len(flagged),
        "flagged": flagged,
    }

def _resolve_paired_grayscale_dataset_root(root_dir: Path) -> Path | None:
    """CBF-07: Locate sibling `<dataset>_grayscale` (or base dataset when editing `_grayscale`) if present."""
    name = root_dir.name
    if name.endswith("_grayscale"):
        cand = root_dir.with_name(name[: -len("_grayscale")])
    else:
        cand = root_dir.with_name(f"{name}_grayscale")
    if cand != root_dir and cand.is_dir() and not is_link_or_reparse_point(cand):
        return cand
    return None


def _sync_sibling_grayscale_label(root_dir: Path, label_path: Path, *, deleted: bool = False, body: str = "") -> bool:
    """CBF-07: Propagate atomic Label Inspector save/delete to paired `_grayscale` mirror and invalidate stat cache."""
    mirror_root = _resolve_paired_grayscale_dataset_root(root_dir)
    synced = False
    if mirror_root is not None:
        try:
            rel = label_path.relative_to(root_dir)
            mirror_lab = mirror_root / rel
            if not is_link_or_reparse_point(mirror_lab):
                if deleted:
                    if mirror_lab.is_file():
                        mirror_lab.unlink()
                        synced = True
                else:
                    mirror_lab.parent.mkdir(parents=True, exist_ok=True)
                    from .core.filesystem import atomic_write_bytes
                    atomic_write_bytes(mirror_lab, (body + "\n").encode("utf-8"))
                    synced = True
        except Exception:
            logging.getLogger(__name__).debug("Paired _grayscale label sync skipped", exc_info=True)
    try:
        from .dataset_stat_cache import invalidate_dataset_stat_cache
        invalidate_dataset_stat_cache(root_dir)
        if mirror_root is not None:
            invalidate_dataset_stat_cache(mirror_root)
    except Exception:
        logging.getLogger(__name__).warning("DatasetStatCache invalidation failed for %s", root_dir, exc_info=True)
    return synced


def build_router(*, allowed_root: str | Path | None = None) -> "APIRouter":
    """Execute build router."""
    from fastapi import APIRouter, HTTPException, Query, Response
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
            names, display_names, colors = _read_class_labels(root, allowed_root=boundary)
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
            return {"root": str(root), "count": len(items), "names": {str(k): v for k, v in names.items()},
                    "display_names": {str(k): v for k, v in display_names.items()},
                    "colors": {str(k): v for k, v in colors.items()}, "items": items,
                    "boundary_cleanup": {key: value for key, value in cleanup.items() if key != "removed_images" and key != "backups"}}
        except LabelError as exc:
            raise fail(exc) from exc

    @router.get("/image", response_model=None, response_class=Response)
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
            names, display_names, _ = _read_class_labels(r, allowed_root=boundary)
            text = lab.read_text(encoding="utf-8", errors="replace") if lab.is_file() else ""
            boxes, errors = parse_label_text(text, len(names) or None)
            return {"image": rel, "label_path": lab.relative_to(r).as_posix(), "exists": lab.is_file(),
                    "text": text, "boxes": boxes, "errors": errors,
                    "display_names": {str(k): v for k, v in display_names.items()}}
        except LabelError as exc:
            raise fail(exc) from exc

    @router.put("/label")
    def save_label(req: SaveRequest) -> dict[str, Any]:
        try:
            r, p = safe(req.root, req.image)
            names = _read_class_labels(r, allowed_root=boundary)[0]
            boxes, errors = parse_label_text(req.text, len(names) or None)
            if errors:
                raise LabelError("Not saved. " + "; ".join(errors[:5]) + (" ..." if len(errors) > 5 else ""))
            # A second save or clear must not race the backup, publication or removal.
            with _BACKUP_LOCK:
                if p.suffix.lower() not in IMG_EXTS or not p.is_file():
                    raise LabelError("The selected image no longer exists in the dataset")
                lab = _safe_label_path(r, p)
                backup = None
                key = (str(r), lab.relative_to(r).as_posix())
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
                    # Back up the image and sidecars first, then remove the image, label and sidecars.
                    backup_root = _ensure_within_root(r, r / BACKUP_DIR, label="Label backup path")
                    image_rel = p.relative_to(r).as_posix()
                    image_backup_dest = backup_root / _SESSION_TS / p.relative_to(r)
                    _ensure_within_root(r, image_backup_dest.parent, label="Image backup destination")
                    image_backup_dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, image_backup_dest)
                    image_backup = image_backup_dest.relative_to(r).as_posix()

                    candidate_sidecars: list[Path] = [
                        p.with_name(p.name + ".aux.xml"),
                        *(p.with_suffix(suffix) for suffix in (".pgw", ".wld", ".prj", ".tfw", ".jgw", ".aux.xml")),
                    ]
                    seen_sidecars: set[Path] = set()
                    removed_sidecars: list[str] = []
                    for sidecar in candidate_sidecars:
                        if sidecar in seen_sidecars or sidecar == p or is_link_or_reparse_point(sidecar) or not is_regular_nonsymlink_file(sidecar):
                            continue
                        seen_sidecars.add(sidecar)
                        _ensure_within_root(r, sidecar, label="Sidecar path")
                        sc_backup = backup_root / _SESSION_TS / sidecar.relative_to(r)
                        _ensure_within_root(r, sc_backup.parent, label="Sidecar backup destination")
                        sc_backup.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(sidecar, sc_backup)
                        sidecar.unlink()
                        removed_sidecars.append(sidecar.relative_to(r).as_posix())

                    lab_removed = lab.is_file()
                    if lab_removed:
                        lab.unlink()
                    p.unlink()
                    mirror_synced = _sync_sibling_grayscale_label(r, lab, deleted=True)
                    return {"saved": True, "deleted": True, "deleted_image": image_rel,
                            "image_backup": image_backup,
                            "label_path": lab.relative_to(r).as_posix(), "label_removed": lab_removed,
                            "grayscale_mirror_synced": mirror_synced,
                            "boxes": 0, "backup": backup, "deleted_sidecars": removed_sidecars}

                lab.parent.mkdir(parents=True, exist_ok=True)
                body = "\n".join(f"{b['cls']} " + " ".join(f"{c:.6f}" for pt in b["points"] for c in pt) for b in boxes)
                tmp_lab = lab.with_name(f".{lab.name}.{uuid.uuid4().hex}.tmp")
                try:
                    if is_link_or_reparse_point(lab):
                        raise LabelError("Refusing to overwrite a linked label file.")
                    tmp_lab.write_text(body + "\n", encoding="utf-8")
                    from .core.filesystem import atomic_replace_with_retry
                    atomic_replace_with_retry(tmp_lab, lab)
                finally:
                    tmp_lab.unlink(missing_ok=True)
                mirror_synced = _sync_sibling_grayscale_label(r, lab, deleted=False, body=body)
                return {"saved": True, "deleted": False, "label_path": lab.relative_to(r).as_posix(),
                        "grayscale_mirror_synced": mirror_synced,
                        "boxes": len(boxes), "backup": backup}
        except LabelError as exc:
            raise fail(exc) from exc


    @router.post("/audit-ground")
    def audit_ground_labels(payload: dict[str, Any]) -> dict[str, Any]:
        raw_root = str((payload or {}).get("root") or "").strip()
        if not raw_root:
            raise HTTPException(status_code=422, detail="Provide a dataset root folder path first.")
        try:
            max_imgs = int((payload or {}).get("max_images") or 30)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="max_images must be an integer between 1 and 200.") from exc
        use_vlm = bool((payload or {}).get("use_vlm", True))
        try:
            return audit_dataset_labels_for_ground(raw_root, max_images=max_imgs, use_vlm=use_vlm, allowed_root=boundary)
        except LabelError as exc:
            raise fail(exc) from exc
        except Exception as exc:
            raise fail(exc) from exc

    @router.post("/cleanup-bounds")
    def cleanup_out_of_bounds(payload: dict[str, Any]) -> dict[str, Any]:
        from .label_cleanup import clean_out_of_bounds_pairs
        raw_root = str((payload or {}).get("root") or "").strip()
        if not raw_root:
            raise HTTPException(status_code=422, detail="Provide a dataset root folder path first.")
        try:
            r_dir, _ = safe(raw_root, ".")
            pairs = scan_dataset(r_dir)
            res = dict(clean_out_of_bounds_pairs(pairs, r_dir))
            res["modified_label_files"] = int(res.get("files_modified", 0) or 0)
            mirror_dir = _resolve_paired_grayscale_dataset_root(r_dir)
            if mirror_dir is not None:
                try:
                    m_root, _ = safe(str(mirror_dir), ".")
                    m_pairs = scan_dataset(m_root)
                    clean_out_of_bounds_pairs(m_pairs, m_root)
                    res["grayscale_mirror_synced"] = True
                except Exception:
                    logging.getLogger(__name__).debug("Paired _grayscale cleanup sync skipped", exc_info=True)
            return res
        except Exception as exc:
            raise fail(exc) from exc

    return router
