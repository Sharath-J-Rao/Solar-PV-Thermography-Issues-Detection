"""Universal FLIR & Sentera Radiometric Temperature Extraction Engine (zero-flyr dependency).

Supports:
  1. All FLIR Radiometric JPEGs (R-JPEG APP1 multi-segment FFF), standalone .fff frames, and .seq streams:
     - Handheld & Industrial: E-series, T-series, A-series, P/B-series (both little-endian and big-endian FFF),
       GF-series, C-series, FLIR ONE, Thermal Studio / ResearchIR exports.
     - Drone & OEM Cores: Vue Pro R, Duo Pro R, Hadron 640R, Zenmuse XT / XT2, Boson, Tau 2 (both Planck ADU
       and TLinear 0.04 K / 0.01 K modes).
     - Embedded payload formats: 16-bit PNG (with automatic FLIR byte-swap detection & correction),
       16-bit TIFF, and uncompressed 16-bit raw sensor arrays.
     - Optional crash-isolated ExifTool CLI fallback for exotic MakerNote-only FLIR firmware.
  2. All FLIR & Sentera Radiometric TIFF / GeoTIFF formats:
     - Sentera 6X Thermal & 6X Thermal Pro 16-bit Centi-Kelvin LWIR (`DN / 100.0 - 273.15`), including
       multi-band 6X aligned TIFFs (isolating the LWIR band and rejecting multispectral reflectance bands),
       winter/cold-sky scenes, high-temperature arcing hotspots (>250°C), and float32 Celsius/Kelvin exports
       from Sentera's Radiometric Correction Tool.
     - FLIR 16-bit TLinear 0.04 K (`DN * 0.04 - 273.15`), 0.01 K (`DN * 0.01 - 273.15`), and FFF-in-TIFF.
"""
from __future__ import annotations
import logging

import io
import json
import math
import os
import re
import shutil
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np


@dataclass(frozen=True)
class FlirCalibrationParams:
    """Calibrated FLIR Planck, atmospheric, window, and scene parameters."""

    planck_r1: float
    planck_b: float
    planck_f: float
    planck_o: float
    planck_r2: float
    emissivity: float = 0.95
    object_distance_m: float = 1.0
    reflected_temp_c: float = 20.0
    atmospheric_temp_c: float = 20.0
    ir_window_temp_c: float = 20.0
    ir_window_transmission: float = 1.0
    relative_humidity: float = 0.50
    alpha1: float = 0.006569
    alpha2: float = 0.01262
    beta1: float = -0.002276
    beta2: float = -0.00667
    atm_x: float = 1.9
    raw_median: int | None = None
    camera_model: str = ""


_NON_THERMAL_BAND_TOKENS = frozenset({
    "red", "green", "blue", "rgb", "nir", "near_infrared", "near-infrared",
    "rededge", "red_edge", "red-edge", "alpha", "mask", "panchromatic",
})
_THERMAL_BAND_TOKENS = frozenset({
    "lwir", "thermal", "tir", "ir", "temperature", "temp", "celsius", "kelvin", "centikelvin",
})


def flir_raw_to_celsius(raw_counts: np.ndarray, cal: FlirCalibrationParams) -> np.ndarray | None:
    """Convert raw 16-bit FLIR sensor counts to calibrated °C using the full atmospheric + window Planck model."""
    raw = np.asarray(raw_counts, dtype=np.float64)
    if raw.ndim != 2 or raw.size < 16:
        return None
    if (
        not all(math.isfinite(v) for v in (cal.planck_r1, cal.planck_b, cal.planck_f, cal.planck_o, cal.planck_r2))
        or cal.planck_r1 <= 0.0
        or cal.planck_r2 <= 0.0
        or cal.planck_b <= 0.0
    ):
        return None

    eps = float(np.clip(cal.emissivity if math.isfinite(cal.emissivity) and cal.emissivity > 0.05 else 0.95, 0.05, 1.0))
    dist = float(np.clip(cal.object_distance_m if math.isfinite(cal.object_distance_m) and cal.object_distance_m >= 0.0 else 1.0, 0.0, 2000.0))
    tau_win = float(np.clip(cal.ir_window_transmission if math.isfinite(cal.ir_window_transmission) and cal.ir_window_transmission > 0.05 else 1.0, 0.05, 1.0))
    rh = float(cal.relative_humidity if math.isfinite(cal.relative_humidity) else 0.50)
    if rh > 1.5:
        rh = rh / 100.0
    rh = float(np.clip(rh, 0.01, 1.0))

    t_refl_c = cal.reflected_temp_c if (math.isfinite(cal.reflected_temp_c) and -80.0 <= cal.reflected_temp_c <= 200.0) else 20.0
    t_atm_c = cal.atmospheric_temp_c if (math.isfinite(cal.atmospheric_temp_c) and -80.0 <= cal.atmospheric_temp_c <= 200.0) else t_refl_c
    t_win_c = cal.ir_window_temp_c if (math.isfinite(cal.ir_window_temp_c) and -80.0 <= cal.ir_window_temp_c <= 200.0) else t_atm_c

    # Water-vapour content (mm H2O) & two-path FLIR atmospheric transmittance (tau1 = object->window, tau2 = window->camera)
    h2o = rh * math.exp(
        1.5587
        + 0.06939 * t_atm_c
        - 0.00027816 * (t_atm_c ** 2)
        + 0.00000068455 * (t_atm_c ** 3)
    )
    sqrt_h2o = math.sqrt(max(0.0, h2o))
    sqrt_d = math.sqrt(max(0.0, dist * 0.5)) if tau_win < 0.999 else math.sqrt(max(0.0, dist))

    def _calc_tau(sd: float) -> float:
        if sd <= 0.0:
            return 1.0
        try:
            e1 = math.exp(-sd * (cal.alpha1 + cal.beta1 * sqrt_h2o))
            e2 = math.exp(-sd * (cal.alpha2 + cal.beta2 * sqrt_h2o))
            t_val = cal.atm_x * e1 + (1.0 - cal.atm_x) * e2
            return float(np.clip(t_val, 0.05, 1.0)) if math.isfinite(t_val) else 1.0
        except OverflowError:
            return 1.0

    if tau_win < 0.999:
        tau1 = _calc_tau(sqrt_d)
        tau2 = tau1
    else:
        tau1 = _calc_tau(sqrt_d)
        tau2 = 1.0

    def _temp_c_to_rad(tc: float) -> float:
        tk = max(50.0, tc + 273.15)
        denom = cal.planck_r2 * (math.exp(cal.planck_b / tk) - cal.planck_f)
        if denom <= 0.0:
            return 0.0
        return (cal.planck_r1 / denom) - cal.planck_o

    raw_refl = _temp_c_to_rad(t_refl_c)
    raw_atm = _temp_c_to_rad(t_atm_c)
    raw_win = _temp_c_to_rad(t_win_c)
    refl_win = max(0.0, 1.0 - tau_win - 0.01) if tau_win < 0.999 else 0.0
    emis_win = max(0.0, 1.0 - tau_win - refl_win)

    denom_gain = eps * tau1 * tau_win * tau2
    if denom_gain <= 1e-9:
        return None

    term_refl = (1.0 - eps) * tau1 * tau_win * tau2 * raw_refl
    term_atm1 = (1.0 - tau1) * tau_win * tau2 * raw_atm
    term_win_e = emis_win * tau2 * raw_win
    term_win_r = refl_win * tau2 * raw_refl
    term_atm2 = (1.0 - tau2) * raw_atm

    raw_obj = (raw - term_refl - term_atm1 - term_win_e - term_win_r - term_atm2) / denom_gain
    with np.errstate(divide="ignore", invalid="ignore"):
        denom_obj = cal.planck_r2 * (raw_obj + cal.planck_o)
        arg = np.where(denom_obj > 0.0, (cal.planck_r1 / denom_obj) + cal.planck_f, np.nan)
        valid_arg = np.isfinite(arg) & (arg > 1.000001)
        celsius = np.full(raw.shape, np.nan, dtype=np.float32)
        celsius[valid_arg] = (cal.planck_b / np.log(arg[valid_arg]) - 273.15).astype(np.float32)

    # Mask unphysical corrupt pixels while preserving genuine cold sky (-90°C) and extreme solar arcing (+650°C)
    celsius[(celsius < -95.0) | (celsius > 800.0)] = np.nan
    if int(np.count_nonzero(np.isfinite(celsius))) < 16:
        return None
    return celsius


