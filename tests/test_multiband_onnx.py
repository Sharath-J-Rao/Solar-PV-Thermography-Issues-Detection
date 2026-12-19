"""Explicit multispectral ONNX input contract regression coverage."""
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from thermoai.inference import (
    InferenceConfig, InferencePipeline, _to_multiband_float,
)
from thermoai.onnx_detector import DetectorError, ONNXRuntimeOBBAdapter


PROFILE = (tuple(range(1, 6)), ((0.0, 1000.0),) * 5)


def _raster(path: Path, bands: int = 5) -> None:
    # Band magnitudes remain distinct so a silent RGB truncation is detectable.
    data = np.stack([
        np.full((96, 96), (index + 1) * 100, dtype=np.uint16)
        for index in range(bands)
    ])
    with rasterio.open(
        path, "w", driver="GTiff", height=96, width=96, count=bands,
        dtype="uint16", crs="EPSG:32632",
        transform=from_origin(500000, 5000000, 0.1, 0.1),
    ) as destination:
        destination.write(data)


def test_five_band_source_is_preserved_through_ortho_and_full_frame(tmp_path: Path) -> None:
    path = tmp_path / "five_band.tif"
    _raster(path)
    received = []

    def detect(image: np.ndarray):
        assert image.shape[-1] == 5
        assert image.dtype == np.float32
        assert np.isfinite(image).all()
        assert image.min() >= 0.0 and image.max() <= 1.0
        assert image[5, 5, :].tolist() == pytest.approx([0.1, 0.2, 0.3, 0.4, 0.5])
        received.append(image.shape)
        return []

    pipeline = InferencePipeline(
        detect, InferenceConfig(tile_width=64, tile_height=64, overlap_fraction=0.0),
        multiband_profile=PROFILE,
    )
    ortho = pipeline.run_orthomosaic(path)
    assert ortho.status == "clean", ortho.error
    raw, _ = pipeline.run_standalone_batch([path], batch_id="multiband")
    assert raw[0].status == "clean", raw[0].error
    assert len(received) >= 2


def test_multiband_normalization_respects_masks_and_zeroes_invalid_samples() -> None:
    array = np.full((5, 4, 4), 500.0, dtype=np.float32)
    mask = np.ones_like(array, dtype=bool)
    mask[3, 0, 1] = False
    array[4, 1, 1] = np.nan
    result = _to_multiband_float(array, mask, PROFILE[1])
    assert result.shape == (4, 4, 5)
    assert result.dtype == np.float32
    assert result[0, 1, 3] == 0.0
    assert result[1, 1, 4] == 0.0
    assert result[2, 2, 0] == pytest.approx(0.5)
    assert np.isfinite(result).all()


def test_multiband_onnx_letterbox_requires_explicit_normalized_float32() -> None:
    image = np.full((64, 96, 5), 0.5, dtype=np.float32)
    boxed, transform = ONNXRuntimeOBBAdapter._letterbox_rgb(
        image, (128, 128), channels=5
    )
    assert boxed.shape == (128, 128, 5)
    assert boxed.dtype == np.float32
    assert boxed[64, 64, 4] == pytest.approx(0.5)
    assert len(transform) == 6
    with pytest.raises(DetectorError, match="finite float32"):
        ONNXRuntimeOBBAdapter._letterbox_rgb(
            (image * 255).astype(np.uint8), (128, 128), channels=5
        )
    with pytest.raises(DetectorError, match="expects 5 input channels"):
        ONNXRuntimeOBBAdapter._letterbox_rgb(
            image[:, :, :3], (128, 128), channels=5
        )


def test_missing_declared_raster_band_fails_without_silent_rgb_fallback(tmp_path: Path) -> None:
    path = tmp_path / "four_band.tif"
    _raster(path, bands=4)
    pipeline = InferencePipeline(
        lambda _image: [], multiband_profile=PROFILE,
    )
    results, _manifest = pipeline.run_standalone_batch([path], batch_id="bad-bands")
    assert len(results) == 1
    assert results[0].status != "clean"
    assert "declared input bands" in str(results[0].error)


def test_multiband_extreme_finite_values_do_not_overflow():
    """Finite extreme ranges must produce finite normalized model input."""
    limit = np.finfo(np.float32).max
    values = np.array([[[-limit, 0.0, limit]]], dtype=np.float32)
    result = _to_multiband_float(values, None, ((-float(limit), float(limit)),))
    assert result.dtype == np.float32
    assert np.isfinite(result).all()
    np.testing.assert_allclose(result[0, :, 0], [0.0, 0.5, 1.0])


def test_fully_nodata_tile_skipped_when_threshold_disabled(tmp_path):
    """Disabling partial coverage filtering must not infer on empty tiles."""
    path = tmp_path / "empty.tif"
    with rasterio.open(
        path, "w", driver="GTiff", width=64, height=64, count=1,
        dtype="uint8", nodata=0, transform=from_origin(0, 64, 1, 1),
        crs="EPSG:32632",
    ) as ds:
        ds.write(np.zeros((1, 64, 64), dtype=np.uint8))
    received = []
    pipeline = InferencePipeline(
        lambda image: received.append(image) or [],
        InferenceConfig(tile_width=64, tile_height=64, nodata_skip_fraction=0.0),
    )
    result = pipeline.run_orthomosaic(path)
    assert result.skipped_nodata_tile_count == 1
    assert not received
