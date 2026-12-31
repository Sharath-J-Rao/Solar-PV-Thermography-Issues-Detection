"""Full-orthomosaic untrained YOLOE-26 visual-prompt Pass-2 connector & layout-agnostic FP Gates A–C.

Design invariants (Rev 2.5 Sections 12 & 17.2):
- Zero ASGI/FastAPI imports (safe inside headless workers and standalone runners).
- Lazy model loading: 0 MB RAM/VRAM when disabled.
- Thermal visual prompts ONLY (never text prompts on thermal orthomosaics); rejects prompt-free `*-seg-pf.pt`.
- Full-raster sweep across valid non-NoData tiles with ZERO PV table/CAD mask preconditions.
- Layout-agnostic FP suppression via Gate A (competitive negative visual prompts),
  Gate B (GSD physical dimensions + self-discovered dominant site orientation `theta_site`),
  and Gate C (3x local rectilinear Sobel seam contrast & peer thermal step).
- Graceful skip (`yoloe_pass2_skipped`) whenever weights, Ultralytics `YOLOE`, or valid visual prompts are absent.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
import math
from pathlib import Path
from typing import Any, Callable

import numpy as np

from .config import load_class_map
from .defect_stitching import circular_mean_axis_rad
from .module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES, normalize_module_type
from .obb import OBBDetection, polygon_to_xywha, xywha_to_polygon

logger = logging.getLogger(__name__)

NEGATIVE_PROMPT_PREFIX = "neg_"
DEFAULT_NEGATIVE_CLASSES: tuple[str, ...] = (
    "neg_ground_track",
    "neg_scrub_shadow",
    "neg_rack_glare",
)
LINEAR_PHYSICAL_CLASSES: frozenset[str] = frozenset({
    "string_failure",
    "string_reverse_polarity",
    "tracker_malfunction",
    "table_disorientation",
    "combiner_box_offline",
})
SMALL_DEFECT_CLASSES: frozenset[str] = frozenset({
    "hotspot",
    "junction_box_hot",
    "partial_edge_cell_hot",
    "partial_interior_cell_hot",
    "full_edge_cell_hot",
    "full_interior_cell_hot",
    "center_brace_hot",
    "end_brace_hot",
})


DEFAULT_YOLOE_WEIGHTS_NAME: str = "yoloe-26s-seg.pt"
AUTO_DOWNLOADABLE_YOLOE_WEIGHTS: frozenset[str] = frozenset({
    "yoloe-26s-seg.pt",
    "yoloe-26m-seg.pt",
    "yoloe-26l-seg.pt",
    "yoloe-11s-seg.pt",
    "yoloe-11m-seg.pt",
    "yoloe-11l-seg.pt",
})
_YOLOE_RELEASE_BASE_URLS: tuple[str, ...] = (
    "https://github.com/ultralytics/assets/releases/download/v8.4.0",
    "https://github.com/ultralytics/assets/releases/download/v8.3.0",
)
_YOLOE_ALLOWED_DOWNLOAD_HOSTS: tuple[str, ...] = (
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
)


@dataclass(frozen=True)
class YOLOEPass2Config:
    """Configuration for untrained YOLOE-26 Visual-Prompt Pass-2 recovery."""

    enabled: bool = False
    weights_path: str | None = None
    prompt_manifest_path: str | None = None
    app_home: str | Path | None = None
    auto_download: bool = False
    conf_thresh: float = 0.18
    pass1_seed_min_conf: float = 0.75
    max_prompts_per_class: int = 5
    dedup_iou_thresh: float = 0.20
    dedup_containment_thresh: float = 0.55
    cross_tile_dedup_iou_thresh: float = 0.25
    cross_tile_dedup_containment_thresh: float = 0.55
    angle_tolerance_deg: float = 12.0
    min_linear_delta_t_c: float = 2.5
    tile_size: int = 1024
    tile_overlap: float = 0.15
    min_spot_delta_t_c: float = 4.0
    min_rectilinear_edge_contrast: float = 6.0
    device: str = "auto"
    module_type: str = "other"


@dataclass
class YOLOEPass2Result:
    """Structured output & audit telemetry from a YOLOE-26 Pass-2 sweep."""

    recoveries: list[dict[str, Any]] = field(default_factory=list)
    skipped: bool = False
    skip_reason: str | None = None
    warnings: list[str] = field(default_factory=list)
    raw_proposals: int = 0
    gate_a_rejected: int = 0
    gate_b_rejected: int = 0
    gate_c_rejected: int = 0
    dedup_rejected: int = 0
    pass1_dedup_rejected: int = 0
    cross_tile_dedup_rejected: int = 0
    geometry_rejected_count: int = 0
    dominant_site_angle_deg: float | None = None
    prompt_class_count: int = 0
    prompts_retained_count: int = 0
    prompts_dropped_count: int = 0
    resolved_weights_path: str | None = None
    auto_downloaded: bool = False
    model_inference_calls: int = 0  # Count only completed real-model predictions.


def _is_valid_torch_pt_file(path: Path) -> bool:
    """Verify path is a non-empty regular non-symlink PyTorch ZIP archive."""
    import zipfile as _zf
    from .filesystem import is_regular_nonsymlink_file

    if not is_regular_nonsymlink_file(path):
        return False
    try:
        if path.stat().st_size < 64:
            return False
        return bool(_zf.is_zipfile(path))
    except OSError:
        return False


def ensure_yoloe_weights(
    weights_path: str | Path | None = None,
    *,
    app_home: str | Path | None = None,
    auto_download: bool = True,
    download_fn: Callable[[str, Path], Path | str | None] | None = None,
) -> tuple[Path | None, str | None, bool]:
    """Resolve YOLOE visual-prompt weights locally or auto-download official `*-seg.pt` into `app_home/models/yoloe/`.

    Returns ``(resolved_path, error_code, was_downloaded)``.
    Prompt-free checkpoints (``*-seg-pf.pt``) are always rejected.
    Explicit directory-qualified missing paths return ``weights_file_not_found`` without silent substitution.
    """
    import os as _os
    from .core.filesystem import atomic_write_bytes
    from .core.http_client import download_https_binary_atomic
    from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file

    raw = str(weights_path or "").strip()
    if raw:
        cand = Path(raw).expanduser()
        name_low = cand.name.casefold()
        if name_low.endswith("-seg-pf.pt") or "-pf." in name_low:
            return None, "prompt_free_weights_not_allowed", False
        if cand.suffix.lower() != ".pt":
            return None, "invalid_weights_extension", False
        if cand.is_file() and not is_link_or_reparse_point(cand):
            return cand.resolve(), None, False
        has_dir_part = ("/" in raw) or ("\\" in raw) or (cand.parent != Path("."))
        if has_dir_part:
            return None, "weights_file_not_found", False
        model_name = cand.name
    else:
        model_name = DEFAULT_YOLOE_WEIGHTS_NAME

    if model_name.casefold() not in AUTO_DOWNLOADABLE_YOLOE_WEIGHTS:
        return None, "weights_file_not_found", False

    home_path = Path(app_home).expanduser().resolve() if app_home else Path.cwd().resolve()
    search_dirs = [
        home_path / "models" / "yoloe",
        home_path / "models",
        Path.cwd(),
    ]
    for sdir in search_dirs:
        existing = sdir / model_name
        if is_regular_nonsymlink_file(existing) and existing.stat().st_size > 0:
            return existing.resolve(), None, False

    if not auto_download:
        return None, "weights_file_not_found", False
    if _os.environ.get("SOLARPV_OFFLINE_MODE", "").strip() == "1":
        return None, "offline_mode_download_disabled", False

    dest_dir = home_path / "models" / "yoloe"
    dest_dir.mkdir(parents=True, exist_ok=True)
    if is_link_or_reparse_point(dest_dir):
        return None, "unsafe_models_directory", False
    dest_path = dest_dir / model_name

    if callable(download_fn):
        try:
            dl_out = download_fn(model_name, dest_path)
            resolved_dl = Path(dl_out).resolve() if dl_out else dest_path.resolve()
            if is_regular_nonsymlink_file(resolved_dl) and resolved_dl.stat().st_size > 0:
                return resolved_dl, None, True
            return None, "yoloe_auto_download_empty", False
        except Exception as exc:
            logger.warning("Injected YOLOE download failed for %s: %s", model_name, exc)
            return None, f"yoloe_auto_download_failed:{type(exc).__name__}", False

    last_err: Exception | None = None
    for base_url in _YOLOE_RELEASE_BASE_URLS:
        url = f"{base_url}/{model_name}"
        try:
            download_https_binary_atomic(
                url,
                dest_path,
                allowed_hosts=_YOLOE_ALLOWED_DOWNLOAD_HOSTS,
                timeout_seconds=180.0,
                max_bytes=512 * 1024 * 1024,
            )
            if _is_valid_torch_pt_file(dest_path):
                logger.info("Auto-downloaded YOLOE-26 visual-prompt weights to %s", dest_path)
                return dest_path.resolve(), None, True
            dest_path.unlink(missing_ok=True)
        except Exception as exc:
            last_err = exc
            logger.debug("YOLOE HTTPS download attempt failed for %s: %s", url, exc)

    try:
        from ultralytics.utils.downloads import attempt_download_asset  # type: ignore[import-not-found]
        ul_path = Path(str(attempt_download_asset(model_name))).expanduser()
        if _is_valid_torch_pt_file(ul_path):
            if ul_path.resolve() != dest_path.resolve():
                atomic_write_bytes(dest_path, ul_path.read_bytes())
                return dest_path.resolve(), None, True
            return ul_path.resolve(), None, True
    except Exception as exc:
        last_err = exc
        logger.warning("Ultralytics fallback YOLOE download failed for %s: %s", model_name, exc)

    err_tag = type(last_err).__name__ if last_err is not None else "DownloadError"
    return None, f"yoloe_auto_download_failed:{err_tag}", False


def validate_yoloe_weights_path(weights_path: str | Path | None) -> tuple[Path | None, str | None]:
    """Validate YOLOE visual-prompt checkpoint path; reject prompt-free `*-seg-pf.pt` models."""
    if not weights_path or not str(weights_path).strip():
        return None, "missing_weights_path"
    p = Path(str(weights_path).strip()).expanduser()
    name_low = p.name.casefold()
    if name_low.endswith("-seg-pf.pt") or "-pf." in name_low:
        return None, "prompt_free_weights_not_allowed"
    if not p.is_file():
        return None, "weights_file_not_found"
    if p.suffix.lower() != ".pt":
        return None, "invalid_weights_extension"
    return p.resolve(), None


def load_thermal_prompt_manifest(manifest_path: str | Path | None = None) -> dict[str, Any]:
    """Load the curated thermal prompt bank manifest safely."""
    default_path = Path(__file__).resolve().parents[1] / "reference" / "yoloe_thermal_prompts" / "manifest.json"
    candidate = Path(str(manifest_path)).expanduser() if manifest_path else default_path
    if not candidate.is_file():
        return {"negative_prompt_classes": [{"name": n} for n in DEFAULT_NEGATIVE_CLASSES], "technologies": {}}
    try:
        doc = json.loads(candidate.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        logger.debug("Unable to parse YOLOE thermal prompt manifest at %s", candidate, exc_info=True)
        return {}


def build_thermal_visual_prompts(
    pass1_detections: list[dict[str, Any] | OBBDetection],
    *,
    module_type: str = "other",
    min_conf: float = 0.75,
    max_per_class: int = 3,
    manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build sequential 0..K-1 thermal visual prompt index map from Pass-1 high-confidence detections + bank + Gate-A negatives."""
    cmap = load_class_map()
    try:
        norm_mt = normalize_module_type(module_type, allow_mixed=True)
    except Exception:
        norm_mt = "other"
    excluded_names = MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(norm_mt, frozenset())

    per_class_boxes: dict[int, list[tuple[float, float, float, list[float]]]] = {}
    for det in pass1_detections:
        raw_dt: Any = None
        if isinstance(det, OBBDetection):
            conf = float(det.confidence)
            c_idx = int(det.class_index)
            poly = det.polygon
            raw_dt = getattr(det, "delta_t_c", None)
        elif isinstance(det, dict):
            if det.get("excluded"):
                continue
            if str(det.get("review_status") or "").strip().casefold() == "rejected":
                continue
            if str(det.get("vlm_action") or "").strip().casefold() == "rejected_fp":
                continue
            conf = float(det.get("confidence") or 0.0)
            c_idx = int(det.get("class_index", -1))
            poly = det.get("polygon") or ()
            raw_dt = det.get("delta_t_c") if det.get("delta_t_c") is not None else det.get("delta_t")
        else:
            continue
        if not math.isfinite(conf) or conf < float(min_conf) or not (0 <= c_idx < 41):
            continue
        cname = str(cmap.model_class(c_idx)["name"])
        if cname in excluded_names:
            continue
        pts = np.asarray(poly, dtype=np.float64).reshape(-1, 2) if len(poly) >= 3 else np.empty((0, 2))
        if len(pts) < 3 or not np.isfinite(pts).all():
            continue
        x0, y0 = float(pts[:, 0].min()), float(pts[:, 1].min())
        x1, y1 = float(pts[:, 0].max()), float(pts[:, 1].max())
        bw, bh = x1 - x0, y1 - y0
        if bw < 2.0 or bh < 2.0:
            continue
        aspect = max(bw, bh) / max(1e-6, min(bw, bh))
        if cname not in LINEAR_PHYSICAL_CLASSES and aspect > 40.0:
            continue
        # Priority 1: Composite exemplar quality score (confidence + radiometric ΔT bonus, penalizing weak thermal spots).
        quality = conf
        if raw_dt is not None and not isinstance(raw_dt, bool):
            try:
                dt_val = float(raw_dt)
                if math.isfinite(dt_val):
                    if dt_val >= 4.0:
                        quality += 0.08 * min(1.0, dt_val / 20.0)
                    elif cname in SMALL_DEFECT_CLASSES and dt_val < 2.0:
                        quality -= 0.10
            except (TypeError, ValueError):
                logging.getLogger(__name__).debug("Ignored non-numeric exemplar delta_t", exc_info=True)
        cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
        per_class_boxes.setdefault(c_idx, []).append((quality, cx, cy, [x0, y0, x1, y1]))

    bboxes: list[list[float]] = []
    cls_ids: list[int] = []
    prompt_id_to_taxonomy: dict[int, dict[str, Any]] = {}
    next_pid = 0
    k_limit = max(1, min(12, int(max_per_class)))

    for c_idx in sorted(per_class_boxes):
        cands = sorted(per_class_boxes[c_idx], key=lambda item: item[0], reverse=True)
        if len(cands) <= k_limit:
            chosen = cands
        else:
            # Quality-weighted farthest-point spatial dispersion across the site
            xs = [c[1] for c in cands]
            ys = [c[2] for c in cands]
            span_diag = max(1.0, math.hypot(max(xs) - min(xs), max(ys) - min(ys)))
            chosen = [cands[0]]
            remaining = list(cands[1:])
            while len(chosen) < k_limit and remaining:
                best_i = 0
                best_val = -1e9
                for r_idx, (q_score, rx, ry, _box) in enumerate(remaining):
                    min_d = min(math.hypot(rx - sx_c, ry - sy_c) for _, sx_c, sy_c, _ in chosen)
                    disp_norm = min(1.0, min_d / max(32.0, 0.25 * span_diag))
                    combined = q_score * (0.65 + 0.35 * disp_norm)
                    if combined > best_val:
                        best_val = combined
                        best_i = r_idx
                chosen.append(remaining.pop(best_i))
        info = cmap.model_class(c_idx)
        prompt_id_to_taxonomy[next_pid] = {
            "is_negative": False,
            "class_index": c_idx,
            "class_id": int(info["class_id"]),
            "class_name": str(info["name"]),
        }
        for _, _, _, box_xyxy in chosen:
            bboxes.append(box_xyxy)
            cls_ids.append(next_pid)
        next_pid += 1

    # Append Gate-A competitive negative prompt class descriptors from manifest
    mf = manifest if isinstance(manifest, dict) else {}
    neg_entries = mf.get("negative_prompt_classes") or [{"name": n} for n in DEFAULT_NEGATIVE_CLASSES]
    for neg in neg_entries:
        neg_name = str(neg.get("name") or "") if isinstance(neg, dict) else str(neg)
        if not neg_name:
            continue
        if not neg_name.startswith(NEGATIVE_PROMPT_PREFIX):
            neg_name = NEGATIVE_PROMPT_PREFIX + neg_name
        prompt_id_to_taxonomy[next_pid] = {
            "is_negative": True,
            "class_index": -1,
            "class_id": -1,
            "class_name": neg_name,
        }
        next_pid += 1

    return {
        "bboxes": bboxes,
        "cls": cls_ids,
        "prompt_map": prompt_id_to_taxonomy,
        "positive_class_count": sum(1 for v in prompt_id_to_taxonomy.values() if not v["is_negative"]),
        "negative_class_count": sum(1 for v in prompt_id_to_taxonomy.values() if v["is_negative"]),
    }


