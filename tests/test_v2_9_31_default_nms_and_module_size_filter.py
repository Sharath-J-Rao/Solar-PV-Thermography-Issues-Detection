"""Regression tests for v2.9.31 default cross-class + containment NMS and module-dimension minimum-size deletion."""
from __future__ import annotations

from pathlib import Path

import numpy as np


def test_default_class_agnostic_and_containment_nms_keeps_one_box_per_module() -> None:
    from thermoai.geo_nms import GeoNMSConfig, geospatial_nms
    from thermoai.inference import InferenceConfig
    from thermoai.obb import OBBDetection, deduplicate_tile_detections
    from thermoai.schemas import DetectRequest

    # Defaults are ON across API schema, InferenceConfig, GeoNMSConfig, and UI HTML
    assert DetectRequest().class_agnostic_nms is True
    assert InferenceConfig().class_agnostic_nms is True
    assert GeoNMSConfig().class_agnostic is True

    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="classAgnosticNms" checked' in html

    # Simulate stacked detections on the SAME module inside a single tile (like Row 4 left edge):
    # - Full module box: module_reverse_polarity (class 4, conf 0.88, 22x46 px)
    # - Half-module nested box: hotspot (class 1, conf 0.79, 20x22 px -> IoU=0.43 < 0.45, containment=0.98 >= 0.65!)
    # - 1/3-module nested box: diode_failure (class 2, conf 0.74, 8x42 px -> IoU=0.33 < 0.45, containment=1.0 >= 0.65!)
    # - Same-class smaller duplicate in the SAME tile: module_reverse_polarity (class 4, conf 0.68, 20x32 px -> IoU=0.63 < 0.80, containment=1.0!)
    # - Neighbouring module right next to it (x=24..46): hotspot (class 1, conf 0.84) -> MUST BE KEPT!
    full_mod = OBBDetection(((0.0, 0.0), (22.0, 0.0), (22.0, 46.0), (0.0, 46.0)), 0.88, 4, source_id="r0001_c0001")
    nested_hot = OBBDetection(((1.0, 1.0), (21.0, 1.0), (21.0, 23.0), (1.0, 23.0)), 0.79, 1, source_id="r0001_c0001")
    nested_diode = OBBDetection(((1.0, 2.0), (9.0, 2.0), (9.0, 44.0), (1.0, 44.0)), 0.74, 2, source_id="r0001_c0001")
    same_tile_sub = OBBDetection(((1.0, 2.0), (21.0, 2.0), (21.0, 34.0), (1.0, 34.0)), 0.68, 4, source_id="r0001_c0001")
    neighbor_mod = OBBDetection(((24.0, 0.0), (46.0, 0.0), (46.0, 46.0), (24.0, 46.0)), 0.84, 1, source_id="r0001_c0001")

    kept = deduplicate_tile_detections(
        [full_mod, nested_hot, nested_diode, same_tile_sub, neighbor_mod],
        iou_threshold=0.45,
        class_agnostic=True,
    )
    assert len(kept) == 2
    assert kept[0].class_index == 4 and kept[0].confidence == 0.88
    assert kept[1].class_index == 1 and kept[1].confidence == 0.84

    # Also verify geospatial_nms suppresses nested cross-class sub-boxes while sparing large layout tables (class 0)
    geo_kept = geospatial_nms([
        {"id": "table-0", "class_index": 0, "confidence": 0.99, "geo_polygon": [[0, 0], [30, 0], [30, 10], [0, 10]]},
        {"id": "mod-full", "class_index": 4, "confidence": 0.88, "geo_polygon": [[2.0, 2.0], [3.1, 2.0], [3.1, 4.3], [2.0, 4.3]]},
        {"id": "mod-sub", "class_index": 2, "confidence": 0.75, "geo_polygon": [[2.05, 2.1], [2.45, 2.1], [2.45, 4.2], [2.05, 4.2]]},
    ])
    assert [d["id"] for d in geo_kept] == ["table-0", "mod-full"]


def test_module_dimensions_deletes_detections_smaller_than_module_in_projected_and_wgs84_crs() -> None:
    from thermoai.inference import _pixel_to_local_metres_matrix, filter_detections_by_module_dimensions
    from thermoai.obb import OBBDetection

    # 0.05 m/px UTM orthomosaic (1.1 m = 22 px, 2.3 m = 46 px)
    utm_transform = (0.05, 0.0, 500000.0, 0.0, -0.05, 1435000.0)
    mat_utm = _pixel_to_local_metres_matrix(utm_transform, "EPSG:32643", width=2000, height=2000)
    assert mat_utm is not None

    dims = [{"name": "Standard PV", "width_m": 2.3, "height_m": 1.1}]

    # 1. Valid full-module hotspot with slight 10% tight margin (20x42 px = 1.00 m x 2.10 m = 2.10 m^2) -> KEPT
    valid_mod = OBBDetection(((10.0, 10.0), (30.0, 10.0), (30.0, 52.0), (10.0, 52.0)), 0.85, 1)
    # 2. Chopped left-edge half-module sliver (10x44 px = 0.50 m x 2.20 m = 1.10 m^2 < 60% of 1.1 m & 2.53 m^2) -> DELETED
    edge_sliver = OBBDetection(((0.0, 10.0), (10.0, 10.0), (10.0, 54.0), (0.0, 54.0)), 0.93, 4)
    # 3. Sub-module 1/3 diode strip (8x42 px = 0.40 m x 2.10 m = 0.84 m^2) -> DELETED
    diode_strip = OBBDetection(((60.0, 10.0), (68.0, 10.0), (68.0, 52.0), (60.0, 52.0)), 0.81, 2)
    # 4. Multi-module string_failure (220x45 px = 11.0 m x 2.25 m) -> KEPT
    full_string = OBBDetection(((100.0, 10.0), (320.0, 10.0), (320.0, 55.0), (100.0, 55.0)), 0.90, 5)
    # 5. Non-module BOS combiner_box_offline (10x10 px = 0.50 m x 0.50 m, class 33) -> EXEMPT & KEPT
    combiner = OBBDetection(((400.0, 10.0), (410.0, 10.0), (410.0, 20.0), (400.0, 20.0)), 0.87, 33)

    filtered = filter_detections_by_module_dimensions(
        [valid_mod, edge_sliver, diode_strip, full_string, combiner],
        dims,
        pixel_to_metres_matrix=mat_utm,
        include_multi_module_classes=True,
    )
    assert filtered == [valid_mod, full_string, combiner]

    # Geographic EPSG:4326 orthomosaic (~0.05 m/px near equator: ~4.5e-7 deg/px)
    deg_per_px = 0.05 / 111320.0
    wgs_transform = (deg_per_px, 0.0, 77.5946, 0.0, -deg_per_px, 12.9716)
    mat_wgs = _pixel_to_local_metres_matrix(wgs_transform, "EPSG:4326", width=2000, height=2000)
    assert mat_wgs is not None
    filtered_wgs = filter_detections_by_module_dimensions(
        [valid_mod, edge_sliver, diode_strip],
        dims,
        pixel_to_metres_matrix=mat_wgs,
    )
    assert filtered_wgs == [valid_mod]