def _spatial_roughness(arr: np.ndarray) -> float:
    """Measure mean absolute adjacent-pixel jump to detect FLIR 16-bit PNG byte-swap corruption."""
    f = arr.astype(np.float64, copy=False)
    dh = np.abs(np.diff(f, axis=1))
    dv = np.abs(np.diff(f, axis=0))
    vals = []
    if dh.size:
        vals.append(float(np.median(dh)))
    if dv.size:
        vals.append(float(np.median(dv)))
    return float(np.mean(vals)) if vals else float("inf")


def _decode_flir_raw_payload(
    payload: bytes,
    width: int,
    height: int,
    *,
    is_little_endian: bool = True,
    expected_median: int | None = None,
) -> np.ndarray | None:
    """Decode embedded FLIR RawThermalImage (16-bit PNG with byte-swap repair, 16-bit TIFF, or raw uint16)."""
    if not payload:
        return None

    # 1. Embedded PNG (`\x89PNG\r\n\x1a\n`)
    png_pos = payload.find(b"\x89PNG\r\n\x1a\n")
    if 0 <= png_pos <= 16:
        try:
            from PIL import Image

            with Image.open(io.BytesIO(payload[png_pos:])) as im:
                arr_be = np.asarray(im, dtype=np.uint16)
            if arr_be.ndim == 2 and arr_be.size >= 16:
                arr_swapped = arr_be.byteswap()
                if not is_little_endian:
                    return arr_be
                # FLIR little-endian cameras famously write LE uint16 into PNG (which expects BE).
                # However, newer Thermal Studio / ExifTool-rewritten files may already store proper BE PNGs.
                # Decide deterministically using expected_median (when available) + spatial smoothness!
                if expected_median and 500 <= expected_median <= 64000:
                    err_be = abs(float(np.median(arr_be)) - float(expected_median))
                    err_sw = abs(float(np.median(arr_swapped)) - float(expected_median))
                    if err_sw * 1.5 < err_be:
                        return arr_swapped
                    if err_be * 1.5 < err_sw:
                        return arr_be
                rough_be = _spatial_roughness(arr_be)
                rough_sw = _spatial_roughness(arr_swapped)
                return arr_swapped if rough_sw < rough_be else arr_be
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback at line 212", exc_info=True)

    # 2. Embedded TIFF (`II*\x00` or `MM\x00*`)
    for sig in (b"II*\x00", b"MM\x00*"):
        t_pos = payload.find(sig)
        if 0 <= t_pos <= 16:
            try:
                from PIL import Image

                with Image.open(io.BytesIO(payload[t_pos:])) as im:
                    arr_t = np.asarray(im)
                if arr_t.ndim == 2 and arr_t.size >= 16:
                    return arr_t.astype(np.uint16, copy=False)
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback at line 226", exc_info=True)

    # 3. Uncompressed 16-bit Raw Counts
    if width > 0 and height > 0:
        needed = width * height * 2
        if len(payload) >= needed:
            dt = np.dtype("<u2" if is_little_endian else ">u2")
            return np.frombuffer(payload[:needed], dtype=dt).reshape((height, width)).copy()
    return None


