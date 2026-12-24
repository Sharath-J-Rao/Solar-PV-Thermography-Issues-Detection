"""Behavioral regression tests for v2.9.67.61 (cp0027) — Live Detection/Batch Log Window & HR-P1 Registration."""
from __future__ import annotations

import json
from pathlib import Path
import cv2
import numpy as np
from PIL import Image

from thermoai.inference import project_ortho_box_to_nearest_raw_frames
from thermoai.live_process_log import build_live_detection_and_batch_log
from thermoai.plugins.raw_frame_registration import (
    OrthomosaicRegistrar,
    _detect_exterior_nodata_mask,
    _estimate_homography_from_pairs,
    _extract_sift_features,
    _match_homography,
    _rotate_rgb_cardinal,
)
from thermoai.store import SQLiteStore


def _synthetic_pv_array_mosaic(width: int = 560, height: int = 560, seed: int = 2027) -> np.ndarray:
    rng = np.random.default_rng(seed)
    ortho = rng.integers(50, 170, size=(height, width, 3), dtype=np.uint8)
    ortho = cv2.GaussianBlur(ortho, (5, 5), 1.0)
    for r_idx, r_y in enumerate(range(36, height - 40, 40)):
        cv2.rectangle(ortho, (28, r_y), (width - 28, r_y + 24), (225, 185, 115), 2)
        for c_x in range(44, width - 36, 26):
            cv2.line(ortho, (c_x, r_y), (c_x, r_y + 24), (75, 95, 135), 1)
        marker_x = 42 + ((r_idx * 73) % (width - 110))
        cv2.circle(ortho, (marker_x, r_y + 12), 6, (250, 240, 210), -1)
    for _ in range(32):
        cx = int(rng.integers(32, width - 32))
        cy = int(rng.integers(32, height - 32))
        cv2.circle(ortho, (cx, cy), int(rng.integers(4, 10)), (245, 235, 220), -1)
    return ortho


