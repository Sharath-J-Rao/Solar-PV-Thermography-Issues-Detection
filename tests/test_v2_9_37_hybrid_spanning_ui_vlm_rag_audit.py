"""Regression tests for v2.9.37: tilted multi-tile tracker_malfunction / string_failure / combiner_box_offline OBB export & NoData masking, Hybrid Pass-1/Pass-2 + 3-2-1 Triangulation + Active Nearest-Image Re-Send, IEC/Site RAG Knowledge Store & VLM LoRA SFT Exporter, OpenAPI /endpoints 500 fix, local VLM provider, multi-issue umbrella NMS, and Studio UI 100% control parity."""
from __future__ import annotations

import os
import re
import zipfile
from pathlib import Path
from PIL import Image
from shapely.geometry import Polygon, box


def test_tilted_spanning_tracker_string_and_combiner_offline_fit_inbounds_obbs() -> None:
    from thermoai.dataset_builder import (
        _TILE_SPANNING_ISSUE_CLASSES,
        _components_for_tile,
        _fit_inbounds_obb_corners,
    )
    from thermoai.defect_stitching import LOGICAL_DEFECT_STITCH_RULES, stitch_tile_spanning_detections
    from thermoai.inference import _MULTI_MODULE_SPANNING_CLASS_INDICES
    from thermoai.obb import OBBDetection, deduplicate_tile_detections
    from thermoai.tiling import make_tile_windows

    for cls_name in ("tracker_malfunction", "string_failure", "string_reverse_polarity", "table_disorientation", "combiner_box_offline"):
        assert cls_name in _TILE_SPANNING_ISSUE_CLASSES
        assert cls_name in LOGICAL_DEFECT_STITCH_RULES
    assert 33 in _MULTI_MODULE_SPANNING_CLASS_INDICES

    tilted_tracker = Polygon([(510.0, -3.0), (528.0, -3.0), (533.4, 2420.0), (515.4, 2420.0)])
    tilted_cbo = Polygon([(790.0, 620.0), (835.0, 620.8), (833.0, 1660.0), (788.0, 1659.2)])
    windows = make_tile_windows(4096, 4096, overlap_fraction=0.2, tile_width=1024, tile_height=1024)

    for cls_name, poly in (("tracker_malfunction", tilted_tracker), ("combiner_box_offline", tilted_cbo)):
        emitted_fragments = []
        for win in windows:
            te = box(win.x_off, win.y_off, win.x_off + win.width, win.y_off + win.height)
            if not poly.intersects(te):
                continue
            comps, unsafe = _components_for_tile(poly, cls_name, te, min_area_px=4.0, source_width=4096, source_height=4096)
            assert unsafe is False
            for comp in comps:
                corners = _fit_inbounds_obb_corners(
                    comp, float(win.x_off), float(win.y_off), float(win.x_off + win.width), float(win.y_off + win.height), min_area_px=4.0
                )
                assert corners is not None and len(corners) == 4
                for px, py in corners:
                    assert win.x_off - 1e-7 <= px <= win.x_off + win.width + 1e-7
                    assert win.y_off - 1e-7 <= py <= win.y_off + win.height + 1e-7
                emitted_fragments.append(OBBDetection(tuple(corners), 0.91, 33 if cls_name == "combiner_box_offline" else 10, source_id=win.tile_id))
        assert len(emitted_fragments) >= 3
        deduped = deduplicate_tile_detections(emitted_fragments, iou_threshold=0.45, class_agnostic=True)
        stitched = stitch_tile_spanning_detections(deduped)
        assert len(stitched) == 1
        assert stitched[0].stitched_fragment_count >= 2


