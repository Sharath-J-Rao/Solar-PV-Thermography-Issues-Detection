"""Selective VLM review for solar-PV detection crops and approval-bound proposals."""
from __future__ import annotations
import logging

import base64
import json
import math
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from typing import Any, Callable

from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file

MAX_VLM_DETECTIONS = 100
MAX_VLM_CROP_BATCH = 16
MAX_CROP_DIMENSION = 1536
DEFAULT_VLM_MAX_PIXELS = 1_048_576
MAX_CROP_BYTES = 1_800_000
MAX_VLM_PATTERNS_PER_PROJECT = 100
MAX_VLM_PATTERN_STORAGE_BYTES = 100 * 1024 * 1024


class VLMReviewError(ValueError):
    """A VLM review request, source image, or provider response is invalid."""


@dataclass(frozen=True)
class CropBounds:
    """Encapsulates crop bounds state and operations."""
    left: int
    top: int
    right: int
    bottom: int
    render_bounds: tuple[int, int, int, int] | None = field(default=None, compare=False, repr=False)
    source_size: tuple[int, int] | None = field(default=None, compare=False, repr=False)

    @property
    def width(self) -> int:
        """Execute width on ``CropBounds``."""
        return self.right - self.left

    @property
    def height(self) -> int:
        """Execute height on ``CropBounds``."""
        return self.bottom - self.top

    @property
    def effective_window(self) -> tuple[int, int, int, int]:
        """Execute effective window on ``CropBounds``."""
        return self.render_bounds if self.render_bounds is not None else (self.left, self.top, self.right, self.bottom)


def _with_min_render_window(bounds: CropBounds, img_w: int, img_h: int, *, min_side: int = 32) -> CropBounds:
    """Attach the exact >=32px boundless window rendered for VLM vision while preserving native clipped left/top/right/bottom."""
    el, et, er, eb = bounds.left, bounds.top, bounds.right, bounds.bottom
    if er - el < min_side:
        need = min_side - (er - el)
        el -= need // 2
        er += need - (need // 2)
    if eb - et < min_side:
        need = min_side - (eb - et)
        et -= need // 2
        eb += need - (need // 2)
    return CropBounds(
        bounds.left,
        bounds.top,
        bounds.right,
        bounds.bottom,
        render_bounds=(el, et, er, eb),
        source_size=(int(img_w), int(img_h)),
    )




def strip_vlm_thinking_blocks(raw_text: str) -> str:
    """Remove Qwen3-VL Thinking `<think>...</think>` blocks so structured JSON and concise prose stay clean."""
    cleaned = re.sub(r"<think>.*?</think>", "", str(raw_text or ""), flags=re.DOTALL | re.IGNORECASE)
    if "<think>" in cleaned.lower():
        cleaned = re.split(r"</think>", cleaned, flags=re.IGNORECASE)[-1]
    return cleaned.strip()


def resolve_qwen_patch_multiple(model_name: str | None = None) -> int:
    """Return 28 for Qwen2/Qwen2.5-VL (14x2 ViT merge) and 32 for Qwen3-VL / default (16x2 ViT merge)."""
    # HR-60-VLM: Match active VLM vision patch stride while keeping default 32-px grid parity.
    low = str(model_name or "").strip().casefold()
    if any(tok in low for tok in ("qwen2.5", "qwen2_5", "qwen2-vl", "qwen2vl", "qwen2.5vl")):
        return 28
    return 32


def compute_qwen_canvas_padding(
    crop_w: int,
    crop_h: int,
    *,
    dynamic_resolution: bool = True,
    max_pixels: int = DEFAULT_VLM_MAX_PIXELS,
    min_pixels: int = 32 * 32 * 4,
    patch_multiple: int = 32,
) -> dict[str, int]:
    """Compute exact resized content size and centered alignment padding applied by `resize_pil_dynamic_qwen_vl`."""
    w, h = max(1, int(crop_w)), max(1, int(crop_h))
    if not dynamic_resolution:
        scale = min(1.0, 768.0 / float(max(w, h)))
        nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
        return {"content_w": nw, "content_h": nh, "canvas_w": nw, "canvas_h": nh, "pad_x": 0, "pad_y": 0}
    eff_max = max(65536, min(4_194_304, int(max_pixels or DEFAULT_VLM_MAX_PIXELS)))
    area = w * h
    scale = 1.0
    if area > eff_max:
        scale = math.sqrt(eff_max / float(area))
    elif area < min_pixels and max(w, h) < 256:
        scale = min(2.0, math.sqrt(min_pixels / float(max(1, area))))
    grid = max(1, int(patch_multiple))
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))

    def aligned(size: int) -> int:
        return ((size + grid - 1) // grid) * grid if size >= 2 * grid else size

    while aligned(new_w) * aligned(new_h) > eff_max:
        shrink = min(0.99, math.sqrt(eff_max / float(aligned(new_w) * aligned(new_h))))
        new_w, new_h = max(1, int(new_w * shrink)), max(1, int(new_h * shrink))
    canvas_w, canvas_h = aligned(new_w), aligned(new_h)
    pad_x = (canvas_w - new_w) // 2
    pad_y = (canvas_h - new_h) // 2
    return {
        "content_w": new_w,
        "content_h": new_h,
        "canvas_w": canvas_w,
        "canvas_h": canvas_h,
        "pad_x": pad_x,
        "pad_y": pad_y,
    }


def resize_pil_dynamic_qwen_vl(
    image: Any,
    *,
    dynamic_resolution: bool = True,
    max_pixels: int = DEFAULT_VLM_MAX_PIXELS,
    min_pixels: int = 32 * 32 * 4,
    patch_multiple: int = 32,
) -> Any:
    """Resize preserving native aspect ratio on Qwen-VL's patch grid without squashing thin hairlines."""
    from PIL import Image
    w, h = int(image.width), int(image.height)
    if w < 1 or h < 1:
        return image
    if not dynamic_resolution:
        work = image.copy()
        work.thumbnail((768, 768), Image.Resampling.LANCZOS)
        return work
    layout = compute_qwen_canvas_padding(
        w, h,
        dynamic_resolution=dynamic_resolution,
        max_pixels=max_pixels,
        min_pixels=min_pixels,
        patch_multiple=patch_multiple,
    )
    new_w, new_h = layout["content_w"], layout["content_h"]
    canvas_size = (layout["canvas_w"], layout["canvas_h"])
    work = image if (new_w, new_h) == (w, h) else image.resize((new_w, new_h), Image.Resampling.LANCZOS)
    if canvas_size == work.size:
        return work
    canvas = Image.new(work.mode, canvas_size)
    canvas.paste(work, (layout["pad_x"], layout["pad_y"]))
    return canvas


def parse_qwen_bbox_2d(raw_val: Any) -> list[int] | None:
    """Validate Qwen3-VL `bbox_2d` coordinates `[x1, y1, x2, y2]` scaled to `0..1000`."""
    cand = raw_val
    if isinstance(cand, list) and len(cand) >= 1 and isinstance(cand[0], dict) and "bbox_2d" in cand[0]:
        cand = cand[0].get("bbox_2d")
    elif isinstance(cand, dict) and "bbox_2d" in cand:
        cand = cand.get("bbox_2d")
    if not isinstance(cand, (list, tuple)) or len(cand) != 4:
        return None
    try:
        vals = [float(v) for v in cand]
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in vals):
        return None
    if all(0.0 <= v <= 1.0 for v in vals) and max(vals) <= 1.0 and (vals[2] - vals[0]) > 0.01:
        vals = [v * 1000.0 for v in vals]
    x1, y1, x2, y2 = (max(0, min(1000, int(round(v)))) for v in vals)
    if x2 < x1:
        x1, x2 = x2, x1
    if y2 < y1:
        y1, y2 = y2, y1
    if (x2 - x1) < 8 or (y2 - y1) < 8:
        return None
    return [x1, y1, x2, y2]


