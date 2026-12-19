"""Shared optional display normalization for thermal raster model inputs."""
from __future__ import annotations

import logging
import os
from typing import Iterable

import numpy as np

DEFAULT_PROFILE = "percentile_1_99"
SUPPORTED_PROFILES = frozenset({DEFAULT_PROFILE, "mad_4"})
SUPPORTED_CONTRAST_METHODS = frozenset({"none", "auto", "clahe", "wallis", "both"})


def resolve_contrast_method(method: str | None = None, legacy_enabled: bool = False) -> str:
    """Resolve requested thermal contrast method with legacy boolean fallback."""
    raw = str(method or "").strip().casefold()
    if raw in {"wallis_clahe", "clahe_wallis"}:
        raw = "both"
    if raw in SUPPORTED_CONTRAST_METHODS:
        if raw == "none" and legacy_enabled:
            return "clahe"
        return raw
    return "clahe" if legacy_enabled else "none"


def active_profile_name() -> str:
    """Return the application-wide contrast profile; legacy percentile scaling is default."""
    value = os.environ.get("SOLARPV_THERMAL_CONTRAST_PROFILE", DEFAULT_PROFILE).strip().casefold()
    if value not in SUPPORTED_PROFILES:
        logging.warning("Unsupported SOLARPV_THERMAL_CONTRAST_PROFILE=%r; using %s", value, DEFAULT_PROFILE)
        return DEFAULT_PROFILE
    return value


def estimate_value_range(values: Iterable[float] | np.ndarray, profile: str | None = None) -> tuple[float, float] | None:
    """Estimate one pooled range from valid samples, preserving the legacy default."""
    selected = profile or active_profile_name()
    if selected not in SUPPORTED_PROFILES:
        raise ValueError(f"Unsupported thermal contrast profile: {selected}")
    sample = (np.asarray(values, dtype=np.float32).reshape(-1)
              if isinstance(values, (np.ndarray, list, tuple))
              else np.fromiter(values, dtype=np.float32))
    sample = sample[np.isfinite(sample)]
    if sample.size < 2:
        return None
    minimum, maximum = float(sample.min()), float(sample.max())
    if maximum <= minimum:
        return None
    if selected == "mad_4":
        median = float(np.median(sample))
        mad = float(np.median(np.abs(sample - median)))
        robust_sigma = 1.4826 * mad
        if math_is_finite_positive(robust_sigma):
            low = max(minimum, median - 4.0 * robust_sigma)
            high = min(maximum, median + 4.0 * robust_sigma)
        else:
            low, high = np.percentile(sample, (1.0, 99.0))
    else:
        low, high = np.percentile(sample, (1.0, 99.0))
    low, high = float(low), float(high)
    return (low, high) if np.isfinite(low) and np.isfinite(high) and high > low else None


def math_is_finite_positive(value: float) -> bool:
    return bool(np.isfinite(value) and value > 1e-9)


def _validate_rgb_and_mask(
    rgb_uint8: np.ndarray,
    valid_mask: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray | None, bool]:
    """Validate HxWx3 uint8 RGB array and optional 2D/3D valid mask."""
    arr = np.asarray(rgb_uint8)
    if arr.ndim != 3 or arr.shape[2] < 3:
        raise ValueError(f"Expected HxWx3 RGB uint8 array, got shape {arr.shape}")
    if arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    rgb = arr[:, :, :3].copy()
    if rgb.shape[0] == 0 or rgb.shape[1] == 0:
        return rgb, None, True

    pixel_valid: np.ndarray | None = None
    if valid_mask is not None:
        mask = np.asarray(valid_mask, dtype=bool)
        if mask.ndim == 3:
            if mask.shape[0] in (1, 3, 4) and mask.shape[2] not in (1, 3, 4) and mask.shape[1:] == rgb.shape[:2]:
                mask = np.transpose(mask, (1, 2, 0))
            pixel_valid = np.any(mask, axis=2)
        elif mask.ndim == 2:
            pixel_valid = mask
        else:
            raise ValueError(f"Unsupported valid_mask shape: {mask.shape}")
        if pixel_valid.shape != rgb.shape[:2]:
            raise ValueError(f"valid_mask shape {pixel_valid.shape} does not match image {rgb.shape[:2]}")
        if not np.any(pixel_valid):
            return np.zeros_like(rgb), pixel_valid, True
    return rgb, pixel_valid, False