def _reassemble_jpeg_flir_fff(data: bytes) -> bytes | None:
    """Extract and reassemble chunked APP1 (`FLIR\\x00`) segments from a FLIR R-JPEG."""
    if len(data) < 64:
        return None
    if data[:4] == b"FFF\x00":
        return data
    if data[:2] != b"\xff\xd8":
        fff_idx = data.find(b"FFF\x00")
        if 0 <= fff_idx <= 512:
            return data[fff_idx:]
        return None

    chunks: list[tuple[int, int, bytes]] = []
    pos = 2
    n = len(data)
    enc_order = 0
    while pos + 4 <= n:
        if data[pos] != 0xFF:
            nxt = data.find(b"\xff", pos)
            if nxt < 0:
                break
            pos = nxt
            continue
        while pos < n and data[pos] == 0xFF:
            pos += 1
        if pos >= n:
            break
        marker = data[pos]
        pos += 1
        if marker in (0xD8, 0xD9) or (0xD0 <= marker <= 0xD7) or marker == 0x01:
            if marker == 0xD9:
                break
            continue
        if marker == 0xDA:  # Start of Scan (compressed visual image stream)
            break
        if pos + 2 > n:
            break
        seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > n:
            break
        seg_body = data[pos + 2 : pos + seg_len]
        pos += seg_len
        if marker == 0xE1 and len(seg_body) > 8 and seg_body[:5] == b"FLIR\x00":
            chunk_idx = seg_body[6]
            chunks.append((chunk_idx, enc_order, seg_body[8:]))
            enc_order += 1

    if not chunks:
        return None
    chunks.sort(key=lambda item: (item[0], item[1]))
    combined = b"".join(c[2] for c in chunks)
    fff_pos = combined.find(b"FFF\x00")
    return combined[fff_pos:] if fff_pos >= 0 else combined


def _kelvin_or_celsius_to_c(val: float, default_c: float = 20.0) -> float:
    """Convert binary FFF CameraInfo temperature field (normally Kelvin ~200..450 K) to °C."""
    if not math.isfinite(val) or val == 0.0:
        return default_c
    if 170.0 <= val <= 550.0:
        return val - 273.15
    if -80.0 <= val <= 150.0:
        return val
    return default_c


def _parse_fff_camera_info(record: bytes) -> tuple[FlirCalibrationParams | None, bool]:
    """Parse ExifTool-documented `FLIR::CameraInfo` binary block (`record_type == 0x0020`)."""
    if len(record) < 0x0100:
        return None, True
    le_tag = struct.unpack_from("<H", record, 0)[0]
    be_tag = struct.unpack_from(">H", record, 0)[0]
    is_le = not (be_tag in (1, 2, 3) and le_tag > 255)
    ep = "<" if is_le else ">"

    def _f32(off: int, default: float = 0.0) -> float:
        if off + 4 > len(record):
            return default
        v = struct.unpack_from(ep + "f", record, off)[0]
        return float(v) if math.isfinite(v) else default

    def _i32(off: int, default: int = 0) -> int:
        if off + 4 > len(record):
            return default
        return int(struct.unpack_from(ep + "i", record, off)[0])

    r1 = _f32(0x0058)
    b = _f32(0x005C)
    f = _f32(0x0060)
    o = float(_i32(0x0308, 0)) if len(record) >= 0x030C else 0.0
    r2 = _f32(0x030C, 0.0) if len(record) >= 0x0310 else 0.0

    raw_med: int | None = None
    if len(record) >= 0x033C:
        cand_med = _i32(0x0338, 0)
        if 100 <= cand_med <= 65534:
            raw_med = cand_med

    model_str = ""
    if len(record) >= 0x00F4:
        model_str = record[0x00D4:0x00F4].split(b"\x00", 1)[0].decode("latin-1", errors="ignore").strip()

    if r1 <= 0.0 or b <= 0.0 or r2 <= 0.0:
        return None, is_le

    cal = FlirCalibrationParams(
        planck_r1=r1,
        planck_b=b,
        planck_f=(f if f > 0.0 else 1.0),
        planck_o=o,
        planck_r2=r2,
        emissivity=_f32(0x0020, 0.95),
        object_distance_m=_f32(0x0024, 1.0),
        reflected_temp_c=_kelvin_or_celsius_to_c(_f32(0x0028, 293.15)),
        atmospheric_temp_c=_kelvin_or_celsius_to_c(_f32(0x002C, 293.15)),
        ir_window_temp_c=_kelvin_or_celsius_to_c(_f32(0x0030, 293.15)),
        ir_window_transmission=_f32(0x0034, 1.0),
        relative_humidity=_f32(0x003C, 0.50),
        alpha1=_f32(0x0070, 0.006569) or 0.006569,
        alpha2=_f32(0x0074, 0.01262) or 0.01262,
        beta1=_f32(0x0078, -0.002276) or -0.002276,
        beta2=_f32(0x007C, -0.00667) or -0.00667,
        atm_x=_f32(0x0080, 1.9) if abs(_f32(0x0080, 1.9)) > 1e-6 else 1.9,
        raw_median=raw_med,
        camera_model=model_str,
    )
    return cal, is_le


