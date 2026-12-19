from pathlib import Path
import json

import pytest
from rasterio.transform import from_origin

from thermoai.export import ExportError, ExportService
from thermoai.inference import AssetInferenceResult
from thermoai.obb import OBBDetection, xywha_to_polygon


def test_export_geojson_from_georeferenced_result(tmp_path: Path) -> None:
    poly = tuple((float(x), float(y)) for x, y in xywha_to_polygon(100.0, 100.0, 20.0, 10.0, 0.0))
    det = OBBDetection(polygon=poly, confidence=0.92, class_index=0, source_id="tile_0")
    res = AssetInferenceResult(
        asset_path="ortho.tif",
        coordinate_space="georeferenced",
        status="needs_review",
        detections=(det,),
        tile_count=1,
        sha256="abc123",
    )
    transform = from_origin(500000.0, 5000000.0, 0.05, 0.05)
    out_file = tmp_path / "detections.geojson"
    svc = ExportService()
    exp = svc.export_geojson(res, crs="EPSG:32632", transform=transform, output_path=out_file)
    assert exp.feature_count == 1
    assert out_file.is_file()
    loaded = json.loads(out_file.read_text(encoding="utf-8"))
    assert loaded["type"] == "FeatureCollection"
    feat = loaded["features"][0]
    assert feat["properties"]["area_m2"] > 0
    assert "severity" not in feat["properties"]
    assert feat["properties"]["review_status"] == "needs_review"


def test_export_geojson_rejects_image_pixels() -> None:
    res = AssetInferenceResult(
        asset_path="raw.jpg",
        coordinate_space="image_pixels",
        status="clean",
        detections=(),
    )
    svc = ExportService()
    with pytest.raises(ExportError):
        svc.export_geojson(res, crs="EPSG:32632", transform=from_origin(0, 0, 1, 1))


def test_export_image_detections(tmp_path: Path) -> None:
    poly = tuple((float(x), float(y)) for x, y in xywha_to_polygon(50.0, 60.0, 10.0, 10.0, 15.0))
    det = OBBDetection(polygon=poly, confidence=0.88, class_index=1)
    res = AssetInferenceResult(
        asset_path="raw.jpg",
        coordinate_space="image_pixels",
        status="needs_review",
        detections=(det,),
        tile_count=1,
        sha256="def456",
    )
    out_file = tmp_path / "raw_dets.json"
    svc = ExportService()
    exp = svc.export_image_detections(res, output_path=out_file)
    assert exp.feature_count == 1
    assert out_file.is_file()
    loaded = json.loads(out_file.read_text(encoding="utf-8"))
    assert loaded["coordinate_space"] == "image_pixels"
    assert len(loaded["detections"]) == 1
    assert "severity" not in loaded["detections"][0]


def test_geojson_export_preserves_logical_stitch_metadata():
    poly = tuple((float(x), float(y)) for x, y in xywha_to_polygon(100.0, 100.0, 80.0, 20.0, 0.0))
    det = OBBDetection(
        polygon=poly, confidence=0.94, class_index=5, source_id="r000_c000",
        logical_defect_id="ld-test123", stitched_fragment_count=3,
        stitched_source_ids=("r000_c000", "r000_c001", "r001_c000"),
        stitch_method="class_aware_tile_seam",
    )
    result = AssetInferenceResult(
        asset_path="ortho.tif", coordinate_space="georeferenced", status="needs_review",
        detections=(det,), tile_count=3,
    )
    exported = ExportService().export_geojson(
        result, crs="EPSG:32632", transform=from_origin(500000, 5000000, 0.05, 0.05),
    )
    properties = exported.payload["features"][0]["properties"]
    assert properties["logical_defect_id"] == "ld-test123"
    assert properties["stitched_fragment_count"] == 3
    assert len(properties["stitched_source_ids"]) == 3
    assert properties["stitch_method"] == "class_aware_tile_seam"

def test_annotated_image_export_reports_the_jpeg_format_it_writes(tmp_path: Path) -> None:
    from PIL import Image

    from thermoai.config import load_class_map
    from thermoai.export import _render_annotated_image

    source = tmp_path / "thermal.png"
    Image.new("RGB", (160, 120), (110, 90, 70)).save(source, format="PNG")
    output = tmp_path / "annotated.jpg"
    detections = [{
        "id": "det-export-1",
        "class_index": 0,
        "confidence": 0.95,
        "review_status": "needs_review",
        "polygon": [[30, 30], [100, 30], [100, 80], [30, 80]],
    }]

    metadata = _render_annotated_image(source, detections, load_class_map(), output)

    assert output.is_file()
    with Image.open(output) as rendered:
        assert rendered.format == "JPEG"
    assert metadata["annotated_format"] == "JPEG"
    assert metadata["rendered_detection_ids"] == ["det-export-1"]