def _box_sum_2d(arr: np.ndarray, radius: int) -> np.ndarray:
    """Fast 2D box sum over (2*radius+1)x(2*radius+1) window using reflect padding."""
    k = 2 * radius + 1
    try:
        import cv2

        return cv2.boxFilter(arr, ddepth=cv2.CV_32F, ksize=(k, k), normalize=False, borderType=cv2.BORDER_REFLECT_101)
    except ImportError:
        padded = np.pad(arr.astype(np.float32), ((radius, radius), (radius, radius)), mode="reflect")
        cs = np.zeros((padded.shape[0] + 1, padded.shape[1] + 1), dtype=np.float64)
        cs[1:, 1:] = np.cumsum(np.cumsum(padded, axis=0), axis=1)
        h, w = arr.shape
        return (cs[k : k + h, k : k + w] - cs[:h, k : k + w] - cs[k : k + h, :w] + cs[:h, :w]).astype(np.float32)


def apply_wallis_contrast_normalization(
    rgb_uint8: np.ndarray,
    valid_mask: np.ndarray | None = None,
    *,
    window_size: int = 31,
    target_mean: float = 128.0,
    target_std: float = 55.0,
    contrast_factor: float = 0.8,
    brightness_factor: float = 0.5,
    _allow_chunking: bool = True,
) -> np.ndarray:
    """Enhance local thermal contrast using a masked Wallis adaptive filter on LAB luminance.

    Adjusts local mean and local standard deviation toward (target_mean, target_std)
    while preserving color palette hue and ignoring masked/nodata borders.
    """
    rgb, pixel_valid, is_empty = _validate_rgb_and_mask(rgb_uint8, valid_mask)
    if is_empty:
        return rgb

    win = max(5, int(window_size))
    if win % 2 == 0:
        win += 1
    min_dim = min(rgb.shape[0], rgb.shape[1])
    if min_dim < 5:
        return rgb
    win = min(win, min_dim if min_dim % 2 == 1 else max(3, min_dim - 1))
    radius = max(1, win // 2)

    c = float(np.clip(contrast_factor, 0.01, 0.99))
    b = float(np.clip(brightness_factor, 0.0, 1.0))
    m_t = float(np.clip(target_mean, 1.0, 254.0))
    s_t = float(max(5.0, target_std))

    h, w = rgb.shape[:2]
    if _allow_chunking and h * w > 4_000_000:
        out = np.empty_like(rgb)
        block = 2048
        halo = radius + 4
        for y0 in range(0, h, block):
            y1 = min(h, y0 + block)
            sy0 = max(0, y0 - halo)
            sy1 = min(h, y1 + halo)
            for x0 in range(0, w, block):
                x1 = min(w, x0 + block)
                sx0 = max(0, x0 - halo)
                sx1 = min(w, x1 + halo)
                sub_mask = pixel_valid[sy0:sy1, sx0:sx1] if pixel_valid is not None else None
                sub_out = apply_wallis_contrast_normalization(
                    rgb[sy0:sy1, sx0:sx1],
                    sub_mask,
                    window_size=win,
                    target_mean=m_t,
                    target_std=s_t,
                    contrast_factor=c,
                    brightness_factor=b,
                    _allow_chunking=False,
                )
                out[y0:y1, x0:x1] = sub_out[(y0 - sy0):(y1 - sy0), (x0 - sx0):(x1 - sx0)]
        return out

    try:
        import cv2

        lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
        l_chan, a_chan, b_chan = cv2.split(lab)
        del lab
        l_f = l_chan.astype(np.float32)
        has_cv2 = True
    except ImportError:
        l_f = (0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]).astype(np.float32)
        has_cv2 = False

    mask_f = pixel_valid.astype(np.float32) if pixel_valid is not None else np.ones((h, w), dtype=np.float32)
    count = _box_sum_2d(mask_f, radius)
    np.maximum(count, 1.0, out=count)
    local_mean = _box_sum_2d(l_f * mask_f, radius)
    local_mean /= count
    local_sq_mean = _box_sum_2d((l_f * l_f) * mask_f, radius)
    local_sq_mean /= count
    del mask_f, count

    local_var = local_sq_mean
    local_var -= local_mean * local_mean
    np.maximum(local_var, 0.0, out=local_var)
    local_std = np.sqrt(local_var, out=local_var)

    gain = (c * s_t) / (c * local_std + (1.0 - c) * s_t)
    del local_std
    l_wallis = (l_f - local_mean) * gain
    del gain
    l_wallis += b * m_t + (1.0 - b) * local_mean
    del local_mean
    np.clip(l_wallis, 0.0, 255.0, out=l_wallis)

    if has_cv2:
        merged = cv2.merge((l_wallis.astype(np.uint8), a_chan, b_chan))
        del l_wallis, a_chan, b_chan, l_f
        out = cv2.cvtColor(merged, cv2.COLOR_LAB2RGB)
        del merged
    else:
        scale = l_wallis / np.maximum(l_f, 1.0)
        del l_wallis, l_f
        out = np.clip(rgb.astype(np.float32) * scale[:, :, None], 0.0, 255.0).astype(np.uint8)

    if pixel_valid is not None:
        out[~pixel_valid] = 0
    return out