def _project_box_along_reference_obb(
    ax1: float,
    ay1: float,
    ax2: float,
    ay2: float,
    reference_polygon: list[list[float]] | None,
) -> list[list[float]]:
    """Preserve module tilt angle when refining a rotated 4-corner OBB via axis-aligned VLM `bbox_2d`."""
    default_poly = [[ax1, ay1], [ax2, ay1], [ax2, ay2], [ax1, ay2]]
    if not isinstance(reference_polygon, (list, tuple)) or len(reference_polygon) < 4:
        return default_poly
    try:
        pts = [(float(p[0]), float(p[1])) for p in reference_polygon[:4] if isinstance(p, (list, tuple)) and len(p) >= 2]
    except (TypeError, ValueError):
        return default_poly
    if len(pts) != 4 or not all(math.isfinite(x) and math.isfinite(y) for x, y in pts):
        return default_poly
    e0 = (pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])
    e1 = (pts[2][0] - pts[1][0], pts[2][1] - pts[1][1])
    len0 = math.hypot(e0[0], e0[1])
    len1 = math.hypot(e1[0], e1[1])
    if len0 < 1e-3 or len1 < 1e-3:
        return default_poly
    ux, uy = (e0[0] / len0, e0[1] / len0) if len0 >= len1 else (e1[0] / len1, e1[1] / len1)
    ang_deg = abs(math.degrees(math.atan2(uy, ux))) % 90.0
    tilt_from_axis = min(ang_deg, 90.0 - ang_deg)
    if tilt_from_axis <= 1.5:
        return default_poly
    vx, vy = -uy, ux
    cx = 0.5 * (ax1 + ax2)
    cy = 0.5 * (ay1 + ay2)
    bw = max(1.0, ax2 - ax1)
    bh = max(1.0, ay2 - ay1)
    c_abs = abs(ux)
    s_abs = abs(uy)
    det = c_abs * c_abs - s_abs * s_abs
    ref_u_vals = [px * ux + py * uy for px, py in pts]
    ref_v_vals = [px * vx + py * vy for px, py in pts]
    ref_wu = max(1.0, max(ref_u_vals) - min(ref_u_vals))
    ref_wv = max(1.0, max(ref_v_vals) - min(ref_v_vals))
    if abs(det) > 0.12:
        cand_wu = (c_abs * bw - s_abs * bh) / det
        cand_wv = (c_abs * bh - s_abs * bw) / det
        if cand_wu >= 2.0 and cand_wv >= 2.0:
            wu, wv = cand_wu, cand_wv
        else:
            scale = math.sqrt((bw * bh) / max(1.0, (c_abs * ref_wu + s_abs * ref_wv) * (s_abs * ref_wu + c_abs * ref_wv)))
            wu, wv = max(2.0, ref_wu * scale), max(2.0, ref_wv * scale)
    else:
        denom = max(1.0, c_abs * (ref_wu + ref_wv))
        scale = 0.5 * (bw + bh) / denom
        wu, wv = max(2.0, ref_wu * scale), max(2.0, ref_wv * scale)
    hu, hv = 0.5 * wu, 0.5 * wv
    corners = [
        (cx - hu * ux - hv * vx, cy - hu * uy - hv * vy),
        (cx + hu * ux - hv * vx, cy + hu * uy - hv * vy),
        (cx + hu * ux + hv * vx, cy + hu * uy + hv * vy),
        (cx - hu * ux + hv * vx, cy - hu * uy + hv * vy),
    ]
    return [[round(px, 2), round(py, 2)] for px, py in corners]


def qwen_bbox_2d_to_asset_geometry(
    bbox_2d: list[int] | tuple[int, int, int, int],
    crop_bounds: CropBounds | list[int] | tuple[int, int, int, int],
    *,
    dynamic_resolution: bool = True,
    max_pixels: int = DEFAULT_VLM_MAX_PIXELS,
    patch_multiple: int = 32,
    apply_canvas_padding: bool = True,
    reference_polygon: list[list[float]] | None = None,
) -> dict[str, Any]:
    """Map Qwen-VL `[x1, y1, x2, y2]` (`0..1000` in padded canvas space) back to asset pixel OBB polygon."""
    parsed = parse_qwen_bbox_2d(list(bbox_2d))
    if parsed is None:
        raise VLMReviewError("Invalid Qwen3-VL bbox_2d coordinates.")
    src_limits: tuple[int, int] | None = None
    if isinstance(crop_bounds, CropBounds):
        left, top, right, bottom = crop_bounds.effective_window
        src_limits = crop_bounds.source_size
    else:
        left, top, right, bottom = (int(crop_bounds[0]), int(crop_bounds[1]), int(crop_bounds[2]), int(crop_bounds[3]))
    cw = max(1.0, float(right - left))
    ch = max(1.0, float(bottom - top))
    if apply_canvas_padding:
        layout = compute_qwen_canvas_padding(
            int(round(cw)),
            int(round(ch)),
            dynamic_resolution=dynamic_resolution,
            max_pixels=max_pixels,
            patch_multiple=patch_multiple,
        )
        can_w = max(1.0, float(layout["canvas_w"]))
        can_h = max(1.0, float(layout["canvas_h"]))
        cnt_w = max(1.0, float(layout["content_w"]))
        cnt_h = max(1.0, float(layout["content_h"]))
        pad_x = float(layout["pad_x"])
        pad_y = float(layout["pad_y"])
        u1 = max(0.0, min(1.0, ((parsed[0] / 1000.0) * can_w - pad_x) / cnt_w))
        v1 = max(0.0, min(1.0, ((parsed[1] / 1000.0) * can_h - pad_y) / cnt_h))
        u2 = max(0.0, min(1.0, ((parsed[2] / 1000.0) * can_w - pad_x) / cnt_w))
        v2 = max(0.0, min(1.0, ((parsed[3] / 1000.0) * can_h - pad_y) / cnt_h))
    else:
        u1, v1, u2, v2 = parsed[0] / 1000.0, parsed[1] / 1000.0, parsed[2] / 1000.0, parsed[3] / 1000.0
    ax1 = left + u1 * cw
    ay1 = top + v1 * ch
    ax2 = left + max(u1 + 1e-3, u2) * cw
    ay2 = top + max(v1 + 1e-3, v2) * ch
    if src_limits is not None and src_limits[0] >= 1 and src_limits[1] >= 1:
        sw, sh = float(src_limits[0]), float(src_limits[1])
        ax1 = min(max(0.0, ax1), max(0.0, sw - 0.5))
        ay1 = min(max(0.0, ay1), max(0.0, sh - 0.5))
        ax2 = min(sw, max(ax1 + 0.5, ax2))
        ay2 = min(sh, max(ay1 + 0.5, ay2))
    ax1, ay1, ax2, ay2 = round(ax1, 2), round(ay1, 2), round(ax2, 2), round(ay2, 2)
    poly_out = _project_box_along_reference_obb(ax1, ay1, ax2, ay2, reference_polygon)
    if src_limits is not None and src_limits[0] >= 1 and src_limits[1] >= 1:
        sw, sh = float(src_limits[0]), float(src_limits[1])
        poly_out = [[round(min(sw, max(0.0, float(px))), 2), round(min(sh, max(0.0, float(py))), 2)] for px, py in poly_out]
    return {
        "bbox_2d": parsed,
        "box_xyxy_px": [ax1, ay1, ax2, ay2],
        "polygon": poly_out,
    }


