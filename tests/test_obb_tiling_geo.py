import numpy as np
import pytest
from affine import Affine
from thermoai.obb import xywha_to_polygon, polygon_to_xywha, polygon_iou, OBBDetection, deduplicate_detections, deduplicate_tile_detections, OBBError
from thermoai.tiling import make_tile_windows, extract_padded_tile, extract_padded_tile_with_mask, map_model_polygon_to_source, tile_affine
from thermoai.geo import polygon_area_m2, build_feature, GeoError


def test_obb_round_trip_preserves_geometry():
    p = xywha_to_polygon(100, 80, 50, 20, 0.3)
    cx, cy, w, h, a = polygon_to_xywha(p)
    p2 = xywha_to_polygon(cx, cy, w, h, a)
    assert polygon_iou(p, p2) == pytest.approx(1.0, abs=1e-7)


def test_obb_invalid_values_rejected():
    with pytest.raises(OBBError):
        xywha_to_polygon(0, 0, -1, 3, 0)


def test_polygon_iou_and_dedup():
    p1 = ((0,0),(10,0),(10,10),(0,10)); p2 = ((1,1),(11,1),(11,11),(1,11))
    assert polygon_iou(p1,p2) > 0.6
    dets = [OBBDetection(p1,0.9,0), OBBDetection(p2,0.8,0), OBBDetection(p2,0.7,1)]
    assert len(deduplicate_detections(dets, iou_threshold=0.5, class_aware=True)) == 2


def test_legacy_square_tile_windows_cover_raster_and_pad():
    windows = make_tile_windows(1500, 700, tile_size=640, overlap_fraction=0.2)
    assert windows[0].x_off == 0 and windows[0].y_off == 0
    assert max(w.x_off + w.width for w in windows) == 1500
    assert max(w.y_off + w.height for w in windows) == 700
    arr = np.ones((300,400), dtype=np.uint16)
    w = make_tile_windows(400,300,640,0.2)[0]
    padded = extract_padded_tile(arr,w)
    assert padded.shape == (640,640)
    assert np.all(padded[:300,:400] == 1)
    assert np.all(padded[300:,:] == 0)


def test_native_640x512_tiles_are_rectangular_and_dtype_preserving():
    src = np.arange(1000*900, dtype=np.uint16).reshape(1000,900)
    windows = make_tile_windows(900,1000,overlap_fraction=0.2,tile_width=640,tile_height=512)
    assert windows
    for win in windows:
        tile, mask = extract_padded_tile_with_mask(src, win)
        assert tile.shape == (512,640)
        assert tile.dtype == np.uint16
        assert mask.shape == (512,640)
        assert mask.sum() == win.width * win.height
    assert max(w.x_off + w.width for w in windows) == 900
    assert max(w.y_off + w.height for w in windows) == 1000


def test_native_h30t_1280x1024_tiles_and_partial_edge_mask():
    src = np.ones((700,1900,3), dtype=np.uint8)
    win = make_tile_windows(1900,700,tile_width=1280,tile_height=1024,overlap_fraction=0.2)[-1]
    tile, mask = extract_padded_tile_with_mask(src, win)
    assert tile.shape == (1024,1280,3)
    assert mask.shape == (1024,1280)
    assert mask.sum() == win.width * win.height
    assert mask.sum() < 1280 * 1024


def test_tile_to_source_transform_handles_padding_and_scale():
    win = make_tile_windows(1000,1000,640,0.2)[0]
    model_poly = np.array([[10,20],[110,20],[110,120],[10,120]], dtype=float)
    mapped = map_model_polygon_to_source(model_poly,win,scale_x=2,scale_y=2,pad_left=10,pad_top=20)
    assert mapped.tolist() == [[0,0],[50,0],[50,50],[0,50]]


def test_tile_affine_preserves_pixel_size_and_offsets_origin():
    source = Affine(0.05,0,500000,0,-0.05,1500000)
    win = make_tile_windows(2000,1200,tile_width=640,tile_height=512)[2]
    transformed = tile_affine(source,win)
    assert transformed.a == source.a and transformed.e == source.e
    assert transformed.c == pytest.approx(source.c + win.x_off * source.a)
    assert transformed.f == pytest.approx(source.f + win.y_off * source.e)


def test_area_is_never_computed_in_geographic_crs():
    pts = [[500000,1500000],[500010,1500000],[500010,1500010],[500000,1500010]]
    with pytest.raises(GeoError, match='geographic CRS'):
        polygon_area_m2(pts,'EPSG:4326')
    with pytest.raises(GeoError, match='projected CRS'):
        polygon_area_m2(pts,'EPSG:4978')  # geocentric Cartesian CRS is not an area CRS
    assert polygon_area_m2(pts,'EPSG:32643') == pytest.approx(100.0)


def test_geojson_polygon_is_closed_and_area_metric():
    pts = [[500000,1500000],[500010,1500000],[500010,1500010],[500000,1500010]]
    feature = build_feature(pts,'EPSG:32643',{'detection_id':'d1','delta_t_c':None})
    ring = feature['geometry']['coordinates'][0]
    assert ring[0] == ring[-1]
    assert feature['properties']['area_m2'] == pytest.approx(100.0)
    assert feature['properties']['area_crs'] == 'EPSG:32643'