def test_hybrid_pass2_collinear_linear_recovery_and_321_triangulation_resend() -> None:
    from thermoai.hybrid_pipeline import coalesce_collinear_linear_anomalies, run_pass2_and_triangulation
    from thermoai.obb import OBBDetection

    # Two sub-threshold collinear String Hot fragments (0.16 & 0.18 < 0.25) across tile seam -> coalesced & promoted >= 0.25!
    frag1 = OBBDetection(((100.0, 100.0), (118.0, 100.0), (118.0, 480.0), (100.0, 480.0)), 0.16, 5, source_id="t1", source_frame_id="f1")
    frag2 = OBBDetection(((100.0, 492.0), (118.0, 492.0), (118.0, 880.0), (100.0, 880.0)), 0.18, 5, source_id="t2", source_frame_id="f1")
    coalesced = coalesce_collinear_linear_anomalies([frag1, frag2], conf_floor=0.12, conf_thresh=0.25)
    assert len(coalesced) == 1
    assert coalesced[0].confidence >= 0.25
    assert coalesced[0].stitched_fragment_count == 2

    # 3-2-1 Triangulation:
    # - det_3 in 3 frames -> auto-confirmed
    # - det_2 in 2 frames -> flagged needs_review
    # - det_1 in 1 frame -> resends all covering nearest frames; when resend returns empty -> flagged needs_review (never dropped!)
    det_3 = OBBDetection(((10.0, 10.0), (30.0, 10.0), (30.0, 30.0), (10.0, 30.0)), 0.62, 1, source_detection_id="d3", source_frame_id="f1", source_frame_aliases=("f2", "f3"))
    det_2 = OBBDetection(((60.0, 10.0), (80.0, 10.0), (80.0, 30.0), (60.0, 30.0)), 0.55, 1, source_detection_id="d2", source_frame_id="f1", source_frame_aliases=("f2",))
    det_1_pass2 = OBBDetection(((120.0, 10.0), (140.0, 10.0), (140.0, 30.0), (120.0, 30.0)), 0.17, 1, source_detection_id="d1", source_frame_id="f1", delta_t_c=6.2)

    reg_frames = [
        {"image": "/tmp/f1.jpg", "width": 640, "height": 512, "homography": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]},
        {"image": "/tmp/f2.jpg", "width": 640, "height": 512, "homography": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]},
        {"image": "/tmp/f3.jpg", "width": 640, "height": 512, "homography": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]},
    ]
    resend_calls = []

    def fake_resend(img_p: str, poly_px: list[list[float]], floor: float):
        resend_calls.append(img_p)
        return []

    out_dets, triage_map, summary = run_pass2_and_triangulation(
        primary_detections=[det_3, det_2],
        pass2_candidates=[det_1_pass2],
        registered_frames=reg_frames,
        raw_results_by_path={},
        conf_thresh=0.25,
        pass2_conf_floor=0.12,
        pass2_min_delta_t_c=2.5,
        redetect_crop_fn=fake_resend,
    )
    assert len(out_dets) == 3
    assert summary["pass2_recovered_count"] == 1
    assert summary["triangulated_confirmed_3plus_frames"] == 1
    assert summary["triangulated_flagged_2_frames"] == 1
    assert summary["single_frame_flagged_under_review"] == 1
    assert len(resend_calls) >= 2
    assert triage_map["d3"] == "confirmed"
    assert triage_map["d2"] == "needs_review"
    assert triage_map["d1"] == "needs_review"


def test_vlm_rag_store_and_sft_lora_package_export(tmp_path: Path) -> None:
    from thermoai.hybrid_pipeline import HybridRAGStore, export_vlm_sft_and_rag_package
    from thermoai.store import SQLiteStore

    app_home = tmp_path / "home"
    app_home.mkdir(parents=True)
    rag = HybridRAGStore(app_home)
    rag.upsert_rule("proj1", title="Custom Combiner Offline SOP", guidance="Check 3+ strings running +3.5C warm.", classes=["combiner_box_offline"])
    hits = rag.retrieve_context(project_id="proj1", query="combiner offline", class_names=["combiner_box_offline"], top_k=3)
    assert any("Custom Combiner Offline SOP" in r["title"] for r in hits)

    store = SQLiteStore(app_home / "app.sqlite3")
    proj = store.ensure_default_project()
    pid = proj["id"]
    img_path = tmp_path / "thermal_sample.png"
    Image.new("RGB", (320, 240), (140, 60, 120)).save(img_path)
    aid = store.register_asset(pid, {"path": str(img_path), "kind": "image", "width": 320, "height": 240})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-vlm-sft-01"
    store.create_job(jid, pid, rid, "inference", {"mode": "standalone_thermal_batch", "module_type": "crystalline_silicon"})
    store.persist_inference_result(jid, {
        "assets": [{
            "asset_id": aid, "asset_path": str(img_path), "coordinate_space": "image_pixels", "width": 320, "height": 240,
            "detections": [
                {"id": "det-vlm-1", "class_index": 5, "class_id": 105, "confidence": 0.93, "review_status": "confirmed", "polygon": [[40, 40], [120, 40], [120, 180], [40, 180]], "t_max_c": 65.2, "delta_t_c": 4.8},
            ],
        }]
    })
    store.review_detection("det-vlm-1", {"status": "confirmed", "notes": "Confirmed String Hot"})

    zip_p = export_vlm_sft_and_rag_package(store=store, app_home=app_home, project_id=pid, job_id=jid)
    assert zip_p.is_file()
    with zipfile.ZipFile(zip_p, "r") as zf:
        names = set(zf.namelist())
        assert "qwen2_5_vl_sharegpt_sft.jsonl" in names
        assert "openai_vision_finetune.jsonl" in names
        assert "rag_knowledge_base.json" in names
        assert "train_vlm_lora.py" in names
        assert "images/sample_00001.jpg" in names


