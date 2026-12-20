"""Regression tests for SolarPV v2.9.59:
- Detect & Review 'Batch Folder' tab UI wiring + recursive orthomosaic/GeoJSON pair discovery
  + end-to-end batch detection, GeoJSON comparison, and automatic missed-issue insertion
- Settings full-width path CSS (.prm.prm-path) + Complete Application Data & Storage Folder Map
  (`build_application_folder_map`) listing all active data/model/training/export/cache/log paths without truncation
- Cycle 9 pure-Python `tile_affine` fallback in `thermoai/tiling.py`.
"""
from __future__ import annotations

import json
from pathlib import Path


def test_ui_exposes_batch_folder_detect_tab_and_extended_settings_folder_map() -> None:
    from thermoai import __version__
    from thermoai.auth import required_role_for_request
    from thermoai.tiling import TileWindow, tile_affine

    assert __version__ == "2.9.67.22"
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")

    # 1. Detect & Review 4th left tab: Batch Folder
    assert 'id="detLeftTabBatch"' in html
    assert 'id="detLeftPaneBatch"' in html
    assert 'id="batchDetectSourceRoot"' in html
    assert "previewBatchDetectPairs()" in html
    assert "runBatchFolderDetectAndCompare()" in html
    assert "/api/v1/detect/discover-batch-pairs" in html

    # 2. Settings extended full-width path rows & complete Folder Map below Folder Paths
    assert ".prm.prm-path{grid-template-columns:minmax(180px,230px) minmax(0,1fr)" in html
    assert "word-break:break-all;overflow-wrap:anywhere;white-space:pre-wrap" in html
    assert 'id="settingsFolderMapPanel"' in html
    assert "loadApplicationFolderMap()" in html
    assert "/api/v1/system/folder-map" in html
    assert "Application data &amp; environment folder" in html
    assert "changeApplicationFolder()" in html

    # 3. Hosted RBAC protects server filesystem map as admin-only
    assert required_role_for_request("GET", "/api/v1/system/folder-map") == "admin"
    assert required_role_for_request("POST", "/api/v1/system/open-folder") == "admin"

    # 4. Pure-Python tile_affine works without optional `affine` package
    win = TileWindow("r0000_c0001", 100, 200, 512, 512, 512, 512, 0, 0)
    ta = tile_affine((0.1, 0.0, 500000.0, 0.0, -0.1, 1500000.0), win)
    assert abs(float(ta.c) - 500010.0) < 1e-6
    assert abs(float(ta.f) - 1499980.0) < 1e-6


