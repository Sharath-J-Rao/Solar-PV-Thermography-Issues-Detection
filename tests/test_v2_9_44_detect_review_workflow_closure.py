"""Regression tests for SolarPV v2.9.59 Detect & Review workflow closure."""
from __future__ import annotations

from pathlib import Path
import numpy as np
from PIL import Image
from pyproj import CRS


def test_detect_review_vlm_refresh_hook_and_project_single_issue_reflectance_fallback(tmp_path: Path) -> None:
    from thermoai import __version__
    from thermoai.routes.detection_exports import build_router
    from thermoai.store import SQLiteStore
    from thermoai.ui import render_ui_html

    assert __version__ == "2.9.59"
    render_ui_html.cache_clear()
    html = render_ui_html()
    assert "typeof loadJobDetections" not in html
    assert "refreshDetectionPage(true)" in html
    assert "v2.9.59" in html

    # Build a synthetic Thermal Reflectance Map (16-bit Sentera centi-Kelvin: 41.0C background, 59.0C hotspot at [60..80, 60..80])
    temp_c = np.full((160, 160), 41.0, dtype=np.float32)
    temp_c[60:80, 60:80] = 59.0
    ck_u16 = np.round((temp_c + 273.15) * 100.0).astype(np.uint16)
    refl_tif = tmp_path / "site_reflectance.tif"
    Image.fromarray(ck_u16, mode="I;16").save(refl_tif, description="Sentera 6X Thermal LWIR")

    ortho_png = tmp_path / "ortho.tif"
    Image.new("RGB", (160, 160), (120, 120, 120)).save(ortho_png)

    home = tmp_path / "home"
    home.mkdir()
    store = SQLiteStore(home / "app.sqlite3")
    proj = store.ensure_default_project()
    aid = store.register_asset(proj["id"], {"path": str(ortho_png), "kind": "raster", "width": 160, "height": 160})
    jid = "job-dr44-refl-proj"
    rid = store.create_inference_run_job_if_idle(
        jid, proj["id"], "ortho_only", None,
        {"mode": "orthomosaic_only", "asset_path": str(ortho_png), "reflectance_map_path": str(refl_tif)},
    )
    store.link_run_asset(rid, aid, role="inference_input")
    wkt_utm32 = CRS.from_epsg(32632).to_wkt()
    res_doc = {
        "reflectance_map_path": str(refl_tif),
        "assets": [{
            "asset_id": "asset-001",
            "asset_path": str(ortho_png),
            "coordinate_space": "georeferenced",
            "crs": "EPSG:32632",
            "crs_wkt": wkt_utm32,
            "transform": [0.05, 0.0, 500000.0, 0.0, -0.05, 5000000.0],
            "width": 160,
            "height": 160,
            "detections": [],
        }],
    }
    store.persist_inference_result(jid, res_doc)
    store.update_job(jid, status="completed", phase="completed", result=res_doc)

    class _DummyState:
        import threading
        review_zip_tasks: dict = {}
        review_zip_tasks_lock = threading.RLock()

    exp_router = build_router(store=store, app_home=home, state=_DummyState())
    if isinstance(exp_router.routes, dict):
        proj_fn = exp_router.routes[("POST", "/api/v1/detect/{job_id}/project-single-issue")]
    else:
        proj_fn = next(
            r.endpoint
            for r in exp_router.routes
            if getattr(r, "path", "") == "/api/v1/detect/{job_id}/project-single-issue"
            and "POST" in getattr(r, "methods", set())
        )
    out = proj_fn(jid, {
        "detection_id": "man-new-1",
        "class_index": 1,
        "polygon": [[60.0, 60.0], [80.0, 60.0], [80.0, 80.0], [60.0, 80.0]],
    })
    assert out["t_max_c"] is not None and abs(float(out["t_max_c"]) - 59.0) < 0.8
    assert float(out["delta_t_c"]) >= 16.5