def extract_flir_fff_celsius(data: bytes) -> np.ndarray | None:
    """Parse reassembled FFF bytes into a calibrated 2D float32 °C array across all FLIR FFF cameras."""
    fff = _reassemble_jpeg_flir_fff(data)
    if not fff or len(fff) < 96 or fff[:3] != b"FFF":
        return None

    dir_off_le, count_le = struct.unpack_from("<II", fff, 24)
    dir_off_be, count_be = struct.unpack_from(">II", fff, 24)
    if 64 <= dir_off_le < len(fff) and 1 <= count_le <= 256 and dir_off_le + count_le * 32 <= len(fff):
        ep = "<"
        dir_off, entry_count = dir_off_le, count_le
    elif 64 <= dir_off_be < len(fff) and 1 <= count_be <= 256 and dir_off_be + count_be * 32 <= len(fff):
        ep = ">"
        dir_off, entry_count = dir_off_be, count_be
    else:
        return None

    raw_record: bytes | None = None
    cam_record: bytes | None = None
    for i in range(entry_count):
        base = dir_off + i * 32
        rec_type, _sub, _ver, _id, rec_off, rec_len = struct.unpack_from(ep + "HHIIII", fff, base)
        if rec_len == 0 or rec_off + rec_len > len(fff):
            continue
        chunk = fff[rec_off : rec_off + rec_len]
        if rec_type == 0x0001 and raw_record is None:
            raw_record = chunk
        elif rec_type == 0x0020 and cam_record is None:
            cam_record = chunk

    if raw_record is None or len(raw_record) <= 32:
        return None

    cal, _cam_is_le = _parse_fff_camera_info(cam_record) if cam_record else (None, ep == "<")

    r_tag_le = struct.unpack_from("<H", raw_record, 0)[0]
    r_tag_be = struct.unpack_from(">H", raw_record, 0)[0]
    raw_is_le = not (r_tag_be in (1, 2, 3) and r_tag_le > 255)
    rep = "<" if raw_is_le else ">"
    width, height = struct.unpack_from(rep + "HH", raw_record, 2)

    raw_counts = _decode_flir_raw_payload(
        raw_record[32:],
        int(width),
        int(height),
        is_little_endian=raw_is_le,
        expected_median=cal.raw_median if cal else None,
    )
    if raw_counts is None:
        return None

    if cal is not None:
        celsius = flir_raw_to_celsius(raw_counts, cal)
        if celsius is not None:
            med_c = float(np.nanmedian(celsius))
            if -65.0 <= med_c <= 350.0:
                return celsius

    # TLinear fallback ONLY when counts represent plausible positive Kelvin temperatures (never raw Planck ADU -> -25°C!)
    valid = raw_counts[(raw_counts > 0) & (raw_counts < 65535)]
    if valid.size >= 32:
        med_dn = float(np.median(valid))
        if 27615.0 <= med_dn <= 39500.0:
            c_arr = (raw_counts.astype(np.float32) * 0.01) - 273.15
            c_arr[(raw_counts == 0) | (raw_counts >= 65535)] = np.nan
            if _is_plausible_untagged_tlinear_celsius(c_arr):
                return c_arr
        if 6900.0 <= med_dn <= 10500.0:
            c_arr = (raw_counts.astype(np.float32) * 0.04) - 273.15
            c_arr[(raw_counts == 0) | (raw_counts >= 65535)] = np.nan
            if _is_plausible_untagged_tlinear_celsius(c_arr):
                return c_arr
    return None

def _extract_exif_or_xmp_planck_celsius(raw_bytes: bytes, raw_counts_override: np.ndarray | None = None) -> np.ndarray | None:
    """Pure-Python XMP / ASCII / EXIF MakerNote Planck tag extractor for FLIR & Zenmuse XT R-JPEGs/TIFFs."""
    text_head = raw_bytes[:262144].decode("latin-1", errors="ignore")
    if len(raw_bytes) > 262144:
        text_head += "\n" + raw_bytes[-131072:].decode("latin-1", errors="ignore")

    def _find_tag_float(names: tuple[str, ...]) -> float | None:
        for nm in names:
            m = re.search(rf"(?:flir|drone-dji|exif|tiff)?[:_]?\b{nm}\b\s*[=:\"'>]+\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)", text_head, flags=re.IGNORECASE)
            if m:
                try:
                    fv = float(m.group(1))
                    if math.isfinite(fv):
                        return fv
                except ValueError:
                    logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 456")
        return None

    r1 = _find_tag_float(("PlanckR1", "R1"))
    b = _find_tag_float(("PlanckB",))
    r2 = _find_tag_float(("PlanckR2", "R2"))
    o = _find_tag_float(("PlanckO",))
    f = _find_tag_float(("PlanckF",))
    if r1 and b and r2 and r1 > 0.0 and b > 100.0 and r2 > 0.0:
        cal = FlirCalibrationParams(
            planck_r1=r1,
            planck_b=b,
            planck_f=(f if (f is not None and f > 0.0) else 1.0),
            planck_o=(o if o is not None else 0.0),
            planck_r2=r2,
            emissivity=_find_tag_float(("Emissivity",)) or 0.95,
            object_distance_m=_find_tag_float(("ObjectDistance", "SubjectDistance")) or 1.0,
            reflected_temp_c=_parse_temp_string(_find_tag_float(("ReflectedApparentTemperature", "ReflectedTemperature")), 20.0),
            atmospheric_temp_c=_parse_temp_string(_find_tag_float(("AtmosphericTemperature",)), 20.0),
            relative_humidity=_find_tag_float(("RelativeHumidity",)) or 0.50,
        )
        counts = raw_counts_override
        if counts is None:
            png_idx = raw_bytes.find(b"\x89PNG\r\n\x1a\n")
            if png_idx >= 0:
                counts = _decode_flir_raw_payload(raw_bytes[png_idx:], 0, 0, is_little_endian=True)
        if counts is not None:
            c_out = flir_raw_to_celsius(counts, cal)
            if c_out is not None:
                med_c = float(np.nanmedian(c_out))
                if -55.0 <= med_c <= 350.0:
                    return c_out
    return None


