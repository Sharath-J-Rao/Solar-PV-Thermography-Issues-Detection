"""Tests for toggleable thermal contrast normalization (CLAHE) and SAHI raw-image tiling."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from thermoai.dataset_builder import build_dataset_from_geojson
from thermoai.inference import InferenceConfig, InferenceMode, InferencePipeline, OBBDetection
from thermoai.thermal_contrast import (
    apply_thermal_contrast_normalization,
    apply_wallis_contrast_normalization,
    estimate_pv_table_mask,
    resolve_contrast_method,
)


def test_apply_thermal_contrast_normalization_preserves_shape_and_mask() -> None:
    rng = np.random.default_rng(7)
    img = rng.integers(70, 120, size=(64, 64, 3), dtype=np.uint8)
    # Inject a subtle hotspot in the center.
    img[24:36, 24:36, 0] = 145
    img[24:36, 24:36, 1] = 135
    mask = np.ones((64, 64), dtype=bool)
    mask[:, :8] = False  # Masked/nodata border

    out = apply_thermal_contrast_normalization(img, mask)
    assert out.shape == img.shape
    assert out.dtype == np.uint8
    assert np.all(out[:, :8, :] == 0)
    assert int(out[28, 28].mean()) > int(out[12, 12].mean())


def test_apply_wallis_contrast_normalization_preserves_shape_and_mask() -> None:
    rng = np.random.default_rng(11)
    img = rng.integers(70, 115, size=(64, 64, 3), dtype=np.uint8)
    img[28:33, 28:33, 0] = 155
    img[28:33, 28:33, 1] = 140
    mask = np.ones((64, 64), dtype=bool)
    mask[:, :8] = False

    out = apply_wallis_contrast_normalization(img, mask, window_size=31)
    assert out.shape == img.shape
    assert out.dtype == np.uint8
    assert np.all(out[:, :8, :] == 0)
    assert float(out[28:33, 28:33].mean()) > float(out[10:20, 10:20].mean())

    via_dispatch = apply_thermal_contrast_normalization(img, mask, method="wallis")
    assert via_dispatch.shape == img.shape
    assert np.all(via_dispatch[:, :8, :] == 0)

    both = apply_thermal_contrast_normalization(img, mask, method="both")
    assert both.shape == img.shape
    assert np.all(both[:, :8, :] == 0)

    assert resolve_contrast_method("none", False) == "none"
    assert resolve_contrast_method("none", True) == "clahe"
    assert resolve_contrast_method("wallis_clahe", False) == "both"

    explicit_table_mask = np.zeros((64, 64), dtype=bool)
    explicit_table_mask[16:48, 16:48] = True
    tables_only_out = apply_thermal_contrast_normalization(
        img, mask, method="both", tables_only=True, table_mask=explicit_table_mask
    )
    assert tables_only_out.shape == img.shape
    assert np.all(tables_only_out[:, :8, :] == 0)
    # Ground pixels well outside the feathered table boundary remain untouched.
    assert np.array_equal(tables_only_out[2:10, 10:14], img[2:10, 10:14])

    auto_mask = estimate_pv_table_mask(img, mask)
    assert auto_mask.shape == (64, 64)
    assert auto_mask.dtype == bool
    assert not np.any(auto_mask[:, :8])


def test_make_dataset_thermal_contrast_normalization_toggle(tmp_path: Path) -> None:
    import rasterio
    from rasterio.transform import from_origin

    tif_path = tmp_path / "ortho.tif"
    geojson_path = tmp_path / "issues.geojson"
    out_dir = tmp_path / "out"

    # Low-contrast 8-bit RGB ironbow-like orthomosaic (256x256).
    data = np.full((3, 256, 256), 90, dtype=np.uint8)
    data[0, 80:120, 80:120] = 125
    data[1, 80:120, 80:120] = 105
    transform = from_origin(500000.0, 4000000.0, 0.05, 0.05)
    with rasterio.open(
        tif_path, "w", driver="GTiff", height=256, width=256, count=3,
        dtype="uint8", crs="EPSG:32643", transform=transform,
    ) as ds:
        ds.write(data)

    # Polygon fully inside tile (500000+4..6, 4000000-4..-6) -> pixels (80..120, 80..120)
    geojson = {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"class_name": "hotspot"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[
                    [500004.0, 3999996.0],
                    [500006.0, 3999996.0],
                    [500006.0, 3999994.0],
                    [500004.0, 3999994.0],
                    [500004.0, 3999996.0],
                ]],
            },
        }],
    }
    geojson_path.write_text(json.dumps(geojson), encoding="utf-8")

    result = build_dataset_from_geojson(
        tif_path, geojson_path, out_dir,
        tile_width=128, tile_height=128, overlap=0.2,
        geojson_crs="EPSG:32643",
        thermal_contrast_normalization=True, module_type="crystalline_silicon",
    )
    assert result["thermal_contrast_normalization"] is True
    manifest = json.loads(Path(result["manifest_path"]).read_text(encoding="utf-8"))
    assert manifest["thermal_contrast_normalization"] is True


def test_raw_image_sahi_tiling_and_contrast_normalization(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    img_path = raw_dir / "h30t_sample.jpg"
    arr = np.full((1024, 1280, 3), 85, dtype=np.uint8)
    arr[500:540, 700:740] = (140, 110, 90)
    Image.fromarray(arr).save(img_path)

    seen_shapes: list[tuple[int, int]] = []

    def fake_batch_detector(images: list[np.ndarray]) -> list[list[OBBDetection]]:
        out: list[list[OBBDetection]] = []
        for im in images:
            seen_shapes.append(im.shape[:2])
            # Emit a detection near the center of each tile.
            out.append([
                OBBDetection(
                    class_index=0, confidence=0.9,
                    polygon=((100.0, 100.0), (140.0, 100.0), (140.0, 140.0), (100.0, 140.0)),
                )
            ])
        return out

    pipeline = InferencePipeline(
        lambda im: fake_batch_detector([im])[0],
        InferenceConfig(
            mode=InferenceMode.STANDALONE_THERMAL_BATCH,
            tile_width=640, tile_height=512, overlap_fraction=0.2,
            thermal_contrast_normalization=True, tile_raw_images=True,
        ),
        batch_detector_fn=fake_batch_detector,
        raw_batch_detector_fn=lambda imgs, conf: fake_batch_detector(imgs),
    )
    results, manifest = pipeline.run_standalone_batch([img_path], batch_id="test-sahi", source_root=raw_dir)
    assert len(results) == 1
    assert results[0].processing_unit == "sahi_tiled"
    assert results[0].tile_count >= 4
    assert all(shape == (512, 640) for shape in seen_shapes)
    assert len(results[0].detections) >= 1
    assert manifest["items"][0]["processing_unit"] == "sahi_tiled"
