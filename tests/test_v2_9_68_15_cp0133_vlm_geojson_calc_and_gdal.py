"""Regression guards for v2.9.68.15 (cp0133) — VLM-02/03 Auto VLM->GeoJSON, CALC-02/03, RAD-02 & SEC-03."""
from __future__ import annotations

import math
from contextlib import closing
from pathlib import Path

from shapely.geometry import box

from thermoai.dataset_builder import _components_for_tile
from thermoai.defect_stitching import circular_mean_axis_rad
from thermoai.export import build_inference_geojson
from thermoai.filesystem import canonical_image_key
from thermoai.inference import SAFE_RASTERIO_DRIVERS, _fast_gdal_env, _safe_rasterio_open
from thermoai.inference_job_runner import run_automated_vlm_review_on_assets
from thermoai.schemas import DetectRequest
from thermoai.store import SQLiteStore


def test_vlm02_vlm03_auto_vlm_review_preserves_original_class_and_exports_geojson() -> None:
    req = DetectRequest(asset_path="/site/ortho.tif")
    assert req.auto_vlm_review is True
    assert req.auto_vlm_gate_mode == "smart"
    assert req.auto_vlm_min_apply_conf == 0.80
    assert req.enable_yoloe_pass2 is False

    assets = [{
        "asset_id": "a1",
        "asset_name": "ortho.tif",
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": [0.05, 0.0, 500000.0, 0.0, -0.05, 1400000.0],
        "width": 1000,
        "height": 1000,
        "detections": [
            {
                "id": "det-1",
                "class_index": 1,
                "class_name": "hotspot",
                "confidence": 0.42,
                "polygon": [[10, 10], [30, 10], [30, 30], [10, 30]],
                "review_status": "needs_review",
            },
            {
                "id": "det-2",
                "class_index": 1,
                "class_name": "hotspot",
                "confidence": 0.31,
                "polygon": [[100, 100], [120, 100], [120, 120], [100, 120]],
                "review_status": "needs_review",
            },
        ],
    }]

    def _mock_vlm(_asset, det):
        if det["id"] == "det-1":
            return {"vlm_action": "reclassified", "target_class_index": 2, "confidence": 0.91, "model": "gemini-3.5-flash-lite", "rationale": "Full substring bypass diode active"}
        return {"vlm_action": "rejected_fp", "confidence": 0.95, "model": "gemini-3.5-flash-lite", "rationale": "Specular sun glare"}

    summary = run_automated_vlm_review_on_assets(assets, vlm_verifier_fn=_mock_vlm)
    assert summary["reviewed"] == 2
    assert summary["reclassified"] == 1
    assert summary["rejected_fp"] == 1

    d1, d2 = assets[0]["detections"]
    assert d1["yolo_original_class_index"] == 1
    assert d1["yolo_original_class_name"] == "hotspot"
    assert d1["class_index"] == 2
    assert d1["vlm_changed"] is True
    assert d1["vlm_action"] == "reclassified"
    assert d1["review_status"] == "vlm_auto_reclassified"
    assert d2["excluded"] is True and d2["review_status"] == "rejected"

    gj = build_inference_geojson(assets)
    assert len(gj["features"]) == 1, "Rejected glare FP must be excluded from GeoJSON by default"
    props = gj["features"][0]["properties"]
    assert props["yolo_original_class_index"] == 1
    assert props["yolo_original_class_name"] == "hotspot"
    assert props["vlm_reviewed"] is True
    assert props["vlm_changed"] is True
    assert props["vlm_action"] == "reclassified"
    assert "hotspot ->" in props["vlm_change_summary"]
    assert props["vlm_model"] == "gemini-3.5-flash-lite"


def test_store_vlm_audit_columns_idempotent(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "app.sqlite3")
    with closing(store.connect()) as conn:
        cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(detections)").fetchall()}
    for col in ("yolo_original_class_index", "yolo_original_class_name", "vlm_reviewed", "vlm_changed", "vlm_action", "vlm_change_summary", "vlm_confidence", "vlm_model", "vlm_rationale"):
        assert col in cols
    store.close_pooled_connections()


def test_calc02_calc03_rad02_and_sec03_guards(tmp_path: Path) -> None:
    mean_ang = circular_mean_axis_rad([math.radians(89.0), math.radians(-89.0)])
    assert abs(mean_ang - (math.pi / 2.0)) < 1e-6, f"Expected pi/2, got {math.degrees(mean_ang):.2f} deg"

    tile_box = box(0.0, 0.0, 512.0, 512.0)
    edge_poly = box(-1.0, 20.0, 40.0, 60.0)
    parts, unsafe = _components_for_tile(
        edge_poly, "hotspot", tile_box,
        min_area_px=16.0, source_width=512, source_height=512,
    )
    assert unsafe is False and len(parts) == 1

    real_img = tmp_path / "Tile_01.PNG"
    real_img.write_bytes(b"PNG")
    link_img = tmp_path / "link_tile.png"
    link_img.symlink_to(real_img)
    assert canonical_image_key(real_img) == canonical_image_key(link_img)
    assert "\\" not in canonical_image_key(real_img)

    seen_env: dict = {}
    seen_open: dict = {}
    class _DummyEnv:
        def __init__(self, **kw):
            seen_env.update(kw)
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
    class _DummyRasterio:
        Env = _DummyEnv
        @staticmethod
        def open(path, **kw):
            seen_open["path"] = path
            seen_open["kw"] = kw
            return _DummyEnv()
    with _fast_gdal_env(_DummyRasterio), _safe_rasterio_open(_DummyRasterio, "sample.tif"):
        pass
    assert seen_env.get("GDAL_SKIP") == "VRT,DOD,HTTP"
    assert tuple(seen_open["kw"]["allowed_drivers"]) == SAFE_RASTERIO_DRIVERS