def estimate_pv_table_mask(
    rgb_uint8: np.ndarray,
    valid_mask: np.ndarray | None = None,
) -> np.ndarray:
    """Estimate a boolean mask covering PV module tables while excluding ground/roads.

    Uses fast downsampled local brightness + high-frequency texture filtering with
    morphological closing and interior hole-filling so hot cells/modules inside a
    table remain included.
    """
    rgb, pixel_valid, is_empty = _validate_rgb_and_mask(rgb_uint8, valid_mask)
    h, w = rgb.shape[:2]
    if is_empty:
        return np.zeros((h, w), dtype=bool)
    valid = pixel_valid if pixel_valid is not None else np.ones((h, w), dtype=bool)

    try:
        import cv2

        max_dim = max(h, w)
        scale = min(1.0, 1400.0 / float(max_dim)) if max_dim > 1400 else 1.0
        if scale < 1.0:
            sw = max(32, int(round(w * scale)))
            sh = max(32, int(round(h * scale)))
            rgb_s = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA)
            valid_s = cv2.resize(valid.astype(np.uint8), (sw, sh), interpolation=cv2.INTER_NEAREST) > 0
        else:
            rgb_s = rgb
            valid_s = valid

        if not np.any(valid_s):
            return valid.copy()

        lab_s = cv2.cvtColor(rgb_s, cv2.COLOR_RGB2LAB)
        l_s = lab_s[:, :, 0].astype(np.float32)
        l_blur = cv2.GaussianBlur(l_s, (7, 7), 0)
        hf = np.abs(l_s - l_blur)
        hf_smooth = cv2.GaussianBlur(hf, (11, 11), 0)
        l_smooth = cv2.GaussianBlur(l_s, (19, 19), 0)

        v_l = l_smooth[valid_s]
        v_hf = hf_smooth[valid_s]
        if v_l.size < 64:
            return valid.copy()

        l_low, l_high = np.percentile(np.asarray(v_l, dtype=np.float64), (10.0, 86.0))
        hf_high = np.percentile(np.asarray(v_hf, dtype=np.float64), 68.0)

        cand = valid_s & (l_smooth >= l_low) & (l_smooth <= l_high) & (hf_smooth <= hf_high)
        mask_u8 = cand.astype(np.uint8) * 255
        k_close = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
        k_open = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
        mask_u8 = cv2.morphologyEx(mask_u8, cv2.MORPH_CLOSE, k_close)
        mask_u8 = cv2.morphologyEx(mask_u8, cv2.MORPH_OPEN, k_open)

        # Fill interior holes (hotspots / bypass cells inside tables)
        contours, _ = cv2.findContours(mask_u8, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        hole_cap = max(200, int(0.015 * mask_u8.size))
        for cnt in contours:
            if cv2.contourArea(cnt) < hole_cap:
                cv2.drawContours(mask_u8, [cnt], 0, 255, -1)

        # Drop tiny isolated ground patches
        num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(mask_u8, connectivity=8)
        min_area = max(64, int(0.0004 * mask_u8.size))
        clean = np.zeros_like(mask_u8)
        for i in range(1, num_labels):
            if stats[i, cv2.CC_STAT_AREA] >= min_area:
                clean[labels == i] = 255

        # Safety dilation so module outer edges are never clipped
        k_dil = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        clean = cv2.dilate(clean, k_dil, iterations=1)

        if scale < 1.0:
            full_u8 = cv2.resize(clean, (w, h), interpolation=cv2.INTER_LINEAR)
            out_mask = (full_u8 >= 128) & valid
        else:
            out_mask = (clean > 0) & valid

        # Fallback: if mask collapsed (<3% of valid area), keep full valid area rather than blanking tables
        if out_mask.sum() < 0.03 * valid.sum():
            return valid.copy()
        return out_mask
    except ImportError:
        return valid.copy()


def _composite_table_only(
    original_rgb: np.ndarray,
    enhanced_rgb: np.ndarray,
    table_mask: np.ndarray,
    valid_mask: np.ndarray | None = None,
    *,
    _allow_chunking: bool = True,
) -> np.ndarray:
    """Blend enhanced table pixels back onto original ground pixels with soft edge feathering."""
    h, w = original_rgb.shape[:2]
    if _allow_chunking and h * w > 4_000_000:
        out = np.empty_like(original_rgb)
        block = 2048
        halo = 8
        for y0 in range(0, h, block):
            y1 = min(h, y0 + block)
            sy0, sy1 = max(0, y0 - halo), min(h, y1 + halo)
            for x0 in range(0, w, block):
                x1 = min(w, x0 + block)
                sx0, sx1 = max(0, x0 - halo), min(w, x1 + halo)
                sub_valid = valid_mask[sy0:sy1, sx0:sx1] if valid_mask is not None else None
                sub_out = _composite_table_only(
                    original_rgb[sy0:sy1, sx0:sx1],
                    enhanced_rgb[sy0:sy1, sx0:sx1],
                    table_mask[sy0:sy1, sx0:sx1],
                    sub_valid,
                    _allow_chunking=False,
                )
                out[y0:y1, x0:x1] = sub_out[(y0 - sy0):(y1 - sy0), (x0 - sx0):(x1 - sx0)]
        return out

    alpha: np.ndarray = table_mask.astype(np.float32)
    try:
        import cv2

        alpha = np.asarray(cv2.GaussianBlur(alpha, (9, 9), 0), dtype=np.float32)
    except ImportError:
        pass
    alpha = np.clip(alpha, 0.0, 1.0)[:, :, None]
    out = np.clip(
        enhanced_rgb.astype(np.float32) * alpha + original_rgb.astype(np.float32) * (1.0 - alpha),
        0.0,
        255.0,
    ).astype(np.uint8)
    if valid_mask is not None:
        out[~valid_mask] = 0
    return out


def select_auto_contrast_method(
    rgb_uint8: np.ndarray,
    valid_mask: np.ndarray | None = None,
) -> str:
    """Automatically choose 'clahe' when thermal contrast is compressed/dark, else 'none'."""
    rgb, pixel_valid, is_empty = _validate_rgb_and_mask(rgb_uint8, valid_mask)
    if is_empty:
        return "none"
    try:
        import cv2

        h, w = rgb.shape[:2]
        max_dim = max(h, w)
        if max_dim > 1024:
            scale = 1024.0 / float(max_dim)
            sw = max(32, int(round(w * scale)))
            sh = max(32, int(round(h * scale)))
            rgb_s = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA)
            if pixel_valid is not None:
                valid_s = cv2.resize(pixel_valid.astype(np.uint8), (sw, sh), interpolation=cv2.INTER_NEAREST) > 0
            else:
                valid_s = None
        else:
            rgb_s = rgb
            valid_s = pixel_valid

        l_chan = cv2.cvtColor(rgb_s, cv2.COLOR_RGB2LAB)[:, :, 0]
        vals = l_chan[valid_s] if valid_s is not None else l_chan.reshape(-1)
        if vals.size < 64:
            return "none"
        p5, p25, p50, p75, p95 = np.percentile(np.asarray(vals, dtype=np.float64), (5.0, 25.0, 50.0, 75.0, 95.0))
        iqr = float(p75 - p25)
        span = float(p95 - p5)
        if iqr < 35.0 or span < 95.0 or float(p50) < 85.0:
            return "clahe"
        return "none"
    except ImportError:
        return "clahe"


