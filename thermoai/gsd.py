"""Ground-sampling-distance measurement and comparison helpers.

GSD metadata is advisory only: this module never resamples imagery or changes
pixel/coordinate measurements.
"""
from __future__ import annotations
import logging

import math
from pathlib import Path
from typing import Any


def estimate_gsd_from_transform(transform: Any, crs_value: Any, width: int, height: int) -> dict[str, Any]:
    """Measure horizontal/vertical pixel size in metres for a raster affine transform."""
    result: dict[str, Any] = {
        "x_m_per_px": None, "y_m_per_px": None, "mean_m_per_px": None, "method": None,
    }
    try:
        from pyproj import CRS, Geod

        crs = CRS.from_user_input(crs_value)
        if hasattr(transform, "a") and hasattr(transform, "e"):
            ta, tb, tc = float(transform.a), float(transform.b), float(transform.c)
            td, te, tf = float(transform.d), float(transform.e), float(transform.f)
        else:
            seq = tuple(transform)
            if len(seq) < 6:
                raise ValueError("Transform must provide 6 affine coefficients")
            ta, tb, tc, td, te, tf = (float(v) for v in seq[:6])
        col_vector = (ta, td)
        row_vector = (tb, te)
        if crs.is_projected:
            x_factor = float(crs.axis_info[0].unit_conversion_factor or 1.0)
            y_factor = float(crs.axis_info[1].unit_conversion_factor or x_factor)
            gsd_x = math.hypot(col_vector[0] * x_factor, col_vector[1] * y_factor)
            gsd_y = math.hypot(row_vector[0] * x_factor, row_vector[1] * y_factor)
            method = "projected_affine_vectors_converted_to_metres"
        elif crs.is_geographic:
            geod = crs.get_geod() or Geod(ellps="WGS84")
            # Inspect crs.axis_info so geographic rasters with (lat, lon) axis order are mapped to (lon, lat) for geod.inv.
            axis_info = list(getattr(crs, "axis_info", None) or [])
            lat_first = False
            if len(axis_info) >= 2:
                a0_name = str(getattr(axis_info[0], "name", "") or "").casefold()
                a0_abbr = str(getattr(axis_info[0], "abbrev", "") or "").casefold()
                a0_dir = str(getattr(axis_info[0], "direction", "") or "").casefold()
                lat_first = ("lat" in a0_name) or (a0_abbr in {"lat", "phi"}) or (a0_dir in {"north", "south"})
            cx_px, cy_px = float(width) / 2.0, float(height) / 2.0
            c0 = (ta * cx_px + tb * cy_px + tc, td * cx_px + te * cy_px + tf)
            nc0 = (c0[0] + col_vector[0], c0[1] + col_vector[1])
            nr0 = (c0[0] + row_vector[0], c0[1] + row_vector[1])
            # NEW-09: Detect genuinely (lat, lon) affine transforms across all longitudes (including |lon| <= 90 such as
            # India, Europe, Africa, and eastern South America) via crs.axis_info + affine matrix orientation:
            # - Standard Rasterio (lon, lat) north-up has ta > 0, te < 0, tb == 0, td == 0 (never swapped).
            # - Lat-first (lat, lon) north-up has ta == 0, te == 0, tb < 0, td > 0 (or north-decreasing first axis ta < 0, te > 0),
            #   or unambiguous |c0[1]| > 90.0 with valid latitude in c0[0].
            valid_lat_lon_bounds = (-90.0 <= c0[0] <= 90.0) and (-180.0 <= c0[1] <= 180.0)
            affine_lat_first_orient = (
                (abs(ta) < 1e-12 and abs(te) < 1e-12 and tb != 0.0 and td != 0.0)
                or (ta < 0.0 and te > 0.0)
            )
            use_swap = lat_first and valid_lat_lon_bounds and ((abs(c0[1]) > 90.0) or affine_lat_first_orient)
            def _to_lonlat(pt: tuple[float, float]) -> tuple[float, float]:
                return (pt[1], pt[0]) if use_swap else (pt[0], pt[1])
            c_ll, nc_ll, nr_ll = _to_lonlat(c0), _to_lonlat(nc0), _to_lonlat(nr0)
            gsd_x = abs(geod.inv(c_ll[0], c_ll[1], nc_ll[0], nc_ll[1])[2])
            gsd_y = abs(geod.inv(c_ll[0], c_ll[1], nr_ll[0], nr_ll[1])[2])
            method = "geodesic_affine_vectors_at_raster_centre"
        else:
            result["method"] = "unsupported_crs_units"
            return result
        if not all(math.isfinite(value) and value > 0 for value in (gsd_x, gsd_y)):
            result["method"] = "invalid_or_non_positive_pixel_size"
            return result
        return {
            "x_m_per_px": float(gsd_x), "y_m_per_px": float(gsd_y),
            "mean_m_per_px": float((gsd_x + gsd_y) / 2.0), "method": method,
        }
    except Exception as exc:
        result["method"] = f"unavailable: {type(exc).__name__}: {exc}"
        return result


