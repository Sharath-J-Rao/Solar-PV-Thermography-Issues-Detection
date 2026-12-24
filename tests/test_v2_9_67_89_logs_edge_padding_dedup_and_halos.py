"""Regression guards for v2.9.67.89 (cp0055):
1. HR-89-SCAN-SKIP-DUPLICATES: prepare_virtual_dataset skips duplicate folders and duplicate content images
   (across train/val and within splits) instead of halting the entire Scan & Prepare run.
2. HR-89-EDGE-CROP-PADDING: Overhanging edge crops in NegativeSampleStore.clip_region,
   export_excluded_detection_crops, vlm_review.encode_crop_jpeg_bytes, inference._open_asset_window_reader,
   and edge-touching manual OBBs in annotation.py pad/clamp cleanly without failing.
3. HR-89-HUMAN-JOB-LOGS & HR-89-REVIEW-ZOOMOUT-HALO: Human-readable Make Data logs, /jobs/{job_id}/log
   summary formatting, zoomed-out Review Map halo rings, and Showing X/Y badge contracts.
"""
from __future__ import annotations

from pathlib import Path
import numpy as np
import pytest
from PIL import Image
import yaml

from thermoai.config import canonical_class_entries
from thermoai.inference import InferenceError, _open_asset_window_reader
from thermoai.ingest import inspect_asset
from thermoai.negative_samples import (
    NegativeSampleStore,
    _expand_edge_crop_box,
    _validate_crop_bounds,
    export_excluded_detection_crops,
)
from thermoai.training import prepare_virtual_dataset
from thermoai.vlm_review import encode_crop_jpeg_bytes, padded_crop_bounds


def test_scan_prepare_skips_duplicate_folders_and_images_without_stopping(tmp_path: Path) -> None:
    root = tmp_path / "Training_Data"
    names = [c["name"] for c in canonical_class_entries()]

    site_a = root / "site_a"
    site_b = root / "site_b"
    site_dup_path = root / "site_dup_path"
    for d in (site_a, site_b, site_dup_path):
        (d / "images").mkdir(parents=True)
        (d / "labels").mkdir(parents=True)
    for d in (site_a, site_b):
        (d / "data.yaml").write_text(
            yaml.safe_dump({"path": d.as_posix(), "train": "images", "val": "images", "nc": len(names), "names": names}),
            encoding="utf-8",
        )
    (site_dup_path / "data.yaml").write_text(
        yaml.safe_dump({"path": site_a.as_posix(), "train": "images", "val": "images", "nc": len(names), "names": names}),
        encoding="utf-8",
    )

    shared_arr = np.full((64, 64, 3), 123, dtype=np.uint8)
    for idx in range(4):
        arr = shared_arr.copy()
        arr[0, 0, 0] = idx * 30
        Image.fromarray(arr).save(site_a / "images" / f"tile_{idx}.png")
        (site_a / "labels" / f"tile_{idx}.txt").write_text("1 0.1 0.1 0.4 0.1 0.4 0.4 0.1 0.4\n", encoding="utf-8")
        Image.fromarray(arr).save(site_b / "images" / f"copy_{idx}.png")
        (site_b / "labels" / f"copy_{idx}.txt").write_text("1 0.1 0.1 0.4 0.1 0.4 0.4 0.1 0.4\n", encoding="utf-8")

    for u in range(3):
        u_arr = np.full((64, 64, 3), 200 + u * 10, dtype=np.uint8)
        Image.fromarray(u_arr).save(site_b / "images" / f"uniq_{u}.png")
        (site_b / "labels" / f"uniq_{u}.txt").write_text("1 0.2 0.2 0.5 0.2 0.5 0.5 0.2 0.5\n", encoding="utf-8")

    res = prepare_virtual_dataset(root, tmp_path / "cache", validation_fraction=0.3, seed=42, split_strategy="source_folder")
    assert res["train_images"] >= 1 and res["val_images"] >= 1
    assert res["duplicate_images_skipped"] >= 4
    assert len(res["skipped_duplicate_folders"]) == 1


def test_edge_crop_zero_padding_across_negative_samples_inference_and_vlm(tmp_path: Path) -> None:
    img_p = tmp_path / "edge_frame.png"
    Image.fromarray(np.full((100, 100, 3), 180, dtype=np.uint8)).save(img_p)

    ns_store = NegativeSampleStore(tmp_path / "neg_store.json")
    clip_res = ns_store.clip_region(str(img_p), x=-10, y=-10, width=40, height=40, category="ground")
    assert len(clip_res["saved_images"]) == 1
    with Image.open(clip_res["saved_images"][0]["path"]) as clipped_im:
        assert clipped_im.size == (40, 40)
        arr_c = np.asarray(clipped_im)
        assert arr_c[0, 0, 0] == 0 and arr_c[20, 20, 0] == 180

    with pytest.raises(ValueError, match="does not overlap"):
        _validate_crop_bounds(200, 200, 40, 40, 100, 100)

    corner_rec = {
        "id": "det-edge-001", "asset_path": str(img_p), "excluded": True,
        "excluded_at": "2026-12-22T00:00:00Z", "review_status": "rejected", "notes": "edge fp",
        "geometry": {"polygon": [[0, 0], [4, 0], [4, 4], [0, 4]], "coordinate_space": "image_pixels"},
    }
    hn_res = export_excluded_detection_crops([corner_rec], tmp_path / "hn_out", run_id="r1", module_type="poly")
    assert hn_res["exported_count"] == 1 and hn_res["skipped_count"] == 0
    with Image.open(Path(hn_res["output_dir"]) / hn_res["exported"][0]["crop"]) as hn_im:
        assert hn_im.width >= 16 and hn_im.height >= 16

    l_i, t_i, r_i, b_i = _expand_edge_crop_box([30, 60], [30, 60], 8, 8, 100, 100, min_side=16)
    assert [l_i, t_i, r_i - l_i, b_i - t_i] == [22, 22, 46, 46]

    cb = padded_crop_bounds([[2, 3], [22, 3], [22, 13], [2, 13]], 100, 100)
    assert (cb.left, cb.top, cb.right, cb.bottom) == (0, 1, 26, 15)
    vlm_bytes, _vb = encode_crop_jpeg_bytes(img_p, {"polygon": [[0, 0], [3, 0], [3, 3], [0, 3]]})
    assert len(vlm_bytes) > 100

    info = inspect_asset(img_p, calculate_hash=False)
    with _open_asset_window_reader(img_p, info) as (rw, _vr):
        arr_w, val_w = rw(80, 80, 40, 40)
        assert arr_w.shape[:2] == (40, 40) and val_w.shape == (40, 40)
        assert bool(val_w[0, 0]) is True and bool(val_w[39, 39]) is False
        with pytest.raises(InferenceError):
            rw(200, 200, 40, 40)


def test_ui_and_api_log_and_zoomout_halo_contracts() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    api_src = (root / "thermoai" / "api.py").read_text(encoding="utf-8")
    for marker in ("function formatMakeDataLog", "Show Log", "Raw JSON", "Failed folders:", "Skipped folders:", "const showHalo = screenMax < 10", "Showing ${visCount}/${detections.length}"):
        assert marker in html
    assert "HR-89-HUMAN-JOB-LOGS" in api_src
    assert "--- Make Data Summary" in api_src
