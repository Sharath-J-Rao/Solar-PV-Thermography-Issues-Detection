"""Regression guards for v2.9.68.9 (cp0101–cp0103) — Oversized JPEG Camera Metadata Fix & Issue-Crop + Marked Nearest-Raw Exports."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path
from PIL import ExifTags, Image

from thermoai.auth import required_role_for_request
from thermoai.config import load_class_map
from thermoai.export import (
    _fit_exif_for_jpeg_segment,
    _gps_decimal,
    _metadata_json_value,
    _read_embedded_image_metadata,
    _render_annotated_image,
    create_orthomosaic_detection_zip,
    render_single_issue_marked_jpeg,
)


def _build_oversized_exif_bytes() -> bytes:
    """Create a valid EXIF block > 70 KiB with ExifIFD + nested InteropIFD (40965) + MakerNote (37500) + GPSIFD (34853)."""
    exif = Image.Exif()
    exif[271] = "DJI"
    exif[272] = "M30T"
    exif[34665] = {
        36867: "2026:12:24 05:30:00",
        37500: b"DJI_MAKERNOTE_BLOB_" + (b"X" * 72_000),
        40965: {1: "R98", 2: b"0100"},
    }
    exif[34853] = {
        1: "N",
        2: (12.0, 58.0, 18.0),
        3: "E",
        4: (77.0, 35.0, 40.0),
    }
    raw = exif.tobytes()
    assert len(raw) > 65_533
    return raw


def _tag_inv(values: dict, names: dict) -> list[dict]:
    return [
        {"tag_id": int(k), "tag_name": names.get(int(k), f"Unknown_{k}"), "value": _metadata_json_value(v)}
        for k, v in sorted(values.items(), key=lambda kv: int(kv[0]))
    ]


def test_hr101_oversized_exif_and_xmp_jpeg_annotation_preserves_gps_and_interop_without_export_error(tmp_path: Path, monkeypatch) -> None:
    oversized_exif = _build_oversized_exif_bytes()
    oversized_xmp = b"<x:xmpmeta>" + (b"A" * 70_000) + b"</x:xmpmeta>"

    # 1. Direct _fit_exif_for_jpeg_segment compacts >70 KiB EXIF to <=65,533 bytes while preserving Make/Model, InteropIFD & GPS
    fitted, trimmed, dropped = _fit_exif_for_jpeg_segment(oversized_exif)
    assert trimmed is True
    assert 37500 in dropped
    assert 0 < len(fitted) <= 65_533
    chk = Image.Exif()
    chk.load(fitted)
    assert chk.get(271) == "DJI" and chk.get(272) == "M30T"
    assert dict(chk.get_ifd(34853))[1] == "N"
    assert dict(chk.get_ifd(40965)).get(1) == "R98"

    # 2. Full _render_annotated_image() with >70 KiB EXIF (incl. InteropIFD + GPSIFD) and >70 KiB XMP succeeds cleanly!
    src_jpg = tmp_path / "DJI_0001_T.jpg"
    Image.new("RGB", (640, 512), (90, 40, 130)).save(src_jpg, format="JPEG", quality=92)
    base_meta = _read_embedded_image_metadata(src_jpg)
    src_parsed = Image.Exif()
    src_parsed.load(oversized_exif)
    gps_ifd = dict(src_parsed.get_ifd(34853))
    exif_ifd = dict(src_parsed.get_ifd(34665))
    interop_ifd = dict(src_parsed.get_ifd(40965))
    injected_meta = {
        **base_meta,
        "exif_bytes": oversized_exif,
        "exif_tags": _tag_inv(dict(src_parsed.items()), ExifTags.TAGS),
        "exif_ifd_tags": _tag_inv(exif_ifd, ExifTags.TAGS),
        "interop_tags": _tag_inv(interop_ifd, ExifTags.TAGS),
        "gps_tags": _tag_inv(gps_ifd, ExifTags.GPSTAGS),
        "gps_decimal": _gps_decimal(gps_ifd),
        "xmp_bytes": oversized_xmp,
    }
    orig_read_meta = _read_embedded_image_metadata

    def _patched_read_meta(p: Path):
        if p.resolve() == src_jpg.resolve():
            return injected_meta
        return orig_read_meta(p)

    monkeypatch.setattr("thermoai.export._read_embedded_image_metadata", _patched_read_meta)
    out_jpg = tmp_path / "annotated.jpg"
    det_row = {
        "detection_id": "det-exif-1",
        "class_index": 1,
        "confidence": 0.92,
        "review_status": "needs_review",
        "polygon_px": [[100.0, 100.0], [180.0, 100.0], [180.0, 160.0], [100.0, 160.0]],
    }
    meta_out = _render_annotated_image(src_jpg, [det_row], load_class_map(), out_jpg)
    assert out_jpg.is_file()
    assert meta_out["exif_embedded_in_annotated_image"] is True
    assert meta_out["exif_oversized_blobs_trimmed"] is True
    assert meta_out["xmp_omitted_oversized_for_jpeg"] is True
    assert meta_out["gps_embedded_in_annotated_image"] is True
    assert meta_out["metadata_inventory"]["annotated"]["interop_tags"] == injected_meta["interop_tags"]

    # 3. render_single_issue_marked_jpeg with oversized cached EXIF does not crash Pillow!
    cache = {str(src_jpg.resolve()): (Image.new("RGB", (640, 512), (80, 40, 120)), oversized_exif)}
    marked_bytes = render_single_issue_marked_jpeg(
        src_jpg,
        {"detection_id": "det-exif-1", "class_index": 1, "marker_px": [140.0, 130.0]},
        load_class_map(),
        rgb_cache=cache,
        crop_to_strip=False,
    )
    assert marked_bytes[:2] == b"\xff\xd8"


def test_hr101_ortho_zip_attaches_issue_crops_and_marked_nearest_raw_not_full_orthomosaic(tmp_path: Path) -> None:
    ortho_img = tmp_path / "site_ortho.png"
    raw_near_1 = tmp_path / "DJI_0101_T.jpg"
    raw_near_2 = tmp_path / "DJI_0102_T.jpg"
    Image.new("RGB", (512, 512), (60, 60, 120)).save(ortho_img)
    Image.new("RGB", (640, 512), (100, 50, 40)).save(raw_near_1, format="JPEG")
    Image.new("RGB", (640, 512), (90, 60, 50)).save(raw_near_2, format="JPEG")

    asset = {
        "asset_id": "ortho-1",
        "run_id": "run-101",
        "asset_path": str(ortho_img),
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": [0.05, 0.0, 500000.0, 0.0, -0.05, 1435000.0],
        "width": 512,
        "height": 512,
        "detections": [{
            "id": "det-issue-1",
            "class_index": 1,
            "confidence": 0.91,
            "polygon": [[100.0, 100.0], [160.0, 100.0], [160.0, 150.0], [100.0, 150.0]],
            "nearest_raw_images": [str(raw_near_1), str(raw_near_2)],
            "raw_image_markers": [
                {"image_path": str(raw_near_1), "image_name": raw_near_1.name, "marker_px": [320.0, 240.0], "inside_frame": True},
                {"image_path": str(raw_near_2), "image_name": raw_near_2.name, "marker_px": [290.0, 260.0], "inside_frame": True},
            ],
        }],
    }
    out_zip = tmp_path / "exports" / "site_ortho_detections.zip"
    res = create_orthomosaic_detection_zip([asset], output_path=out_zip, archive_root_name="site_ortho")

    assert res["nearest_raw_marked_count"] == 2
    with zipfile.ZipFile(out_zip, "r") as zf:
        names = zf.namelist()
        assert not any("/overviews/" in n for n in names)
        assert any("/crops/" in n for n in names)
        assert any("/issue_images/" in n for n in names)
        near_entries = [n for n in names if "/nearest_raw_images/" in n]
        assert len(near_entries) == 2
        assert any("DJI_0101_T" in n for n in near_entries)
        assert any("DJI_0102_T" in n for n in near_entries)
        man = json.loads(zf.read("site_ortho/manifest.json").decode("utf-8"))
        assert man["overview_count"] == 0
        assert man["crop_count"] == 1
        assert man["nearest_raw_marked_count"] == 2
        csv_txt = zf.read("site_ortho/detections_summary.csv").decode("utf-8")
        assert "nearest_raw_marked_images" in csv_txt and "DJI_0101_T" in csv_txt


def test_hr103_post_change_audit_guards_batch_export_rbac_and_dedup_coverage() -> None:
    root = Path(__file__).resolve().parents[1]
    assert required_role_for_request("GET", "/api/v1/train/scheduler/status") == "operator"
    assert required_role_for_request("POST", "/api/v1/train/scheduler/start") == "operator"

    bdc_src = (root / "thermoai/batch_detect_compare.py").read_text(encoding="utf-8")
    assert "include_overview=False" in bdc_src
    assert "include_overview=(not fast_batch_export)" not in bdc_src

    api_src = (root / "thermoai/api.py").read_text(encoding="utf-8")
    assert api_src.count("list_deduplicated_review_dataset_yamls(") >= 3