def estimate_raster_gsd(path: str | Path) -> dict[str, Any]:
    """Read raster metadata and calculate native GSD without touching pixel values."""
    try:
        import rasterio

        from .inference import _fast_gdal_env, _safe_rasterio_open
        with _fast_gdal_env(rasterio), _safe_rasterio_open(rasterio, Path(path).expanduser().resolve(strict=True)) as source:
            if source.crs is None:
                return {"x_m_per_px": None, "y_m_per_px": None,
                        "mean_m_per_px": None, "method": "raster_has_no_crs"}
            return estimate_gsd_from_transform(source.transform, source.crs, source.width, source.height)
    except Exception as exc:
        try:
            from .xml_metadata import parse_metadata_xml
            from PIL import Image as _Image
            target_p = Path(path).expanduser().resolve(strict=True)
            with _Image.open(target_p) as _im:
                w_px, h_px = _im.size
            crs_txt = None
            aff_6 = None
            aux_p = target_p.with_name(target_p.name + ".aux.xml")
            if not aux_p.is_symlink() and aux_p.is_file():
                root_el = parse_metadata_xml(aux_p.read_text(encoding="utf-8", errors="ignore"))
                crs_txt = (root_el.findtext("SRS") or "").strip() or None
                gt_txt = (root_el.findtext("GeoTransform") or "").strip()
                if gt_txt:
                    gt_vals = [float(x.strip()) for x in gt_txt.split(",") if x.strip()]
                    if len(gt_vals) >= 6:
                        c_v, a_v, b_v, f_v, d_v, e_v = gt_vals[:6]
                        aff_6 = (a_v, b_v, c_v, d_v, e_v, f_v)
            if crs_txt is None:
                prj_p = target_p.with_suffix(".prj")
                if not prj_p.is_symlink() and prj_p.is_file():
                    crs_txt = prj_p.read_text(encoding="utf-8", errors="ignore").strip() or None
            if aff_6 is None:
                for w_ext in (".pgw", ".tfw", ".jgw", ".wld"):
                    wf_p = target_p.with_suffix(w_ext)
                    if not wf_p.is_symlink() and wf_p.is_file():
                        w_vals = [float(x.strip()) for x in wf_p.read_text(encoding="ascii").splitlines() if x.strip()]
                        if len(w_vals) >= 6:
                            a_v, d_v, b_v, e_v, c_ctr, f_ctr = w_vals[:6]
                            aff_6 = (a_v, b_v, c_ctr - 0.5 * a_v - 0.5 * b_v, d_v, e_v, f_ctr - 0.5 * d_v - 0.5 * e_v)
                            break
            if crs_txt and aff_6:
                return estimate_gsd_from_transform(aff_6, crs_txt, w_px, h_px)
            if not crs_txt:
                return {"x_m_per_px": None, "y_m_per_px": None,
                        "mean_m_per_px": None, "method": "raster_has_no_crs"}
        except Exception:
            logging.getLogger(__name__).debug("Non-fatal fallback at line 110", exc_info=True)
        return {"x_m_per_px": None, "y_m_per_px": None,
                "mean_m_per_px": None, "method": f"unavailable: {type(exc).__name__}: {exc}"}


