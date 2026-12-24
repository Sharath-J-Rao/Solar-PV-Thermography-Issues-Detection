"""Regression tests for SolarPV v2.9.59 (Cycle 20–21 audit closure)."""
from __future__ import annotations

import inspect
from pathlib import Path

from PIL import Image


def test_direct_rest_review_exclude_purges_tp_feedback_and_undo_restores_pid_alias(tmp_path: Path) -> None:
    from thermoai.annotation import list_review_dataset_yamls
    from thermoai.missed_geojson_import import import_missed_issues_from_geojson
    from thermoai.routes.detection_actions import build_actions_router
    from thermoai.schemas import ReviewDecisionRequest
    from thermoai.store import SQLiteStore


    app_home = tmp_path / "home_57_4"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    ortho_p = tmp_path / "ortho_574.png"
    Image.new("RGB", (300, 300), (110, 110, 110)).save(ortho_p)
    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 300, "height": 300})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-rest-574"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})

    asset_doc = {
        "asset_id": aid,
        "asset_path": str(ortho_p),
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": [1.0, 0.0, 500000.0, 0.0, -1.0, 1435000.0],
        "width": 300,
        "height": 300,
        "detections": [
            {"id": "det-r1", "class_index": 1, "class_id": 101, "confidence": 0.91, "polygon": [[20.0, 20.0], [60.0, 20.0], [60.0, 60.0], [20.0, 60.0]]},
            {"id": "det-r2", "class_index": 7, "class_id": 107, "confidence": 0.89, "polygon": [[120.0, 20.0], [160.0, 20.0], [160.0, 60.0], [120.0, 60.0]]},
        ],
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})

    rep = import_missed_issues_from_geojson(
        store=store,
        app_home=app_home,
        job_id=jid,
        asset_path=str(ortho_p),
        geojson_data={
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
            "features": [
                {"type": "Feature", "properties": {"class_name": "hotspot"}, "geometry": {"type": "Polygon", "coordinates": [[[500020.0, 1434980.0], [500060.0, 1434980.0], [500060.0, 1434940.0], [500020.0, 1434940.0], [500020.0, 1434980.0]]]}},
                {"type": "Feature", "properties": {"class_name": "potential_induced_degradation"}, "geometry": {"type": "Polygon", "coordinates": [[[500120.0, 1434980.0], [500160.0, 1434980.0], [500160.0, 1434940.0], [500120.0, 1434940.0], [500120.0, 1434980.0]]]}},
            ],
        },
        reward_matched_positives=True,
    )
    assert rep["confirmed_true_positive_count"] == 2
    tp_root = app_home / "reviewed_confirmed_positives" / pid
    assert len(list_review_dataset_yamls(tp_root)) == 2

    router = build_actions_router(
        store=store,
        app_home=app_home,
        refresh_detection_module_association=lambda _j, _d: None,
    )
    rev_ep = next(r.endpoint for r in router.routes if r.path == "/api/v1/detections/{detection_id}/review")
    exc_ep = next(r.endpoint for r in router.routes if r.path == "/api/v1/detections/{detection_id}/exclude")
    undo_ep = next(r.endpoint for r in router.routes if r.path == "/api/v1/detections/{detection_id}/undo")

    rev_ep("det-r1", ReviewDecisionRequest(status="rejected", notes="Glare"))
    assert len(list_review_dataset_yamls(tp_root)) == 1

    exc_ep("det-r2")
    assert list_review_dataset_yamls(tp_root) == []

    store.edit_detection_geometry_and_class(
        job_id=jid,
        detection_id="det-r2",
        asset_path=str(ortho_p),
        class_index=1,
        class_id=101,
        class_name="hotspot",
        class_display_name="Hotspot",
        polygon=[[120.0, 20.0], [160.0, 20.0], [160.0, 60.0], [120.0, 60.0]],
    )
    undone = undo_ep("det-r2")
    assert undone["restored"]["class_name"] == "potential_induced_degradation"
    assert undone["restored"]["class_display_name"] == "Suspected Crack Module"


def test_copilot_context_inheritance_mcp_signatures_and_train_scan_chips() -> None:
    from thermoai.ai_copilot import apply_detection_context, apply_training_context, sanitize_ui_context
    from thermoai.mcp_server import SolarPVMCPService

    ui_ctx = sanitize_ui_context({
        "dataset_parent": "/data/Datasets",
        "include_reviewed_missed_issues": "true",
        "technology_filter": "crystalline_silicon",
        "weights_path": "/data/models/best.pt",
        "module_type": "crystalline_silicon",
        "mode": "orthomosaic_with_raw_fallback",
        "asset_path": "/data/site.tif",
        "raw_folder_path": "/data/raw",
        "hybrid_missed_defect_pipeline": "true",
    })
    train_args = apply_training_context({}, ui_ctx, "start training now")
    assert train_args["dataset_parent"] == "/data/Datasets"
    assert train_args["include_reviewed_missed_issues"] is True
    assert train_args["technology_filter"] == "crystalline_silicon"

    det_args = apply_detection_context({}, ui_ctx, "run detection", has_attachments=False)
    assert det_args["hybrid_missed_defect_pipeline"] is True
    assert det_args["module_type"] == "crystalline_silicon"

    sig_train = inspect.signature(SolarPVMCPService.start_training)
    assert "technology_filter" in sig_train.parameters and sig_train.parameters["technology_filter"].default == "all"
    sig_inf = inspect.signature(SolarPVMCPService.start_inference)
    assert "hybrid_missed_defect_pipeline" in sig_inf.parameters and sig_inf.parameters["hybrid_missed_defect_pipeline"].default is True

    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "TP Feedback (1.0×):" in html
    assert "Missed Feedback (2.0×):" in html
    assert "Hard Negatives (2.0× BCE):" in html
    assert "confirmed_positive_feedback_images" in html
    assert "hard_negative_2x_samples_staged" in html