def mask_polygon_to_obb_corners(
    mask_xy: Any,
    *,
    width: int | None = None,
    height: int | None = None,
    min_area_px: float = 9.0,
) -> tuple[tuple[float, float], ...] | None:
    """Convert an arbitrary segmentation polygon into a finite 4-corner OBB via convex-hull `polygon_to_xywha`."""
    from shapely.geometry import Polygon as _ShpPolygon

    pts = np.asarray(mask_xy, dtype=np.float64).reshape(-1, 2)
    if len(pts) < 3 or not np.isfinite(pts).all():
        return None
    poly = _ShpPolygon([(float(x), float(y)) for x, y in pts])
    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.is_empty or float(poly.area) < float(min_area_px):
        return None
    hull = poly.convex_hull
    if hull.geom_type != "Polygon" or float(hull.area) < float(min_area_px):
        return None
    hull_coords = [(float(x), float(y)) for x, y in list(hull.exterior.coords)[:-1]]
    if len(hull_coords) < 3:
        return None
    try:
        cx, cy, w_box, h_box, angle = polygon_to_xywha(hull_coords)
        if not all(math.isfinite(v) for v in (cx, cy, w_box, h_box, angle)) or w_box <= 1.0 or h_box <= 1.0:
            return None
        obb_area = float(w_box) * float(h_box)
        if obb_area < float(min_area_px):
            return None
        # Priority 3: Reject hollow/noisy L- or U-shaped masks whose OBB inflates far beyond actual mask area,
        # extreme needle-like aspect ratios (>60:1), or giant hallucinations covering >45% of a large orthomosaic.
        if (float(poly.area) / max(1e-6, obb_area)) < 0.22:
            return None
        if (max(w_box, h_box) / max(1e-6, min(w_box, h_box))) > 60.0:
            return None
        if width is not None and height is not None and width >= 512 and height >= 512:
            if obb_area > 0.45 * float(width) * float(height):
                return None
        corners = xywha_to_polygon(cx, cy, w_box, h_box, angle)
    except Exception:
        logging.getLogger(__name__).debug("YOLOE hull-to-OBB conversion failed", exc_info=True)
        return None
    if width is not None and height is not None and width > 0 and height > 0:
        fw, fh = float(width), float(height)
        corners = tuple((min(fw, max(0.0, float(x))), min(fh, max(0.0, float(y)))) for x, y in corners)
        clamped_poly = _ShpPolygon(corners)
        if not clamped_poly.is_valid:
            clamped_poly = clamped_poly.buffer(0)
        if clamped_poly.is_empty or float(clamped_poly.area) < float(min_area_px):
            return None
    return corners