def _is_plausible_untagged_tlinear_celsius(c_arr: np.ndarray) -> bool:
    """Require physically plausible outdoor PV temperatures when guessing untagged TLinear 0.04K/0.01K.

    Raw 14-bit Planck ADU counts (~6,100..6,800 ADU) multiplied by 0.04K - 273.15 yield -29°C..-1°C,
    and raw 16-bit sensor counts (~24,500..26,500 ADU) multiplied by 0.01K - 273.15 yield -28°C..-8°C.
    Rejecting sub-zero untagged medians prevents uncalibrated Planck ADU counts from producing bogus
    negative temperatures (-25.2°C .. -10.4°C) while keeping genuine tagged winter scenes intact.
    """
    fin = c_arr[np.isfinite(c_arr)]
    if fin.size < 32:
        return False
    p05, med, p99 = (float(v) for v in np.percentile(fin, (5.0, 50.0, 99.0)))
    span = float(np.max(fin) - np.min(fin))
    return (p05 >= -2.0) and (3.0 <= med <= 105.0) and (p99 <= 240.0) and (span >= 0.15)



def _parse_temp_string(val: Any, default_c: float = 20.0) -> float:
    """Parse ExifTool numeric (-n -> Celsius, including <= 0.0°C winter temps!) or unit-suffixed temperature tags."""
    if val is None or isinstance(val, bool):
        return default_c
    if isinstance(val, (int, float)):
        fv = float(val)
        if not math.isfinite(fv):
            return default_c
        # ExifTool -n outputs FLIR temperatures in Celsius (e.g. -25.0 .. +150.0, including 0.0°C!)
        if -90.0 <= fv <= 160.0:
            return fv
        if 170.0 <= fv <= 550.0:
            return fv - 273.15
        return default_c
    s = str(val).strip()
    m = re.search(r"([+-]?\d+(?:\.\d+)?)\s*([CKF]?)", s, flags=re.IGNORECASE)
    if not m:
        return default_c
    num = float(m.group(1))
    unit = m.group(2).upper()
    if unit == "K":
        return num - 273.15
    if unit == "F":
        return (num - 32.0) * (5.0 / 9.0)
    if not unit and 170.0 <= num <= 550.0:
        return num - 273.15
    return num


def _extract_flir_via_exiftool_cli(image_path: Path) -> np.ndarray | None:
    """Crash-isolated ExifTool fallback for MakerNote-only FLIR R-JPEGs / R-TIFFs (when exiftool is installed)."""
    exe = shutil.which("exiftool.exe" if os.name == "nt" else "exiftool")
    if not exe and os.name == "nt":
        for cand_et in (
            Path(os.environ.get("SOLARPV_EXIFTOOL_PATH", "")),
            Path(__file__).resolve().parent / "exiftool" / "exiftool.exe",
            Path.home() / "AppData" / "Roaming" / "QGIS" / "QGIS3" / "profiles" / "default" / "python" / "plugins" / "sensehawk" / "windows" / "packages" / "exiftool" / "exiftool.exe",
        ):
            if cand_et.name and cand_et.is_file():
                exe = str(cand_et)
                break
    if not exe:
        return None
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    resolved = str(image_path.resolve())
    try:
        meta_proc = subprocess.run(
            [exe, "-j", "-n", resolved],
            shell=False,
            check=False,
            capture_output=True,
            timeout=15,
            creationflags=creationflags,
        )
        if meta_proc.returncode != 0 or not meta_proc.stdout:
            return None
        docs = json.loads(meta_proc.stdout.decode("utf-8", errors="ignore"))
        if not isinstance(docs, list) or not docs or not isinstance(docs[0], dict):
            return None
        meta = docs[0]
        make_model = f"{meta.get('Make', '')} {meta.get('Model', '')} {meta.get('CameraModel', '')}".casefold()
        has_planck = "PlanckR1" in meta and "PlanckB" in meta and "PlanckR2" in meta
        if not has_planck and "flir" not in make_model and "xt" not in make_model:
            return None

        raw_proc = subprocess.run(
            [exe, "-b", "-RawThermalImage", resolved],
            shell=False,
            check=False,
            capture_output=True,
            timeout=15,
            creationflags=creationflags,
        )
        if raw_proc.returncode != 0 or not raw_proc.stdout:
            return None
        w = int(meta.get("RawThermalImageWidth") or 0)
        h = int(meta.get("RawThermalImageHeight") or 0)
        img_type = str(meta.get("RawThermalImageType") or "").upper()
        raw_arr = _decode_flir_raw_payload(
            raw_proc.stdout,
            w,
            h,
            is_little_endian=(img_type != "TIFF"),
            expected_median=int(meta["RawValueMedian"]) if str(meta.get("RawValueMedian", "")).isdigit() else None,
        )
        if raw_arr is None:
            return None
        if has_planck:
            cal = FlirCalibrationParams(
                planck_r1=float(meta["PlanckR1"]),
                planck_b=float(meta["PlanckB"]),
                planck_f=float(meta.get("PlanckF", 1.0)),
                planck_o=float(meta.get("PlanckO", 0.0)),
                planck_r2=float(meta["PlanckR2"]),
                emissivity=float(meta.get("Emissivity", 0.95)),
                object_distance_m=float(meta.get("ObjectDistance", 1.0)),
                reflected_temp_c=_parse_temp_string(meta.get("ReflectedApparentTemperature"), 20.0),
                atmospheric_temp_c=_parse_temp_string(meta.get("AtmosphericTemperature"), 20.0),
                ir_window_temp_c=_parse_temp_string(meta.get("IRWindowTemperature"), 20.0),
                ir_window_transmission=float(meta.get("IRWindowTransmission", 1.0)),
                relative_humidity=float(meta.get("RelativeHumidity", 0.50)),
                alpha1=float(meta.get("AtmosphericTransAlpha1", 0.006569) or 0.006569),
                alpha2=float(meta.get("AtmosphericTransAlpha2", 0.01262) or 0.01262),
                beta1=float(meta.get("AtmosphericTransBeta1", -0.002276) or -0.002276),
                beta2=float(meta.get("AtmosphericTransBeta2", -0.00667) or -0.00667),
                atm_x=float(meta.get("AtmosphericTransX", 1.9) or 1.9),
            )
            return flir_raw_to_celsius(raw_arr, cal)
    except Exception:
        logging.getLogger(__name__).debug("ExifTool FLIR thermal extraction fallback failed", exc_info=True)
        return None
    return None