def test_nms_free_onnx_decode_preserves_close_predictions():
    from thermoai.config import load_class_map
    from thermoai.yolo26_obb import DEFAULT_CLASSES_PATH, decode_yolo26_obb_onnx_output

    class_map = load_class_map(DEFAULT_CLASSES_PATH)
    # Both rows represent nearby same-class objects. The NMS-free layout must not run NMS again.
    raw = np.array([[[100, 100, 20, 18, 0.92, 1, 0.0],
                     [119, 100, 20, 18, 0.89, 1, 0.0]]], dtype=np.float32)
    detections = decode_yolo26_obb_onnx_output(raw, class_map=class_map, conf_thresh=0.2)
    assert len(detections) == 2
    assert [item.class_index for item in detections] == [1, 1]


def test_three_overlapping_tile_detections_merge_without_identity_keyerror():
    # The three similar boxes model one hotspot observed in three overlapping tiles.
    polygons = [
        ((10.0, 10.0), (30.0, 10.0), (30.0, 20.0), (10.0, 20.0)),
        ((10.4, 10.0), (30.4, 10.0), (30.4, 20.0), (10.4, 20.0)),
        ((9.8, 10.2), (29.8, 10.2), (29.8, 20.2), (9.8, 20.2)),
    ]
    detections = [
        OBBDetection(polygon, confidence, 2, source_id=f"tile-{index}",
                     source_detection_id=f"detection-{index}")
        for index, (polygon, confidence) in enumerate(zip(polygons, (0.92, 0.89, 0.87)), start=1)
    ]
    merged = deduplicate_tile_detections(
        detections, iou_threshold=0.45, center_distance_ratio=0.45
    )
    assert len(merged) == 1
    assert set(merged[0].source_detection_aliases) == {"detection-2", "detection-3"}


def test_elongated_cross_tile_obb_uses_containment_not_isotropic_centroid_gate():
    # A 240x24 string repeat shifted 35 px along its major axis has high
    # containment, but its centroid is farther apart than the old sqrt(area) gate.
    first = ((0, 0), (240, 0), (240, 24), (0, 24))
    second = ((35, 0), (275, 0), (275, 24), (35, 24))
    merged = deduplicate_tile_detections([
        OBBDetection(first, 0.92, 3, source_id="tile-a", source_detection_id="d-a"),
        OBBDetection(second, 0.88, 3, source_id="tile-b", source_detection_id="d-b"),
    ])
    assert len(merged) == 1
    assert "d-b" in merged[0].source_detection_aliases


def test_same_tile_one_to_one_query_duplicates_get_high_iou_safety_pass():
    first = ((0, 0), (10, 0), (10, 10), (0, 10))
    second = ((0.5, 0), (10.5, 0), (10.5, 10), (0.5, 10))
    merged = deduplicate_tile_detections([
        OBBDetection(first, 0.91, 2, source_id="same-tile"),
        OBBDetection(second, 0.89, 2, source_id="same-tile"),
    ])
    assert len(merged) == 1


def test_long_string_containment_deduplicates_even_when_iou_is_below_threshold():
    large = ((0, 0), (240, 0), (240, 24), (0, 24))
    contained = ((20, 2), (120, 2), (120, 22), (20, 22))
    merged = deduplicate_tile_detections([
        OBBDetection(large, 0.93, 3, source_id="tile-a", source_detection_id="large-string"),
        OBBDetection(contained, 0.88, 3, source_id="tile-b", source_detection_id="contained-repeat"),
    ], iou_threshold=0.45)
    assert len(merged) == 1
    assert "contained-repeat" in merged[0].source_detection_aliases


def test_class_aware_stitching_reconstructs_one_string_hot_from_adjacent_tiles():
    from thermoai.defect_stitching import stitch_tile_spanning_detections

    first = ((0, 0), (100, 0), (100, 20), (0, 20))
    second = ((103, 0), (203, 0), (203, 20), (103, 20))
    stitched = stitch_tile_spanning_detections([
        OBBDetection(first, 0.88, 5, source_id="tile-1", source_detection_id="frag-1"),
        OBBDetection(second, 0.91, 5, source_id="tile-2", source_detection_id="frag-2"),
    ], class_names_by_index={5: "string_failure"})
    assert len(stitched) == 1
    assert stitched[0].stitched_fragment_count == 2
    assert stitched[0].logical_defect_id.startswith("ld-")
    assert stitched[0].stitch_method == "class_aware_tile_seam"
    assert stitched[0].confidence == pytest.approx(0.91)
    assert stitched[0].stitched_source_ids == ("tile-1", "tile-2")
    assert "frag-1" in stitched[0].source_detection_aliases