def estimate_dominant_site_angle_rad(
    pass1_detections: list[dict[str, Any] | OBBDetection],
    *,
    min_conf: float = 0.50,
) -> float | None:
    """Gate B helper: Discover site PV row orientation `theta_site` in [0, pi) from Pass-1 OBBs via doubled-angle vector space."""
    angles: list[float] = []
    weights: list[float] = []
    for det in pass1_detections:
        if isinstance(det, OBBDetection):
            conf = float(det.confidence)
            poly = det.polygon
        elif isinstance(det, dict):
            if det.get("excluded"):
                continue
            conf = float(det.get("confidence") or 0.0)
            poly = det.get("polygon") or ()
        else:
            continue
        if not math.isfinite(conf) or conf < float(min_conf) or len(poly) < 3:
            continue
        try:
            _, _, w_box, h_box, ang = polygon_to_xywha(poly)
        except Exception:
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/yoloe_pass2.py:275", exc_info=True)
            continue
        if not (math.isfinite(w_box) and math.isfinite(h_box) and math.isfinite(ang)):
            continue
        aspect = max(w_box, h_box) / max(1e-6, min(w_box, h_box))
        if aspect < 1.15:
            continue
        angles.append(float(ang) % math.pi)
        weights.append(max(1.0, float(w_box * h_box)) * conf)
    if not angles:
        return None
    return circular_mean_axis_rad(angles, weights)


def _orientation_deviation_mod90_deg(angle_a_rad: float, angle_b_rad: float) -> float:
    """Angular distance modulo 90 degrees (allows modules and perpendicular strings/substrings)."""
    diff_deg = abs(math.degrees(angle_a_rad - angle_b_rad)) % 90.0
    return min(diff_deg, 90.0 - diff_deg)


def filter_gate_a_negative_prompts(proposal: dict[str, Any]) -> bool:
    """Gate A: Reject proposals matched to competitive negative terrain/glare prompt classes."""
    if bool(proposal.get("is_negative", False)):
        return False
    cname = str(proposal.get("class_name") or "").strip().casefold()
    if not cname or cname.startswith(NEGATIVE_PROMPT_PREFIX):
        return False
    neg_score = proposal.get("best_negative_score")
    conf = float(proposal.get("confidence") or 0.0)
    if neg_score is not None and math.isfinite(float(neg_score)) and float(neg_score) >= conf:
        return False
    return True


def filter_gate_b_gsd_and_orientation(
    proposal: dict[str, Any],
    *,
    gsd_m_per_px: float | None,
    theta_site_rad: float | None,
    angle_tolerance_deg: float = 12.0,
) -> bool:
    """Gate B: Enforce GSD physical bounds and +/-12 deg (mod 90 deg) dominant site orientation consensus."""
    poly = proposal.get("polygon")
    if poly is None:
        poly = ()
    if len(poly) < 3:
        return False
    try:
        _, _, w_px, h_px, ang_rad = polygon_to_xywha(poly)
    except Exception:
        return False
    if not all(math.isfinite(v) for v in (w_px, h_px, ang_rad)) or w_px <= 1.0 or h_px <= 1.0:
        return False

    long_px = max(w_px, h_px)
    short_px = min(w_px, h_px)
    aspect = long_px / max(1e-6, short_px)
    cname = str(proposal.get("class_name") or "").strip().casefold()

    # Orientation consensus for non-square elongated shapes (aspect >= 1.35)
    if theta_site_rad is not None and aspect >= 1.35:
        dev_deg = _orientation_deviation_mod90_deg(ang_rad % math.pi, theta_site_rad % math.pi)
        if dev_deg > float(angle_tolerance_deg):
            return False

    # GSD-scaled physical size sanity bounds (rejects single-pixel thermal noise and huge desert mounds)
    if gsd_m_per_px is not None and math.isfinite(float(gsd_m_per_px)) and float(gsd_m_per_px) > 0.0:
        g = float(gsd_m_per_px)
        area_m2 = (w_px * g) * (h_px * g)
        if cname in LINEAR_PHYSICAL_CLASSES:
            if area_m2 < 1.0 or area_m2 > 2500.0 or aspect < 1.8:
                return False
        elif cname in SMALL_DEFECT_CLASSES:
            if area_m2 < 0.005 or area_m2 > 25.0 or aspect > 12.0:
                return False
        else:
            if area_m2 < 0.05 or area_m2 > 120.0 or aspect > 18.0:
                return False
    return True