_MAX_FLIR_SINGLE_FRAME_BYTES = 256 * 1024 * 1024
_MAX_FLIR_SEQ_BYTES = 512 * 1024 * 1024


def extract_flir_celsius_from_file(image_path: str | Path) -> np.ndarray | None:
    """Universal FLIR R-JPEG / .fff / .seq extractor (native FFF -> ExifTool CLI -> optional flirpy)."""
    path = Path(image_path)
    if not path.is_file():
        return None
    try:
        f_size = path.stat().st_size
        if f_size <= 0 or f_size > _MAX_FLIR_SINGLE_FRAME_BYTES:
            return None
        raw_bytes = path.read_bytes()
    except OSError:
        return None

    # Tier 1: Native pure-Python FFF / multi-segment APP1 Planck & TLinear decoder
    arr = extract_flir_fff_celsius(raw_bytes)
    if arr is not None:
        return arr

    # Tier 1b: Pure-Python XMP / EXIF Planck tag + embedded PNG raw payload decoder
    arr = _extract_exif_or_xmp_planck_celsius(raw_bytes)
    if arr is not None:
        return arr

    # Tier 2: Crash-isolated ExifTool CLI fallback (if present on machine)
    arr = _extract_flir_via_exiftool_cli(path)
    if arr is not None:
        return arr

    # Tier 3: Optional flirpy library (if installed in user environment)
    try:
        from flirpy.io.fff import Fff

        fff_obj = Fff(raw_bytes)
        rad = np.array(fff_obj.get_radiometric_image(dtype="float"), dtype=np.float32, copy=True)
        if rad.ndim == 2 and rad.size >= 16:
            rad[~np.isfinite(rad) | (rad <= -95.0) | (rad >= 800.0)] = np.nan
            if int(np.count_nonzero(np.isfinite(rad))) >= 16:
                return rad
    except Exception:
        logging.getLogger(__name__).debug("Non-fatal fallback at line 654", exc_info=True)
    return None


def _inspect_tiff_text_headers(path: Path) -> str:
    """Read ASCII/XMP/EXIF header text from a TIFF without decoding gigabytes of pixels."""
    chunks: list[str] = []
    try:
        with path.open("rb") as fh:
            head = fh.read(128 * 1024)
            chunks.append(head.decode("latin-1", errors="ignore"))
            size = path.stat().st_size
            if size > 256 * 1024:
                fh.seek(max(0, size - 128 * 1024))
                chunks.append(fh.read(128 * 1024).decode("latin-1", errors="ignore"))
    except OSError:
        logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 671")
    return "\n".join(chunks)