def test_batch_folder_detect_and_compare_auto_adds_only_missed_geojson_issues(tmp_path: Path) -> None:
    import contextlib
    import numpy as np
    import tifffile
    from pyproj import CRS
    from thermoai.batch_detect_compare import (
        discover_batch_detect_pairs,
        run_batch_folder_detect_and_compare,
    )
    from thermoai.georeference import write_png_georeference
    from thermoai.obb import OBBDetection
    from thermoai.store import SQLiteStore

    app_home = tmp_path / "app_home"
    app_home.mkdir(parents=True)
    store = SQLiteStore(app_home / "data" / "app.sqlite3")

    batch_root = tmp_path / "incoming_batch"
    utm_wkt = CRS.from_epsg(32643).to_wkt()
    transform = [0.10, 0.0, 500000.0, 0.0, -0.10, 1500000.0]

    for site_dir, stem_name, second_cls in (
        (batch_root / "poly" / "site_alpha", "alpha_ortho", "vegetation"),
        (batch_root / "thin_film" / "site_beta", "beta_ortho", "vegetation"),
    ):
        site_dir.mkdir(parents=True, exist_ok=True)
        tif_file = site_dir / f"{stem_name}.tif"
        synth_img = np.full((400, 600, 3), 115, dtype=np.uint8)
        synth_img[::16, :, :] = 95
        synth_img[50:90, 50:80] = (240, 210, 175)
        synth_img[200:240, 300:340] = (235, 205, 170)
        tifffile.imwrite(tif_file, synth_img)
        write_png_georeference(tif_file, transform, utm_wkt, 0, 0)
        geo_doc = {
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
            "features": [
                {
                    # Issue A at pixel (50..80, 50..90) -> ALREADY DETECTED by model
                    "type": "Feature",
                    "properties": {"class_name": "module_failure"},
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[500005.0, 1499995.0], [500008.0, 1499995.0], [500008.0, 1499991.0], [500005.0, 1499991.0], [500005.0, 1499995.0]]],
                    },
                },
                {
                    # Issue B at pixel (300..340, 200..240) -> MISSED by model -> AUTO-ADDED!
                    "type": "Feature",
                    "properties": {"class_name": second_cls},
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[500030.0, 1499980.0], [500034.0, 1499980.0], [500034.0, 1499976.0], [500030.0, 1499976.0], [500030.0, 1499980.0]]],
                    },
                },
            ],
        }
        (site_dir / f"{stem_name}.geojson").write_text(json.dumps(geo_doc), encoding="utf-8")

    disc = discover_batch_detect_pairs(batch_root)
    assert disc["pair_count"] == 2
    by_tech = {p["module_type"]: p for p in disc["pairs"]}
    assert set(by_tech) == {"crystalline_silicon", "thin_film"}

    try:
        import rasterio  # noqa: F401
        has_rasterio = True
    except ImportError:
        has_rasterio = False

    if not has_rasterio:
        import thermoai.annotation as ann_mod
        import thermoai.inference as inf_mod
        from thermoai.ingest import AssetInspection

        orig_inf_inspect = inf_mod.inspect_asset
        orig_inf_reader = inf_mod._open_asset_window_reader
        orig_ann_inspect = ann_mod._inspect

        def _fake_inspect(p, calculate_hash=False):
            arr = tifffile.imread(str(p))
            return AssetInspection(
                path=str(Path(p).resolve()), sha256="deadbeef", kind="raster", media_type="image/tiff",
                width=int(arr.shape[1]), height=int(arr.shape[0]), band_count=3, dtypes=("uint8", "uint8", "uint8"),
                crs="EPSG:32643", transform=tuple(transform), nodata=(None, None, None),
                calibration_state="relative_only", adapter_name="tifffile_stub", crs_wkt=utm_wkt,
            )

        @contextlib.contextmanager
        def _fake_reader(p, info, model_profile=None):
            arr = tifffile.imread(str(p))
            chw = np.transpose(arr, (2, 0, 1))
            def _read_win(x0, y0, w, h):
                sub = chw[:, y0:y0+h, x0:x0+w]
                return sub, np.ones((sub.shape[1], sub.shape[2]), dtype=bool)
            yield _read_win, None

        inf_mod.inspect_asset = _fake_inspect
        inf_mod._open_asset_window_reader = _fake_reader
        ann_mod._inspect = lambda p: _fake_inspect(p)

    try:
        def _fake_detector(_tile_rgb):
            return [OBBDetection(((50.0, 50.0), (80.0, 50.0), (80.0, 90.0), (50.0, 90.0)), 0.91, 3)]

        batch_res = run_batch_folder_detect_and_compare(
            store=store,
            app_home=app_home,
            source_root=batch_root,
            detector_fn=_fake_detector,
        )
    finally:
        if not has_rasterio:
            inf_mod.inspect_asset = orig_inf_inspect
            inf_mod._open_asset_window_reader = orig_inf_reader
            ann_mod._inspect = orig_ann_inspect

    assert batch_res["status"] == "completed"
    assert batch_res["sites_processed"] == 2
    assert batch_res["total_model_detected"] == 2
    assert batch_res["total_matched_in_geojson"] == 2
    assert batch_res["total_missed_issues_added"] == 2

    sites_by_tech = {s["module_type"]: s for s in batch_res["sites"]}
    poly_dets = store.list_detections_page(sites_by_tech["crystalline_silicon"]["run_id"], limit=20)["items"]
    assert len(poly_dets) == 2
    poly_manual = [d for d in poly_dets if d["manual"]]
    assert len(poly_manual) == 1
    assert poly_manual[0]["class_name"] == "hotspot"
    assert poly_manual[0]["missed_diagnosis"] is not None
    assert "[Why missed:" in poly_manual[0]["notes"]

    tf_dets = store.list_detections_page(sites_by_tech["thin_film"]["run_id"], limit=20)["items"]
    assert len(tf_dets) == 2
    tf_manual = [d for d in tf_dets if d["manual"]]
    assert len(tf_manual) == 1
    assert tf_manual[0]["class_name"] == "cell_failure"
    assert tf_manual[0]["missed_diagnosis"] is not None


def test_application_folder_map_inventories_all_full_untruncated_paths(tmp_path: Path) -> None:
    from thermoai.folder_map import build_application_folder_map
    from thermoai.settings import SettingsStore
    from thermoai.store import SQLiteStore
    from thermoai.ui_state import UIStateStore

    home = tmp_path / "Deep_Long_SolarPV_Installation_Root_Folder_With_Full_Visibility"
    (home / "models").mkdir(parents=True)
    (home / "logs" / "inference_workers").mkdir(parents=True)
    store = SQLiteStore(home / "data" / "app.sqlite3")
    settings = SettingsStore(home / "user_settings.json")
    long_train_src = tmp_path / "External_Storage_Array_01" / "Solar_Thermography_2026" / "Training_Datasets_Root"
    long_train_src.mkdir(parents=True)
    settings.update({"PATHS": {"TrainingInputFolder": str(long_train_src)}})
    UIStateStore(home / "ui_state.json").update({"p.batchDetectSourceRoot": str(tmp_path / "Batch_Sites")})

    fmap = build_application_folder_map(app_home=home, settings=settings, store=store, deploy_mode="desktop")
    assert fmap["app_home"] == str(home.resolve())
    assert fmap["total_locations"] >= 30
    assert fmap["can_open_in_explorer"] is True

    by_key = {item["key"]: item for item in fmap["items"]}
    required_keys = {
        "app_home", "sqlite_db", "user_settings", "ui_state",
        "models_dir", "training_runs_dir", "reviewed_missed_issues", "negative_samples",
        "virtual_dataset_cache", "vlm_rag_dir", "project_exports", "anomaly_images_app",
        "uploads_complete", "cfg_training_input", "cfg_detect_input", "logs_dir",
        "missed_diag_log", "worker_logs_dir", "backups_dir", "pip_cache_dir",
    }
    assert required_keys.issubset(set(by_key))
    assert by_key["cfg_training_input"]["path"] == str(long_train_src.resolve())
    assert "…" not in by_key["cfg_training_input"]["path"]
    assert by_key["sqlite_db"]["exists"] is True
    assert by_key["models_dir"]["exists"] is True