def filter_gate_c_rectilinear_seam_and_contrast(
    proposal: dict[str, Any],
    *,
    image_rgb: np.ndarray | None = None,
    celsius_map: np.ndarray | None = None,
    min_linear_delta_t_c: float = 2.5,
    min_spot_delta_t_c: float = 4.0,
    min_edge_contrast: float = 6.0,
) -> bool:
    """Gate C: Check 3x local context patch for sharp rectilinear seam contrast & peer thermal step (rejecting diffuse soil)."""
    cname = str(proposal.get("class_name") or "").strip().casefold()
    min_dt = float(min_linear_delta_t_c if cname in LINEAR_PHYSICAL_CLASSES else min_spot_delta_t_c)

    # 1. Explicit radiometric peer-contrast check when Celsius array or measured delta_t_c is available
    delta_t = proposal.get("delta_t_c")
    if delta_t is not None and math.isfinite(float(delta_t)):
        if abs(float(delta_t)) < min_dt:
            return False

    poly = proposal.get("polygon") or ()
    if len(poly) < 3:
        return False
    pts = np.asarray(poly, dtype=np.float64).reshape(-1, 2)
    if not np.isfinite(pts).all():
        return False
    bx0, by0 = float(pts[:, 0].min()), float(pts[:, 1].min())
    bx1, by1 = float(pts[:, 0].max()), float(pts[:, 1].max())
    bw = max(2.0, bx1 - bx0)
    bh = max(2.0, by1 - by0)

    if isinstance(celsius_map, np.ndarray) and celsius_map.ndim == 2 and delta_t is None:
        h_img, w_img = celsius_map.shape
        ix0, iy0 = max(0, int(math.floor(bx0))), max(0, int(math.floor(by0)))
        ix1, iy1 = min(w_img, int(math.ceil(bx1))), min(h_img, int(math.ceil(by1)))
        ox0, oy0 = max(0, int(math.floor(bx0 - bw))), max(0, int(math.floor(by0 - bh)))
        ox1, oy1 = min(w_img, int(math.ceil(bx1 + bw))), min(h_img, int(math.ceil(by1 + bh)))
        inner = celsius_map[iy0:iy1, ix0:ix1]
        outer = celsius_map[oy0:oy1, ox0:ox1]
        in_valid = inner[np.isfinite(inner)]
        out_valid = outer[np.isfinite(outer)]
        if in_valid.size >= 3 and out_valid.size >= 10:
            step_c = float(np.percentile(in_valid, 95) - np.median(out_valid))
            if abs(step_c) < min_dt:
                return False

    # 2. Local boundary-ring rectilinear gradient sharpness check (measures step edge at candidate perimeter vs diffuse soil)
    if isinstance(image_rgb, np.ndarray) and image_rgb.ndim >= 2:
        h_img, w_img = image_rgb.shape[:2]
        pad_x = max(3, int(round(bw * 0.25)))
        pad_y = max(3, int(round(bh * 0.25)))
        ox0, oy0 = max(0, int(math.floor(bx0)) - pad_x), max(0, int(math.floor(by0)) - pad_y)
        ox1, oy1 = min(w_img, int(math.ceil(bx1)) + pad_x), min(h_img, int(math.ceil(by1)) + pad_y)
        patch = image_rgb[oy0:oy1, ox0:ox1]
        if patch.shape[0] >= 4 and patch.shape[1] >= 4:
            if patch.ndim == 3:
                gray = (0.299 * patch[..., 0].astype(np.float32)
                        + 0.587 * patch[..., 1].astype(np.float32)
                        + 0.114 * patch[..., 2].astype(np.float32))
            else:
                gray = patch.astype(np.float32)
            gx = np.abs(np.diff(gray, axis=1))
            gy = np.abs(np.diff(gray, axis=0))
            # Compare boundary-region 98th percentile step gradient (captures sharp module/cell edges even on clean backgrounds)
            edge_step = max(float(np.percentile(gx, 98)) if gx.size else 0.0,
                            float(np.percentile(gy, 98)) if gy.size else 0.0)
            if edge_step < float(min_edge_contrast):
                return False
    return True


def _is_duplicate_of_pass1(
    cand_poly: tuple[tuple[float, float], ...],
    pass1_polys: list[Any],
    *,
    iou_thresh: float = 0.20,
    containment_thresh: float = 0.55,
) -> bool:
    from shapely.geometry import Polygon as _ShpPolygon

    c_poly = _ShpPolygon(cand_poly)
    if not c_poly.is_valid:
        c_poly = c_poly.buffer(0)
    c_area = float(getattr(c_poly, "area", 0.0) or 0.0)
    if c_area <= 0.0:
        return True
    for p1_poly in pass1_polys:
        if p1_poly is None:
            continue
        if not c_poly.intersects(p1_poly):
            continue
        inter = float(c_poly.intersection(p1_poly).area)
        if inter <= 0.0:
            continue
        p1_area = float(getattr(p1_poly, "area", 0.0) or 0.0)
        union = c_area + p1_area - inter
        iou = inter / union if union > 0.0 else 0.0
        min_a = min(c_area, p1_area)
        containment = inter / min_a if min_a > 0.0 else 0.0
        if iou >= iou_thresh or containment >= containment_thresh:
            return True
    return False


def _is_duplicate_of_accepted_recoveries(
    cand_poly: Any,
    cand_class_idx: int,
    accepted_polys: list[tuple[Any, int]],
    *,
    iou_thresh: float = 0.25,
    containment_thresh: float = 0.55,
    cross_class_iou_thresh: float = 0.45,
) -> bool:
    """Global cross-tile deduplication across surviving YOLOE Pass-2 proposals (highest-confidence wins)."""
    c_area = float(getattr(cand_poly, "area", 0.0) or 0.0)
    if c_area <= 0.0:
        return True
    for acc_poly, acc_cls in accepted_polys:
        if acc_poly is None or not cand_poly.intersects(acc_poly):
            continue
        inter = float(cand_poly.intersection(acc_poly).area)
        if inter <= 0.0:
            continue
        a_area = float(getattr(acc_poly, "area", 0.0) or 0.0)
        union = c_area + a_area - inter
        iou = inter / union if union > 0.0 else 0.0
        min_a = min(c_area, a_area)
        containment = inter / min_a if min_a > 0.0 else 0.0
        if int(acc_cls) == int(cand_class_idx):
            if iou >= iou_thresh or containment >= containment_thresh:
                return True
        elif iou >= cross_class_iou_thresh:
            return True
    return False


def evaluate_yoloe_recovery_metrics(
    pass1_detections: list[dict[str, Any] | OBBDetection],
    yoloe_recoveries: list[dict[str, Any] | OBBDetection],
    ground_truth_detections: list[dict[str, Any] | OBBDetection],
    *,
    iou_thresh: float = 0.20,
    containment_thresh: float = 0.55,
    match_same_class: bool = False,
) -> dict[str, Any]:
    """Priority 6: Measure YOLOE-26 Recovery Recall and genuine-defect / false-positive rates against ground truth.

    Recovery Recall = (Previously missed GT defects recovered by YOLOE) / (All previously missed GT defects).
    """
    from shapely.geometry import Polygon as _ShpPolygon

    cmap = load_class_map()

    def _to_entries(rows: list[Any]) -> list[tuple[Any, int, str]]:
        parsed: list[tuple[Any, int, str]] = []
        for row in rows or []:
            if isinstance(row, OBBDetection):
                pts, c_idx = row.polygon, int(row.class_index)
                c_name = str((cmap.model_by_index.get(c_idx) or {}).get("name") or f"class_{c_idx}")
            elif isinstance(row, dict):
                if row.get("excluded"):
                    continue
                pts = row.get("polygon") or (row.get("geometry") or {}).get("polygon") or ()
                try:
                    raw_class = row.get("class_index", row.get("model_index", -1))
                    c_idx = int(raw_class if raw_class is not None else -1)
                except (TypeError, ValueError, OverflowError):
                    continue
                c_name = str(row.get("class_name") or (cmap.model_by_index.get(c_idx) or {}).get("name") or f"class_{c_idx}")
            elif isinstance(row, tuple) and len(row) >= 2:
                poly_obj = row[0]
                c_idx = int(row[1])
                c_name = str(row[2]) if len(row) >= 3 else f"class_{c_idx}"
                if poly_obj is not None and not getattr(poly_obj, "is_empty", True) and float(getattr(poly_obj, "area", 0.0) or 0.0) > 0.0:
                    parsed.append((poly_obj, c_idx, c_name))
                continue
            else:
                continue
            if len(pts) < 3:
                continue
            poly = _ShpPolygon([(float(x), float(y)) for x, y in pts])
            if not poly.is_valid:
                poly = poly.buffer(0)
            if not poly.is_empty and float(poly.area) > 0.0:
                parsed.append((poly, c_idx, c_name))
        return parsed

    def _overlaps(p_a: Any, p_b: Any) -> bool:
        if not p_a.intersects(p_b):
            return False
        inter = float(p_a.intersection(p_b).area)
        if inter <= 0.0:
            return False
        a_a, a_b = float(p_a.area), float(p_b.area)
        union = a_a + a_b - inter
        iou = inter / union if union > 0.0 else 0.0
        min_a = min(a_a, a_b)
        cont = inter / min_a if min_a > 0.0 else 0.0
        return iou >= iou_thresh or cont >= containment_thresh

    gt_list = _to_entries(ground_truth_detections)
    p1_list = _to_entries(pass1_detections)
    y_list = _to_entries(yoloe_recoveries)

    p1_matched_gt: set[int] = set()
    for gi, (g_poly, g_cls, _gn) in enumerate(gt_list):
        for p_poly, p_cls, _pn in p1_list:
            if match_same_class and p_cls != g_cls:
                continue
            if _overlaps(g_poly, p_poly):
                p1_matched_gt.add(gi)
                break

    missed_gt_indices = [gi for gi in range(len(gt_list)) if gi not in p1_matched_gt]
    missed_gt_set = set(missed_gt_indices)
    recovered_missed_gt: set[int] = set()
    yoloe_genuine = 0
    yoloe_dup_p1_gt = 0
    yoloe_fp = 0
    per_class: dict[str, dict[str, int]] = {}

    def _cls_bucket(cname: str) -> dict[str, int]:
        return per_class.setdefault(cname or "unknown", {
            "previously_missed": 0,
            "recovered_missed": 0,
            "yoloe_total": 0,
            "yoloe_genuine": 0,
            "yoloe_false_positive": 0,
        })

    for gi in missed_gt_indices:
        _cls_bucket(gt_list[gi][2])["previously_missed"] += 1

    for y_poly, y_cls, y_name in y_list:
        bkt = _cls_bucket(y_name)
        bkt["yoloe_total"] += 1
        matched_missed = None
        for gi in missed_gt_indices:
            g_poly, g_cls, _gn = gt_list[gi]
            if match_same_class and y_cls != g_cls:
                continue
            if _overlaps(y_poly, g_poly):
                matched_missed = gi
                break
        if matched_missed is not None:
            yoloe_genuine += 1
            bkt["yoloe_genuine"] += 1
            if matched_missed not in recovered_missed_gt:
                recovered_missed_gt.add(matched_missed)
                _cls_bucket(gt_list[matched_missed][2])["recovered_missed"] += 1
            continue
        matched_p1 = False
        for gi in p1_matched_gt:
            g_poly, g_cls, _gn = gt_list[gi]
            if match_same_class and y_cls != g_cls:
                continue
            if _overlaps(y_poly, g_poly):
                matched_p1 = True
                break
        if matched_p1:
            yoloe_dup_p1_gt += 1
        else:
            yoloe_fp += 1
            bkt["yoloe_false_positive"] += 1

    total_gt = len(gt_list)
    prev_missed_n = len(missed_gt_set)
    rec_missed_n = len(recovered_missed_gt)
    y_total_n = len(y_list)
    pass1_recall = round(len(p1_matched_gt) / total_gt, 4) if total_gt > 0 else None
    combined_recall = round((len(p1_matched_gt) + rec_missed_n) / total_gt, 4) if total_gt > 0 else None
    recovery_recall = round(rec_missed_n / prev_missed_n, 4) if prev_missed_n > 0 else None
    genuine_rate = round(yoloe_genuine / y_total_n, 4) if y_total_n > 0 else None
    fp_rate = round(yoloe_fp / y_total_n, 4) if y_total_n > 0 else None

    return {
        "total_ground_truth": total_gt,
        "pass1_matched_gt": len(p1_matched_gt),
        "previously_missed_gt": prev_missed_n,
        "yoloe_recovered_missed_gt": rec_missed_n,
        "recovery_recall": recovery_recall,
        "pass1_recall": pass1_recall,
        "combined_recall": combined_recall,
        "recall_gain": round((combined_recall - pass1_recall), 4) if (combined_recall is not None and pass1_recall is not None) else None,
        "yoloe_total_recoveries": y_total_n,
        "yoloe_genuine_defects": yoloe_genuine,
        "yoloe_duplicate_of_pass1_gt": yoloe_dup_p1_gt,
        "yoloe_false_positives": yoloe_fp,
        "yoloe_genuine_defect_rate": genuine_rate,
        "yoloe_false_positive_rate": fp_rate,
        "per_class": per_class,
    }


