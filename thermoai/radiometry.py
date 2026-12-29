"""Traceable thermal measurements with conservative calibration/normalisation gates."""
from __future__ import annotations
import logging

import math
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Literal
import numpy as np

from collections import OrderedDict as _OrderedDict
import threading as _threading

MeasurementState = Literal["radiometric_calibrated", "palette_calibrated", "relative_only", "raw_dn", "unavailable"]


class RadiometryError(ValueError):
    """Domain exception raised for radiometry error failures."""
    pass


@dataclass(frozen=True)
class MeasurementResult:
    """Encapsulates measurement result state and operations."""
    t_max_c: float | None
    t_hot_statistic_c: float | None
    t_ref_c: float | None
    delta_t_c: float | None
    delta_t_norm_c: float | None
    measurement_state: MeasurementState
    measurement_quality: str
    hot_pixel_count: int
    baseline_pixel_count: int
    hot_statistic: str
    baseline_statistic: str
    baseline_method: str
    normalisation_method: str | None = None
    normalisation_exponent: float | None = None
    irradiance_w_m2: float | None = None
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        """Execute to dict on ``MeasurementResult``."""
        return asdict(self)


IEC_62446_SEVERITY_3_DELTA_T_C: float = 40.0


def verify_radiometric_band_metadata(
    dtype: Any,
    tags: dict[str, Any] | None = None,
    *,
    band_count: int = 1,
) -> dict[str, Any]:
    """RAD-01: Verify calibrated radiometric band metadata before permitting Celsius output.

    Rejects 8-bit visual RGB/Ironbow GeoTIFFs that lack calibrated thermal gain/offset tags.
    """
    dtype_str = str(getattr(dtype, "name", dtype) or "").strip().casefold()
    clean_tags = {str(k).casefold(): str(v) for k, v in (tags or {}).items()} if isinstance(tags, dict) else {}
    has_thermal_tag = any(
        k in clean_tags
        for k in (
            "planckr1", "flir_planckr1", "thermal_scale", "thermal_offset",
            "tlinear_resolution", "radiometric_scale", "celsius_scale", "kelvin_scale",
        )
    )
    if int(band_count) >= 3 and dtype_str in {"uint8", "int8", "byte"} and not has_thermal_tag:
        return {
            "radiometric": False,
            "measurement_state": "relative_only",
            "reason": "8-bit multi-band visual/palette raster lacks calibrated thermal metadata.",
        }
    if dtype_str in {"float32", "float64"} and int(band_count) == 1:
        return {"radiometric": True, "measurement_state": "radiometric_calibrated", "reason": "single_band_float_celsius"}
    if dtype_str in {"uint16", "int16"} and int(band_count) == 1 and has_thermal_tag:
        return {"radiometric": True, "measurement_state": "radiometric_calibrated", "reason": "calibrated_16bit_thermal"}
    if dtype_str in {"uint16", "int16"} and int(band_count) == 1:
        return {"radiometric": False, "measurement_state": "raw_dn", "reason": "16-bit band lacks explicit Kelvin/Celsius scale tag."}
    return {"radiometric": False, "measurement_state": "relative_only", "reason": f"unsupported_radiometric_dtype:{dtype_str}"}


def classify_iec_62446_severity(delta_t_c: float | None, *, base_severity: int = 2) -> int:
    """IEC 62446 severity rule: auto-escalate any verified defect with Delta-T > 40 C to Severity Level 3."""
    sev = max(1, min(3, int(base_severity)))
    if delta_t_c is not None and math.isfinite(float(delta_t_c)) and float(delta_t_c) > IEC_62446_SEVERITY_3_DELTA_T_C:
        return 3
    return sev