def extract_tiff_or_sentera_celsius(path: Path) -> np.ndarray | None:
    """Extract calibrated °C from Sentera 6X / 6X Thermal Pro, FLIR 16-bit/float TIFF, or calibrated GeoTIFF."""
    header_blob = _inspect_tiff_text_headers(path)
    header_low = header_blob.casefold()

    # Check if TIFF embeds a raw FLIR FFF block
    if "fff\x00" in header_low:
        try:
            fff_c = extract_flir_fff_celsius(path.read_bytes())
            if fff_c is not None:
                return fff_c
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback at line 686", exc_info=True)

    is_sentera = any(tok in header_low for tok in ("sentera", "6x thermal", "fieldagent", "centikelvin"))
    is_flir_tiff = any(tok in header_low for tok in ("flir", "boson", "tau", "vue pro", "duo pro", "hadron", "zenmuse xt", "tlinear", "researchir"))
    xmp_band_match = re.search(r"BandName[=\"'>\s]+([A-Za-z0-9_-]+)", header_blob, flags=re.IGNORECASE)
    xmp_band_name = xmp_band_match.group(1).strip().casefold() if xmp_band_match else ""

    # Reject single-file Sentera multispectral reflectance bands (Green, Red, RedEdge, NIR, Blue)
    if xmp_band_name in _NON_THERMAL_BAND_TOKENS:
        return None

    selected_band: np.ndarray | None = None
    band_unit = ""
    band_scale = 1.0
    band_offset = 0.0
    band_nodata: float | None = None
    _band_desc = ""

    # Prefer rasterio for multi-band GeoTIFF / BigTIFF / LZW float32 predictor=3 support
    try:
        import rasterio

        with rasterio.open(path) as ds:
            count = int(ds.count)
            descriptions = [str(d or "").strip().casefold() for d in ds.descriptions]
            units = [str(u or "").strip().casefold() for u in ds.units]
            chosen_bidx: int | None = None

            if count == 1:
                if descriptions[0] in _NON_THERMAL_BAND_TOKENS:
                    return None
                chosen_bidx = 1
            else:
                # Multi-band TIFF (e.g. Sentera 6X aligned 6-band stack or Thermal + Alpha):
                # ONLY pick an explicitly labelled LWIR/Thermal band or uint16/float band when non-RGB!
                for idx_1 in range(1, count + 1):
                    d_str = descriptions[idx_1 - 1]
                    u_str = units[idx_1 - 1]
                    b_tags = " ".join(f"{k}={v}" for k, v in ds.tags(idx_1).items()).casefold()
                    combined_meta = f"{d_str} {u_str} {b_tags}"
                    if any(tok in combined_meta.split() or tok in d_str or tok in u_str for tok in _THERMAL_BAND_TOKENS):
                        chosen_bidx = idx_1
                        break
                if chosen_bidx is None and count == 2:
                    # 2-band Thermal + Alpha mask TIFF
                    if str(ds.dtypes[0]).lower() in {"float32", "float64", "uint16", "int16"}:
                        chosen_bidx = 1
                if chosen_bidx is None:
                    # Multi-band RGB/multispectral raster without an identified thermal band -> do NOT guess band 1!
                    return None

            raw_band = ds.read(chosen_bidx)
            selected_band = np.asarray(raw_band)
            band_unit = units[chosen_bidx - 1] if (chosen_bidx - 1) < len(units) else ""
            _band_desc = descriptions[chosen_bidx - 1] if (chosen_bidx - 1) < len(descriptions) else ""
            band_scale = float(ds.scales[chosen_bidx - 1]) if ds.scales and len(ds.scales) >= chosen_bidx else 1.0
            band_offset = float(ds.offsets[chosen_bidx - 1]) if ds.offsets and len(ds.offsets) >= chosen_bidx else 0.0
            band_nodata = float(ds.nodatavals[chosen_bidx - 1]) if ds.nodatavals and ds.nodatavals[chosen_bidx - 1] is not None else None
            ds_tags_low = " ".join(f"{k}={v}" for k, v in {**ds.tags(), **ds.tags(chosen_bidx)}.items()).casefold()
            if "sentera" in ds_tags_low or "centikelvin" in ds_tags_low:
                is_sentera = True
            if "flir" in ds_tags_low or "tlinear" in ds_tags_low:
                is_flir_tiff = True
            if not band_unit and ("kelvin" in ds_tags_low and "centikelvin" not in ds_tags_low):
                band_unit = "kelvin"
    except Exception:
        selected_band = None

    # Fallback to Pillow when rasterio is unavailable
    if selected_band is None:
        try:
            from PIL import Image

            with Image.open(path) as img:
                n_frames = int(getattr(img, "n_frames", 1) or 1)
                chosen_arr = None
                if n_frames > 1:
                    # Check multi-page IFDs (e.g. Sentera/FLIR multi-page TIFF) for a uint16/float32 thermal page
                    for page_i in range(n_frames):
                        img.seek(page_i)
                        page_desc = str(img.tag_v2.get(270, "") if hasattr(img, "tag_v2") else "").casefold()
                        if page_desc in _NON_THERMAL_BAND_TOKENS:
                            continue
                        arr_p = np.asarray(img)
                        if any(tok in page_desc for tok in _THERMAL_BAND_TOKENS):
                            chosen_arr = arr_p
                            _band_desc = page_desc
                            break
                        if chosen_arr is None and arr_p.ndim == 2 and arr_p.dtype in (np.uint16, np.float32, np.float64):
                            chosen_arr = arr_p
                else:
                    arr_0 = np.asarray(img)
                    if arr_0.ndim == 2:
                        chosen_arr = arr_0
                    elif arr_0.ndim == 3 and arr_0.shape[2] == 2 and arr_0.dtype in (np.uint16, np.float32, np.float64):
                        chosen_arr = arr_0[:, :, 0]
                selected_band = chosen_arr
        except Exception:
            selected_band = None

    if selected_band is None or selected_band.ndim != 2 or selected_band.size < 32:
        return None

    nodata_mask = ~np.isfinite(selected_band)
    if band_nodata is not None and math.isfinite(band_nodata):
        nodata_mask |= np.isclose(selected_band, band_nodata, rtol=0.0, atol=1e-4)

    # Apply explicit GDAL scale/offset when declared (e.g. scale=0.01, offset=-273.15 or scale=0.04, offset=-273.15)
    if (abs(band_scale - 1.0) > 1e-7 or abs(band_offset) > 1e-7) and math.isfinite(band_scale) and math.isfinite(band_offset):
        scaled = selected_band.astype(np.float32) * float(band_scale) + float(band_offset)
        if band_unit in {"k", "kelvin"}:
            scaled = scaled - 273.15
        scaled[nodata_mask | (scaled <= -95.0) | (scaled >= 650.0)] = np.nan
        if int(np.count_nonzero(np.isfinite(scaled))) >= 32:
            return scaled

    # Case 1: Float32 / Float64 TIFF (Sentera Radiometric Correction Tool °C or Kelvin, Pix4D/ODM thermal ortho, FLIR float TIFF)
    if selected_band.dtype in (np.float32, np.float64):
        f_arr = selected_band.astype(np.float32, copy=True)
        f_arr[nodata_mask | (f_arr <= -1000.0) | (f_arr >= 10000.0)] = np.nan
        valid_f = f_arr[np.isfinite(f_arr)]
        if valid_f.size < 32:
            return None
        med_f = float(np.median(valid_f))
        p01_f = float(np.percentile(valid_f, 1.0))
        # Distinguish Kelvin float32 (230..420 K, e.g. 298.15 K) vs Celsius float32 (-50..180 °C)
        if band_unit in {"k", "kelvin"} or (
            band_unit not in {"c", "celsius", "degc", "°c"}
            and 235.0 <= p01_f
            and 245.0 <= med_f <= 395.0
        ):
            f_arr = f_arr - 273.15
        f_arr[~np.isfinite(f_arr) | (f_arr <= -90.0) | (f_arr >= 650.0)] = np.nan
        return f_arr if int(np.count_nonzero(np.isfinite(f_arr))) >= 32 else None

    # Normalize Pillow mode="I" (int32 0..65535) 16-bit unsigned TIFF arrays to uint16
    if selected_band.dtype in (np.int32, np.uint32) and int(np.nanmin(selected_band)) >= 0 and int(np.nanmax(selected_band)) <= 65535:
        selected_band = selected_band.astype(np.uint16)
    # Case 2: Uint16 / Int16 Radiometric TIFF (Sentera 6X Centi-Kelvin, FLIR 0.04 K / 0.01 K TLinear, decidegree °C*10)
    if selected_band.dtype in (np.uint16, np.int16):
        u_arr = selected_band
        valid_mask = (~nodata_mask) & (u_arr > 0) & (u_arr < 65535)
        valid_u = u_arr[valid_mask]
        if valid_u.size < 32:
            return None
        med_u = float(np.median(valid_u))

        # 2.0 First check if TIFF carries XMP/EXIF Planck constants (e.g. raw 14/16-bit FLIR/Zenmuse XT TIFF)
        try:
            planck_tiff_c = _extract_exif_or_xmp_planck_celsius(path.read_bytes(), raw_counts_override=u_arr)
            if planck_tiff_c is not None:
                return planck_tiff_c
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback at line 839", exc_info=True)
        et_tiff_c = _extract_flir_via_exiftool_cli(path)
        if et_tiff_c is not None:
            return et_tiff_c

        # 2A. Explicit Sentera 6X / 6X Thermal Pro OR Centi-Kelvin (0.01 K: DN / 100.0 - 273.15)
        explicit_ck = band_unit in {"centikelvin", "ck", "0.01k"} or (is_sentera and 17000.0 <= med_u <= 60000.0)
        if explicit_ck or (27615.0 <= med_u <= 46500.0):
            celsius = (u_arr.astype(np.float32) / 100.0) - 273.15
            celsius[~valid_mask | (celsius <= -95.0) | (celsius >= 650.0)] = np.nan
            if int(np.count_nonzero(np.isfinite(celsius))) >= 32 and (explicit_ck or _is_plausible_untagged_tlinear_celsius(celsius)):
                return celsius

        # 2B. FLIR Boson / Tau 2 / Vue Pro R / Duo Pro R 0.04 K TLinear (`DN * 0.04 - 273.15`)
        explicit_04k = band_unit in {"0.04k"} or ("tlinear" in header_low) or (is_flir_tiff and 6800.0 <= med_u <= 15000.0)
        if explicit_04k or (6900.0 <= med_u <= 11200.0):
            celsius = (u_arr.astype(np.float32) * 0.04) - 273.15
            celsius[~valid_mask | (celsius <= -95.0) | (celsius >= 650.0)] = np.nan
            if int(np.count_nonzero(np.isfinite(celsius))) >= 32 and (explicit_04k or _is_plausible_untagged_tlinear_celsius(celsius)):
                return celsius

        # 2C. Signed int16 decidegrees Celsius (`DN / 10.0`, e.g. DJI/Thermal raw int16 TIFF export)
        if selected_band.dtype == np.int16 and band_unit in {"0.1c", "decidegree", "decidegrees"}:
            celsius = u_arr.astype(np.float32) / 10.0
            celsius[nodata_mask | (celsius <= -90.0) | (celsius >= 650.0)] = np.nan
            if int(np.count_nonzero(np.isfinite(celsius))) >= 32:
                return celsius

    return None