class YOLOEPass2Connector:
    """Lazy-loaded full-orthomosaic untrained YOLOE-26 Visual-Prompt Pass-2 Connector."""

    def __init__(
        self,
        config: YOLOEPass2Config,
        *,
        predictor_fn: Callable[[np.ndarray, dict[str, Any]], list[dict[str, Any]]] | None = None,
    ) -> None:
        self.config = config
        self._predictor_fn = predictor_fn
        self._model: Any = None
        self._resolved_weights_path: Path | None = None

    def run_on_orthomosaic(
        self,
        *,
        pass1_detections: list[dict[str, Any] | OBBDetection],
        image_rgb: np.ndarray | None = None,
        asset_path: str | Path | None = None,
        celsius_map: np.ndarray | None = None,
        gsd_m_per_px: float | None = None,
        width: int | None = None,
        height: int | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> YOLOEPass2Result:
        """Sweep full valid orthomosaic with visual-prompt YOLOE-26 and apply Gates A, B, C + Pass-1 dedup."""
        out = YOLOEPass2Result()
        self._model_inference_calls = 0  # Reset for each asset.
        self._cancel_check = cancel_check
        if not self.config.enabled:
            out.skipped = True
            out.skip_reason = "disabled"
            return out

        if self._predictor_fn is None:
            if self.config.auto_download:
                w_path, w_err, was_dl = ensure_yoloe_weights(
                    self.config.weights_path,
                    app_home=self.config.app_home,
                    auto_download=True,
                )
                out.auto_downloaded = bool(was_dl)
            else:
                w_path, w_err = validate_yoloe_weights_path(self.config.weights_path)
            if w_err is not None or w_path is None:
                out.skipped = True
                out.skip_reason = w_err or "missing_weights"
                out.warnings.append(f"yoloe_pass2_skipped:{out.skip_reason}")
                return out
            self._resolved_weights_path = w_path
            out.resolved_weights_path = str(w_path)
            try:
                from ultralytics import YOLOE  # type: ignore[import-not-found]
                from ultralytics.models.yolo.yoloe import YOLOEVPSegPredictor  # type: ignore[import-not-found]
            except Exception as exc:
                out.skipped = True
                out.skip_reason = f"ultralytics_yoloe_unavailable:{type(exc).__name__}"
                out.warnings.append(f"yoloe_pass2_skipped:{out.skip_reason}")
                return out
            _ = (YOLOE, YOLOEVPSegPredictor)

        manifest = load_thermal_prompt_manifest(self.config.prompt_manifest_path)
        prompts = build_thermal_visual_prompts(
            pass1_detections,
            module_type=self.config.module_type,
            min_conf=self.config.pass1_seed_min_conf,
            max_per_class=self.config.max_prompts_per_class,
            manifest=manifest,
        )
        out.prompt_class_count = int(prompts["positive_class_count"])
        if out.prompt_class_count == 0 or len(prompts.get("bboxes") or ()) == 0:
            out.skipped = True
            out.skip_reason = "no_valid_thermal_visual_prompts"
            out.warnings.append("yoloe_pass2_skipped:no_valid_thermal_visual_prompts")
            return out

        has_mem_image = isinstance(image_rgb, np.ndarray) and image_rgb.size > 0
        has_disk_asset = bool(asset_path and Path(asset_path).is_file())
        if not has_mem_image and not has_disk_asset:
            out.skipped = True
            out.skip_reason = "missing_orthomosaic_image"
            out.warnings.append("yoloe_pass2_skipped:missing_orthomosaic_image")
            return out

        if has_mem_image and int(np.count_nonzero(image_rgb)) == 0:
            out.skipped = True
            out.skip_reason = "blank_nodata_raster"
            out.warnings.append("yoloe_pass2_skipped:blank_nodata_raster")
            return out

        theta_site = estimate_dominant_site_angle_rad(pass1_detections)
        out.dominant_site_angle_deg = round(math.degrees(theta_site), 2) if theta_site is not None else None

        _raw_p_boxes = prompts.get("bboxes")
        total_prompts = len(_raw_p_boxes) if _raw_p_boxes is not None else 0
        out.prompts_retained_count = total_prompts
        out.prompts_dropped_count = 0
        try:
            if has_mem_image:
                img_h, img_w = int(height or image_rgb.shape[0]), int(width or image_rgb.shape[1])
                if self._predictor_fn is not None:
                    raw_proposals = self._predictor_fn(image_rgb, prompts) or []
                else:
                    raw_proposals = self._run_ultralytics_yoloe_tiled(image_rgb, prompts)
            else:
                raw_proposals, img_w, img_h, retained_n, dropped_n = self._run_disk_tiled_yoloe(
                    Path(asset_path), prompts, width=width, height=height
                )
                out.prompts_retained_count = retained_n
                out.prompts_dropped_count = dropped_n
                if img_w <= 0 or img_h <= 0:
                    out.skipped = True
                    out.skip_reason = "disk_tile_reader_unavailable"
                    out.warnings.append("yoloe_pass2_skipped:disk_tile_reader_unavailable")
                    return out
        finally:
            out.model_inference_calls = self._model_inference_calls
            self._release_model_vram()
            self._cancel_check = None

        from shapely.geometry import Polygon as _ShpPolygon

        from shapely.strtree import STRtree
        pass1_polys = []
        for det in pass1_detections:
            poly_pts = det.polygon if isinstance(det, OBBDetection) else (det.get("polygon") or ())
            if len(poly_pts) >= 3:
                p = _ShpPolygon([(float(x), float(y)) for x, y in poly_pts])
                if not p.is_valid:
                    p = p.buffer(0)
                if not p.is_empty and p.area > 0:
                    pass1_polys.append(p)

        pass1_tree = STRtree(pass1_polys) if pass1_polys else None
        cmap = load_class_map()
        try:
            norm_mt = normalize_module_type(self.config.module_type, allow_mixed=True)
        except Exception:
            norm_mt = "other"
        excluded_names = MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(norm_mt, frozenset())
        prompt_map = prompts["prompt_map"]

        # Priority 4: Sort raw proposals by descending confidence so global cross-tile deduplication keeps the strongest recovery.
        sorted_proposals = sorted(
            (r for r in raw_proposals if isinstance(r, dict)),
            key=lambda r: float(r.get("confidence") or 0.0) if math.isfinite(float(r.get("confidence") or 0.0)) else -1.0,
            reverse=True,
        )
        accepted_recovery_polys: list[tuple[Any, int]] = []

        for raw in sorted_proposals:
            out.raw_proposals += 1
            conf = float(raw.get("confidence") or 0.0)
            if not math.isfinite(conf) or conf < float(self.config.conf_thresh):
                continue

            # Map object prompt index -> HelioRise 41-class taxonomy (or Gate-A negative prompt)
            pid = raw.get("prompt_cls")
            mapped_meta = prompt_map.get(int(pid)) if (pid is not None and not isinstance(pid, bool)) else None
            cand = dict(raw)
            if mapped_meta is not None:
                cand["is_negative"] = bool(mapped_meta["is_negative"])
                cand["class_index"] = int(mapped_meta["class_index"])
                cand["class_id"] = int(mapped_meta["class_id"])
                cand["class_name"] = str(mapped_meta["class_name"])
            elif cand.get("class_index") is not None and 0 <= int(cand["class_index"]) < 41:
                info = cmap.model_class(int(cand["class_index"]))
                cand["class_id"] = int(info["class_id"])
                cand["class_name"] = str(info["name"])

            # Gate A: Competitive Negative Visual Prompts
            if not filter_gate_a_negative_prompts(cand):
                out.gate_a_rejected += 1
                continue

            # Technology taxonomy guard
            if str(cand.get("class_name") or "") in excluded_names:
                out.gate_a_rejected += 1
                continue

            # Convert mask polygon -> 4-corner OBB via convex hull
            mask_xy = cand.get("mask_xy")
            if mask_xy is None or (hasattr(mask_xy, "__len__") and len(mask_xy) == 0):
                mask_xy = cand.get("polygon")
            obb_corners = mask_polygon_to_obb_corners(mask_xy, width=img_w, height=img_h)
            if obb_corners is None:
                out.geometry_rejected_count += 1
                continue
            cand["polygon"] = [[float(x), float(y)] for x, y in obb_corners]

            # Spatial index returns only overlapping envelopes; exact IoU gates are unchanged.
            nearby = pass1_tree.query(_ShpPolygon(obb_corners)) if pass1_tree is not None else []
            nearby_polys = [pass1_polys[int(p)] if isinstance(p, (int, np.integer)) else p for p in nearby]
            if _is_duplicate_of_pass1(
                obb_corners,
                nearby_polys,
                iou_thresh=self.config.dedup_iou_thresh,
                containment_thresh=self.config.dedup_containment_thresh,
            ):
                out.pass1_dedup_rejected += 1
                out.dedup_rejected += 1
                continue

            # Gate B: GSD physical bounds & dominant site row orientation
            if not filter_gate_b_gsd_and_orientation(
                cand,
                gsd_m_per_px=gsd_m_per_px,
                theta_site_rad=theta_site,
                angle_tolerance_deg=self.config.angle_tolerance_deg,
            ):
                out.gate_b_rejected += 1
                continue

            # F-03: Gate C parity across BOTH in-memory and disk-streamed orthomosaics.
            disk_gate_c_rgb = cand.pop("_disk_gate_c_rgb_passed", None)
            if disk_gate_c_rgb is False:
                out.gate_c_rejected += 1
                continue
            has_explicit_dt = cand.get("delta_t_c") is not None
            if (has_mem_image or celsius_map is not None or has_explicit_dt) and not filter_gate_c_rectilinear_seam_and_contrast(
                cand,
                image_rgb=image_rgb,
                celsius_map=celsius_map,
                min_linear_delta_t_c=self.config.min_linear_delta_t_c,
                min_spot_delta_t_c=self.config.min_spot_delta_t_c,
                min_edge_contrast=self.config.min_rectilinear_edge_contrast,
            ):
                out.gate_c_rejected += 1
                continue

            # Priority 4: Global cross-tile deduplication across accepted YOLOE Pass-2 recoveries.
            cand_shp = _ShpPolygon(obb_corners)
            if not cand_shp.is_valid:
                cand_shp = cand_shp.buffer(0)
            if _is_duplicate_of_accepted_recoveries(
                cand_shp,
                int(cand["class_index"]),
                accepted_recovery_polys,
                iou_thresh=self.config.cross_tile_dedup_iou_thresh,
                containment_thresh=self.config.cross_tile_dedup_containment_thresh,
            ):
                out.cross_tile_dedup_rejected += 1
                out.dedup_rejected += 1
                continue

            accepted_recovery_polys.append((cand_shp, int(cand["class_index"])))
            cand["confidence"] = round(max(0.0, min(1.0, conf)), 4)
            cand["detection_source"] = "yoloe_pass2"
            cand["review_status"] = "needs_review"
            cand["yolo_original_class_index"] = int(cand["class_index"])
            cand["yolo_original_class_name"] = str(cand["class_name"])
            # The dense segmentation mask is temporary; only the final OBB is persisted.
            cand.pop("mask_xy", None)
            out.recoveries.append(cand)

        return out

    def _release_model_vram(self) -> None:
        """Release cached YOLOE predictor tensors and CUDA VRAM cleanly (CBF-08)."""
        if getattr(self, "_model", None) is not None:
            self._model = None
            import gc
            gc.collect()
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                logger.debug("Optional torch.cuda.empty_cache() skipped in YOLOEPass2Connector", exc_info=True)

    def _iter_tile_windows(self, width: int, height: int) -> list[tuple[int, int, int, int]]:
        """Generate overlapping tile windows (`tile_size x tile_size`) covering the full orthomosaic."""
        ts = max(256, int(self.config.tile_size or 1024))
        ov = max(0.0, min(0.5, float(self.config.tile_overlap or 0.15)))
        if width <= ts and height <= ts:
            return [(0, 0, width, height)]
        step = max(64, int(round(ts * (1.0 - ov))))

        def _starts(length: int) -> list[int]:
            if length <= ts:
                return [0]
            out_s = [0]
            while out_s[-1] + ts < length:
                nxt = out_s[-1] + step
                if nxt + ts >= length:
                    nxt = max(0, length - ts)
                if nxt == out_s[-1]:
                    break
                out_s.append(nxt)
            return out_s

        windows: list[tuple[int, int, int, int]] = []
        for y0 in _starts(height):
            for x0 in _starts(width):
                windows.append((x0, y0, min(width, x0 + ts), min(height, y0 + ts)))
        return windows

    def _build_tile_reference_and_prompts(
        self,
        refer_rgb: np.ndarray,
        prompts: dict[str, Any],
    ) -> tuple[np.ndarray, dict[str, np.ndarray]]:
        """Build a bounded visual-prompt reference canvas with rescaled prompt boxes."""
        rh, rw = int(refer_rgb.shape[0]), int(refer_rgb.shape[1])
        ts = max(256, int(self.config.tile_size or 1024))
        bboxes = np.asarray(prompts["bboxes"], dtype=np.float32).copy()
        cls_arr = np.asarray(prompts["cls"], dtype=np.int32).copy()
        if max(rw, rh) <= ts:
            return refer_rgb, {"bboxes": bboxes, "cls": cls_arr}
        scale = float(ts) / float(max(rw, rh))
        new_w = max(64, int(round(rw * scale)))
        new_h = max(64, int(round(rh * scale)))
        try:
            from PIL import Image
            ref_small = np.asarray(Image.fromarray(refer_rgb, mode="RGB").resize((new_w, new_h)), dtype=np.uint8)
        except Exception:
            step_y = max(1, rh // new_h)
            step_x = max(1, rw // new_w)
            ref_small = refer_rgb[::step_y, ::step_x]
            scale = float(ref_small.shape[1]) / float(max(1, rw))
        if bboxes.ndim == 2 and bboxes.shape[1] == 4:
            bboxes *= scale
        return ref_small, {"bboxes": bboxes, "cls": cls_arr}

    def _predict_single_tile_ultralytics(
        self,
        tile_rgb: np.ndarray,
        refer_rgb: np.ndarray,
        visual_prompts: dict[str, np.ndarray],
        *,
        col_off: int,
        row_off: int,
    ) -> list[dict[str, Any]]:
        """Run Ultralytics `YOLOE` on one 1024x1024 tile and offset masks back to full-orthomosaic coordinates."""
        from ultralytics import YOLOE  # type: ignore[import-not-found]
        from ultralytics.models.yolo.yoloe import YOLOEVPSegPredictor  # type: ignore[import-not-found]

        if self._model is None:
            load_target = self._resolved_weights_path or self.config.weights_path
            self._model = YOLOE(str(load_target))
            self._visual_prompt_ready = False
        # YOLOE stores the reference VPE in the model after the first successful prediction.
        # Subsequent tiles use the same learned embeddings, without re-encoding or rebuilding predictors.
        prompt_kwargs = {} if self._visual_prompt_ready else {
            "refer_image": refer_rgb, "visual_prompts": visual_prompts, "predictor": YOLOEVPSegPredictor,
        }
        results = self._model.predict(
            source=tile_rgb,
            conf=float(self.config.conf_thresh),
            imgsz=max(256, int(self.config.tile_size or 1024)),
            verbose=False,
            **prompt_kwargs,
        )
        self._visual_prompt_ready = getattr(getattr(self._model, "model", None), "pe", None) is not None
        self._model_inference_calls = getattr(self, "_model_inference_calls", 0) + 1
        proposals: list[dict[str, Any]] = []
        for res in results or []:
            boxes = getattr(res, "boxes", None)
            masks = getattr(res, "masks", None)
            if boxes is None or masks is None:
                continue
            xy_list = getattr(masks, "xy", None) or []
            confs = boxes.conf.cpu().numpy().tolist() if getattr(boxes, "conf", None) is not None else []
            clss = boxes.cls.cpu().numpy().tolist() if getattr(boxes, "cls", None) is not None else []
            for idx_m, m_xy in enumerate(xy_list):
                if idx_m >= len(confs) or idx_m >= len(clss):
                    break
                arr_xy = np.asarray(m_xy, dtype=np.float64)
                if arr_xy.ndim == 2 and arr_xy.shape[1] >= 2:
                    arr_xy = arr_xy[:, :2].copy()
                    arr_xy[:, 0] += float(col_off)
                    arr_xy[:, 1] += float(row_off)
                    proposals.append({
                        "prompt_cls": int(clss[idx_m]),
                        "confidence": float(confs[idx_m]),
                        "mask_xy": arr_xy,
                    })
        return proposals

    def _run_ultralytics_yoloe_tiled(self, image_rgb: np.ndarray, prompts: dict[str, Any]) -> list[dict[str, Any]]:
        """Sweep the full in-memory orthomosaic in overlapping `tile_size x tile_size` (1024x1024) tiles."""
        img_h, img_w = int(image_rgb.shape[0]), int(image_rgb.shape[1])
        refer_rgb, visual_prompts = self._build_tile_reference_and_prompts(image_rgb, prompts)
        proposals: list[dict[str, Any]] = []
        for x0, y0, x1, y1 in self._iter_tile_windows(img_w, img_h):
            if callable(getattr(self, "_cancel_check", None)) and self._cancel_check():
                break
            tile = image_rgb[y0:y1, x0:x1]
            if tile.size == 0 or int(np.count_nonzero(tile)) == 0:
                continue
            proposals.extend(
                self._predict_single_tile_ultralytics(tile, refer_rgb, visual_prompts, col_off=x0, row_off=y0)
            )
        return proposals

    @staticmethod
    def _build_distributed_disk_reference_canvas(
        read_window: Any,
        to_rgb_fn: Any,
        raw_bboxes: np.ndarray,
        raw_cls: np.ndarray,
        *,
        img_w: int,
        img_h: int,
        canvas_size: int = 1024,
        max_exemplars: int = 25,
    ) -> tuple[np.ndarray, dict[str, np.ndarray], int, int]:
        """F-06: Compose a spatially distributed reference mosaic preserving dispersed Pass-1 exemplars across large sites."""
        ts = max(256, int(canvas_size))
        if raw_bboxes.ndim != 2 or len(raw_bboxes) == 0 or raw_bboxes.shape[1] != 4:
            empty_ref = np.zeros((min(ts, max(1, img_h)), min(ts, max(1, img_w)), 3), dtype=np.uint8)
            return (
                empty_ref,
                {"bboxes": np.zeros((0, 4), dtype=np.float32), "cls": np.zeros((0,), dtype=np.int32), "contiguous_to_orig_pid": {}},
                0,
                0,
            )

        def _pack_contiguous_prompts(boxes_list: list[list[float]], orig_cls_list: list[int]) -> dict[str, Any]:
            # ASAP-04: Remap surviving prompt class IDs to contiguous 0..M-1 so YOLOEVPSegPredictor.set_prompts()
            # never crashes or mis-indexes when spatially clipped/dropped exemplars leave gaps.
            orig_to_contig: dict[int, int] = {}
            contig_to_orig: dict[int, int] = {}
            remapped_cls: list[int] = []
            for raw_cid in orig_cls_list:
                c_int = int(raw_cid)
                if c_int not in orig_to_contig:
                    next_idx = len(orig_to_contig)
                    orig_to_contig[c_int] = next_idx
                    contig_to_orig[next_idx] = c_int
                remapped_cls.append(orig_to_contig[c_int])
            return {
                "bboxes": np.asarray(boxes_list, dtype=np.float32) if boxes_list else np.zeros((0, 4), dtype=np.float32),
                "cls": np.asarray(remapped_cls, dtype=np.int32) if remapped_cls else np.zeros((0,), dtype=np.int32),
                "contiguous_to_orig_pid": contig_to_orig,
            }

        total = len(raw_bboxes)
        # Check if all prompt boxes already fit comfortably inside one ts x ts window
        min_x = float(np.min(raw_bboxes[:, 0]))
        min_y = float(np.min(raw_bboxes[:, 1]))
        max_x = float(np.max(raw_bboxes[:, 2]))
        max_y = float(np.max(raw_bboxes[:, 3]))
        if (max_x - min_x) <= float(ts - 16) and (max_y - min_y) <= float(ts - 16):
            cx = 0.5 * (min_x + max_x)
            cy = 0.5 * (min_y + max_y)
            ref_x0 = max(0, min(max(0, img_w - ts), int(round(cx - ts * 0.5))))
            ref_y0 = max(0, min(max(0, img_h - ts), int(round(cy - ts * 0.5))))
            ref_w = min(ts, max(1, img_w - ref_x0))
            ref_h = min(ts, max(1, img_h - ref_y0))
            r_arr, r_val = read_window(ref_x0, ref_y0, ref_w, ref_h)
            refer_tile = to_rgb_fn(r_arr, r_val)
            local_boxes: list[list[float]] = []
            local_cls: list[int] = []
            for b_row, c_val in zip(raw_bboxes.tolist(), raw_cls.tolist()):
                lx0 = max(0.0, min(float(ref_w), float(b_row[0]) - float(ref_x0)))
                ly0 = max(0.0, min(float(ref_h), float(b_row[1]) - float(ref_y0)))
                lx1 = max(0.0, min(float(ref_w), float(b_row[2]) - float(ref_x0)))
                ly1 = max(0.0, min(float(ref_h), float(b_row[3]) - float(ref_y0)))
                if (lx1 - lx0) >= 2.0 and (ly1 - ly0) >= 2.0:
                    local_boxes.append([lx0, ly0, lx1, ly1])
                    local_cls.append(int(c_val))
            retained = len(local_boxes)
            return (
                refer_tile,
                _pack_contiguous_prompts(local_boxes, local_cls),
                retained,
                max(0, total - retained),
            )

        # Spatially dispersed exemplars: select up to max_exemplars (round-robin across classes for balanced diversity)
        by_cls: dict[int, list[int]] = {}
        for i, c_val in enumerate(raw_cls.tolist()):
            by_cls.setdefault(int(c_val), []).append(i)
        selected_indices: list[int] = []
        round_idx = 0
        while len(selected_indices) < min(total, max_exemplars):
            added_any = False
            for cid in sorted(by_cls):
                bucket = by_cls[cid]
                if round_idx < len(bucket):
                    selected_indices.append(bucket[round_idx])
                    added_any = True
                    if len(selected_indices) >= max_exemplars:
                        break
            if not added_any:
                break
            round_idx += 1

        n_sel = max(1, len(selected_indices))
        grid_n = max(1, int(math.ceil(math.sqrt(n_sel))))
        cell_sz = max(64, ts // grid_n)
        mosaic_dim = cell_sz * grid_n
        canvas = np.zeros((mosaic_dim, mosaic_dim, 3), dtype=np.uint8)
        local_boxes = []
        local_cls = []

        for slot_idx, p_idx in enumerate(selected_indices):
            bx0, by0, bx1, by1 = [float(v) for v in raw_bboxes[p_idx].tolist()]
            bw = max(4.0, bx1 - bx0)
            bh = max(4.0, by1 - by0)
            pad = max(24.0, 0.75 * max(bw, bh))
            crop_span = max(bw + 2.0 * pad, bh + 2.0 * pad, 64.0)
            cx = 0.5 * (bx0 + bx1)
            cy = 0.5 * (by0 + by1)
            rx0 = max(0, int(math.floor(cx - 0.5 * crop_span)))
            ry0 = max(0, int(math.floor(cy - 0.5 * crop_span)))
            rx1 = min(img_w, int(math.ceil(cx + 0.5 * crop_span)))
            ry1 = min(img_h, int(math.ceil(cy + 0.5 * crop_span)))
            rw, rh = rx1 - rx0, ry1 - ry0
            if rw < 4 or rh < 4:
                continue
            r_arr, r_val = read_window(rx0, ry0, rw, rh)
            patch = to_rgb_fn(r_arr, r_val)
            if patch.size == 0:
                continue
            scale = min(float(cell_sz) / float(rw), float(cell_sz) / float(rh))
            tw = max(4, min(cell_sz, int(round(rw * scale))))
            th = max(4, min(cell_sz, int(round(rh * scale))))
            try:
                from PIL import Image
                patch_rs = np.asarray(Image.fromarray(patch, mode="RGB").resize((tw, th)), dtype=np.uint8)
            except Exception:
                ys_i = np.linspace(0, patch.shape[0] - 1, th).astype(int)
                xs_i = np.linspace(0, patch.shape[1] - 1, tw).astype(int)
                patch_rs = patch[np.ix_(ys_i, xs_i)]
            gx = (slot_idx % grid_n) * cell_sz
            gy = (slot_idx // grid_n) * cell_sz
            canvas[gy : gy + th, gx : gx + tw] = patch_rs
            sx = float(tw) / float(rw)
            sy = float(th) / float(rh)
            lx0 = gx + max(0.0, min(float(tw), (bx0 - float(rx0)) * sx))
            ly0 = gy + max(0.0, min(float(th), (by0 - float(ry0)) * sy))
            lx1 = gx + max(0.0, min(float(tw), (bx1 - float(rx0)) * sx))
            ly1 = gy + max(0.0, min(float(th), (by1 - float(ry0)) * sy))
            if (lx1 - lx0) >= 2.0 and (ly1 - ly0) >= 2.0:
                local_boxes.append([lx0, ly0, lx1, ly1])
                local_cls.append(int(raw_cls[p_idx]))

        retained = len(local_boxes)
        return (
            canvas,
            _pack_contiguous_prompts(local_boxes, local_cls),
            retained,
            max(0, total - retained),
        )

    def _evaluate_tile_local_gate_c(
        self,
        proposal: dict[str, Any],
        tile_rgb: np.ndarray,
        *,
        col_off: int,
        row_off: int,
    ) -> bool:
        """F-03 / SIM-05: Evaluate Gate C RGB rectilinear edge sharpness on OBB corners in tile_rgb before discarding the tile buffer.

        Strips `delta_t_c` here so radiometric ΔT checks execute uniformly in the main loop AFTER `prompt_cls -> class_name`
        mapping (ensuring linear vs spot ΔT thresholds match in-memory evaluation identically).
        """
        raw_pts = proposal.get("mask_xy")
        if raw_pts is None:
            raw_pts = proposal.get("polygon")
        if raw_pts is None:
            return True
        arr = np.asarray(raw_pts, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[1] < 2 or len(arr) < 3 or not np.isfinite(arr[:, :2]).all():
            return True
        th, tw = int(tile_rgb.shape[0]), int(tile_rgb.shape[1])
        local_pts = [[float(px) - float(col_off), float(py) - float(row_off)] for px, py in arr[:, :2].tolist()]
        obb = mask_polygon_to_obb_corners(local_pts, width=tw, height=th)
        local_poly = [[float(x), float(y)] for x, y in obb] if obb is not None else local_pts
        local_prop = {k: v for k, v in proposal.items() if k != "delta_t_c"}
        local_prop["polygon"] = local_poly
        return filter_gate_c_rectilinear_seam_and_contrast(
            local_prop,
            image_rgb=tile_rgb,
            celsius_map=None,
            min_linear_delta_t_c=self.config.min_linear_delta_t_c,
            min_spot_delta_t_c=self.config.min_spot_delta_t_c,
            min_edge_contrast=self.config.min_rectilinear_edge_contrast,
        )

    def _run_disk_tiled_yoloe(
        self,
        asset_path: Path,
        prompts: dict[str, Any],
        *,
        width: int | None = None,
        height: int | None = None,
    ) -> tuple[list[dict[str, Any]], int, int, int, int]:
        """Disk-streaming 1024x1024 tiled sweep with F-03 tile-local Gate C & F-06 distributed reference canvas."""
        proposals: list[dict[str, Any]] = []
        try:
            from .inference import _open_asset_window_reader, _to_rgb_uint8
            from .ingest import inspect_asset
            info = inspect_asset(asset_path)
            with _open_asset_window_reader(asset_path, info) as (read_window, value_range):
                img_w = int(width or getattr(info, "width", 0) or 0)
                img_h = int(height or getattr(info, "height", 0) or 0)
                if img_w <= 0 or img_h <= 0:
                    return [], 0, 0, 0, 0
                windows = self._iter_tile_windows(img_w, img_h)
                ts = max(256, int(self.config.tile_size or 1024))
                ch_first = getattr(info, "kind", "") == "raster"
                def to_rgb(a: Any, v: Any) -> Any:
                    return _to_rgb_uint8(a, v, value_range=value_range, channel_first=ch_first)
                raw_bboxes = np.asarray(prompts["bboxes"], dtype=np.float32)
                raw_cls = np.asarray(prompts["cls"], dtype=np.int32)
                refer_tile, visual_prompts, retained_n, dropped_n = self._build_distributed_disk_reference_canvas(
                    read_window,
                    to_rgb,
                    raw_bboxes,
                    raw_cls,
                    img_w=img_w,
                    img_h=img_h,
                    canvas_size=ts,
                )
                contiguous_to_orig_pid: dict[int, int] = dict(visual_prompts.pop("contiguous_to_orig_pid", {}) or {})
                local_boxes_len = int(len(visual_prompts["bboxes"]))
                for x0, y0, x1, y1 in windows:
                    if callable(getattr(self, "_cancel_check", None)) and self._cancel_check():
                        break
                    arr, valid = read_window(x0, y0, x1 - x0, y1 - y0)
                    tile_rgb = to_rgb(arr, valid)
                    if tile_rgb.size == 0 or int(np.count_nonzero(tile_rgb)) == 0:
                        continue
                    tile_emitted: list[dict[str, Any]] = []
                    if self._predictor_fn is not None:
                        tile_props = self._predictor_fn(tile_rgb, prompts) or []
                        for tp in tile_props:
                            if not isinstance(tp, dict):
                                continue
                            tp_copy = dict(tp)
                            if "mask_xy" in tp_copy:
                                m_arr = np.asarray(tp_copy["mask_xy"], dtype=np.float64)
                                if m_arr.ndim == 2 and m_arr.shape[1] >= 2:
                                    m_arr = m_arr[:, :2].copy()
                                    m_arr[:, 0] += float(x0)
                                    m_arr[:, 1] += float(y0)
                                    tp_copy["mask_xy"] = m_arr
                            elif "polygon" in tp_copy:
                                tp_copy["polygon"] = [[float(px) + float(x0), float(py) + float(y0)] for px, py in tp_copy["polygon"]]
                            tile_emitted.append(tp_copy)
                    elif local_boxes_len > 0:
                        ul_preds = self._predict_single_tile_ultralytics(tile_rgb, refer_tile, visual_prompts, col_off=x0, row_off=y0)
                        for up in ul_preds:
                            if contiguous_to_orig_pid and up.get("prompt_cls") is not None and not isinstance(up.get("prompt_cls"), bool):
                                up["prompt_cls"] = contiguous_to_orig_pid.get(int(up["prompt_cls"]), int(up["prompt_cls"]))
                        tile_emitted.extend(ul_preds)
                    # F-03: Stamp tile-local Gate-C RGB check while tile_rgb is resident
                    for tp_item in tile_emitted:
                        tp_item["_disk_gate_c_rgb_passed"] = self._evaluate_tile_local_gate_c(
                            tp_item, tile_rgb, col_off=x0, row_off=y0
                        )
                        proposals.append(tp_item)
                return proposals, img_w, img_h, retained_n, dropped_n
        except Exception as exc:
            if type(exc).__name__ in {"InferenceCancelled", "TrainingCancelled", "DatasetBuildCancelled", "CancelledError"}:
                raise
            logging.getLogger(__name__).warning("Disk-streaming YOLOE tile sweep failed for %s", asset_path, exc_info=True)
            raise RuntimeError("YOLOE disk tile sweep failed") from exc