def polygon_mask_local(shape: tuple[int, int], polygon: np.ndarray) -> tuple[int, int, int, int, np.ndarray]:
    """REV33-PERF-01: Rasterise a polygon strictly inside its tight bounding box `[y0:y1, x0:x1]` (zero full-frame alloc)."""
    height, width = shape
    pts = np.asarray(polygon, dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 2 or len(pts) < 3 or not np.isfinite(pts).all():
        raise RadiometryError("polygon must be a finite Nx2 array with N>=3")
    x0 = max(0, int(np.floor(np.min(pts[:, 0]))))
    x1 = min(width, int(np.ceil(np.max(pts[:, 0]))))
    y0 = max(0, int(np.floor(np.min(pts[:, 1]))))
    y1 = min(height, int(np.ceil(np.max(pts[:, 1]))))
    if x1 <= x0 or y1 <= y0:
        return x0, y0, x0, y0, np.zeros((0, 0), dtype=bool)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    xx = xx + 0.5
    yy = yy + 0.5
    inside = np.zeros(xx.shape, dtype=bool)
    xj, yj = pts[-1]
    for xi, yi in pts:
        cross = ((yi > yy) != (yj > yy)) & (xx < (xj - xi) * (yy - yi) / ((yj - yi) + 1e-20) + xi)
        inside ^= cross
        xj, yj = xi, yi
    return x0, y0, x1, y1, inside


def polygon_mask(shape: tuple[int, int], polygon: np.ndarray) -> np.ndarray:
    """Rasterise a polygon in pixel coordinates using pixel-centre ray casting."""
    height, width = shape
    x0, y0, x1, y1, inside = polygon_mask_local(shape, polygon)
    mask = np.zeros((height, width), dtype=bool)
    if x1 > x0 and y1 > y0:
        mask[y0:y1, x0:x1] = inside
    return mask


def _group_indices_by_spatial_block(
    parsed_items: list[tuple[int | None, str | None, np.ndarray | None]],
    *,
    block_size: int = 2048,
) -> list[int]:
    """REV33-PERF-01: Order detection indices by spatial raster block `(by, bx)` for GDAL/OS cache locality."""
    bs = max(256, int(block_size))
    order: list[tuple[int, int, int]] = []
    for idx_d, (_ci, _cn, poly) in enumerate(parsed_items):
        if poly is None or len(poly) < 1:
            order.append((10**9, 10**9, idx_d))
        else:
            cx = float(np.mean(poly[:, 0]))
            cy = float(np.mean(poly[:, 1]))
            order.append((int(cy // bs), int(cx // bs), idx_d))
    order.sort()
    return [idx_d for _, _, idx_d in order]


def measure_delta_t(
    values: np.ndarray,
    detection_polygon: np.ndarray,
    baseline_mask: np.ndarray | None,
    *,
    measurement_state: MeasurementState,
    valid_mask: np.ndarray | None = None,
    hot_percentile: float = 99.0,
    min_hot_pixels: int = 3,
    min_baseline_pixels: int = 20,
    baseline_method: str = "qualified_peer_region",
    irradiance_w_m2: float | None = None,
    normalisation_enabled: bool = False,
    normalisation_method: str | None = None,
    normalisation_exponent: float | None = None,
    reference_irradiance_w_m2: float = 1000.0,
) -> MeasurementResult:
    """Compute robust hotspot-vs-peer Delta-T.

    `t_max_c` is the true pixel maximum. `t_hot_statistic_c` is the selected
    percentile and is used for the robust Delta-T. Absolute values are emitted
    only for calibrated Celsius or explicitly palette-calibrated inputs. Palette
    values remain approximate and carry a warning.

    Irradiance scaling is disabled unless the site method explicitly supplies
    the approved IEC-style exponent and method identifier. The exponent is not
    guessed here; an inspector/site method must provide it for the anomaly type.
    """
    arr = np.asarray(values, dtype=np.float32)
    if arr.ndim != 2:
        raise RadiometryError("values must be a 2D single-channel measurement array")
    if not 0 < hot_percentile <= 100 or min_hot_pixels < 1 or min_baseline_pixels < 1:
        raise RadiometryError("invalid percentile or minimum pixel counts")
    hmask = polygon_mask(arr.shape, detection_polygon)
    finite = np.isfinite(arr)
    if valid_mask is not None:
        vm = np.asarray(valid_mask, dtype=bool)
        if vm.shape != arr.shape:
            raise RadiometryError("valid_mask shape must match values")
        finite &= vm
    hvals = arr[hmask & finite]

    def empty(quality: str, warning: str, baseline_count: int = 0) -> MeasurementResult:
        return MeasurementResult(None, None, None, None, None, measurement_state, quality,
                                 int(hvals.size), baseline_count, f"p{hot_percentile:g}", "median",
                                 baseline_method, warnings=(warning,))

    if measurement_state not in ("radiometric_calibrated", "palette_calibrated"):
        return empty("not_calibrated", "Temperature output suppressed: source samples are not calibrated.")
    if hvals.size < min_hot_pixels:
        return empty("insufficient_pixels", "Too few valid pixels inside the detection polygon.")
    if baseline_mask is None:
        return empty("weak_baseline", "No independently selected healthy peer baseline was supplied.")
    bmask = np.asarray(baseline_mask, dtype=bool)
    if bmask.shape != arr.shape:
        raise RadiometryError("baseline_mask shape must match values")
    bvals = arr[bmask & finite]
    if bvals.size < min_baseline_pixels:
        return empty("insufficient_baseline", "Too few valid pixels in the healthy peer region.", int(bvals.size))
    if np.any(hmask & bmask):
        return empty("contaminated_baseline", "Detection and baseline masks overlap.", int(bvals.size))

    t_max = float(np.max(hvals))
    t_hot = float(np.percentile(hvals, hot_percentile))
    t_ref = float(np.median(bvals))
    delta = t_hot - t_ref
    norm = None
    warnings: list[str] = []
    if measurement_state == "palette_calibrated":
        warnings.append("Palette-derived temperature is approximate; verify the exact source palette, endpoints, export and resampling pipeline.")
    if normalisation_enabled:
        if normalisation_method != "iec_ts_62446_3_project_approved":
            warnings.append("Irradiance normalisation was not applied: no approved project method identifier was supplied.")
        elif normalisation_exponent is None or not np.isfinite(normalisation_exponent) or normalisation_exponent < 0:
            warnings.append("Irradiance normalisation was not applied: an approved anomaly-specific exponent is required.")
        elif irradiance_w_m2 is None or not np.isfinite(irradiance_w_m2) or irradiance_w_m2 <= 0:
            warnings.append("Irradiance missing or invalid; Delta-T was not normalised.")
        elif reference_irradiance_w_m2 <= 0 or not np.isfinite(reference_irradiance_w_m2):
            raise RadiometryError("reference_irradiance_w_m2 must be finite and positive")
        else:
            norm = delta * (reference_irradiance_w_m2 / float(irradiance_w_m2)) ** float(normalisation_exponent)
    return MeasurementResult(
        t_max, t_hot, t_ref, delta, norm, measurement_state,
        "approximate_palette" if measurement_state == "palette_calibrated" else "valid",
        int(hvals.size), int(bvals.size), f"p{hot_percentile:g}", "median", baseline_method,
        normalisation_method if norm is not None else None,
        float(normalisation_exponent) if norm is not None else None,
        float(irradiance_w_m2) if irradiance_w_m2 is not None else None,
        tuple(warnings),
    )


def _candidate_dji_sdk_dirs(explicit_path: str | Path | None = None) -> list[Path]:
    import os

    dirs: list[Path] = []
    if explicit_path:
        p = Path(explicit_path)
        dirs.append(p if p.is_dir() else p.parent)
    for env_var in ("SOLARPV_DJI_IRP_PATH", "SOLARPV_DJI_SDK_DIR"):
        val = os.environ.get(env_var, "").strip()
        if val:
            vp = Path(val)
            dirs.append(vp if vp.is_dir() else vp.parent)
    from .bundle_paths import bundle_root, executable_dir

    here = Path(__file__).resolve().parent
    b_root = bundle_root()
    e_dir = executable_dir()
    plat_sub = ("windows", "release_x64") if os.name == "nt" else ("linux", "release_x64")
    dirs.extend([
        b_root / "thermoai" / "dji_thermal_sdk" / plat_sub[0] / plat_sub[1],
        b_root / "thermoai" / "dji_thermal_sdk",
        b_root / "dji_thermal_sdk",
        e_dir / "thermoai" / "dji_thermal_sdk" / plat_sub[0] / plat_sub[1],
        e_dir / "dji_thermal_sdk",
        here / "dji_thermal_sdk" / plat_sub[0] / plat_sub[1],
        here / "dji_thermal_sdk",
        here.parent / "dji_thermal_sdk",
    ])
    home_val = os.environ.get("SOLARPV_HOME", "").strip()
    if home_val:
        dirs.append(Path(home_val) / "dji_thermal_sdk")
    dirs.extend([
        Path.home() / "AppData" / "Local" / "SolarPV_Thermography_AI" / "dji_thermal_sdk",
        Path("C:/dji_thermal_sdk"),
        Path("C:/Program Files/DJI Thermal SDK"),
    ])
    expanded: list[Path] = []
    seen: set[str] = set()
    for d in dirs:
        sub_cands = (
            (
                d,
                d / "windows" / "release_x64",
                d / "utility" / "bin" / "windows" / "release_x64",
                d / "tsdk-core" / "lib" / "windows" / "release_x64",
            )
            if os.name == "nt"
            else (
                d,
                d / "linux" / "release_x64",
                d / "utility" / "bin" / "linux" / "release_x64",
                d / "tsdk-core" / "lib" / "linux" / "release_x64",
            )
        )
        for sub in sub_cands:
            key = str(sub)
            if key not in seen and sub.is_dir():
                seen.add(key)
                expanded.append(sub)
    return expanded


def _find_dji_irp_executable(explicit_path: str | Path | None = None) -> Path | None:
    import os
    import shutil

    if explicit_path and Path(explicit_path).is_file() and Path(explicit_path).name.lower().startswith("dji_irp"):
        return Path(explicit_path)
    env_path = os.environ.get("SOLARPV_DJI_IRP_PATH", "").strip()
    if env_path and Path(env_path).is_file():
        return Path(env_path)
    exe_names = ("dji_irp.exe",) if os.name == "nt" else ("dji_irp",)
    for d in _candidate_dji_sdk_dirs(explicit_path):
        for name in exe_names:
            cand = d / name
            if cand.is_file():
                if os.name != "nt" and not os.access(cand, os.X_OK):
                    try:
                        cand.chmod(cand.stat().st_mode | 0o111)
                    except OSError:
                        logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 233")
                return cand
    which_hit = shutil.which("dji_irp.exe") if os.name == "nt" else shutil.which("dji_irp")
    if which_hit:
        return Path(which_hit)
    return None


def _extract_dji_celsius_via_irp_cli(image_path: Path, irp: Path) -> np.ndarray | None:
    """Run bundled DJI TSDK v1.9 dji_irp in a crash-isolated child process for exact float32 °C."""
    import os
    import subprocess
    import tempfile

    try:
        from PIL import Image

        with Image.open(image_path) as img:
            img_w, img_h = img.size
    except Exception:
        img_w, img_h = 0, 0

    irp_resolved = irp.resolve()
    sdk_bin_dir = str(irp_resolved.parent)
    img_resolved = str(image_path.resolve())
    env = dict(os.environ)
    if os.name == "nt":
        env["PATH"] = sdk_bin_dir + os.pathsep + env.get("PATH", "")
    else:
        cur_ld = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = sdk_bin_dir + (":" + cur_ld if cur_ld else "")

    candidate_shapes = []
    if img_h > 0 and img_w > 0:
        candidate_shapes.append((img_h, img_w))
    for shape in ((1024, 1280), (960, 1280), (720, 1280), (512, 640), (480, 640), (256, 320), (240, 320)):
        if shape not in candidate_shapes:
            candidate_shapes.append(shape)

    try:
        with tempfile.TemporaryDirectory() as td:
            raw_f32 = Path(td) / "measure_f32.raw"
            proc_f32 = subprocess.run(
                [str(irp_resolved), "-s", img_resolved, "-a", "measure", "--measurefmt", "float32", "-o", str(raw_f32)],
                cwd=sdk_bin_dir,
                env=env,
                shell=False,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0),
                timeout=30,
            )
            if proc_f32.returncode == 0 and raw_f32.is_file():
                f_data = np.fromfile(raw_f32, dtype=np.float32)
                for (rh, rw) in candidate_shapes:
                    if f_data.size == rh * rw:
                        arr = f_data.reshape((rh, rw))
                        if np.isfinite(arr).any() and (float(np.nanmax(arr)) - float(np.nanmin(arr)) > 1e-4 or float(np.nanmax(np.abs(arr))) > 1e-3):
                            return arr
            raw_i16 = Path(td) / "measure_i16.raw"
            proc_i16 = subprocess.run(
                [str(irp_resolved), "-s", img_resolved, "-a", "measure", "-o", str(raw_i16)],
                cwd=sdk_bin_dir,
                env=env,
                shell=False,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0),
                timeout=30,
            )
            if proc_i16.returncode == 0 and raw_i16.is_file():
                raw_data = np.fromfile(raw_i16, dtype=np.int16)
                for (rh, rw) in candidate_shapes:
                    if raw_data.size == rh * rw:
                        arr_i16 = raw_data.reshape((rh, rw)).astype(np.float32) / 10.0
                        arr_i16[(arr_i16 <= -95.0) | (arr_i16 >= 650.0)] = np.nan
                        fin_i16 = arr_i16[np.isfinite(arr_i16)]
                        if fin_i16.size >= 16 and (
                            float(np.max(fin_i16)) - float(np.min(fin_i16)) > 1e-4
                            or float(np.max(np.abs(fin_i16))) > 1e-3
                        ):
                            return arr_i16
    except Exception:
        logging.getLogger(__name__).debug("DJI thermal SDK int16 extraction fallback failed", exc_info=True)
        return None
    return None


_CELSIUS_CACHE_LOCK = _threading.Lock()
_CELSIUS_MAP_CACHE: "_OrderedDict[tuple[str, int, int, str], tuple[np.ndarray, MeasurementState]]" = _OrderedDict()
_CELSIUS_CACHE_MAX_ITEMS = 20


def _cache_store_celsius(
    cache_key: tuple[str, int, int, str] | None,
    celsius_arr: np.ndarray,
    state: MeasurementState,
) -> tuple[np.ndarray, MeasurementState]:
    frozen = np.array(celsius_arr, dtype=np.float32, copy=True)
    frozen.setflags(write=False)
    if cache_key is not None:
        with _CELSIUS_CACHE_LOCK:
            _CELSIUS_MAP_CACHE[cache_key] = (frozen, state)
            _CELSIUS_MAP_CACHE.move_to_end(cache_key)
            while len(_CELSIUS_MAP_CACHE) > _CELSIUS_CACHE_MAX_ITEMS:
                _CELSIUS_MAP_CACHE.popitem(last=False)
    return frozen, state


def extract_celsius_map(
    image_path: str | Path,
    *,
    dji_irp_path: str | Path | None = None,
) -> tuple[np.ndarray, MeasurementState] | None:
    """Extract a 2D Celsius array from any radiometric FLIR (R-JPEG/.fff/.seq/TIFF), Sentera 6X/Thermal Pro TIFF, DJI R-JPEG, or calibrated GeoTIFF."""
    from .flir_radiometry import extract_flir_celsius_from_file, extract_tiff_or_sentera_celsius

    path = Path(image_path)
    if not path.is_file():
        return None
    cache_key: tuple[str, int, int, str] | None = None
    try:
        st = path.stat()
        cache_key = (str(path.resolve()), int(st.st_mtime_ns), int(st.st_size), str(dji_irp_path or ""))
        with _CELSIUS_CACHE_LOCK:
            hit = _CELSIUS_MAP_CACHE.get(cache_key)
            if hit is not None:
                _CELSIUS_MAP_CACHE.move_to_end(cache_key)
                return hit
    except OSError:
        cache_key = None
    suffix = path.suffix.lower()

    if suffix in {".tif", ".tiff", ".btf"}:
        celsius_tiff = extract_tiff_or_sentera_celsius(path)
        if celsius_tiff is not None:
            return _cache_store_celsius(cache_key, celsius_tiff, "radiometric_calibrated")
        return None

    if suffix in {".fff", ".seq"}:
        celsius_fff = extract_flir_celsius_from_file(path)
        if celsius_fff is not None:
            return _cache_store_celsius(cache_key, celsius_fff, "radiometric_calibrated")
        return None

    if suffix in {".jpg", ".jpeg"}:
        # 1. Universal FLIR radiometric R-JPEG decoder (native FFF multi-segment APP1 Planck/TLinear -> ExifTool -> flirpy)
        celsius_flir = extract_flir_celsius_from_file(path)
        if celsius_flir is not None:
            return _cache_store_celsius(cache_key, celsius_flir, "radiometric_calibrated")

        # 2. DJI radiometric R-JPEG via bundled DJI Thermal SDK v1.9 dji_irp (crash-isolated & multi-core parallel)
        irp = _find_dji_irp_executable(dji_irp_path)
        if irp is not None:
            arr = _extract_dji_celsius_via_irp_cli(path, irp)
            if arr is not None:
                return _cache_store_celsius(cache_key, arr, "radiometric_calibrated")
    return None


# Mechanical / structural defect classes whose thermal temperatures must be 0.0
MECHANICAL_ZERO_CLASS_INDICES: frozenset[int] = frozenset({
    0,   # table
    10,  # tracker_malfunction
    12,  # modules
    13,  # strings
    19,  # missing_module
    20,  # table_disorientation
    31,  # misaligned_module
    34,  # train_boundary
})

MECHANICAL_ZERO_CLASS_NAMES: frozenset[str] = frozenset({
    "table",
    "tracker_malfunction",
    "modules",
    "strings",
    "missing_module",
    "table_disorientation",
    "misaligned_module",
    "train_boundary",
})

STRING_LEVEL_CLASS_INDICES: frozenset[int] = frozenset({5, 6, 33})  # string_failure, string_reverse_polarity, combiner_box_offline
STRING_LEVEL_CLASS_NAMES: frozenset[str] = frozenset({"string_failure", "string_reverse_polarity", "combiner_box_offline"})


def is_mechanical_zero_class(class_index: int | None = None, class_name: str | None = None) -> bool:
    """Return True for mechanical/structural issues (Tracker Malfunction, Table Disorientation, etc.)."""
    if class_name and str(class_name).strip().casefold() in MECHANICAL_ZERO_CLASS_NAMES:
        return True
    if class_index is not None:
        try:
            if int(class_index) in MECHANICAL_ZERO_CLASS_INDICES:
                return True
        except (TypeError, ValueError):
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 438")
    return False


def mechanical_zero_measurement() -> dict[str, object]:
    """Canonical zeroed temperature payload for mechanical / alignment issues."""
    return {
        "t_max_c": 0.0,
        "t_min_c": 0.0,
        "t_mean_c": 0.0,
        "t_hot_statistic_c": 0.0,
        "t_ref_c": 0.0,
        "delta_t_c": 0.0,
        "measurement_state": "mechanical_zero",
        "measurement_quality": "mechanical_issue_zeroed",
    }


def _oriented_box_axes(polygon: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, float, float]:
    """Return (center, u_axis, v_axis, half_w, half_h) for an oriented polygon."""
    pts = np.asarray(polygon, dtype=float)
    center = pts.mean(axis=0)
    if len(pts) >= 4:
        e0 = pts[1] - pts[0]
        e1 = pts[2] - pts[1]
        n0 = float(np.linalg.norm(e0))
        n1 = float(np.linalg.norm(e1))
        if n0 > 1e-6 and n1 > 1e-6:
            u = e0 / n0
            v = np.array([-u[1], u[0]], dtype=float)
            if float(np.dot(v, e1)) < 0:
                v = -v
            rel = pts - center
            u_proj = rel @ u
            v_proj = rel @ v
            hw = max(0.5, 0.5 * float(u_proj.max() - u_proj.min()))
            hh = max(0.5, 0.5 * float(v_proj.max() - v_proj.min()))
            return center, u, v, hw, hh
    # Fallback PCA/SVD orientation for generic polygons
    rel = pts - center
    cov = rel.T @ rel
    _eigvals, eigvecs = np.linalg.eigh(cov)
    u = eigvecs[:, 1]
    v = np.array([-u[1], u[0]], dtype=float)
    u_proj = rel @ u
    v_proj = rel @ v
    hw = max(0.5, 0.5 * float(u_proj.max() - u_proj.min()))
    hh = max(0.5, 0.5 * float(v_proj.max() - v_proj.min()))
    return center, u, v, hw, hh


def chamfered_core_polygon(
    polygon: np.ndarray,
    *,
    edge_inset: float = 0.14,
    corner_chamfer: float = 0.28,
    min_half_span_px: float = 1.6,
) -> np.ndarray:
    """Shrink an oriented box inward and bevel all 4 corners into an 8-gon core.

    Guarantees module corners, aluminum frames, junction boxes, adjacent panels,
    and surrounding ground outside the module edge are never sampled.
    """
    center, u, v, hw, hh = _oriented_box_axes(polygon)
    keep_u = max(min(hw, min_half_span_px), hw * (1.0 - 2.0 * edge_inset))
    keep_v = max(min(hh, min_half_span_px), hh * (1.0 - 2.0 * edge_inset))
    c = float(np.clip(corner_chamfer, 0.05, 0.45))
    du_inner = keep_u * (1.0 - c)
    dv_inner = keep_v * (1.0 - c)
    local_oct = np.array([
        [-du_inner, -keep_v],
        [ du_inner, -keep_v],
        [ keep_u,   -dv_inner],
        [ keep_u,    dv_inner],
        [ du_inner,  keep_v],
        [-du_inner,  keep_v],
        [-keep_u,    dv_inner],
        [-keep_u,   -dv_inner],
    ], dtype=float)
    basis = np.stack([u, v], axis=0)
    return center + local_oct @ basis


def _glare_filtered_hot_max(core_mask: np.ndarray, celsius_map: np.ndarray) -> tuple[float, float, bool]:
    """Compute (t_max_c, t_hot_p99_c, glare_suppressed) inside the chamfered issue core.

    Rejects isolated 1-2 pixel specular sun-glint or dead-pixel spikes by requiring
    local spatial support when an extreme spike towers above p98.
    """
    finite = np.isfinite(celsius_map)
    valid_core = core_mask & finite
    vals = celsius_map[valid_core]
    if vals.size == 0:
        return 0.0, 0.0, False
    raw_max = float(np.max(vals))
    p99 = float(np.percentile(vals, 99.0))
    if vals.size < 9:
        return raw_max, p99, False
    p98 = float(np.percentile(vals, 98.0))
    # Specular glint check: isolated single-pixel spike > 6.5°C above 98th percentile
    if (raw_max - p98) > 6.5:
        near_peak = valid_core & (celsius_map >= (raw_max - 2.5))
        peak_count = int(np.count_nonzero(near_peak))
        if peak_count <= 2:
            # Suppress isolated 1-2 px specular glint impulse
            filtered_vals = vals[vals < (raw_max - 2.5)]
            if filtered_vals.size >= 4:
                clean_max = float(np.percentile(filtered_vals, 99.2))
                return clean_max, float(np.percentile(filtered_vals, 98.5)), True
    return raw_max, p99, False


def _find_nearest_healthy_module_temp(
    spoly: np.ndarray,
    celsius_map: np.ndarray,
    all_dets_mask: np.ndarray,
    *,
    is_string_issue: bool = False,
    hot_ref_c: float | None = None,
) -> tuple[float | None, str]:
    """Sample the interior chamfered core of the nearest healthy PV module, stepping far out across Combiner-Box-Hot blocks when needed."""
    h, w = celsius_map.shape
    finite = np.isfinite(celsius_map)
    all_valid = celsius_map[finite & ~all_dets_mask]
    if all_valid.size < 32:
        all_valid = celsius_map[finite]
    if all_valid.size < 16:
        return None, "insufficient_frame_pixels"

    frame_p10, frame_p25, frame_p50, frame_p88 = (
        float(v) for v in np.percentile(all_valid, (10.0, 25.0, 50.0, 88.0))
    )
    panel_iqr = max(1.5, float(np.percentile(all_valid, 75.0) - frame_p25))
    ground_hot_ceiling = frame_p88 + max(3.5, 0.9 * panel_iqr)
    sky_cold_floor = frame_p10 - max(4.0, 1.0 * panel_iqr)
    in_band = all_valid[(all_valid >= sky_cold_floor) & (all_valid <= ground_hot_ceiling)]
    cool_panel_mode = float(np.percentile(in_band, 12.0)) if in_band.size >= 16 else frame_p10

    center, u, v, hw, hh = _oriented_box_axes(spoly)
    aspect = max(hw, hh) / max(1.0, min(hw, hh))
    far_multipliers = (1.0, 1.9, 3.6, 6.5, 11.0, 17.0, 25.0, 36.0, 48.0)

    if is_string_issue or aspect >= 2.4:
        if hw >= hh:
            mod_hw = max(4.0, min(hw * 0.35, hh * 1.15))
            mod_hh = max(4.0, hh)
            base_cross = max(10.0, 2.25 * hh)
            base_along = max(12.0, 1.35 * hw)
            offsets: list[tuple[float, float]] = [
                (-0.35 * hw, base_cross), (0.35 * hw, base_cross),
                (-0.35 * hw, -base_cross), (0.35 * hw, -base_cross),
            ]
            for mult in far_multipliers:
                offsets.extend([
                    (0.0, mult * base_cross),
                    (0.0, -mult * base_cross),
                    (mult * base_along, 0.0),
                    (-mult * base_along, 0.0),
                ])
        else:
            mod_hw = max(4.0, hw)
            mod_hh = max(4.0, min(hh * 0.35, hw * 1.15))
            base_cross = max(10.0, 2.25 * hw)
            base_along = max(12.0, 1.35 * hh)
            offsets = [
                (base_cross, -0.35 * hh), (base_cross, 0.35 * hh),
                (-base_cross, -0.35 * hh), (-base_cross, 0.35 * hh),
            ]
            for mult in far_multipliers:
                offsets.extend([
                    (mult * base_cross, 0.0),
                    (-mult * base_cross, 0.0),
                    (0.0, mult * base_along),
                    (0.0, -mult * base_along),
                ])
    else:
        mod_hw = max(5.0, hw)
        mod_hh = max(5.0, hh)
        step_u = max(12.0, 2.35 * mod_hw)
        step_v = max(12.0, 2.35 * mod_hh)
        offsets = [
            (step_u, step_v), (-step_u, step_v),
            (step_u, -step_v), (-step_u, -step_v),
        ]
        for mult in far_multipliers:
            offsets.extend([
                (mult * step_u, 0.0),
                (-mult * step_u, 0.0),
                (0.0, mult * step_v),
                (0.0, -mult * step_v),
            ])

    best_candidates: list[tuple[int, int, float, float, float]] = []
    basis = np.stack([u, v], axis=0)
    local_rect = np.array([
        [-mod_hw, -mod_hh],
        [ mod_hw, -mod_hh],
        [ mod_hw,  mod_hh],
        [-mod_hw,  mod_hh],
    ], dtype=float)

    for du, dv in offsets:
        cand_center = center + du * u + dv * v
        cand_poly = cand_center + local_rect @ basis
        cand_core = chamfered_core_polygon(cand_poly, edge_inset=0.18, corner_chamfer=0.30, min_half_span_px=2.0)
        if (
            np.any(cand_core[:, 0] < 1.0) or np.any(cand_core[:, 0] >= (w - 1.0))
            or np.any(cand_core[:, 1] < 1.0) or np.any(cand_core[:, 1] >= (h - 1.0))
        ):
            continue
        cmask = polygon_mask((h, w), cand_core)
        total_core_px = int(np.count_nonzero(cmask))
        if total_core_px < 5:
            continue
        if int(np.count_nonzero(cmask & all_dets_mask)) > max(1, int(0.05 * total_core_px)):
            continue
        cvals = celsius_map[cmask & finite & ~all_dets_mask]
        if cvals.size < max(4, int(0.6 * total_core_px)):
            continue

        c_med = float(np.median(cvals))
        c_iqr = float(np.percentile(cvals, 75.0) - np.percentile(cvals, 25.0))
        dist = float(np.hypot(du, dv))

        looks_like_ground_or_rail = (
            c_med > ground_hot_ceiling
            or c_med < sky_cold_floor
            or c_iqr > max(4.5, 1.65 * panel_iqr)
        )
        ground_flag = 1 if looks_like_ground_or_rail else 0

        on_same_hot_plateau = (
            ground_flag == 0
            and hot_ref_c is not None
            and (hot_ref_c - cool_panel_mode) >= 2.8
            and (
                (hot_ref_c - c_med) < max(2.2, 0.32 * (hot_ref_c - cool_panel_mode))
                or c_med > (cool_panel_mode + max(2.0, 0.18 * (hot_ref_c - cool_panel_mode)))
            )
        )
        plateau_flag = 1 if on_same_hot_plateau else 0
        best_candidates.append((ground_flag, plateau_flag, dist, c_iqr, c_med))

    if best_candidates:
        best_candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
        chosen = best_candidates[0]
        if chosen[0] == 0 and chosen[1] == 0:
            quality = "far_field_healthy_block_core" if chosen[2] > 6.5 * max(mod_hw, mod_hh) else "nearest_healthy_module_core"
        elif chosen[0] == 0:
            quality = "nearest_uniform_panel_core"
        else:
            quality = "nearest_peer_core_fallback"
        return round(chosen[4], 2), quality

    band_vals = all_valid[(all_valid >= max(sky_cold_floor, frame_p10)) & (all_valid <= frame_p88)]
    ref_val = float(np.percentile(band_vals, 20.0)) if band_vals.size >= 8 else frame_p50
    return round(ref_val, 2), "panel_band_p20_fallback"


def inspect_radiometric_source_provenance(
    image_path: str | Path,
    *,
    calibrated: bool,
    dji_irp_path: str | Path | None = None,
) -> dict[str, Any]:
    """Inspect sensor vendor/model, capture timestamp, calibration decoder, and Images-ZIP archive lineage."""
    from .inference_paths import resolve_extracted_archive_member_lineage

    p = Path(image_path)
    suffix = p.suffix.lower()
    make_s = ""
    model_s = ""
    captured_at: str | None = None
    has_dji_xmp = False
    has_flir_app1 = False

    if p.is_file():
        try:
            from PIL import Image as _PilImg
            with _PilImg.open(p) as im:
                exif = im.getexif()
                if exif:
                    make_s = str(exif.get(271) or "").strip().rstrip("\x00")
                    model_s = str(exif.get(272) or "").strip().rstrip("\x00")
                    dt_raw = str(exif.get(36867) or exif.get(306) or "").strip().rstrip("\x00")
                    if dt_raw:
                        captured_at = dt_raw
                raw_xmp = im.info.get("XML:com.adobe.xmp") or im.info.get("xmp") or ""
                if isinstance(raw_xmp, (bytes, bytearray)):
                    raw_xmp = raw_xmp.decode("utf-8", errors="ignore")
                if "drone-dji" in str(raw_xmp).casefold():
                    has_dji_xmp = True
            if suffix in {".jpg", ".jpeg"}:
                with p.open("rb") as fh:
                    head_b = fh.read(65536)
                if b"FLIR\x00" in head_b:
                    has_flir_app1 = True
                if b"drone-dji" in head_b.lower():
                    has_dji_xmp = True
        except Exception:
            import logging as _fallback_log
            _fallback_log.getLogger(__name__).debug('Optional thermal vendor probe failed.')

    vendor = make_s
    if not vendor:
        comb = f"{make_s} {model_s} {p.name}".casefold()
        if has_flir_app1 or "flir" in comb:
            vendor = "FLIR"
        elif has_dji_xmp or "dji" in comb or "m3t" in comb or "m30t" in comb or "h20t" in comb or "h30t" in comb or "m2ea" in comb:
            vendor = "DJI"
        elif "sentera" in comb:
            vendor = "Sentera"

    cal_source: str | None = None
    uncal_reason: str | None = None
    if calibrated:
        if suffix in {".tif", ".tiff", ".btf"}:
            cal_source = "sentera_6x_centikelvin_tiff" if "sentera" in f"{vendor} {model_s}".casefold() else "radiometric_thermal_tiff"
        elif suffix in {".fff", ".seq"} or has_flir_app1:
            cal_source = "flir_fff_planck_or_tlinear"
        elif suffix in {".jpg", ".jpeg"}:
            cal_source = "dji_thermal_sdk_irp" if (has_dji_xmp or vendor.upper() == "DJI" or _find_dji_irp_executable(dji_irp_path) is not None) else "radiometric_rjpeg"
        else:
            cal_source = "radiometric_sensor_decoder"
    else:
        if suffix in {".jpg", ".jpeg"}:
            if (has_dji_xmp or vendor.upper() == "DJI") and _find_dji_irp_executable(dji_irp_path) is None:
                uncal_reason = "dji_rjpeg_sdk_unavailable"
            else:
                uncal_reason = "non_radiometric_colorized_or_rgb_jpeg"
        elif suffix in {".png", ".bmp", ".webp"}:
            uncal_reason = "non_radiometric_display_image"
        elif suffix in {".tif", ".tiff", ".btf"}:
            uncal_reason = "uncalibrated_raw_dn_or_rgb_tiff"
        else:
            uncal_reason = "unsupported_or_missing_radiometric_signal"

    arch_meta = resolve_extracted_archive_member_lineage(p)
    return {
        "temperature_unit": "C",
        "calibrated": bool(calibrated),
        "calibration_source": cal_source,
        "uncalibrated_reason": uncal_reason,
        "sensor_vendor": vendor or None,
        "sensor_model": model_s or None,
        "capture_timestamp": captured_at,
        "source_image": p.name,
        "source_archive_name": arch_meta.get("source_archive_name") or None,
        "source_archive_member": arch_meta.get("source_archive_member") or None,
        "source_member_crc32": arch_meta.get("source_member_crc32") or None,
    }


def measure_raw_frame_temperatures(
    image_path: str | Path,
    detections: list | tuple,
    *,
    dji_irp_path: str | Path | None = None,
    ring_px: int = 30,
    include_traceability: bool = False,
) -> list[dict[str, object]]:
    """Extract corner-free, ground-free, glare-filtered temperatures per issue.

    - Mechanical issues (`tracker_malfunction`, `table_disorientation`, etc.) -> 0.0 for max, min, delta.
    - Thermal issues -> `t_max_c` from the chamfered interior core of the issue (no corners/frames/glare),
      `t_min_c` from the chamfered interior core of the nearest non-issue module (no corners/ground),
      and `delta_t_c = max(0.0, t_max_c - t_min_c)`.
    """
    if not detections:
        return []

    det_meta: list[tuple[int | None, str | None, Any]] = []
    any_thermal = False
    for det in detections:
        if isinstance(det, dict):
            c_idx = det.get("class_index", det.get("model_index"))
            c_name = det.get("class_name")
            raw_poly = det.get("polygon_px") or det.get("polygon") or ()
        else:
            c_idx = getattr(det, "class_index", None)
            c_name = getattr(det, "class_name", None)
            raw_poly = getattr(det, "polygon", ())
        mech = is_mechanical_zero_class(c_idx, c_name)
        if not mech:
            any_thermal = True
        det_meta.append((c_idx, c_name, raw_poly))

    if not any_thermal:
        return [mechanical_zero_measurement() for _ in detections]

    extracted = extract_celsius_map(image_path, dji_irp_path=dji_irp_path)
    if extracted is None:
        uncal_prov = (
            inspect_radiometric_source_provenance(image_path, calibrated=False, dji_irp_path=dji_irp_path)
            if include_traceability else None
        )
        return [
            mechanical_zero_measurement()
            if is_mechanical_zero_class(c_idx, c_name)
            else (
                {
                    "measurement_state": "unavailable",
                    "measurement_quality": str((uncal_prov or {}).get("uncalibrated_reason") or "unavailable"),
                    "radiometric_traceability": dict(uncal_prov),
                }
                if uncal_prov is not None else {}
            )
            for c_idx, c_name, _ in det_meta
        ]
    celsius_map, state = extracted
    h, w = celsius_map.shape
    scale_x, scale_y = 1.0, 1.0
    img_w, img_h = 0, 0
    try:
        from PIL import Image

        with Image.open(image_path) as img:
            img_w, img_h = int(img.size[0]), int(img.size[1])
    except Exception:
        try:
            import rasterio

            with rasterio.open(image_path) as rds:
                img_w, img_h = int(rds.width), int(rds.height)
        except Exception:
            img_w, img_h = 0, 0
    if img_w > 0 and img_h > 0 and (img_w != w or img_h != h):
        scale_x = float(w) / float(img_w)
        scale_y = float(h) / float(img_h)

    scaled_polys: list[np.ndarray | None] = []
    core_slices: list[tuple[int, int, int, int, np.ndarray] | None] = []
    all_dets_mask = np.zeros((h, w), dtype=bool)

    for c_idx, c_name, raw_poly in det_meta:
        poly = np.asarray(raw_poly, dtype=float)
        if poly.ndim != 2 or poly.shape[1] != 2 or len(poly) < 3 or not np.isfinite(poly).all():
            scaled_polys.append(None)
            core_slices.append(None)
            continue
        spoly = poly.copy()
        spoly[:, 0] *= scale_x
        spoly[:, 1] *= scale_y
        fx0, fy0, fx1, fy1, floc = polygon_mask_local((h, w), spoly)
        core_poly = chamfered_core_polygon(spoly, edge_inset=0.14, corner_chamfer=0.28, min_half_span_px=1.5)
        cx0, cy0, cx1, cy1, cloc = polygon_mask_local((h, w), core_poly)
        if cloc.size == 0 or not np.any(cloc):
            cx0, cy0, cx1, cy1, cloc = fx0, fy0, fx1, fy1, floc
        scaled_polys.append(spoly)
        core_slices.append((cx0, cy0, cx1, cy1, cloc) if (cx1 > cx0 and cy1 > cy0 and np.any(cloc)) else None)
        if not is_mechanical_zero_class(c_idx, c_name) and fx1 > fx0 and fy1 > fy0:
            all_dets_mask[fy0:fy1, fx0:fx1] |= floc

    results: list[dict[str, object]] = []
    for (c_idx, c_name, _), spoly, cslice_info in zip(det_meta, scaled_polys, core_slices):
        if is_mechanical_zero_class(c_idx, c_name):
            results.append(mechanical_zero_measurement())
            continue
        if spoly is None or cslice_info is None:
            results.append({})
            continue
        cx0, cy0, cx1, cy1, cloc = cslice_info
        c_sub = celsius_map[cy0:cy1, cx0:cx1]
        hvals = c_sub[cloc & np.isfinite(c_sub)]
        if hvals.size < 1:
            results.append({})
            continue

        t_max_raw, t_hot_raw, glare_filtered = _glare_filtered_hot_max(cloc, c_sub)
        t_max = round(t_max_raw, 2)
        t_hot = round(t_hot_raw, 2)
        t_mean = round(float(np.mean(hvals)), 2)

        parsed_c_idx: int | None = None
        if c_idx is not None and not isinstance(c_idx, bool):
            try:
                parsed_c_idx = int(c_idx)
            except (TypeError, ValueError):
                parsed_c_idx = None
        is_str = (
            (c_name is not None and str(c_name).strip().casefold() in STRING_LEVEL_CLASS_NAMES)
            or (parsed_c_idx is not None and parsed_c_idx in STRING_LEVEL_CLASS_INDICES)
        )
        peer_min, peer_quality = _find_nearest_healthy_module_temp(
            spoly, celsius_map, all_dets_mask, is_string_issue=is_str, hot_ref_c=t_hot
        )
        if peer_min is None:
            peer_min = round(float(np.percentile(hvals, 15.0)), 2)
            peer_quality = "core_p15_fallback"

        final_max = max(t_max, peer_min) if not (parsed_c_idx == 27 or str(c_name or "").casefold() == "coldspot") else t_max
        final_min = peer_min
        delta_val = round(final_max - final_min, 2)
        qual = f"{peer_quality}_glare_filtered" if glare_filtered else peer_quality

        cal_prov = (
            inspect_radiometric_source_provenance(image_path, calibrated=True, dji_irp_path=dji_irp_path)
            if include_traceability else None
        )
        row_out: dict[str, object] = {
            "t_max_c": round(final_max, 2),
            "t_min_c": round(final_min, 2),
            "t_mean_c": t_mean,
            "t_hot_statistic_c": t_hot,
            "t_ref_c": round(peer_min, 2),
            "delta_t_c": delta_val,
            "measurement_state": state,
            "measurement_quality": qual,
        }
        if cal_prov is not None:
            px_cx = round(float(spoly[:, 0].mean()), 2)
            px_cy = round(float(spoly[:, 1].mean()), 2)
            row_out["radiometric_traceability"] = {
                **cal_prov,
                "thermal_pixel_xy": [px_cx, px_cy],
            }
        results.append(row_out)
    return results


def reconcile_multiframe_glare_temperatures(
    frame_measurements: list[dict[str, object]],
) -> dict[str, object]:
    """Cross-check temperatures of the same physical issue across 2+ overlapping raw images.

    Solar glare (sun glint) is view-angle dependent and spikes in one view while vanishing
    in neighboring views, whereas a true thermal PV fault remains hot across views.
    """
    valid = [
        m for m in frame_measurements
        if isinstance(m, dict) and m.get("t_max_c") is not None
    ]
    if not valid:
        return {}
    if valid[0].get("measurement_state") == "mechanical_zero":
        return dict(valid[0])
    if len(valid) == 1:
        return dict(valid[0])

    # Sort by t_max_c ascending: ordered[-1] is the hottest view and ordered[-2] is the second-hottest view!
    # Comparing ordered[-1] against ordered[-2] (rather than ordered[0]) prevents 1 oblique/edge cold view from
    # falsely rejecting 2+ consistent hot views on a genuine multi-angle defect (HR-67-RAD-01).
    ordered = sorted(valid, key=lambda m: float(m.get("t_max_c") or 0.0))
    second_m, high_m = ordered[-2], ordered[-1]
    t_high = float(high_m.get("t_max_c") or 0.0)
    t_second = float(second_m.get("t_max_c") or 0.0)
    dt_high = float(high_m.get("delta_t_c") or 0.0)
    dt_second = float(second_m.get("delta_t_c") or 0.0)

    # If the single hottest frame spikes > 6°C hotter AND > 1.6x delta above the second-hottest view,
    # discard that specular-glare outlier and reconcile across the remaining clean view(s).
    if (t_high - t_second) > 6.0 and dt_high > max(4.0, 1.6 * max(0.5, dt_second)):
        clean_views = ordered[:-1]
        if len(clean_views) == 1:
            chosen = dict(clean_views[0])
            chosen["measurement_quality"] = f"{clean_views[0].get('measurement_quality', 'valid')}_multiview_glare_rejected"
            return chosen
        avg_min_clean = round(sum(float(m.get("t_min_c") or 0.0) for m in clean_views) / len(clean_views), 2)
        med_max_clean = round(float(np.median([float(m.get("t_max_c") or 0.0) for m in clean_views])), 2)
        chosen = dict(clean_views[-1])
        chosen["t_max_c"] = med_max_clean
        chosen["t_min_c"] = avg_min_clean
        chosen["t_ref_c"] = avg_min_clean
        chosen["delta_t_c"] = round(med_max_clean - avg_min_clean, 2)
        chosen["measurement_quality"] = f"{clean_views[-1].get('measurement_quality', 'valid')}_multiview_glare_rejected"
        return chosen

    # Otherwise views agree on a genuine thermal anomaly: stabilize healthy peer min & take median peak
    avg_min = round(sum(float(m.get("t_min_c") or 0.0) for m in ordered) / len(ordered), 2)
    med_max = round(float(np.median([float(m.get("t_max_c") or 0.0) for m in ordered])), 2)
    chosen = dict(high_m)
    chosen["t_max_c"] = med_max
    chosen["t_min_c"] = avg_min
    chosen["t_ref_c"] = avg_min
    chosen["delta_t_c"] = round(med_max - avg_min, 2)
    chosen["measurement_quality"] = f"{high_m.get('measurement_quality', 'valid')}_multiview_verified"
    if isinstance(chosen.get("radiometric_traceability"), dict):
        sampled_frames = []
        for vm in ordered:
            rt = vm.get("radiometric_traceability")
            if isinstance(rt, dict) and rt.get("source_image"):
                sampled_frames.append({
                    "source_image": rt.get("source_image"),
                    "source_archive_member": rt.get("source_archive_member"),
                    "t_max_c": vm.get("t_max_c"),
                    "delta_t_c": vm.get("delta_t_c"),
                })
        chosen["radiometric_traceability"] = {
            **dict(chosen["radiometric_traceability"]),
            "reconciled_view_count": len(ordered),
            "sampled_raw_frames": sampled_frames,
        }
    return chosen



def _convert_raster_window_to_celsius(
    raw_band: np.ndarray,
    *,
    nodata_val: float | None = None,
    scale: float = 1.0,
    offset: float = 0.0,
    unit: str = "",
    tags_low: str = "",
) -> np.ndarray | None:
    """Convert a 2D Thermal Reflectance Map window (float32 °C/K, Sentera/Altum centi-Kelvin, FLIR/Wiris 0.04K, SenseFly ThermoMAP, or GDAL scale/offset) to °C."""
    if raw_band.ndim != 2 or raw_band.size < 16:
        return None
    nodata_mask = ~np.isfinite(raw_band)
    if nodata_val is not None and math.isfinite(nodata_val):
        nodata_mask |= np.isclose(raw_band, nodata_val, rtol=0.0, atol=1e-4)
    if np.issubdtype(raw_band.dtype, np.floating):
        nodata_mask |= (raw_band <= -999.0) | (raw_band >= 9999.0)

    u_low = str(unit or "").strip().casefold()
    if (abs(scale - 1.0) > 1e-7 or abs(offset) > 1e-7) and math.isfinite(scale) and math.isfinite(offset):
        arr = raw_band.astype(np.float32) * float(scale) + float(offset)
        if u_low in {"k", "kelvin"}:
            arr = arr - 273.15
        arr[nodata_mask | (arr <= -95.0) | (arr >= 650.0)] = np.nan
        return arr if int(np.count_nonzero(np.isfinite(arr))) >= 16 else None

    if raw_band.dtype in (np.float32, np.float64):
        arr = raw_band.astype(np.float32, copy=True)
        arr[nodata_mask] = np.nan
        fin = arr[np.isfinite(arr)]
        if fin.size < 16:
            return None
        med = float(np.median(fin))
        p01 = float(np.percentile(fin, 1.0))
        if "thermomap" in tags_low and 7000.0 <= med <= 22000.0:
            arr = arr * 0.01 - 100.0
        elif u_low in {"centikelvin", "ck", "0.01k"} or ("sentera" in tags_low or "altum" in tags_low) and 17000.0 <= med <= 60000.0:
            arr = (arr / 100.0) - 273.15
        elif u_low in {"k", "kelvin"} or (
            u_low not in {"c", "celsius", "degc", "°c"}
            and p01 >= 255.0
            and 273.15 <= med <= 395.0
            and float(np.max(fin)) > 255.5
        ):
            arr = arr - 273.15
        arr[~np.isfinite(arr) | (arr <= -95.0) | (arr >= 650.0)] = np.nan
        return arr if int(np.count_nonzero(np.isfinite(arr))) >= 16 else None

    if raw_band.dtype in (np.uint16, np.int16):
        valid_mask = (~nodata_mask) & (raw_band > 0) & (raw_band < 65535)
        fin_u = raw_band[valid_mask]
        if fin_u.size < 16:
            return None
        med_u = float(np.median(fin_u))
        is_thermomap = "thermomap" in tags_low
        is_sentera = any(t in tags_low for t in ("sentera", "altum", "centikelvin")) or u_low in {"centikelvin", "ck", "0.01k"}
        is_flir = any(t in tags_low for t in ("flir", "wiris", "tlinear")) or u_low == "0.04k"
        if is_thermomap and 7000.0 <= med_u <= 22000.0:
            arr = raw_band.astype(np.float32) * 0.01 - 100.0
            arr[~valid_mask | (arr <= -95.0) | (arr >= 650.0)] = np.nan
            return arr if int(np.count_nonzero(np.isfinite(arr))) >= 16 else None
        if is_sentera or (27615.0 <= med_u <= 46500.0):
            arr = (raw_band.astype(np.float32) / 100.0) - 273.15
            arr[~valid_mask | (arr <= -95.0) | (arr >= 650.0)] = np.nan
            fin_a = arr[np.isfinite(arr)]
            if fin_a.size >= 16 and (is_sentera or float(np.median(fin_a)) >= 3.0):
                return arr
        if is_flir or (6900.0 <= med_u <= 11200.0):
            arr = (raw_band.astype(np.float32) * 0.04) - 273.15
            arr[~valid_mask | (arr <= -95.0) | (arr >= 650.0)] = np.nan
            fin_a = arr[np.isfinite(arr)]
            if fin_a.size >= 16 and (is_flir or float(np.median(fin_a)) >= 3.0):
                return arr
    return None


def _map_polygon_to_reflectance_px_stage(
    arr_px: np.ndarray,
    *,
    can_geoproject: bool,
    src_aff: Any,
    inv_refl_aff: Any,
    crs_transformer: Any,
    prop_sx: float,
    prop_sy: float,
) -> np.ndarray | None:
    """Project an orthomosaic pixel polygon into thermal reflectance map pixel coordinates."""
    if can_geoproject and src_aff is not None and inv_refl_aff is not None:
        mx = src_aff.a * arr_px[:, 0] + src_aff.b * arr_px[:, 1] + src_aff.c
        my = src_aff.d * arr_px[:, 0] + src_aff.e * arr_px[:, 1] + src_aff.f
        if crs_transformer is not None:
            tx, ty = crs_transformer.transform(mx.tolist(), my.tolist())
            mx = np.asarray(tx, dtype=float)
            my = np.asarray(ty, dtype=float)
        rx = inv_refl_aff.a * mx + inv_refl_aff.b * my + inv_refl_aff.c
        ry = inv_refl_aff.d * mx + inv_refl_aff.e * my + inv_refl_aff.f
        out_p = np.column_stack([rx, ry])
        return out_p if np.isfinite(out_p).all() else None
    return np.column_stack([arr_px[:, 0] * prop_sx, arr_px[:, 1] * prop_sy])


def _measure_single_reflectance_detection_stage(
    idx_d: int,
    *,
    use_ds: bool,
    parsed_items: list[tuple[Any, Any, np.ndarray | None]],
    W: int,
    H: int,
    context_radius_px: int,
    full_celsius_cache: np.ndarray | None,
    ds: Any,
    chosen_bidx: int,
    alpha_bidx: int | None,
    b_nodata: float | None,
    b_scale: float,
    b_offset: float,
    b_unit: str,
    tags_low: str,
    Window: Any,
    Resampling: Any,
    _PilImg: Any,
    _PilDraw: Any,
    rad_tree: Any,
    rad_id_map: Any,
    rad_wkb_map: Any,
    rad_tree_idx: Any,
    _rad_box: Any,
    _rad_cands: Any,
    non_mech_polys: list[np.ndarray],
    non_mech_bounds: list[tuple[float, float, float, float]],
) -> dict[str, object]:
    """Measure calibrated °C temperatures and nearest-peer delta-T for one reflectance-map detection."""
    ci, cn, poly = parsed_items[idx_d]
    if is_mechanical_zero_class(ci, cn):
        return mechanical_zero_measurement()
    if poly is None:
        return {}
    bx0, by0 = float(np.min(poly[:, 0])), float(np.min(poly[:, 1]))
    bx1, by1 = float(np.max(poly[:, 0])), float(np.max(poly[:, 1]))
    if bx1 <= 0.0 or by1 <= 0.0 or bx0 >= float(W) or by0 >= float(H):
        return {}
    rad = max(int(context_radius_px), int(max(bx1 - bx0, by1 - by0) * 3.5))
    wx0 = max(0, int(math.floor(bx0 - rad)))
    wy0 = max(0, int(math.floor(by0 - rad)))
    wx1 = min(W, int(math.ceil(bx1 + rad)))
    wy1 = min(H, int(math.ceil(by1 + rad)))
    ww, wh = wx1 - wx0, wy1 - wy0
    if ww < 8 or wh < 8:
        return {}
    max_win_dim = 1600
    ds_scale = min(1.0, float(max_win_dim) / float(max(ww, wh)))
    min_det_span = max(1.0, min(bx1 - bx0, by1 - by0))
    if min_det_span * ds_scale < 10.0:
        ds_scale = min(1.0, 10.0 / min_det_span)
    ow = max(8, int(round(ww * ds_scale)))
    oh = max(8, int(round(wh * ds_scale)))
    sx = float(ow) / float(ww)
    sy = float(oh) / float(wh)

    if full_celsius_cache is not None and not use_ds:
        sub_c = full_celsius_cache[wy0:wy1, wx0:wx1]
        if ow == ww and oh == wh:
            c_win = sub_c
        else:
            fin_sub = np.isfinite(sub_c)
            val_zero = np.where(fin_sub, sub_c, 0.0).astype(np.float32)
            w_sub = fin_sub.astype(np.float32)
            try:
                import cv2 as _rad_cv2
                num_r = _rad_cv2.resize(val_zero, (ow, oh), interpolation=_rad_cv2.INTER_LINEAR)
                den_r = _rad_cv2.resize(w_sub, (ow, oh), interpolation=_rad_cv2.INTER_LINEAR)
            except Exception:
                num_r = np.asarray(_PilImg.fromarray(val_zero, mode="F").resize((ow, oh), _PilImg.Resampling.BILINEAR), dtype=np.float32)
                den_r = np.asarray(_PilImg.fromarray(w_sub, mode="F").resize((ow, oh), _PilImg.Resampling.BILINEAR), dtype=np.float32)
            c_win = np.where(den_r > 0.25, num_r / np.maximum(den_r, 1e-6), np.nan).astype(np.float32)
    else:
        raw_win = ds.read(
            chosen_bidx,
            window=Window(wx0, wy0, ww, wh),
            out_shape=(oh, ow),
            resampling=Resampling.bilinear,
        )
        c_win = _convert_raster_window_to_celsius(
            np.asarray(raw_win),
            nodata_val=b_nodata,
            scale=b_scale,
            offset=b_offset,
            unit=b_unit,
            tags_low=tags_low,
        )
        if c_win is None:
            return {}
        if alpha_bidx is not None:
            alpha_win = ds.read(
                alpha_bidx,
                window=Window(wx0, wy0, ww, wh),
                out_shape=(oh, ow),
                resampling=Resampling.nearest,
            )
            c_win[np.asarray(alpha_win) <= 0] = np.nan

    if rad_tree is not None and _rad_box is not None and _rad_cands is not None:
        cand_nbrs = _rad_cands(rad_tree, rad_id_map, rad_wkb_map, rad_tree_idx, _rad_box(wx0, wy0, wx1, wy1), len(non_mech_polys))
    else:
        cand_nbrs = range(len(non_mech_polys))
    mask_canvas = _PilImg.new("L", (ow, oh), 0)
    draw_canvas = _PilDraw.Draw(mask_canvas)
    for n_idx in cand_nbrs:
        ox0, oy0, ox1, oy1 = non_mech_bounds[n_idx]
        if ox1 < wx0 or ox0 > wx1 or oy1 < wy0 or oy0 > wy1:
            continue
        opoly = non_mech_polys[n_idx]
        pts_loc = [(float((pt[0] - wx0) * sx), float((pt[1] - wy0) * sy)) for pt in opoly]
        if len(pts_loc) >= 3:
            draw_canvas.polygon(pts_loc, outline=1, fill=1)
    win_dets_mask = np.asarray(mask_canvas, dtype=bool)

    loc_p = np.column_stack([(poly[:, 0] - wx0) * sx, (poly[:, 1] - wy0) * sy])
    core_p = chamfered_core_polygon(loc_p, edge_inset=0.14, corner_chamfer=0.28, min_half_span_px=1.5)
    cx0, cy0, cx1, cy1, cloc = polygon_mask_local((oh, ow), core_p)
    if cloc.size == 0 or not np.any(cloc):
        cx0, cy0, cx1, cy1, cloc = polygon_mask_local((oh, ow), loc_p)
    if cx1 <= cx0 or cy1 <= cy0 or not np.any(cloc):
        return {}
    c_sub = c_win[cy0:cy1, cx0:cx1]
    hvals = c_sub[cloc & np.isfinite(c_sub)]
    if hvals.size < 1:
        return {}

    t_max_raw, t_hot_raw, glare_flt = _glare_filtered_hot_max(cloc, c_sub)
    t_max = round(t_max_raw, 2)
    t_hot = round(t_hot_raw, 2)
    t_mean = round(float(np.mean(hvals)), 2)

    p_cidx: int | None = None
    if ci is not None and not isinstance(ci, bool):
        try:
            p_cidx = int(ci)
        except (TypeError, ValueError):
            p_cidx = None
    is_str = (
        (cn is not None and str(cn).strip().casefold() in STRING_LEVEL_CLASS_NAMES)
        or (p_cidx is not None and p_cidx in STRING_LEVEL_CLASS_INDICES)
    )
    peer_min, peer_qual = _find_nearest_healthy_module_temp(
        loc_p, c_win, win_dets_mask, is_string_issue=is_str, hot_ref_c=t_hot
    )
    if peer_min is None:
        peer_min = round(float(np.percentile(hvals, 15.0)), 2)
        peer_qual = "core_p15_fallback"
    final_max = max(t_max, peer_min) if not (p_cidx == 27 or str(cn or "").casefold() == "coldspot") else t_max
    delta_v = round(final_max - peer_min, 2)
    qual_tag = f"reflectance_map_{peer_qual}" + ("_glare_filtered" if glare_flt else "")
    return {
        "t_max_c": final_max,
        "t_min_c": peer_min,
        "t_mean_c": t_mean,
        "t_hot_statistic_c": t_hot,
        "t_ref_c": peer_min,
        "delta_t_c": delta_v,
        "measurement_state": "radiometric_calibrated",
        "measurement_quality": qual_tag,
    }


def measure_reflectance_map_temperatures(
    reflectance_map_path: str | Path,
    detections: list | tuple,
    *,
    ortho_transform: tuple[float, ...] | list[float] | None = None,
    ortho_crs: str | None = None,
    ortho_width: int | None = None,
    ortho_height: int | None = None,
    context_radius_px: int = 1800,
    progress_callback: Any | None = None,
    cancel_check: Any | None = None,
) -> list[dict[str, object]]:
    """Measure calibrated °C temperatures strictly from an explicitly provided Thermal Reflectance Map GeoTIFF.

    Supports cross-GSD and cross-CRS geotransform projection between a visual detection orthomosaic and a
    Thermal Reflectance Map (e.g. Pix4D `*_index_thermal.tif` or `*_transparent_reflectance_thermal.tif`).
    Never extracts or fabricates temperatures from 8-bit visual colour-mapped orthomosaics.
    """
    if not detections:
        return []
    path = Path(reflectance_map_path)
    if not path.is_file():
        return [{} for _ in detections]

    try:
        import rasterio
        from affine import Affine
        from rasterio.enums import Resampling
        from rasterio.windows import Window
        from .flir_radiometry import _NON_THERMAL_BAND_TOKENS, _THERMAL_BAND_TOKENS
    except Exception:
        if callable(cancel_check):
            cancel_check()
        scaled_dets = list(detections)
        if ortho_width and ortho_height and ortho_width > 0 and ortho_height > 0:
            ext_c = extract_celsius_map(path)
            if ext_c is not None:
                rh, rw = ext_c[0].shape
                sx_f, sy_f = float(rw) / float(ortho_width), float(rh) / float(ortho_height)
                if abs(sx_f - 1.0) > 1e-4 or abs(sy_f - 1.0) > 1e-4:
                    scaled_dets = []
                    for d in detections:
                        if isinstance(d, dict):
                            pts = d.get("polygon_px") or d.get("polygon") or ()
                            scaled_dets.append({**d, "polygon": [[float(p[0]) * sx_f, float(p[1]) * sy_f] for p in pts], "polygon_px": None})
                        else:
                            pts = getattr(d, "polygon", ())
                            scaled_dets.append({"class_index": getattr(d, "class_index", None), "class_name": getattr(d, "class_name", None), "polygon": [[float(p[0]) * sx_f, float(p[1]) * sy_f] for p in pts]})
        raw_res = measure_raw_frame_temperatures(path, scaled_dets)
        for item in raw_res:
            if isinstance(item, dict) and item.get("measurement_quality") and not str(item["measurement_quality"]).startswith("reflectance_map_"):
                item["measurement_quality"] = f"reflectance_map_{item['measurement_quality']}"
        return raw_res

    out: list[dict[str, object]] = [{} for _ in detections]
    try:
        with rasterio.open(path) as ds:
            W, H = int(ds.width), int(ds.height)
            count = int(ds.count)
            descs = [str(d or "").strip().casefold() for d in ds.descriptions]
            units = [str(u or "").strip().casefold() for u in ds.units]
            chosen_bidx: int | None = None
            alpha_bidx: int | None = None
            if count == 1:
                if descs[0] not in _NON_THERMAL_BAND_TOKENS and str(ds.dtypes[0]).lower() in {"float32", "float64", "uint16", "int16"}:
                    chosen_bidx = 1
            else:
                for idx_1 in range(1, count + 1):
                    d_s = descs[idx_1 - 1]
                    u_s = units[idx_1 - 1]
                    b_t = " ".join(f"{k}={v}" for k, v in ds.tags(idx_1).items()).casefold()
                    if any(tok in f"{d_s} {u_s} {b_t}".split() or tok in d_s or tok in u_s for tok in _THERMAL_BAND_TOKENS):
                        chosen_bidx = idx_1
                        break
                if chosen_bidx is None and count == 2 and str(ds.dtypes[0]).lower() in {"float32", "float64", "uint16", "int16"}:
                    # Pix4D transparent reflectance thermal map: Band 1 = float32 Celsius, Band 2 = Alpha/validity mask
                    chosen_bidx = 1
                    alpha_bidx = 2
            if chosen_bidx is None:
                return [
                    mechanical_zero_measurement()
                    if is_mechanical_zero_class(
                        (d.get("class_index", d.get("model_index")) if isinstance(d, dict) else getattr(d, "class_index", None)),
                        (d.get("class_name") if isinstance(d, dict) else getattr(d, "class_name", None)),
                    )
                    else {}
                    for d in detections
                ]

            b_unit = units[chosen_bidx - 1] if (chosen_bidx - 1) < len(units) else ""
            b_scale = float(ds.scales[chosen_bidx - 1]) if ds.scales and len(ds.scales) >= chosen_bidx else 1.0
            b_offset = float(ds.offsets[chosen_bidx - 1]) if ds.offsets and len(ds.offsets) >= chosen_bidx else 0.0
            b_nodata = float(ds.nodatavals[chosen_bidx - 1]) if ds.nodatavals and ds.nodatavals[chosen_bidx - 1] is not None else None
            tags_low = " ".join(f"{k}={v}" for k, v in {**ds.tags(), **ds.tags(chosen_bidx)}.items()).casefold()

            refl_crs = ds.crs
            refl_transform = ds.transform
            can_geoproject = (
                ortho_transform is not None
                and len(ortho_transform) >= 6
                and refl_transform is not None
                and not refl_transform.is_degenerate
                # Rasterio uses the identity matrix for an ungeoreferenced TIFF.
                # The visual map's CRS alone does not place the thermal pixels in world space.
                and not (refl_crs is None and refl_transform.is_identity)
                and (bool(refl_crs) or bool(ortho_crs))
            )
            crs_transformer = None
            src_aff = None
            inv_refl_aff = None
            if can_geoproject:
                try:
                    src_aff = Affine(*[float(v) for v in ortho_transform[:6]])
                    inv_refl_aff = ~refl_transform
                    if ortho_crs and refl_crs:
                        from pyproj import CRS, Transformer
                        c_src = CRS.from_user_input(ortho_crs)
                        c_dst = CRS.from_user_input(refl_crs)
                        if c_src != c_dst:
                            crs_transformer = Transformer.from_crs(c_src, c_dst, always_xy=True)
                except Exception:
                    can_geoproject = False

            prop_sx = (float(W) / float(ortho_width)) if (ortho_width and ortho_width > 0) else 1.0
            prop_sy = (float(H) / float(ortho_height)) if (ortho_height and ortho_height > 0) else 1.0

            def _map_poly_to_refl(arr_px: np.ndarray) -> np.ndarray | None:
                return _map_polygon_to_reflectance_px_stage(
                    arr_px,
                    can_geoproject=can_geoproject,
                    src_aff=src_aff,
                    inv_refl_aff=inv_refl_aff,
                    crs_transformer=crs_transformer,
                    prop_sx=prop_sx,
                    prop_sy=prop_sy,
                )

            parsed_items: list[tuple[int | None, str | None, np.ndarray | None]] = []
            for det in detections:
                if isinstance(det, dict):
                    ci = det.get("class_index", det.get("model_index"))
                    cn = det.get("class_name")
                    rp = det.get("polygon_px") or det.get("polygon") or ()
                else:
                    ci = getattr(det, "class_index", None)
                    cn = getattr(det, "class_name", None)
                    rp = getattr(det, "polygon", ())
                arr_p = np.asarray(rp, dtype=float)
                if arr_p.ndim != 2 or arr_p.shape[1] != 2 or len(arr_p) < 3 or not np.isfinite(arr_p).all():
                    parsed_items.append((ci, cn, None))
                else:
                    parsed_items.append((ci, cn, _map_poly_to_refl(arr_p)))

            # HR-66-RADIOMETRY-STRTREE: Build spatial index over non-mechanical detections ONCE (O(N log N) vs O(N^2))
            # and optionally preload compact reflectance rasters (<=256 MB as float32) to avoid N repeated ds.read() calls.
            from PIL import Image as _PilImg, ImageDraw as _PilDraw
            non_mech_polys: list[np.ndarray] = []
            non_mech_bounds: list[tuple[float, float, float, float]] = []
            shp_neighbor_boxes: list[Any] = []
            try:
                from shapely.geometry import box as _rad_box
                from .obb import _spatial_candidates as _rad_cands, _spatial_index as _rad_idx
                _has_rad_spatial = True
            except Exception:
                _rad_box = None  # type: ignore[assignment]
                _rad_cands = None  # type: ignore[assignment]
                _rad_idx = None  # type: ignore[assignment]
                _has_rad_spatial = False

            for oci, ocn, opoly in parsed_items:
                if opoly is None or is_mechanical_zero_class(oci, ocn):
                    continue
                ox0, oy0 = float(np.min(opoly[:, 0])), float(np.min(opoly[:, 1]))
                ox1, oy1 = float(np.max(opoly[:, 0])), float(np.max(opoly[:, 1]))
                non_mech_polys.append(opoly)
                non_mech_bounds.append((ox0, oy0, ox1, oy1))
                if _has_rad_spatial and _rad_box is not None:
                    shp_neighbor_boxes.append(_rad_box(ox0, oy0, max(ox0 + 1e-6, ox1), max(oy0 + 1e-6, oy1)))

            rad_tree, rad_id_map, rad_wkb_map, rad_tree_idx = (
                _rad_idx(shp_neighbor_boxes)
                if (_has_rad_spatial and _rad_idx is not None and len(shp_neighbor_boxes) >= 8)
                else (None, {}, {}, None)
            )

            full_celsius_cache: np.ndarray | None = None
            if len(parsed_items) >= 4 and (W * H * 4) <= (256 * 1024 * 1024):
                try:
                    raw_full = ds.read(chosen_bidx)
                    c_full = _convert_raster_window_to_celsius(
                        np.asarray(raw_full),
                        nodata_val=b_nodata,
                        scale=b_scale,
                        offset=b_offset,
                        unit=b_unit,
                        tags_low=tags_low,
                    )
                    del raw_full
                    if c_full is not None and alpha_bidx is not None:
                        a_full = ds.read(alpha_bidx)
                        c_full[np.asarray(a_full) <= 0] = np.nan
                        del a_full
                    full_celsius_cache = c_full
                except MemoryError:
                    full_celsius_cache = None

            total_items = len(parsed_items)
            ordered_indices = _group_indices_by_spatial_block(parsed_items, block_size=2048)

            def _measure_one_reflectance(idx_d: int, *, use_ds: bool) -> dict[str, object]:
                return _measure_single_reflectance_detection_stage(
                    idx_d,
                    use_ds=use_ds,
                    parsed_items=parsed_items,
                    W=W,
                    H=H,
                    context_radius_px=context_radius_px,
                    full_celsius_cache=full_celsius_cache,
                    ds=ds,
                    chosen_bidx=chosen_bidx,
                    alpha_bidx=alpha_bidx,
                    b_nodata=b_nodata,
                    b_scale=b_scale,
                    b_offset=b_offset,
                    b_unit=b_unit,
                    tags_low=tags_low,
                    Window=Window,
                    Resampling=Resampling,
                    _PilImg=_PilImg,
                    _PilDraw=_PilDraw,
                    rad_tree=rad_tree,
                    rad_id_map=rad_id_map,
                    rad_wkb_map=rad_wkb_map,
                    rad_tree_idx=rad_tree_idx,
                    _rad_box=_rad_box,
                    _rad_cands=_rad_cands,
                    non_mech_polys=non_mech_polys,
                    non_mech_bounds=non_mech_bounds,
                )

            if full_celsius_cache is not None and total_items >= 8:
                import os as _os_rad
                from concurrent.futures import ThreadPoolExecutor
                rad_workers = max(1, min(4, (_os_rad.cpu_count() or 2), total_items))
                done_n = 0
                with ThreadPoolExecutor(max_workers=rad_workers, thread_name_prefix="heliorise-rad") as rad_pool:
                    for idx_d, res_d in zip(ordered_indices, rad_pool.map(lambda i_d: _measure_one_reflectance(i_d, use_ds=False), ordered_indices)):
                        if callable(cancel_check) and (done_n & 15) == 0:
                            cancel_check()
                        out[idx_d] = res_d
                        done_n += 1
                        if callable(progress_callback) and (done_n == 1 or done_n == total_items or (done_n % 25) == 0):
                            try:
                                progress_callback(done_n, total_items)
                            except Exception:
                                logging.getLogger(__name__).debug("Radiometry progress callback error ignored", exc_info=True)
            else:
                for step_i, idx_d in enumerate(ordered_indices):
                    if callable(cancel_check) and (step_i & 15) == 0:
                        cancel_check()
                    if callable(progress_callback) and (step_i == 0 or (step_i + 1) == total_items or ((step_i + 1) % 25) == 0):
                        try:
                            progress_callback(step_i + 1, total_items)
                        except Exception:
                            logging.getLogger(__name__).debug("Radiometry progress callback error ignored", exc_info=True)
                    out[idx_d] = _measure_one_reflectance(idx_d, use_ds=(full_celsius_cache is None))
    except Exception as exc:
        if type(exc).__name__ in {"InferenceCancelled", "TrainingCancelled", "DatasetBuildCancelled", "CancelledError"}:
            raise
        logging.getLogger(__name__).debug("Reflectance temperature sweep aborted non-fatally", exc_info=True)
        return out
    return out
