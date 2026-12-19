"""Regression tests for v2.9.39: .zip upload & extraction support in Detect & Review (chunked uploads, raw-image .zip archives with nested folders + XMP/POS sidecars + Zip-Slip rejection, orthomosaic GeoTIFF .zip archives, and UI controls)."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path
from PIL import Image


def test_raw_images_zip_and_orthomosaic_zip_safe_extraction_and_resync(tmp_path: Path) -> None:
    from thermoai.inference_paths import (
        _clean_archive_member_relpath,
        discover_raw_image_paths,
        resolve_orthomosaic_or_zip_path,
    )
    from thermoai.routes.chunked_uploads import _ALLOWED_SUFFIXES, _safe_filename

    assert ".zip" in _ALLOWED_SUFFIXES
    assert _safe_filename("flight_batch_01.zip") == "flight_batch_01.zip"
    assert _clean_archive_member_relpath("../../evil.jpg") is None
    assert _clean_archive_member_relpath("__MACOSX/._DJI_0001.JPG") is None
    assert _clean_archive_member_relpath("flight1/rowA/DJI_0001_T.JPG") == Path("flight1/rowA/DJI_0001_T.JPG")

    # 1. Raw thermal images .zip (nested subfolders + XMP sidecar + harmless macOS fork + attempted traversal entry)
    raw_zip = tmp_path / "thermal_flight.zip"
    img_buf = io.BytesIO()
    Image.new("RGB", (64, 48), (180, 90, 40)).save(img_buf, format="JPEG")
    jpg_bytes = img_buf.getvalue()

    with zipfile.ZipFile(raw_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("sub1/DJI_0001_T.JPG", jpg_bytes)
        zf.writestr("sub2/DJI_0002_T.JPG", jpg_bytes)
        zf.writestr("sub1/DJI_0001_T.xmp", "<x:xmpmeta/>")
        zf.writestr("__MACOSX/._DJI_0001_T.JPG", b"junk")
        zf.writestr("../outside_escape.jpg", jpg_bytes)

    discovered = discover_raw_image_paths(raw_zip)
    assert len(discovered) == 2
    assert [p.name for p in discovered] == ["DJI_0001_T.JPG", "DJI_0002_T.JPG"]
    assert not (tmp_path / "outside_escape.jpg").exists()
    assert (tmp_path / "thermal_flight_extracted" / "sub1" / "DJI_0001_T.xmp").is_file()

    # 2. Orthomosaic .zip containing a GeoTIFF/TIFF + .tfw worldfile sidecar
    ortho_zip = tmp_path / "site_orthomosaic.zip"
    tif_buf = io.BytesIO()
    Image.new("RGB", (128, 128), (100, 110, 120)).save(tif_buf, format="TIFF")
    with zipfile.ZipFile(ortho_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("ortho/site_main.tif", tif_buf.getvalue())
        zf.writestr("ortho/site_main.tfw", "0.05\n0\n0\n-0.05\n500000\n1400000\n")

    resolved_tif = resolve_orthomosaic_or_zip_path(ortho_zip)
    assert resolved_tif.is_file()
    assert resolved_tif.name == "site_main.tif"
    assert (resolved_tif.parent / "site_main.tfw").is_file()


def test_detect_and_review_ui_exposes_zip_upload_controls() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert 'id="orthoUploadFile"' in html
    assert 'id="rawImagesZipUploadFile"' in html
    assert "function uploadDetectionRawInput(" in html
    assert "function uploadDetectionInputAsset(" in html
    assert "'.zip'" in html