def normalize_gsd_metadata(value: Any) -> dict[str, Any] | None:
    """Accept only finite, positive GSD values from trusted local dataset metadata."""
    if not isinstance(value, dict):
        return None
    try:
        mean = float(value.get("mean_m_per_px"))
        x_value = float(value.get("x_m_per_px", mean))
        y_value = float(value.get("y_m_per_px", mean))
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(math.isfinite(item) and item > 0 for item in (mean, x_value, y_value)):
        return None
    return {
        "x_m_per_px": x_value, "y_m_per_px": y_value,
        "mean_m_per_px": mean, "method": str(value.get("method") or "dataset_metadata"),
    }


def load_dataset_gsd(yaml_path: str | Path, config: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Read GSD from generated YAML or its sibling export manifest, never following a manifest link."""
    yaml_file = Path(yaml_path).expanduser().resolve()
    yaml_config = config if isinstance(config, dict) else {}
    gsd = normalize_gsd_metadata(yaml_config.get("solar_pv_gsd"))
    if gsd is not None:
        return gsd
    manifest_path = yaml_file.parent / "export_manifest.json"
    try:
        if manifest_path.is_symlink() or not manifest_path.is_file():
            return None
        import json
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        return normalize_gsd_metadata(manifest.get("orthomosaic_gsd") if isinstance(manifest, dict) else None)
    except (OSError, ValueError, TypeError):
        return None


def summarize_training_gsd(sources: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Summarize per-source native GSD with a median; unknown sources are not guessed."""
    measurements = []
    for source in sources:
        gsd = normalize_gsd_metadata(source.get("gsd"))
        if gsd is None:
            continue
        measurements.append({
            "dataset": str(source.get("dataset_dir") or source.get("dataset") or ""),
            "yaml": str(source.get("yaml_path") or source.get("yaml") or ""),
            "mean_m_per_px": gsd["mean_m_per_px"],
            "x_m_per_px": gsd["x_m_per_px"], "y_m_per_px": gsd["y_m_per_px"],
        })
    if not measurements:
        return None
    values = sorted(item["mean_m_per_px"] for item in measurements)
    mid = len(values) // 2
    median = values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2.0
    return {
        "median_m_per_px": float(median), "min_m_per_px": float(values[0]),
        "max_m_per_px": float(values[-1]), "source_count": len(measurements),
        "sources": measurements,
        "method": "median_of_verified_source_dataset_gsd",
    }


def compare_gsd(input_gsd: Any, training_gsd: Any, *, threshold_factor: float = 2.0) -> dict[str, Any]:
    """Compare measured input GSD with training median; report only, never rescale."""
    input_value = normalize_gsd_metadata(input_gsd)
    training_value = None
    if isinstance(training_gsd, dict):
        try:
            training_mean = float(training_gsd.get("median_m_per_px"))
            if math.isfinite(training_mean) and training_mean > 0:
                training_value = training_mean
        except (TypeError, ValueError, OverflowError):
            training_value = None
    try:
        factor = float(threshold_factor)
    except (TypeError, ValueError, OverflowError):
        factor = 2.0
    if not math.isfinite(factor):
        factor = 2.0
    factor = min(10.0, max(1.1, factor))
    result = {
        "status": "unavailable", "input_gsd_m_per_px": (input_value or {}).get("mean_m_per_px"),
        "training_median_gsd_m_per_px": training_value, "ratio": None,
        "threshold_factor": factor, "resampled": False,
    }
    if input_value is None or training_value is None:
        result["reason"] = "A measured input GSD or training-dataset GSD is unavailable; no scale comparison was made."
        return result
    ratio = max(input_value["mean_m_per_px"], training_value) / min(input_value["mean_m_per_px"], training_value)
    result["ratio"] = float(ratio)
    if ratio > factor:
        result["status"] = "warning"
        result["warning"] = (
            f"Input orthomosaic GSD differs from the model's training median by {ratio:.2f}× "
            f"(warning threshold {factor:.2f}×). Detection scale and recall may vary. "
            "Source pixels were not resampled."
        )
    else:
        result["status"] = "within_threshold"
        result["message"] = "Input GSD is within the configured scale-comparison threshold; source pixels were not resampled."
    return result