def asset_polygon_to_qwen_bbox_2d(
    polygon: list[list[float]],
    crop_bounds: CropBounds | list[int] | tuple[int, int, int, int],
    *,
    dynamic_resolution: bool = True,
    max_pixels: int = DEFAULT_VLM_MAX_PIXELS,
    patch_multiple: int = 32,
    apply_canvas_padding: bool = True,
) -> list[int]:
    """Convert an asset-space OBB polygon into Qwen-VL `[x1, y1, x2, y2]` (`0..1000`) within padded `crop_bounds`."""
    if isinstance(crop_bounds, CropBounds):
        left, top, right, bottom = crop_bounds.effective_window
    else:
        left, top, right, bottom = (int(crop_bounds[0]), int(crop_bounds[1]), int(crop_bounds[2]), int(crop_bounds[3]))
    cw = max(1.0, float(right - left))
    ch = max(1.0, float(bottom - top))
    xs = [float(pt[0]) for pt in polygon if isinstance(pt, (list, tuple)) and len(pt) >= 2]
    ys = [float(pt[1]) for pt in polygon if isinstance(pt, (list, tuple)) and len(pt) >= 2]
    if not xs or not ys:
        return [167, 167, 833, 833]
    u1 = max(0.0, min(1.0, (min(xs) - left) / cw))
    v1 = max(0.0, min(1.0, (min(ys) - top) / ch))
    u2 = max(0.0, min(1.0, (max(xs) - left) / cw))
    v2 = max(0.0, min(1.0, (max(ys) - top) / ch))
    if apply_canvas_padding:
        layout = compute_qwen_canvas_padding(
            int(round(cw)),
            int(round(ch)),
            dynamic_resolution=dynamic_resolution,
            max_pixels=max_pixels,
            patch_multiple=patch_multiple,
        )
        can_w = max(1.0, float(layout["canvas_w"]))
        can_h = max(1.0, float(layout["canvas_h"]))
        cnt_w = float(layout["content_w"])
        cnt_h = float(layout["content_h"])
        pad_x = float(layout["pad_x"])
        pad_y = float(layout["pad_y"])
        x1 = max(0, min(1000, int(round(((pad_x + u1 * cnt_w) / can_w) * 1000.0))))
        y1 = max(0, min(1000, int(round(((pad_y + v1 * cnt_h) / can_h) * 1000.0))))
        x2 = max(x1 + 8, min(1000, int(round(((pad_x + u2 * cnt_w) / can_w) * 1000.0))))
        y2 = max(y1 + 8, min(1000, int(round(((pad_y + v2 * cnt_h) / can_h) * 1000.0))))
    else:
        x1 = max(0, min(1000, int(round(u1 * 1000.0))))
        y1 = max(0, min(1000, int(round(v1 * 1000.0))))
        x2 = max(x1 + 8, min(1000, int(round(u2 * 1000.0))))
        y2 = max(y1 + 8, min(1000, int(round(v2 * 1000.0))))
    return [min(x1, 992), min(y1, 992), min(1000, x2), min(1000, y2)]


def padded_crop_bounds(
    polygon: list[list[float]], image_width: int, image_height: int, *,
    padding_fraction: float = 0.20,
) -> CropBounds:
    """Expand an OBB's axis-aligned extent by 20% of width/height on each side."""
    if image_width < 1 or image_height < 1:
        raise VLMReviewError("Source image dimensions must be positive.")
    if not math.isfinite(padding_fraction) or not 0.0 <= padding_fraction <= 1.0:
        raise VLMReviewError("Crop padding must be between 0 and 100 percent.")
    points: list[tuple[float, float]] = []
    for point in polygon:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise VLMReviewError("Detection polygon points must contain x and y.")
        x, y = float(point[0]), float(point[1])
        if not math.isfinite(x) or not math.isfinite(y):
            raise VLMReviewError("Detection polygon coordinates must be finite.")
        points.append((x, y))
    if len(points) < 3:
        raise VLMReviewError("Detection polygon must contain at least three points.")
    min_x, max_x = min(p[0] for p in points), max(p[0] for p in points)
    min_y, max_y = min(p[1] for p in points), max(p[1] for p in points)
    width, height = max_x - min_x, max_y - min_y
    if width <= 0 or height <= 0:
        raise VLMReviewError("Detection polygon has no measurable area.")
    pad_x, pad_y = width * padding_fraction, height * padding_fraction
    bounds = CropBounds(
        max(0, math.floor(min_x - pad_x)), max(0, math.floor(min_y - pad_y)),
        min(image_width, math.ceil(max_x + pad_x)), min(image_height, math.ceil(max_y + pad_y)),
    )
    if bounds.width < 1 or bounds.height < 1:
        raise VLMReviewError("Padded detection crop falls outside the source image.")
    return bounds


def _scale_channel(channel: Any) -> Any:
    import numpy as np

    mask = np.ma.getmaskarray(channel) if np.ma.isMaskedArray(channel) else None
    values = np.asarray(np.ma.getdata(channel), dtype=np.float32)
    valid = np.isfinite(values) if mask is None else (np.isfinite(values) & ~mask)
    finite = values[valid]
    if finite.size == 0:
        return np.zeros(values.shape, dtype=np.uint8)
    low, high = np.percentile(finite, [2, 98])
    if high <= low:
        low, high = float(finite.min()), float(finite.max())
    if high <= low:
        return np.zeros(values.shape, dtype=np.uint8)
    out = np.zeros(values.shape, dtype=np.uint8)
    out[valid] = np.clip((values[valid] - low) * (255.0 / (high - low)), 0, 255).astype(np.uint8)
    return out