def test_multi_issue_umbrella_box_suppressed_and_local_vlm_and_studio_ui_parity(tmp_path: Path) -> None:
    from thermoai.ai_provider import configure_fallback, configured_providers
    from thermoai.geo_nms import GeoNMSConfig, geospatial_nms
    from thermoai.missed_geojson_import import _build_class_resolver, _resolve_feature_class
    from thermoai.obb import OBBDetection, deduplicate_tile_detections
    from thermoai.settings import SettingsStore

    umbrella = OBBDetection(((100.0, 100.0), (120.0, 100.0), (120.0, 142.0), (100.0, 142.0)), 0.92, 1, source_id="t1")
    issue_a = OBBDetection(((100.0, 100.0), (120.0, 100.0), (120.0, 119.0), (100.0, 119.0)), 0.85, 1, source_id="t1")
    issue_b = OBBDetection(((100.0, 122.0), (120.0, 122.0), (120.0, 142.0), (100.0, 142.0)), 0.83, 1, source_id="t1")
    kept = deduplicate_tile_detections([umbrella, issue_a, issue_b], iou_threshold=0.45, class_agnostic=True)
    assert len(kept) == 2 and umbrella not in kept

    geo_kept = geospatial_nms(
        [
            {"id": "umb", "class_index": 1, "confidence": 0.92, "geo_polygon": [list(p) for p in umbrella.polygon]},
            {"id": "a", "class_index": 1, "confidence": 0.85, "geo_polygon": [list(p) for p in issue_a.polygon]},
            {"id": "b", "class_index": 1, "confidence": 0.83, "geo_polygon": [list(p) for p in issue_b.polygon]},
        ],
        config=GeoNMSConfig(iou_threshold=0.45, class_agnostic=True),
    )
    assert {item["id"] for item in geo_kept} == {"a", "b"}

    settings = SettingsStore(tmp_path / "user_settings.json")
    settings.update({"VLM": {"Provider": "local", "Model": "qwen2.5-vl:7b", "BaseUrl": "http://127.0.0.1:11434/v1"}})
    old_env = {k: os.environ.pop(k, None) for k in ("SOLARPV_VLM_PROVIDER", "SOLARPV_VLM_MODEL", "SOLARPV_VLM_API_KEY", "SOLARPV_VLM_BASE_URL")}
    try:
        configure_fallback(settings, None, None)
        providers = configured_providers(target="vlm")
        assert len(providers) == 1 and providers[0].name == "local" and providers[0].base_url == "http://127.0.0.1:11434/v1"
    finally:
        configure_fallback(None, None, None)
        for k, v in old_env.items():
            if v is not None:
                os.environ[k] = v

    by_index, by_id, by_slug = _build_class_resolver()
    entry, reason = _resolve_feature_class({"class_id": 999, "class_name": "combiner_box_offline"}, by_index, by_id, by_slug)
    assert reason is None and entry is not None and entry["name"] == "combiner_box_offline"

    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "ADDED_ISSUE_COLOR = '#ff2bf2'" in html
    for dom_id in (
        "detLeftTabClasses", "detLeftTabSetup", "detLeftTabIo",
        "detRightTabInspector", "detRightTabTable",
        "moduleType", "inferMode", "assetPath", "rawFolderPath", "calibrationPath",
        "moduleFootprintsPath", "weightsPath", "savedModelSelect", "useModuleDimensions",
        "confThresh", "classAgnosticNms", "detectThermalContrastMethod", "detectTileProfile",
        "detectOverlapPct", "detectTileRawImages", "detectMultiViewVerification", "detectHybridPipeline",
        "detectCanvas", "detWrap", "detLegend", "detClassCardsList", "detReviewCallout",
        "detId", "statusSelect", "segStatus", "status", "reviewNotes",
        "btnSaveAllDetections", "btnSaveAllReviewPanel", "btnSaveMissedIssue",
        "missedGeojsonImportDetails", "missedGeojsonFile", "missedGeojsonPath", "btnImportMissedGeojson",
        "nearestDefectImagesBox", "nearestDefectImagesTitle", "nearestDefectImagesGrid", "rawImageModal",
        "fSearch", "fClass", "fStatus", "fSource", "fSort", "fMinConf", "showExcluded",
        "detectTable", "detectPageInfo", "detectPrevPage", "detectNextPage", "appVersionFooter",
    ):
        assert len(re.findall(rf'\bid=["\']{re.escape(dom_id)}["\']', html)) == 1, f"Missing or duplicate DOM id: {dom_id}"