def apply_thermal_contrast_normalization(
    rgb_uint8: np.ndarray,
    valid_mask: np.ndarray | None = None,
    *,
    method: str = "clahe",
    tables_only: bool = False,
    table_mask: np.ndarray | None = None,
    clip_limit: float = 2.0,
    tile_grid_size: tuple[int, int] = (8, 8),
) -> np.ndarray:
    """Enhance local thermal contrast on an RGB uint8 tile/orthomosaic without altering hue.

    Supports method='clahe', 'wallis', or 'both' (Wallis + CLAHE). When tables_only=True
    (or table_mask is provided), contrast statistics are computed only on PV table pixels
    and ground pixels retain their original appearance.
    """
    rgb, pixel_valid, is_empty = _validate_rgb_and_mask(rgb_uint8, valid_mask)
    if is_empty:
        return rgb

    normalized_method = resolve_contrast_method(method, legacy_enabled=False)
    if normalized_method == "auto":
        normalized_method = select_auto_contrast_method(rgb, pixel_valid)
    if normalized_method == "none":
        return rgb

    active_table_mask: np.ndarray | None = None
    if table_mask is not None:
        tm = np.asarray(table_mask, dtype=bool)
        if tm.shape != rgb.shape[:2]:
            raise ValueError(f"table_mask shape {tm.shape} does not match image {rgb.shape[:2]}")
        active_table_mask = tm & pixel_valid if pixel_valid is not None else tm
    elif tables_only:
        active_table_mask = estimate_pv_table_mask(rgb, pixel_valid)

    calc_mask = active_table_mask if active_table_mask is not None else pixel_valid

    if normalized_method == "wallis":
        enhanced = apply_wallis_contrast_normalization(rgb, calc_mask)
    elif normalized_method == "both":
        wallis_rgb = apply_wallis_contrast_normalization(rgb, calc_mask)
        enhanced = apply_thermal_contrast_normalization(
            wallis_rgb,
            calc_mask,
            method="clahe",
            tables_only=False,
            clip_limit=clip_limit,
            tile_grid_size=tile_grid_size,
        )
        del wallis_rgb
    else:
        try:
            import cv2

            lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
            l_chan, a_chan, b_chan = cv2.split(lab)
            l_samples = l_chan[calc_mask] if calc_mask is not None else l_chan.reshape(-1)
            if l_samples.size >= 4:
                lo, hi = np.percentile(np.asarray(l_samples, dtype=np.float64), (1.0, 99.0))
                if np.isfinite(lo) and np.isfinite(hi) and hi > lo + 1.0:
                    l_stretched = np.clip((l_chan.astype(np.float32) - lo) / (hi - lo) * 255.0, 0.0, 255.0).astype(np.uint8)
                else:
                    l_stretched = l_chan
            else:
                l_stretched = l_chan
            grid_w = max(2, min(int(tile_grid_size[0]), max(2, rgb.shape[1] // 8)))
            grid_h = max(2, min(int(tile_grid_size[1]), max(2, rgb.shape[0] // 8)))
            clahe = cv2.createCLAHE(clipLimit=float(max(0.5, clip_limit)), tileGridSize=(grid_w, grid_h))
            l_eq = clahe.apply(l_stretched)
            merged = cv2.merge((l_eq, a_chan, b_chan))
            enhanced = cv2.cvtColor(merged, cv2.COLOR_LAB2RGB)
        except ImportError:
            lum = (0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]).astype(np.float32)
            samples = lum[calc_mask] if calc_mask is not None else lum.reshape(-1)
            if samples.size >= 4:
                lo, hi = np.percentile(samples, (1.0, 99.0))
                if np.isfinite(lo) and np.isfinite(hi) and hi > lo + 1.0:
                    scale = np.clip((lum - lo) / (hi - lo) * 255.0, 0.0, 255.0) / np.maximum(lum, 1.0)
                    enhanced = np.clip(rgb.astype(np.float32) * scale[:, :, None], 0.0, 255.0).astype(np.uint8)
                else:
                    enhanced = rgb
            else:
                enhanced = rgb

    if active_table_mask is not None:
        return _composite_table_only(rgb, enhanced, active_table_mask, pixel_valid)
    if pixel_valid is not None:
        enhanced[~pixel_valid] = 0
    return enhanced