def _read_tiff_crop(path: Path, polygon: list[list[float]], *, dynamic_resolution: bool = True, max_pixels: int = DEFAULT_VLM_MAX_PIXELS, patch_multiple: int = 32) -> tuple[Any, CropBounds]:
    try:
        import numpy as np
        import rasterio
        from rasterio.enums import ColorInterp, Resampling
        from rasterio.windows import Window
        from PIL import Image
    except ImportError:
        try:
            import numpy as np
            import tifffile
            from PIL import Image
            arr = tifffile.imread(str(path))
            if arr.ndim == 3 and arr.shape[0] in (1, 3, 4) and arr.shape[2] not in (1, 3, 4):
                arr = np.moveaxis(arr, 0, 2)
            h_img, w_img = int(arr.shape[0]), int(arr.shape[1])
            bounds = _with_min_render_window(padded_crop_bounds(polygon, w_img, h_img), w_img, h_img)
            el, et, er, eb = bounds.effective_window
            ix0, iy0, ix1, iy1 = max(0, el), max(0, et), min(w_img, er), min(h_img, eb)
            sub_in = arr[iy0:iy1, ix0:ix1]
            if arr.ndim == 2:
                gray_in = _scale_channel(sub_in) if sub_in.dtype != np.uint8 else sub_in
                gray = np.zeros((eb - et, er - el), dtype=np.uint8)
                gray[iy0 - et : iy0 - et + (iy1 - iy0), ix0 - el : ix0 - el + (ix1 - ix0)] = gray_in
                im = Image.fromarray(np.repeat(gray[:, :, None], 3, axis=2), mode="RGB")
            else:
                if sub_in.dtype == np.uint8 and sub_in.shape[2] >= 3:
                    rgb_in = sub_in[:, :, :3].copy()
                else:
                    chs = [_scale_channel(sub_in[:, :, idx]) for idx in range(min(3, sub_in.shape[2]))]
                    rgb_in = np.stack(chs[:3], axis=2) if len(chs) >= 3 else np.repeat(chs[0][:, :, None], 3, axis=2)
                rgb = np.zeros((eb - et, er - el, 3), dtype=np.uint8)
                rgb[iy0 - et : iy0 - et + (iy1 - iy0), ix0 - el : ix0 - el + (ix1 - ix0)] = rgb_in
                im = Image.fromarray(rgb, mode="RGB")
            im = resize_pil_dynamic_qwen_vl(im, dynamic_resolution=dynamic_resolution, max_pixels=max_pixels, patch_multiple=patch_multiple)
            return im, bounds
        except Exception as exc:
            raise VLMReviewError("GeoTIFF VLM crops require rasterio or tifffile + Pillow.") from exc

    with rasterio.open(path) as dataset:
        width, height = int(dataset.width), int(dataset.height)
        # HR-89-EDGE-CROP-PADDING & HR-74-VLM-TINY-EDGE-BBOX-COORD-PARITY: Record exact >=32px boundless render window on CropBounds.
        bounds = _with_min_render_window(padded_crop_bounds(polygon, width, height), width, height)
        eff_l, eff_t, eff_r, eff_b = bounds.effective_window
        eff_w, eff_h = eff_r - eff_l, eff_b - eff_t
        scale = (min(1.0, math.sqrt(max(65536, int(max_pixels)) / float(max(1, eff_w * eff_h)))) if dynamic_resolution else min(1.0, 768 / max(eff_w, eff_h)))
        out_w, out_h = max(1, round(eff_w * scale)), max(1, round(eff_h * scale))
        is_edge_boundless = eff_l < 0 or eff_t < 0 or eff_r > width or eff_b > height
        if is_edge_boundless:
            scale = (min(1.0, math.sqrt(max(65536, int(max_pixels)) / float(max(1, eff_w * eff_h)))) if dynamic_resolution else min(1.0, 768 / max(eff_w, eff_h)))
            out_w, out_h = max(1, round(eff_w * scale)), max(1, round(eff_h * scale))
        window = Window(eff_l, eff_t, eff_w, eff_h)
        if dataset.count == 1:
            try:
                cmap = dataset.colormap(1)
            except (ValueError, KeyError):
                cmap = None
            resamp = Resampling.nearest if cmap else Resampling.bilinear
            band = dataset.read(1, window=window, out_shape=(out_h, out_w), resampling=resamp, masked=True, boundless=is_edge_boundless, fill_value=0)
            if cmap:
                lut = np.zeros((max(cmap) + 1, 4), dtype=np.uint8)
                for key, rgba in cmap.items():
                    if 0 <= int(key) < len(lut):
                        lut[int(key)] = [int(v) for v in rgba]
                raw_band = np.asarray(np.ma.getdata(band))
                indexes = np.clip(raw_band.astype(np.int64), 0, len(lut) - 1)
                rgb = lut[indexes][:, :, :3].copy()
                if np.ma.isMaskedArray(band):
                    rgb[np.ma.getmaskarray(band)] = 0
            else:
                gray = _scale_channel(band)
                rgb = np.repeat(gray[:, :, None], 3, axis=2)
        else:
            interp = list(dataset.colorinterp)
            wanted = [ColorInterp.red, ColorInterp.green, ColorInterp.blue]
            selected = [interp.index(kind) + 1 for kind in wanted if kind in interp]
            if len(selected) < 3:
                selected = list(range(1, min(dataset.count, 3) + 1))
            if len(selected) == 1:
                band = dataset.read(selected[0], window=window, out_shape=(out_h, out_w),
                                    resampling=Resampling.bilinear, masked=True, boundless=is_edge_boundless, fill_value=0)
                gray = _scale_channel(band)
                rgb = np.repeat(gray[:, :, None], 3, axis=2)
            else:
                bands = dataset.read(selected[:3], window=window,
                                     out_shape=(len(selected[:3]), out_h, out_w),
                                     resampling=Resampling.bilinear, masked=True, boundless=is_edge_boundless, fill_value=0)
                if len(selected) >= 3 and all(dataset.dtypes[index - 1] == "uint8" for index in selected[:3]):
                    rgb = np.moveaxis(np.asarray(np.ma.getdata(bands)), 0, 2).astype(np.uint8).copy()
                    if np.ma.isMaskedArray(bands):
                        rgb[np.all(np.ma.getmaskarray(bands), axis=0)] = 0
                else:
                    channels = [_scale_channel(bands[idx]) for idx in range(bands.shape[0])]
                    rgb = np.stack([channels[0], channels[1], channels[2]], axis=2) if len(channels) >= 3 else np.repeat(channels[0][:, :, None], 3, axis=2)
        aligned_im = resize_pil_dynamic_qwen_vl(
            Image.fromarray(rgb, mode="RGB"),
            dynamic_resolution=dynamic_resolution,
            max_pixels=max_pixels,
            patch_multiple=patch_multiple,
        )
        return aligned_im, bounds


def encode_crop_jpeg_bytes(path: str | Path, geometry: dict[str, Any], *, dynamic_resolution: bool = True, max_pixels: int = DEFAULT_VLM_MAX_PIXELS, patch_multiple: int = 32) -> tuple[bytes, CropBounds]:
    """Read and encode a 20%-padded detection crop as bounded JPEG bytes."""
    try:
        from PIL import Image
    except ImportError as exc:
        raise VLMReviewError("VLM image crops require Pillow. Install the application's image components.") from exc
    source = Path(path).expanduser()
    if is_link_or_reparse_point(source) or not source.is_file():
        raise VLMReviewError("A selected detection source image is unavailable or is a linked file.")
    polygon = geometry.get("polygon")
    if not isinstance(polygon, list):
        raise VLMReviewError("Detection source geometry does not contain a polygon.")
    if source.suffix.casefold() in {".tif", ".tiff", ".btf", ".mbtiles"}:
        image, bounds = _read_tiff_crop(source, polygon, dynamic_resolution=dynamic_resolution, max_pixels=max_pixels, patch_multiple=patch_multiple)
    elif source.suffix.casefold() in {".fff", ".seq"}:
        from .flir_radiometry import render_flir_raw_visual_uint8
        gray_u8 = render_flir_raw_visual_uint8(source)
        if gray_u8 is None:
            raise VLMReviewError(f"Could not decode FLIR raw frame crop: {source.name}")
        import numpy as _np_flir
        fw, fh = int(gray_u8.shape[1]), int(gray_u8.shape[0])
        bounds = _with_min_render_window(padded_crop_bounds(polygon, fw, fh), fw, fh)
        pl, pt, pr, pb = bounds.effective_window
        ix0, iy0, ix1, iy1 = max(0, pl), max(0, pt), min(fw, pr), min(fh, pb)
        cropped_u8 = _np_flir.zeros((pb - pt, pr - pl), dtype=gray_u8.dtype)
        cropped_u8[iy0 - pt : iy0 - pt + (iy1 - iy0), ix0 - pl : ix0 - pl + (ix1 - ix0)] = gray_u8[iy0:iy1, ix0:ix1]
        image = resize_pil_dynamic_qwen_vl(Image.fromarray(cropped_u8, mode="L").convert("RGB"), dynamic_resolution=dynamic_resolution, max_pixels=max_pixels, patch_multiple=patch_multiple)
    else:
        try:
            with Image.open(source) as original:
                bounds = _with_min_render_window(padded_crop_bounds(polygon, original.width, original.height), original.width, original.height)
                pl, pt, pr, pb = bounds.effective_window
                image = original.crop((pl, pt, pr, pb))
                if image.mode in {"I", "F"} or image.mode.startswith("I;16"):
                    import numpy as np
                    scaled = _scale_channel(np.asarray(image, dtype=np.float32))
                    image = resize_pil_dynamic_qwen_vl(Image.fromarray(scaled, mode="L").convert("RGB"), dynamic_resolution=dynamic_resolution, max_pixels=max_pixels, patch_multiple=patch_multiple)
                else:
                    image = resize_pil_dynamic_qwen_vl(image.convert("RGB"), dynamic_resolution=dynamic_resolution, max_pixels=max_pixels, patch_multiple=patch_multiple)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise VLMReviewError(f"Could not read a selected detection crop: {exc}") from exc
    output = BytesIO()
    image.save(output, format="JPEG", quality=82, optimize=True)
    payload = output.getvalue()
    if len(payload) > MAX_CROP_BYTES:
        output = BytesIO()
        image.save(output, format="JPEG", quality=68, optimize=True)
        payload = output.getvalue()
    if len(payload) > MAX_CROP_BYTES:
        raise VLMReviewError("A padded detection crop exceeds the VLM image size limit.")
    return payload, bounds


