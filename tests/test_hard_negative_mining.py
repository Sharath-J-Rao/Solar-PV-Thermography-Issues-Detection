from pathlib import Path

import numpy as np
import pytest

from thermoai.negative_samples import export_excluded_detection_crops


def _record(asset: Path, *, excluded=True, coordinate_space="image_pixels", transform=None):
    return {
        "id": "det-test-001", "asset_path": str(asset), "excluded": excluded,
        "excluded_at": "2026-12-12T10:00:00Z" if excluded else None,
        "review_status": "rejected", "notes": "verified false positive",
        "geometry": {
            "polygon": [[30, 30], [60, 30], [60, 60], [30, 60]],
            "coordinate_space": coordinate_space, "transform": transform,
        },
    }


def test_exports_only_reviewer_excluded_pixel_detection(tmp_path: Path):
    from PIL import Image
    source = tmp_path / "frame.png"
    Image.fromarray(np.full((100, 100, 3), 120, dtype=np.uint8)).save(source)
    output = tmp_path / "hard_negatives"
    result = export_excluded_detection_crops([_record(source)], output, run_id="run-1", module_type="poly")
    assert result["exported_count"] == 1
    assert result["module_type"] == "crystalline_silicon"
    assert (output / result["exported"][0]["crop"]).is_file()
    assert (output / "hard_negative_manifest.json").is_file()


def test_unexcluded_detection_is_not_mined(tmp_path: Path):
    from PIL import Image
    source = tmp_path / "frame.png"
    Image.fromarray(np.full((100, 100, 3), 120, dtype=np.uint8)).save(source)
    result = export_excluded_detection_crops(
        [_record(source, excluded=False)], tmp_path / "hard_negatives", run_id="run-1", module_type="thin_film"
    )
    assert result["exported_count"] == 0
    assert result["skipped_count"] == 1
    assert "not explicitly excluded" in result["skipped"][0]["reason"]


def test_georeferenced_geotiff_crop_inverts_saved_affine(tmp_path: Path):
    rasterio = pytest.importorskip("rasterio")
    from rasterio.transform import from_origin
    source = tmp_path / "ortho.tif"
    transform = from_origin(500, 1000, 1, 1)
    with rasterio.open(source, "w", driver="GTiff", width=100, height=100, count=1,
                       dtype="uint16", transform=transform, crs="EPSG:32643") as dataset:
        dataset.write(np.arange(10000, dtype=np.uint16).reshape(100, 100), 1)
    # Pixel points (30..60, 30..60) mapped through the same affine.
    world = [transform * (x, y) for x, y in ((30, 30), (60, 30), (60, 60), (30, 60))]
    record = _record(source, coordinate_space="georeferenced", transform=list(transform)[:6])
    record["geometry"]["polygon"] = [[x, y] for x, y in world]
    result = export_excluded_detection_crops(
        [record], tmp_path / "hard_negatives", run_id="run-1", module_type="thin-film"
    )
    assert result["exported_count"] == 1
    crop_record = result["exported"][0]
    crop = Path(result["output_dir"]) / crop_record["crop"]
    from PIL import Image
    with Image.open(crop) as image:
        assert image.width >= 30 and image.height >= 30
        assert image.mode == "RGB"
    assert crop.suffix == ".png"
    assert crop_record["source_crs"] == "EPSG:32643"
    assert crop_record["crop_window_px"][2] >= 30
    assert crop_record["normalization"] == "shared_asset_percentile_rgb_uint8"


def test_mixed_site_is_rejected_for_training_hard_negative_export(tmp_path: Path):
    with pytest.raises(ValueError, match="Unsupported PV module technology"):
        export_excluded_detection_crops([], tmp_path / "hard_negatives", run_id="run-1", module_type="mixed")