def test_class_aware_stitching_handles_all_four_tile_spanning_issue_classes():
    from thermoai.defect_stitching import stitch_tile_spanning_detections

    names = {5: "string_failure", 6: "string_reverse_polarity",
             10: "tracker_malfunction", 20: "table_disorientation"}
    results = []
    for class_index in names:
        # Table disorientation has the strictest gap rule; these fragments touch.
        first = ((0, 0), (50, 0), (50, 20), (0, 20))
        second = ((50, 0), (100, 0), (100, 20), (50, 20))
        results.append(stitch_tile_spanning_detections([
            OBBDetection(first, 0.9, class_index, source_id="tile-left"),
            OBBDetection(second, 0.85, class_index, source_id="tile-right"),
        ], class_names_by_index=names))
    assert all(len(result) == 1 for result in results)
    assert all(result[0].stitched_fragment_count == 2 for result in results)


def test_class_aware_stitching_does_not_merge_two_detections_from_same_tile():
    from thermoai.defect_stitching import stitch_tile_spanning_detections

    first = ((0, 0), (100, 0), (100, 20), (0, 20))
    second = ((103, 0), (203, 0), (203, 20), (103, 20))
    stitched = stitch_tile_spanning_detections([
        OBBDetection(first, 0.9, 5, source_id="same-tile"),
        OBBDetection(second, 0.88, 5, source_id="same-tile"),
    ], class_names_by_index={5: "string_failure"})
    assert len(stitched) == 2


def test_class_aware_stitching_does_not_merge_other_classes_or_mismatched_classes():
    from thermoai.defect_stitching import stitch_tile_spanning_detections

    first = ((0, 0), (100, 0), (100, 20), (0, 20))
    second = ((103, 0), (203, 0), (203, 20), (103, 20))
    ordinary = stitch_tile_spanning_detections([
        OBBDetection(first, 0.9, 2, source_id="tile-1"),
        OBBDetection(second, 0.88, 2, source_id="tile-2"),
    ], class_names_by_index={2: "hotspot"})
    mismatch = stitch_tile_spanning_detections([
        OBBDetection(first, 0.9, 5, source_id="tile-1"),
        OBBDetection(second, 0.88, 6, source_id="tile-2"),
    ], class_names_by_index={5: "string_failure", 6: "string_reverse_polarity"})
    assert len(ordinary) == 2
    assert len(mismatch) == 2


def test_class_aware_stitching_respects_gap_and_orientation_guards():
    from thermoai.defect_stitching import stitch_tile_spanning_detections

    first = ((0, 0), (100, 0), (100, 20), (0, 20))
    too_far = ((130, 0), (230, 0), (230, 20), (130, 20))
    perpendicular = ((100, 23), (120, 23), (120, 123), (100, 123))
    separated = stitch_tile_spanning_detections([
        OBBDetection(first, 0.9, 5, source_id="tile-1"),
        OBBDetection(too_far, 0.88, 5, source_id="tile-2"),
    ], class_names_by_index={5: "string_failure"})
    angled = stitch_tile_spanning_detections([
        OBBDetection(first, 0.9, 5, source_id="tile-1"),
        OBBDetection(perpendicular, 0.88, 5, source_id="tile-2"),
    ], class_names_by_index={5: "string_failure"})
    assert len(separated) == 2
    assert len(angled) == 2


def test_dataset_parent_defect_groups_keep_one_identity_across_tiles():
    from thermoai.defect_stitching import build_parent_defect_groups

    groups = build_parent_defect_groups([
        {"tile_id": "r0c0", "image": "images/a.png", "label": "labels/a.txt",
         "defect_fragments": [{"parent_defect_id": "feature-1", "source_class_name": "string_failure",
                               "training_class_name": "string_failure", "fragment_index": 0,
                               "clipped_at_tile_seam": True}]},
        {"tile_id": "r0c1", "image": "images/b.png", "label": "labels/b.txt",
         "defect_fragments": [{"parent_defect_id": "feature-1", "source_class_name": "string_failure",
                               "training_class_name": "string_failure", "fragment_index": 0,
                               "clipped_at_tile_seam": True}]},
    ])
    assert groups["feature-1"]["fragment_count"] == 2
    assert groups["feature-1"]["tile_ids"] == ["r0c0", "r0c1"]


def test_class_aware_stitching_supports_transitive_fragments_without_duplicate_tile_ids():
    from thermoai.defect_stitching import stitch_tile_spanning_detections

    boxes = [
        ((0, 0), (80, 0), (80, 20), (0, 20)),
        ((83, 0), (163, 0), (163, 20), (83, 20)),
        ((166, 0), (246, 0), (246, 20), (166, 20)),
    ]
    merged = stitch_tile_spanning_detections([
        OBBDetection(boxes[0], 0.87, 5, source_id="tile-1"),
        OBBDetection(boxes[1], 0.91, 5, source_id="tile-2"),
        OBBDetection(boxes[2], 0.89, 5, source_id="tile-3"),
    ], class_names_by_index={5: "string_failure"})
    assert len(merged) == 1
    assert merged[0].stitched_fragment_count == 3
    assert merged[0].stitched_source_ids == ("tile-1", "tile-2", "tile-3")