def _encode_crop(path: str | Path, geometry: dict[str, Any]) -> tuple[str, CropBounds]:
    payload, bounds = encode_crop_jpeg_bytes(path, geometry)
    uri = "data:image/jpeg;base64," + base64.b64encode(payload).decode("ascii")
    return uri, bounds


def _parse_json_response(raw: str) -> dict[str, Any]:
    value = strip_vlm_thinking_blocks(raw)
    if value.startswith("```"):
        value = value.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    parsed: Any = None
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", value, flags=re.DOTALL | re.IGNORECASE)
        candidate = fenced.group(1).strip() if fenced else ""
        if candidate:
            try:
                parsed = json.loads(candidate)
            except json.JSONDecodeError:
                parsed = None
        if parsed is None:
            brace_pos = value.find("{")
            if brace_pos >= 0:
                try:
                    parsed, _ = json.JSONDecoder().raw_decode(value[brace_pos:])
                except json.JSONDecodeError:
                    parsed = None
        if parsed is None:
            raise VLMReviewError("VLM returned an invalid structured review response.") from exc
    if not isinstance(parsed, dict) or not isinstance(parsed.get("items"), list):
        raise VLMReviewError("VLM response must contain an items array.")
    return parsed


def analyze_detection_patterns(
    *,
    job_id: str,
    detections: list[dict[str, Any]],
    instruction: str,
    class_taxonomy: list[dict[str, Any]],
    provider: Callable[..., dict[str, Any]] | None = None,
    pattern_memory: dict[str, Any] | None = None,
    app_home: str | Path | None = None,
    project_id: str | None = None,
    module_type: str | None = None,
) -> dict[str, Any]:
    """Compare up to 100 selected detections against an optional saved site pattern."""
    from .ai_provider import chat as default_chat

    prompt = str(instruction or "").strip()
    if not 1 <= len(prompt) <= 2000:
        raise VLMReviewError("Describe the visual pattern in 1–2000 characters.")
    if not isinstance(detections, list) or not 1 <= len(detections) <= MAX_VLM_DETECTIONS:
        raise VLMReviewError(f"VLM pattern analysis supports 1–{MAX_VLM_DETECTIONS} selected detections per request.")
    if not isinstance(class_taxonomy, list) or not class_taxonomy:
        raise VLMReviewError("The canonical issue taxonomy is unavailable.")

    taxonomy_by_name: dict[str, dict[str, Any]] = {}
    for item in class_taxonomy:
        if isinstance(item, dict) and item.get("name"):
            taxonomy_by_name[str(item["name"]).casefold()] = item
            if item.get("display_name"):
                taxonomy_by_name[str(item["display_name"]).casefold()] = item

    reference_memory = pattern_memory if isinstance(pattern_memory, dict) else None
    reference_examples = reference_memory.get("examples", []) if reference_memory else []
    if not isinstance(reference_examples, list) or len(reference_examples) > 8:
        raise VLMReviewError("Saved visual pattern reference set is invalid.")
    reference_examples = [item for item in reference_examples if isinstance(item, dict) and item.get("image_url")]
    crop_metadata: dict[str, dict[str, Any]] = {}
    prepared: list[tuple[str, str]] = []
    any_multiview_composite = False
    for item in detections:
        detection_id = str(item.get("id") or "").strip()
        if not detection_id or detection_id in crop_metadata:
            raise VLMReviewError("Selected detections must have unique IDs.")
        geometry = item.get("geometry") if isinstance(item.get("geometry"), dict) else {}
        raw_markers = item.get("raw_image_markers") if isinstance(item.get("raw_image_markers"), list) else None
        if raw_markers:
            import base64 as _b64
            jpg_bytes, bounds = encode_crop_jpeg_bytes(item.get("asset_path") or "", geometry)
            try:
                from .vlm_service import build_multiview_vlm_composite_jpeg
                merged_jpg = build_multiview_vlm_composite_jpeg(jpg_bytes, raw_markers)
                if merged_jpg and merged_jpg is not jpg_bytes:
                    jpg_bytes = merged_jpg
                    any_multiview_composite = True
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback at line 451", exc_info=True)
            data_uri = "data:image/jpeg;base64," + _b64.b64encode(jpg_bytes).decode("ascii")
        else:
            data_uri, bounds = _encode_crop(item.get("asset_path") or "", geometry)
        try:
            current_index = int(item.get("class_index", item.get("model_index", -1)))
            current_confidence = float(item.get("confidence") or 0.0)
        except (TypeError, ValueError, OverflowError) as exc:
            raise VLMReviewError("Selected detection metadata contains an invalid class or confidence.") from exc
        if not math.isfinite(current_confidence):
            current_confidence = 0.0
        from .config import optional_finite_float as _opt_float

        crop_metadata[detection_id] = {
            "current_class_index": current_index,
            "current_class_name": str(item.get("class_name") or ""),
            "current_confidence": min(1.0, max(0.0, current_confidence)),
            "review_status": str(item.get("review_status") or "needs_review"),
            "t_max_c": _opt_float(item.get("t_max_c")),
            "t_min_c": _opt_float(item.get("t_min_c")),
            "t_ref_c": _opt_float(item.get("t_ref_c")),
            "delta_t_c": _opt_float(item.get("delta_t_c")),
            "consensus_frame_count": max(1, int(item.get("consensus_frame_count") or 1)),
            "notes": str(item.get("notes") or "").strip()[:240],
            "crop_bounds": [bounds.left, bounds.top, bounds.right, bounds.bottom],
        }
        prepared.append((detection_id, data_uri))

    if provider is not None:
        caller = provider
    else:
        def _default_vlm_caller(msgs: Any, **kw: Any) -> Any:
            return default_chat(msgs, target="vlm", **kw)
        caller = _default_vlm_caller
    raw_findings: list[dict[str, Any]] = []
    system = {"role": "system", "content": (
        "You are a careful vision-language reviewer for solar PV thermal inspection. Analyse only the "
        "provided padded detection crops. Be conservative and do not claim electrical root cause or safety."
    )}
    for offset in range(0, len(prepared), MAX_VLM_CROP_BATCH):
        batch = prepared[offset:offset + MAX_VLM_CROP_BATCH]
        content: list[dict[str, Any]] = [{
            "type": "text",
            "text": (
                "Compare these solar-PV thermal detection crops against the operator's visual pattern description. "
                "Each crop has an exact detection ID. Distinguish evidence from inference. Do not invent IDs, "
                "measurements or classes. A suggested class must exactly match a canonical class name or display name. "
                "Mark uncertain when evidence is weak. "
                + (
                    "Images may be either a single 20%-padded orthomosaic crop OR a 3-panel multi-view composite "
                    "[ORTHOMOSAIC CROP | RAW THERMAL VIEW #1 | RAW THERMAL VIEW #2] showing multi-angle glare verification. "
                    if any_multiview_composite
                    else "Each crop has 20% padding on every side of the original detection box, clipped at image edges. "
                )
                + "Return ONLY JSON shaped as "
                "{\"items\":[{\"detection_id\":string,\"matches_pattern\":boolean,"
                "\"pattern\":string,\"suggested_class\":string|null,\"confidence\":number,\"review_decision\":\"keep\"|\"reject\"|\"uncertain\","
                "\"uncertain\":boolean,\"explanation\":string}]}. Return exactly one result per crop. "
                "Use review_decision=keep or reject only for a clear visual decision under the operator rule; otherwise uncertain. "
                "Do not suggest a class change just because detections share the same source class. "
                + ("Compare candidate crops against the saved site pattern shown as REFERENCE examples. "
                   "Reference pattern name: " + str(reference_memory.get("name")) + ". Description: "
                   + str(reference_memory.get("description")) + ". If a target class is recorded, use that "
                   "canonical target class only when the crop visibly matches the reference pattern. "
                   if reference_memory else "")
                + (lambda _cls_list, _dt_list: (
                    "\nRetrieved IEC TS 62446-3 & Site RAG Triage Rules:\n" + "\n".join(
                        f"- [{r.get('standard')}] {r.get('title')}: {r.get('guidance')}"
                        for r in __import__("thermoai.hybrid_pipeline", fromlist=["HybridRAGStore"])
                        .HybridRAGStore(
                            Path(app_home)
                            if app_home
                            else Path(os.environ.get("SOLARPV_HOME") or os.environ.get("SOLARPV_APP_HOME") or (Path.home() / ".solarpv"))
                        )
                        .retrieve_context(
                            project_id=str(project_id or "default"),
                            query=prompt,
                            class_names=_cls_list,
                            delta_t_values=_dt_list,
                            module_type=module_type,
                            top_k=5,
                        )
                    )
                ))(
                    [crop_metadata[did]["current_class_name"] for did, _ in batch],
                    [crop_metadata[did]["delta_t_c"] for did, _ in batch if crop_metadata[did]["delta_t_c"] is not None],
                )
                + f"\nOperator instruction: {prompt}\nInference job: {job_id}"
                + (f"\nSite PV module technology: {module_type}" if module_type else "")
                + f"\nCanonical issue taxonomy: {json.dumps(class_taxonomy, ensure_ascii=False)}"
            ),
        }]
        for ref_index, example in enumerate(reference_examples, start=1):
            content.append({"type": "text", "text": (
                f"REFERENCE PATTERN EXAMPLE {ref_index}: saved class "
                f"{example.get('source_class_name')}; bounds {example.get('crop_bounds')}."
            )})
            content.append({"type": "image_url", "image_url": {"url": str(example["image_url"])}})
        for detection_id, data_uri in batch:
            current = crop_metadata[detection_id]
            therm_parts = [f"status: {current['review_status']}", f"triangulated_frames: {current['consensus_frame_count']}"]
            if current["t_max_c"] is not None:
                therm_parts.append(f"T_max: {current['t_max_c']:.1f}C")
            if current["t_min_c"] is not None:
                therm_parts.append(f"T_peer_min: {current['t_min_c']:.1f}C")
            if current["delta_t_c"] is not None:
                therm_parts.append(f"Delta_T: {current['delta_t_c']:.1f}C")
            if current["notes"]:
                therm_parts.append(f"notes: {current['notes']}")
            content.append({"type": "text", "text": (
                f"Detection ID: {detection_id}; current class: {current['current_class_name']}; "
                f"YOLO confidence: {current['current_confidence']:.4f}; " + "; ".join(therm_parts) + ". Crop follows."
            )})
            content.append({"type": "image_url", "image_url": {"url": data_uri}})
        response = caller(
            [system, {"role": "user", "content": content}],
            max_tokens=2400, temperature=0.1,
        )
        parsed = _parse_json_response(str(response.get("content") or ""))
        raw_findings.extend(item for item in parsed["items"] if isinstance(item, dict))

    allowed_ids = set(crop_metadata)
    seen: set[str] = set()
    findings: list[dict[str, Any]] = []
    for raw in raw_findings:
        detection_id = str(raw.get("detection_id") or "")
        if detection_id not in allowed_ids or detection_id in seen:
            continue
        seen.add(detection_id)
        try:
            confidence = float(raw.get("confidence", 0.0))
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = min(1.0, max(0.0, confidence)) if math.isfinite(confidence) else 0.0
        suggested_name = str(raw.get("suggested_class") or "").strip()
        suggested = taxonomy_by_name.get(suggested_name.casefold())
        current = crop_metadata[detection_id]
        matches = raw.get("matches_pattern") is True
        uncertain = raw.get("uncertain") is not False or confidence < 0.70 or bool(suggested_name and suggested is None)
        decision = str(raw.get("review_decision") or "").strip().casefold()
        if decision not in {"keep", "reject"} or uncertain:
            decision = "uncertain"
        target = None
        if suggested is not None and matches and not uncertain:
            target = {
                "class_index": int(suggested["model_index"]),
                "class_id": int(suggested["class_id"]),
                "class_name": str(suggested["name"]),
                "display_name": str(suggested["display_name"]),
            }
        findings.append({
            "detection_id": detection_id,
            "current_class_index": current["current_class_index"],
            "current_class_name": current["current_class_name"],
            "current_confidence": current["current_confidence"],
            "matches_pattern": matches, "pattern": str(raw.get("pattern") or "")[:240],
            "suggested_class": target, "confidence": confidence, "uncertain": uncertain, "review_decision": decision,
            "explanation": str(raw.get("explanation") or "")[:600],
            "crop_bounds": current["crop_bounds"],
            "bbox_2d": parse_qwen_bbox_2d(raw.get("bbox_2d")),
        })
    for detection_id, current in crop_metadata.items():
        if detection_id not in seen:
            findings.append({
                "detection_id": detection_id, "current_class_index": current["current_class_index"],
                "current_class_name": current["current_class_name"], "current_confidence": current["current_confidence"],
                "matches_pattern": False, "pattern": "", "suggested_class": None,
                "confidence": 0.0, "uncertain": True,
                "explanation": "The VLM did not return an assessment for this crop.",
                "crop_bounds": current["crop_bounds"],
            })
    matches_count = sum(1 for item in findings if item["matches_pattern"] and not item["uncertain"])
    uncertain_count = sum(1 for item in findings if item["uncertain"])
    changes = [
        {
            "detection_id": item["detection_id"],
            "class_index": item["suggested_class"]["class_index"],
            "expected_class_index": item["current_class_index"],
        }
        for item in findings
        if item["matches_pattern"] and not item["uncertain"] and item["suggested_class"]
        and item["suggested_class"]["class_index"] != item["current_class_index"]
    ]
    return {
        "job_id": job_id, "instruction": prompt, "padding_fraction": 0.20,
        "pattern_id": reference_memory.get("pattern_id") if reference_memory else None,
        "pattern_name": reference_memory.get("name") if reference_memory else None,
        "analysed_count": len(findings), "matches_count": matches_count,
        "uncertain_count": uncertain_count, "suggested_change_count": len(changes),
        "provider_batch_count": math.ceil(len(prepared) / MAX_VLM_CROP_BATCH),
        "findings": findings, "suggested_changes": changes, "read_only": True,
    }


