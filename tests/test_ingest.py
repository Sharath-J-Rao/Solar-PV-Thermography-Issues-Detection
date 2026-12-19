import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from PIL import Image
from thermoai.ingest import inspect_asset, read_raster_window, read_palette_colormap, IngestError


def test_uint16_geotiff_is_raw_dn_not_celsius(tmp_path):
    path=tmp_path/'sensor.tif'
    arr=np.arange(100,dtype=np.uint16).reshape(10,10)
    with rasterio.open(path,'w',driver='GTiff',width=10,height=10,count=1,dtype='uint16',crs='EPSG:32643',transform=from_origin(500000,1500000,0.1,0.1),nodata=0) as ds:
        ds.write(arr,1)
    info=inspect_asset(path)
    assert info.width==10 and info.height==10
    assert info.crs=='EPSG:32643'
    assert info.calibration_state=='raw_dn'
    assert any('raw digital numbers' in w for w in info.warnings)


def test_rasterio_window_is_bounded(tmp_path):
    path=tmp_path/'r.tif'
    arr=np.arange(400,dtype=np.uint16).reshape(20,20)
    with rasterio.open(path,'w',driver='GTiff',width=20,height=20,count=1,dtype='uint16') as ds:
        ds.write(arr,1)
    data, valid=read_raster_window(path,5,6,4,3,indexes=1)
    assert data.shape==(3,4)
    assert valid.shape==(3,4)
    assert data[0,0]==arr[6,5]
    with pytest.raises(IngestError,match='exceeds'):
        read_raster_window(path,19,19,3,3)


def test_rgb_jpeg_is_not_assumed_radiometric(tmp_path):
    path=tmp_path/'frame.jpg'
    Image.fromarray(np.zeros((8,9,3),dtype=np.uint8)).save(path)
    info=inspect_asset(path)
    assert info.calibration_state=='unavailable'
    assert any('decoder' in w for w in info.warnings)


def test_unsupported_file_extension_rejected(tmp_path):
    path=tmp_path/'payload.exe'; path.write_bytes(b'MZ')
    with pytest.raises(IngestError,match='Unsupported asset extension'):
        inspect_asset(path)


def test_palette_geotiff_is_detected_from_rasterio_enum_name(tmp_path):
    path = tmp_path / "palette.tif"
    values = np.zeros((8, 8), dtype=np.uint8)
    with rasterio.open(
        path, "w", driver="GTiff", width=8, height=8, count=1, dtype="uint8",
        crs="EPSG:32643", transform=from_origin(500000, 1500000, 1, 1),
    ) as dataset:
        dataset.write_colormap(1, {index: (index, 0, 0, 255) for index in range(256)})
        dataset.write(values, 1)
    info = inspect_asset(path, calculate_hash=False)
    assert any("Palette-indexed raster" in warning for warning in info.warnings)
