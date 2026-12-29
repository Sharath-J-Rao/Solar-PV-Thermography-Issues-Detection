"""REM-01c regression guards: export_metadata & geojson_import_helpers extraction + re-export parity (cp0212)."""
from __future__ import annotations

import numpy as np

from thermoai import export, export_metadata, geojson_import_helpers, missed_geojson_import


def test_rem01c_export_metadata_extraction_and_reexport_parity() -> None:
    for sym in (
        "ExportError",
        "_metadata_json_value",
        "_rational_float",
        "_gps_decimal",
        "_read_tiff_metadata_with_tifffile",
        "_read_embedded_image_metadata",
        "_read_pillow_metadata",
        "_fit_exif_for_jpeg_segment",
    ):
        assert getattr(export, sym) is getattr(export_metadata, sym), f"Re-export mismatch: export.{sym}"

    assert abs(float(export_metadata._rational_float((45, 2)) or 0.0) - 22.5) < 1e-9
    assert export_metadata._rational_float((1, 0)) is None
    gps = export_metadata._gps_decimal({1: "N", 2: ((12, 1), (30, 1), (0, 1)), 3: "W", 4: ((77, 1), (30, 1), (0, 1))})
    assert gps is not None and abs(float(gps["latitude"]) - 12.5) < 1e-6 and abs(float(gps["longitude"]) + 77.5) < 1e-6
    assert export_metadata._metadata_json_value(b"hello") == {"type": "bytes", "base64": "aGVsbG8="}
    assert export_metadata._metadata_json_value(float("nan")) == "nan"


def test_rem01c_geojson_import_helpers_extraction_and_reexport_parity() -> None:
    for sym in (
        "MissedGeoJSONImportError",
        "_COMMON_CLASS_ALIASES",
        "_LAYOUT_SKIP_CLASS_NAMES",
        "_build_class_resolver",
        "_export_penalties",
        "_exterior_pixels",
        "_exterior_pixels_python",
        "_first_sample_coord",
        "_fit_valid_inbounds_obb",
        "_purge_auto_hard_negatives_for_asset",
        "_resolve_feature_class",
        "_round_geojson_coords_recursive",
        "_slug",
        "_training_tile_obb_for_polygon",
        "compute_geojson_issues_sha256",
    ):
        assert getattr(missed_geojson_import, sym) is getattr(geojson_import_helpers, sym), f"Re-export mismatch: {sym}"

    # Order-invariant canonical GeoJSON issues SHA-256
    f1 = {"type": "Feature", "properties": {"class_name": "Hotspot"}, "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]}}
    f2 = {"type": "Feature", "properties": {"class_name": "Module Hot"}, "geometry": {"type": "Polygon", "coordinates": [[[2, 2], [3, 2], [3, 3], [2, 3], [2, 2]]]}}
    h_ab = geojson_import_helpers.compute_geojson_issues_sha256(geojson_data={"type": "FeatureCollection", "features": [f1, f2]})
    h_ba = geojson_import_helpers.compute_geojson_issues_sha256(geojson_data={"type": "FeatureCollection", "features": [f2, f1]})
    assert h_ab is not None and len(h_ab) == 64 and h_ab == h_ba

    # Taxonomy alias resolution
    by_idx, by_id, by_slug = geojson_import_helpers._build_class_resolver()
    resolved, reason = geojson_import_helpers._resolve_feature_class({"class_name": "Bypass Diode Active"}, by_idx, by_id, by_slug)
    assert resolved is not None and reason is None and resolved["name"] == "diode_failure"

    # Exterior border-connected background mask parity (OpenCV/fast vs pure-Python fallback)
    cand_bg = np.ones((7, 7), dtype=bool)
    cand_bg[1:6, 1:6] = False
    cand_bg[3, 3] = True  # enclosed interior hole must NOT be marked exterior
    ext_fast = geojson_import_helpers._exterior_pixels(cand_bg)
    ext_py = geojson_import_helpers._exterior_pixels_python(cand_bg)
    assert ext_fast.shape == (7, 7) and np.array_equal(ext_fast, ext_py)
    assert bool(ext_py[0, 0]) is True and bool(ext_py[3, 3]) is False