class VLMReviewLedger:
    """Short-lived, conversation-bound source of truth for VLM-approved candidate changes."""

    def __init__(self, path: str | Path, *, ttl_seconds: int = 1800):
        self.path = Path(path).expanduser().absolute()
        if is_link_or_reparse_point(self.path):
            raise RuntimeError("VLM proposal ledger cannot be a linked file.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and not is_regular_nonsymlink_file(self.path):
            raise RuntimeError("VLM proposal ledger must be a regular file.")
        if not 60 <= int(ttl_seconds) <= 7200:
            raise ValueError("VLM proposal lifetime must be between 1 and 120 minutes.")
        self.ttl_seconds = int(ttl_seconds)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("""CREATE TABLE IF NOT EXISTS proposals(
                proposal_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, job_id TEXT NOT NULL,
                changes_json TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
                consumed_at TEXT
            )""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_vlm_proposals_expiry ON proposals(expires_at)")
            conn.execute("""CREATE TABLE IF NOT EXISTS visual_patterns(
                pattern_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, name TEXT NOT NULL,
                description TEXT NOT NULL, target_class_index INTEGER, target_class_name TEXT,
                source_job_id TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                UNIQUE(project_id,name)
            )""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_visual_patterns_project ON visual_patterns(project_id,updated_at)")
            conn.execute("""CREATE TABLE IF NOT EXISTS visual_pattern_examples(
                example_id TEXT PRIMARY KEY, pattern_id TEXT NOT NULL REFERENCES visual_patterns(pattern_id) ON DELETE CASCADE,
                source_detection_id TEXT, source_class_index INTEGER NOT NULL, source_class_name TEXT NOT NULL,
                crop_bounds_json TEXT NOT NULL, crop_jpeg BLOB NOT NULL, created_at TEXT NOT NULL
            )""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_visual_pattern_examples_pattern ON visual_pattern_examples(pattern_id,created_at)")
        if os.name != "nt":
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 679")

    @staticmethod
    def _canonical_conversation_id(conversation_id: str) -> str:
        try:
            return str(uuid.UUID(str(conversation_id).strip()))
        except (TypeError, ValueError, AttributeError) as exc:
            raise VLMReviewError("A saved Co-Pilot conversation UUID is required for VLM proposals.") from exc

    @contextmanager
    def _connect(self):
        if is_link_or_reparse_point(self.path) or (self.path.exists() and not is_regular_nonsymlink_file(self.path)):
            raise RuntimeError("VLM proposal ledger path changed to a linked or non-regular file.")
        from .core.sqlite import open_tuned_sqlite
        conn = open_tuned_sqlite(self.path, busy_timeout_ms=30000, wal=True, foreign_keys=True, row_factory=sqlite3.Row)
        try:
            yield conn
            if conn.in_transaction:
                conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

    def create(self, *, conversation_id: str, job_id: str, changes: list[dict[str, Any]]) -> str | None:
        """Execute create on ``VLMReviewLedger``."""
        canonical_conv = self._canonical_conversation_id(conversation_id)
        if not job_id or not isinstance(changes, list) or not changes:
            return None
        clean: dict[str, int] = {}
        for item in changes:
            if not isinstance(item, dict):
                raise VLMReviewError("VLM suggested-change list is invalid.")
            detection_id = str(item.get("detection_id") or "")
            class_index = item.get("class_index")
            expected_class_index = item.get("expected_class_index")
            if (not detection_id or isinstance(class_index, bool) or not isinstance(class_index, int)
                    or not 0 <= class_index <= 40
                    or isinstance(expected_class_index, bool) or not isinstance(expected_class_index, int)
                    or not 0 <= expected_class_index <= 40):
                raise VLMReviewError("VLM suggested-change entry is invalid.")
            if detection_id in clean:
                raise VLMReviewError("VLM suggested-change list contains duplicate detection IDs.")
            clean[detection_id] = {
                "class_index": class_index, "expected_class_index": expected_class_index,
            }
        proposal_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM proposals WHERE expires_at<=?", (now.isoformat(timespec="seconds"),))
            conn.execute(
                "INSERT INTO proposals(proposal_id,conversation_id,job_id,changes_json,created_at,expires_at) VALUES(?,?,?,?,?,?)",
                (proposal_id, canonical_conv, str(job_id),
                 json.dumps(clean, sort_keys=True, separators=(",", ":")),
                 now.isoformat(timespec="seconds"),
                 (now + timedelta(seconds=self.ttl_seconds)).isoformat(timespec="seconds")),
            )
        return proposal_id


    def save_pattern(
        self, *, project_id: str, job_id: str, name: str, description: str,
        target_class_index: int | None, target_class_name: str | None,
        detections: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Persist operator-approved reference crops in the project-scoped visual pattern library."""
        clean_project = str(project_id or "").strip()
        clean_job = str(job_id or "").strip()
        clean_name = str(name or "").strip()
        clean_description = str(description or "").strip()
        if not clean_project or len(clean_project) > 128 or not clean_job or len(clean_job) > 128:
            raise VLMReviewError("A valid project and completed inference job are required.")
        if not 2 <= len(clean_name) <= 100 or len(clean_description) < 8 or len(clean_description) > 2000:
            raise VLMReviewError("Pattern name must be 2–100 characters and description 8–2000 characters.")
        if not isinstance(detections, list) or not 1 <= len(detections) <= 8:
            raise VLMReviewError("Save between 1 and 8 representative detection crops per pattern.")
        if target_class_index is not None and (
            isinstance(target_class_index, bool) or not isinstance(target_class_index, int)
            or not 0 <= target_class_index <= 40
        ):
            raise VLMReviewError("The pattern target class is outside the canonical 41-class taxonomy.")
        examples: list[dict[str, Any]] = []
        unique: set[str] = set()
        for item in detections:
            detection_id = str(item.get("id") or "").strip()
            if not detection_id or detection_id in unique:
                raise VLMReviewError("Pattern reference detections must have unique IDs.")
            unique.add(detection_id)
            geometry = item.get("geometry") if isinstance(item.get("geometry"), dict) else {}
            data_uri, bounds = _encode_crop(item.get("asset_path") or "", geometry)
            try:
                encoded = data_uri.split(",", 1)[1]
                crop_bytes = base64.b64decode(encoded, validate=True)
                class_index = int(item.get("class_index", item.get("model_index", -1)))
            except (IndexError, ValueError, TypeError) as exc:
                raise VLMReviewError("A pattern reference detection has invalid crop or class metadata.") from exc
            if not 0 <= class_index <= 40:
                raise VLMReviewError("A pattern reference source class is outside the canonical taxonomy.")
            examples.append({
                "detection_id": detection_id, "class_index": class_index,
                "class_name": str(item.get("class_name") or f"class_{class_index}"),
                "crop_bounds": [bounds.left, bounds.top, bounds.right, bounds.bottom],
                "crop_jpeg": crop_bytes,
            })
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        pattern_id = uuid.uuid4().hex
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT pattern_id FROM visual_patterns WHERE project_id=? AND lower(name)=lower(?)",
                (clean_project, clean_name),
            ).fetchone()
            if existing:
                pattern_id = str(existing["pattern_id"])
                conn.execute("DELETE FROM visual_pattern_examples WHERE pattern_id=?", (pattern_id,))
                conn.execute(
                    "UPDATE visual_patterns SET description=?,target_class_index=?,target_class_name=?,"
                    "source_job_id=?,updated_at=? WHERE pattern_id=?",
                    (clean_description, target_class_index, target_class_name, clean_job, now, pattern_id),
                )
            else:
                pattern_count = conn.execute(
                    "SELECT COUNT(*) AS n FROM visual_patterns WHERE project_id=?", (clean_project,)
                ).fetchone()["n"]
                if int(pattern_count or 0) >= MAX_VLM_PATTERNS_PER_PROJECT:
                    raise VLMReviewError(
                        f"This project has reached the limit of {MAX_VLM_PATTERNS_PER_PROJECT} saved visual patterns."
                    )
                conn.execute(
                    "INSERT INTO visual_patterns(pattern_id,project_id,name,description,target_class_index,"
                    "target_class_name,source_job_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                    (pattern_id, clean_project, clean_name, clean_description, target_class_index,
                     target_class_name, clean_job, now, now),
                )
            current_bytes = conn.execute(
                "SELECT COALESCE(SUM(length(e.crop_jpeg)),0) AS n FROM visual_pattern_examples e "
                "JOIN visual_patterns p ON p.pattern_id=e.pattern_id WHERE p.project_id=?",
                (clean_project,),
            ).fetchone()["n"]
            proposed_bytes = sum(len(example["crop_jpeg"]) for example in examples)
            if int(current_bytes or 0) + proposed_bytes > MAX_VLM_PATTERN_STORAGE_BYTES:
                raise VLMReviewError(
                    "The project's saved visual pattern library has reached its 100 MiB storage limit. "
                    "Remove older references before saving another pattern."
                )
            for example in examples:
                conn.execute(
                    "INSERT INTO visual_pattern_examples(example_id,pattern_id,source_detection_id,source_class_index,"
                    "source_class_name,crop_bounds_json,crop_jpeg,created_at) VALUES(?,?,?,?,?,?,?,?)",
                    (uuid.uuid4().hex, pattern_id, example["detection_id"], example["class_index"],
                     example["class_name"], json.dumps(example["crop_bounds"]), example["crop_jpeg"], now),
                )
        return {
            "pattern_id": pattern_id, "project_id": clean_project, "name": clean_name,
            "description": clean_description, "target_class_index": target_class_index,
            "target_class_name": target_class_name, "example_count": len(examples),
            "source_job_id": clean_job, "updated_at": now,
        }

    def list_patterns(self, project_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        """Return metadata only; crop bytes are disclosed only to an explicit VLM comparison."""
        if not str(project_id or "").strip():
            raise VLMReviewError("A project ID is required for the site pattern library.")
        page_limit = max(1, min(100, int(limit)))
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT p.*,COUNT(e.example_id) AS example_count FROM visual_patterns p "
                "LEFT JOIN visual_pattern_examples e ON e.pattern_id=p.pattern_id "
                "WHERE p.project_id=? GROUP BY p.pattern_id ORDER BY p.updated_at DESC LIMIT ?",
                (str(project_id), page_limit),
            ).fetchall()
        return [{
            "pattern_id": row["pattern_id"], "project_id": row["project_id"],
            "name": row["name"], "description": row["description"],
            "target_class_index": row["target_class_index"], "target_class_name": row["target_class_name"],
            "source_job_id": row["source_job_id"], "example_count": int(row["example_count"]),
            "created_at": row["created_at"], "updated_at": row["updated_at"],
        } for row in rows]

    def get_pattern(self, project_id: str, pattern_id: str) -> dict[str, Any] | None:
        """Load one project-bound reference pattern and its bounded JPEG crops."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM visual_patterns WHERE project_id=? AND pattern_id=?",
                (str(project_id), str(pattern_id)),
            ).fetchone()
            if row is None:
                return None
            examples = conn.execute(
                "SELECT source_class_index,source_class_name,crop_bounds_json,crop_jpeg "
                "FROM visual_pattern_examples WHERE pattern_id=? ORDER BY created_at,example_id LIMIT 8",
                (str(pattern_id),),
            ).fetchall()
        return {
            "pattern_id": row["pattern_id"], "project_id": row["project_id"],
            "name": row["name"], "description": row["description"],
            "target_class_index": row["target_class_index"], "target_class_name": row["target_class_name"],
            "source_job_id": row["source_job_id"],
            "examples": [{
                "source_class_index": int(item["source_class_index"]),
                "source_class_name": str(item["source_class_name"]),
                "crop_bounds": json.loads(item["crop_bounds_json"]),
                "image_url": "data:image/jpeg;base64," + base64.b64encode(item["crop_jpeg"]).decode("ascii"),
            } for item in examples],
        }

    get_pattern_with_examples = get_pattern

    def consume(self, *, conversation_id: str, job_id: str, proposal_id: str, changes: list[dict[str, Any]]) -> None:
        """Execute consume on ``VLMReviewLedger``."""
        self.validate(proposal_id, conversation_id=conversation_id, job_id=job_id, changes=changes, consume=True)

    def delete_pattern(self, project_id: str, pattern_id: str) -> bool:
        """Delete one project-scoped visual pattern and cascade-remove its reference crops."""
        clean_project = str(project_id or "").strip()
        clean_pattern = str(pattern_id or "").strip()
        if not clean_project or not re.fullmatch(r"[0-9a-f]{32}", clean_pattern):
            raise VLMReviewError("Invalid project or visual pattern identifier.")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM visual_pattern_examples WHERE pattern_id IN (SELECT pattern_id FROM visual_patterns WHERE project_id=? AND pattern_id=?)", (clean_project, clean_pattern))
            cur = conn.execute(
                "DELETE FROM visual_patterns WHERE project_id=? AND pattern_id=?",
                (clean_project, clean_pattern),
            )
            return cur.rowcount > 0

    def validate(self, proposal_id: str, *, conversation_id: str, job_id: str,
                 changes: list[dict[str, Any]], consume: bool = False) -> None:
        """Execute validate on ``VLMReviewLedger``."""
        canonical_conv = self._canonical_conversation_id(conversation_id)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._connect() as conn:
            if consume:
                conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM proposals WHERE proposal_id=? AND lower(conversation_id)=? AND job_id=? "
                "AND expires_at>? AND consumed_at IS NULL",
                (str(proposal_id), canonical_conv, str(job_id), now),
            ).fetchone()
            if row is None:
                raise VLMReviewError("The VLM proposal is missing, expired, already used, or belongs to another conversation/job.")
            allowed = json.loads(row["changes_json"])
            if not isinstance(changes, list) or not changes or len(changes) > len(allowed):
                raise VLMReviewError("Batch changes do not match the saved VLM proposal.")
            used: set[str] = set()
            for item in changes:
                if not isinstance(item, dict):
                    raise VLMReviewError("Batch changes do not match the saved VLM proposal.")
                detection_id = str(item.get("detection_id") or "")
                class_index = item.get("class_index")
                expected_class_index = item.get("expected_class_index")
                expected = allowed.get(detection_id)
                if (detection_id in used or not isinstance(expected, dict)
                        or expected.get("class_index") != class_index
                        or expected.get("expected_class_index") != expected_class_index):
                    raise VLMReviewError("A batch entry was not proposed by the matching VLM review.")
                used.add(detection_id)
            if consume:
                conn.execute("UPDATE proposals SET consumed_at=? WHERE proposal_id=? AND consumed_at IS NULL",
                             (now, str(proposal_id)))

    def release_consumed(self, proposal_id: str, *, conversation_id: str | None = None, job_id: str | None = None) -> None:
        """Restore a claimed proposal if the downstream detection database commit fails."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conversation_id and job_id:
                canonical_conv = self._canonical_conversation_id(conversation_id)
                conn.execute(
                    "UPDATE proposals SET consumed_at=NULL WHERE proposal_id=? AND lower(conversation_id)=? AND job_id=?",
                    (str(proposal_id), canonical_conv, str(job_id)),
                )
            else:
                conn.execute("UPDATE proposals SET consumed_at=NULL WHERE proposal_id=?", (str(proposal_id),))