def render_flir_raw_visual_uint8(image_path: str | Path) -> np.ndarray | None:
    """Render a standalone FLIR .fff or .seq frame into a 2nd-98th percentile 2D uint8 array for visual inference & crops."""
    celsius = extract_flir_celsius_from_file(image_path)
    if celsius is None or celsius.ndim != 2 or celsius.size < 16:
        return None
    valid = np.isfinite(celsius)
    finite = celsius[valid]
    if finite.size == 0:
        return None
    lo, hi = (float(v) for v in np.percentile(finite, (2.0, 98.0)))
    if hi <= lo:
        lo, hi = float(finite.min()), float(finite.max())
    if hi <= lo:
        return np.full(celsius.shape, 128, dtype=np.uint8)
    out = np.zeros(celsius.shape, dtype=np.uint8)
    out[valid] = np.clip((celsius[valid] - lo) * (255.0 / (hi - lo)), 0.0, 255.0).astype(np.uint8)
    return out


def split_flir_seq_frames(seq_path: str | Path, output_dir: str | Path, *, max_frames: int = 500) -> list[Path]:
    """Split a multi-frame FLIR .seq recording into individual frame_NNNN.fff files when >1 FFF frame is present."""
    from .filesystem import is_link_or_reparse_point

    src = Path(seq_path)
    if not src.is_file() or is_link_or_reparse_point(src):
        return []
    try:
        seq_size = src.stat().st_size
        if seq_size <= 0 or seq_size > _MAX_FLIR_SEQ_BYTES:
            return []
        blob = src.read_bytes()
    except OSError:
        return []
    cap_frames = max(1, min(int(max_frames), 5000))
    offsets: list[int] = []
    start = 0
    while len(offsets) <= cap_frames:
        idx = blob.find(b"FFF\x00", start)
        if idx < 0:
            break
        # Verify plausible FFF directory header at idx + 24 before accepting as a real frame boundary
        if idx + 64 <= len(blob):
            d_le, c_le = struct.unpack_from("<II", blob, idx + 24)
            d_be, c_be = struct.unpack_from(">II", blob, idx + 24)
            if (64 <= d_le <= 4096 and 1 <= c_le <= 128) or (64 <= d_be <= 4096 and 1 <= c_be <= 128):
                offsets.append(idx)
        start = idx + 4
    if len(offsets) <= 1:
        return [src]
    out_root = Path(output_dir)
    if out_root.exists() and is_link_or_reparse_point(out_root):
        raise ValueError("Refusing to write split FLIR .seq frames into a linked output directory.")
    out_root.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", src.stem).strip("._") or "flir"
    written_frames: list[Path] = []
    for f_idx, off in enumerate(offsets[:cap_frames]):
        end_off = offsets[f_idx + 1] if (f_idx + 1) < len(offsets) else len(blob)
        frame_bytes = blob[off:end_off]
        if len(frame_bytes) < 96:
            continue
        frame_file = out_root / f"{safe_stem}_frame_{f_idx:04d}.fff"
        if is_link_or_reparse_point(frame_file):
            continue
        if not frame_file.exists():
            frame_file.write_bytes(frame_bytes)
        written_frames.append(frame_file)
    return written_frames or [src]