def test_live_detection_and_batch_log_aggregator_and_ui_wiring(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "detect-live-log-window" in html
    assert "batch-live-log-window" in html
    assert 'renderLiveLogWindow("detect")' in html
    assert 'renderLiveLogWindow("batch")' in html
    assert "/api/v1/detect/live-log" in html
    assert "React.Fragment" not in html

    ds_src = (root / "thermoai/routes/detection_status.py").read_text(encoding="utf-8")
    # Ensure /api/v1/detect/live-log is registered BEFORE /api/v1/detect/{job_id}
    assert ds_src.index('"/api/v1/detect/live-log"') < ds_src.index('"/api/v1/detect/{job_id}"')

    app_home = tmp_path / "app_home"
    (app_home / "logs" / "inference_workers").mkdir(parents=True)
    (app_home / "logs" / "inference_workers" / "worker_01.log").write_text(
        "2026-12-21 09:30:01 INFO Loaded YOLO26m-OBB weights on CUDA:0\n"
        "2026-12-21 09:30:04 INFO TileBatchSize=32 active\n",
        encoding="utf-8",
    )
    store = SQLiteStore(app_home / "hr.sqlite3")
    pid = store.ensure_default_project()["id"]

    # 1. Single Detection live log stream
    rid_det = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon", "asset_path": "/data/ortho_1.tif"})
    jid_det = "job-single-det-61"
    store.create_job(jid_det, pid, rid_det, "inference", {"mode": "orthomosaic_only"})
    store.update_job(
        jid_det,
        status="running",
        phase="tiling",
        message="Running SAHI orthomosaic tile batch",
        progress={"message": "Processed 32 of 64 tiles", "tile_current": 32, "tile_total": 64},
    )

    det_log = build_live_detection_and_batch_log(
        store=store, app_home=app_home, job_id=jid_det, scope="detect", source="all", tail=80
    )
    assert det_log["ok"] is True and det_log["active"] is True and det_log["scope"] == "detect"
    assert "Detection Job job-single-d" in det_log["content"]
    assert "tile 32/64" in det_log["content"]
    assert "TileBatchSize=32 active" in det_log["content"]

    # 2. Batch Process live log stream across multiple site jobs
    rid_b1 = store.create_run(pid, "ortho_only", {"batch_id": "batch-61demo", "asset_path": "/data/11A101.tif"})
    jid_b1 = "job-batch-site-1"
    store.create_job(jid_b1, pid, rid_b1, "inference", {"batch_id": "batch-61demo"})
    store.update_job(
        jid_b1,
        status="completed",
        phase="completed",
        message="Inference & GeoJSON compare completed (14 active · 11 matched · +3 missed).",
        result={"detection_count": 14, "batch_geojson_compare_summary": {"matched_count": 11, "imported_missed_count": 3}},
    )

    rid_b2 = store.create_run(pid, "ortho_only", {"batch_id": "batch-61demo", "asset_path": "/data/11B104.tif"})
    jid_b2 = "job-batch-site-2"
    store.create_job(jid_b2, pid, rid_b2, "inference", {"batch_id": "batch-61demo"})
    store.update_job(
        jid_b2,
        status="running",
        phase="running",
        message="Processed 18 of 42 orthomosaic tiles.",
        progress={"message": "Processed 18 of 42 orthomosaic tiles.", "tile_current": 18, "tile_total": 42},
    )

    batches_dir = app_home / "projects" / pid / "batch_jobs"
    batches_dir.mkdir(parents=True, exist_ok=True)
    (batches_dir / "batch-61demo.json").write_text(
        json.dumps({
            "batch_id": "batch-61demo",
            "project_id": pid,
            "source_root": "/data/sites",
            "sites": [
                {"site_index": 1, "tif_name": "11A101.tif", "job_id": jid_b1, "run_id": rid_b1},
                {"site_index": 2, "tif_name": "11B104.tif", "job_id": jid_b2, "run_id": rid_b2},
            ],
        }),
        encoding="utf-8",
    )

    batch_log = build_live_detection_and_batch_log(
        store=store, app_home=app_home, batch_id="batch-61demo", scope="batch", source="all", tail=120
    )
    assert batch_log["ok"] is True and batch_log["active"] is True and batch_log["scope"] == "batch"
    assert "Batch Process batch-61demo (RUNNING)" in batch_log["content"]
    assert "1/2 completed · 1 running" in batch_log["content"]
    assert "14 active detections · 11 GeoJSON matched · +3 missed auto-added" in batch_log["content"]
    assert "[Site 2/2 11B104.tif]" in batch_log["content"]
    assert "tile 18/42" in batch_log["content"]


def test_nodata_cutline_mask_prevents_perimeter_sift_starvation() -> None:
    mosaic = _synthetic_pv_array_mosaic(520, 520, seed=11)
    ortho_edge = mosaic.copy()
    yy, xx = np.ogrid[:520, :520]
    nodata_region = (xx + yy) < 340
    ortho_edge[nodata_region] = 0

    mask = _detect_exterior_nodata_mask(ortho_edge)
    assert mask is not None
    _gray, kps, descs = _extract_sift_features(ortho_edge)
    assert descs is not None and len(kps) >= 50
    for kp in kps:
        kx, ky = int(round(kp.pt[0])), int(round(kp.pt[1]))
        assert not nodata_region[ky, kx], f"SIFT keypoint leaked onto artificial nodata cutline at ({kx}, {ky})"

    x0, y0, rw, rh = 190, 190, 260, 220
    raw_edge = mosaic[y0:y0 + rh, x0:x0 + rw].copy()
    H, meta = _match_homography(raw_edge, ortho_edge)
    assert H is not None, f"Perimeter frame failed registration against nodata-bordered ortho: {meta}"
    corners = np.float32([[[0, 0]], [[rw - 1, 0]], [[rw - 1, rh - 1]], [[0, rh - 1]]])
    mapped = cv2.perspectiveTransform(corners, H).reshape(4, 2)
    expected = np.float32([[x0, y0], [x0 + rw - 1, y0], [x0 + rw - 1, y0 + rh - 1], [x0, y0 + rh - 1]])
    assert float(np.linalg.norm(mapped - expected, axis=1).max()) < 1.2


def test_structural_gradient_ncc_rejects_invertible_aliased_homography(monkeypatch) -> None:
    monkeypatch.setenv("SOLARPV_STRICT_GRADIENT_NCC", "1")
    mosaic = _synthetic_pv_array_mosaic(560, 560, seed=42)
    raw_crop = mosaic[80:280, 80:320].copy()

    rng = np.random.default_rng(99)
    pts_raw = np.column_stack([rng.uniform(20, 220, 36), rng.uniform(20, 180, 36)]).astype(np.float32)

    pts_true = pts_raw + np.array([80.0, 80.0], dtype=np.float32)
    H_true, meta_true = _estimate_homography_from_pairs(raw_crop, pts_raw, pts_true, ortho_rgb=mosaic)
    assert H_true is not None
    assert meta_true["reversibility_max_error_px"] is not None and meta_true["reversibility_max_error_px"] < 1e-2
    assert meta_true["structural_gradient_ncc"] is not None and meta_true["structural_gradient_ncc"] > 0.70

    pts_aliased = pts_raw + np.array([295.0, 263.0], dtype=np.float32)
    H_bad, meta_bad = _estimate_homography_from_pairs(raw_crop, pts_raw, pts_aliased, ortho_rgb=mosaic)
    assert H_bad is None, f"Expected aliased wrong-row homography to be rejected, got: {meta_bad}"
    assert meta_bad["reversibility_max_error_px"] is not None and meta_bad["reversibility_max_error_px"] < 1e-2
    assert any("structural_gradient_ncc=" in fc for fc in meta_bad.get("failed_checks", []))


def test_yaw_prioritized_180deg_return_pass_and_multiframe_support_hull(tmp_path: Path) -> None:
    mosaic = _synthetic_pv_array_mosaic(520, 520, seed=77)
    x0, y0, rw, rh = 120, 140, 260, 200
    raw_180 = _rotate_rgb_cardinal(mosaic[y0:y0 + rh, x0:x0 + rw].copy(), 180)

    H, meta = _match_homography(raw_180, mosaic, yaw_hint_deg=-179.4)
    assert H is not None
    assert meta["cardinal_rotation_deg"] == 180
    assert meta["fallback_chain"] == ["SIFT-rot180"]

    ortho_box = [[100.0, 100.0], [140.0, 100.0], [140.0, 140.0], [100.0, 140.0]]
    frames = [
        {
            "image_path": "/flight/DJI_0001.JPG",
            "width": 640,
            "height": 512,
            "homography": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            "absolute_anchor_verified": False,
        },
        {
            "image_path": "/flight/DJI_0002.JPG",
            "width": 640,
            "height": 512,
            "homography": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            "absolute_anchor_verified": True,
            "support_polygon": [[420.0, 340.0], [620.0, 340.0], [620.0, 500.0], [420.0, 500.0]],
            "median_reprojection_error_px": 0.4,
        },
        {
            "image_path": "/flight/DJI_0003.JPG",
            "width": 640,
            "height": 512,
            "homography": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            "absolute_anchor_verified": True,
            "support_polygon": [[40.0, 40.0], [480.0, 40.0], [480.0, 420.0], [40.0, 420.0]],
            "median_reprojection_error_px": 0.6,
        },
    ]
    paths, markers = project_ortho_box_to_nearest_raw_frames(ortho_box, frames, top_k=4)
    assert "/flight/DJI_0001.JPG" not in paths
    assert markers[0]["image_name"] == "DJI_0003.JPG"
    assert markers[0]["inside_frame"] is True and markers[0]["inside_support_hull"] is True
    m_b = next(m for m in markers if m["image_name"] == "DJI_0002.JPG")
    assert m_b["inside_support_hull"] is False and m_b["inside_frame"] is False

    root = Path(__file__).resolve().parents[1]
    md_src = (root / "thermoai/missed_diagnostics.py").read_text(encoding="utf-8")
    assert ("RawFrame" + "Registrar") not in md_src
    assert "with OrthomosaicRegistrar(" in md_src

    jpg_p = tmp_path / "DJI_0899.JPG"
    Image.new("RGB", (640, 512), (90, 120, 140)).save(jpg_p, format="JPEG")
    rgb, w, h, sx, sy = OrthomosaicRegistrar._read_raw(jpg_p, max_dim=320)
    assert (w, h) == (640, 512) and rgb.shape == (256, 320, 3)
