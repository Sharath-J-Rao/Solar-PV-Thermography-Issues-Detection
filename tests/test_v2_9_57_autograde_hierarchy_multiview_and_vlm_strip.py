"""Regression tests for SolarPV v2.9.59."""
from __future__ import annotations

import hashlib
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image


def test_module_hot_inside_string_hot_suppressed_in_obb_and_geonms() -> None:
    from thermoai import __version__
    from thermoai.geo_nms import GeoNMSConfig, geospatial_nms
    from thermoai.obb import OBBDetection, deduplicate_tile_detections, suppress_subdefects_inside_spanning_strings

    assert __version__ == "2.9.67.22"

    string_hot = OBBDetection(((100.0, 40.0), (145.0, 40.0), (145.0, 320.0), (100.0, 320.0)), 0.81, 5, source_id="t1")
    nested_mod_hot = OBBDetection(((103.0, 80.0), (142.0, 80.0), (142.0, 140.0), (103.0, 140.0)), 0.96, 3, source_id="t1")
    separate_hotspot = OBBDetection(((240.0, 80.0), (265.0, 80.0), (265.0, 110.0), (240.0, 110.0)), 0.77, 1, source_id="t1")

    direct = suppress_subdefects_inside_spanning_strings([nested_mod_hot, string_hot, separate_hotspot])
    assert [d.class_index for d in direct] == [5, 1]

    tile_out = deduplicate_tile_detections([nested_mod_hot, string_hot, separate_hotspot], class_agnostic=True)
    assert sorted(d.class_index for d in tile_out) == [1, 5]

    geo_in = [
        {"id": "m1", "class_index": 3, "confidence": 0.96, "polygon": [[103.0, 80.0], [142.0, 80.0], [142.0, 140.0], [103.0, 140.0]]},
        {"id": "s1", "class_index": 5, "confidence": 0.81, "polygon": [[100.0, 40.0], [145.0, 40.0], [145.0, 320.0], [100.0, 320.0]]},
        {"id": "h2", "class_index": 1, "confidence": 0.77, "polygon": [[240.0, 80.0], [265.0, 80.0], [265.0, 110.0], [240.0, 110.0]]},
    ]
    geo_out = geospatial_nms(geo_in, config=GeoNMSConfig(class_agnostic=True))
    assert sorted(d["id"] for d in geo_out) == ["h2", "s1"]


def test_geojson_autograde_rewards_tp_1x_adds_missed_2x_penalizes_fp_2x_and_ignores_nested_in_string(tmp_path: Path) -> None:
    from thermoai.annotation import list_review_dataset_yamls
    from thermoai.missed_geojson_import import import_missed_issues_from_geojson
    from thermoai.negative_samples import NegativeSampleStore
    from thermoai.store import SQLiteStore

    app_home = tmp_path / "home_57"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    ortho_p = tmp_path / "site57.png"
    Image.new("RGB", (400, 400), (115, 115, 115)).save(ortho_p)
    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 400, "height": 400})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-auto-57"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})

    asset_doc = {
        "asset_id": aid,
        "asset_path": str(ortho_p),
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": [1.0, 0.0, 500000.0, 0.0, -1.0, 1435000.0],
        "width": 400,
        "height": 400,
        "detections": [
            {"id": "det-tp", "class_index": 1, "class_id": 101, "confidence": 0.88, "polygon": [[20.0, 20.0], [50.0, 20.0], [50.0, 50.0], [20.0, 50.0]]},
            {"id": "det-nested-mod", "class_index": 3, "class_id": 103, "confidence": 0.84, "polygon": [[105.0, 60.0], [135.0, 60.0], [135.0, 110.0], [105.0, 110.0]]},
            {"id": "det-fp", "class_index": 1, "class_id": 101, "confidence": 0.61, "polygon": [[300.0, 300.0], [340.0, 300.0], [340.0, 340.0], [300.0, 340.0]]},
        ],
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})

    ref_geojson = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
        "features": [
            {
                "type": "Feature",
                "properties": {"class_name": "hotspot"},
                "geometry": {"type": "Polygon", "coordinates": [[[500020.0, 1434980.0], [500050.0, 1434980.0], [500050.0, 1434950.0], [500020.0, 1434950.0], [500020.0, 1434980.0]]]},
            },
            {
                "type": "Feature",
                "properties": {"class_name": "string_failure"},
                "geometry": {"type": "Polygon", "coordinates": [[[500100.0, 1434960.0], [500140.0, 1434960.0], [500140.0, 1434760.0], [500100.0, 1434760.0], [500100.0, 1434960.0]]]},
            },
        ],
    }

    report = import_missed_issues_from_geojson(
        store=store,
        app_home=app_home,
        job_id=jid,
        asset_path=str(ortho_p),
        geojson_data=ref_geojson,
        reward_matched_positives=True,
        penalize_unmatched_false_positives=True,
    )
    assert report["confirmed_true_positive_count"] == 1
    assert report["imported_missed_count"] == 1
    assert report["ignored_nested_in_string_count"] == 1
    assert report["penalized_false_positive_count"] == 1

    all_rows = {r["id"]: r for r in store.list_detections(rid, include_retired=False, include_excluded=True)}
    assert all_rows["det-tp"]["review_status"] == "confirmed" and not all_rows["det-tp"]["excluded"]
    assert all_rows["det-fp"]["review_status"] == "rejected" and all_rows["det-fp"]["excluded"]
    assert all_rows["det-nested-mod"]["excluded"]

    missed_yamls = list_review_dataset_yamls(app_home / "reviewed_missed_issues" / pid)
    tp_yamls = list_review_dataset_yamls(app_home / "reviewed_confirmed_positives" / pid)
    assert len(missed_yamls) == 1 and "reviewed_missed_issues: true" in missed_yamls[0].read_text(encoding="utf-8")
    assert len(tp_yamls) == 1
    tp_yaml_txt = tp_yamls[0].read_text(encoding="utf-8")
    assert "reviewed_missed_issues: false" in tp_yaml_txt and "confirmed_positive_feedback: true" in tp_yaml_txt

    # Note: ortho_p is a plain PNG whose persisted detections have coordinate_space='georeferenced';
    # verify det-fp was excluded and det-nested-mod was never marked as a hard negative.
    assert "[Unmatched false positive" in (all_rows["det-fp"].get("notes") or "")
    assert "[Ignored redundant sub-module box" in (all_rows["det-nested-mod"].get("notes") or "")

    # Also test NegativeSampleStore hard_negatives directory tag ("hard_negative": "1")
    hn_img_dir = app_home / "negative_samples" / "hard_negatives" / "poly" / "fp_batch" / "images"
    hn_img_dir.mkdir(parents=True)
    Image.new("RGB", (64, 64), (80, 80, 80)).save(hn_img_dir / "fp1.png")
    ns = NegativeSampleStore(app_home / "negative_samples" / "negative_samples.json")
    ns.add_folder(str(hn_img_dir), "normal_pv")
    collected = ns.collect_images()
    assert any(item.get("hard_negative") == "1" for item in collected)


def test_multiview_4plus_glare_suppression_hotspot_proposals_and_3panel_vlm_strip(tmp_path: Path, monkeypatch) -> None:
    import thermoai.radiometry as rad
    from thermoai.hybrid_pipeline import detect_thermal_hotspot_proposals, run_pass2_and_triangulation
    from thermoai.obb import OBBDetection
    from thermoai.vlm_service import build_multiview_vlm_composite_jpeg

    synth = np.full((256, 256, 3), 85, dtype=np.uint8)
    synth[110:128, 130:146] = 235
    props = detect_thermal_hotspot_proposals(synth, [])
    assert len(props) >= 1 and props[0].class_index == 1

    f_paths = []
    for k in range(1, 5):
        fp = tmp_path / f"raw_{k}.jpg"
        Image.new("RGB", (160, 120), (90, 90, 90)).save(fp)
        f_paths.append(fp)

    f1_hash = hashlib.sha256(str(f_paths[0].resolve()).casefold().encode("utf-8")).hexdigest()[:16]
    glare_det = OBBDetection(((40.0, 40.0), (65.0, 40.0), (65.0, 65.0), (40.0, 65.0)), 0.52, 1, source_detection_id="glare-1", source_frame_id=f1_hash)
    reg_4 = [
        {"image": str(fp), "width": 160, "height": 120, "homography": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]}
        for fp in f_paths
    ]
    monkeypatch.setattr(rad, "measure_raw_frame_temperatures", lambda *_a, **_k: [{"t_max_c": 38.2, "t_ref_c": 37.9, "delta_t_c": 0.3}])
    out_dets, triage_map, summary = run_pass2_and_triangulation(
        primary_detections=[glare_det],
        pass2_candidates=[],
        registered_frames=reg_4,
        raw_results_by_path={},
        conf_thresh=0.25,
        suppress_single_frame_glare=True,
    )
    assert len(out_dets) == 0
    assert triage_map["glare-1"] == "glare_suppressed"
    assert summary["single_frame_glare_suppressed_in_4plus_views"] == 1

    buf_o = BytesIO()
    Image.new("RGB", (120, 120), (200, 100, 40)).save(buf_o, format="JPEG")
    comp_bytes = build_multiview_vlm_composite_jpeg(
        buf_o.getvalue(),
        [
            {"image_path": str(f_paths[0]), "polygon_px": [[20, 20], [60, 20], [60, 60], [20, 60]]},
            {"image_path": str(f_paths[1]), "polygon_px": [[25, 25], [65, 25], [65, 65], [25, 65]]},
        ],
    )
    assert comp_bytes is not None
    with Image.open(BytesIO(comp_bytes)) as comp_im:
        assert comp_im.size[0] >= 500 and comp_im.size[1] == 302

    repo_root = Path(__file__).resolve().parents[1]
    assert (repo_root / "docs/RGB_VLM_VISUAL_RECLASSIFICATION_PLAN.md").is_file()
    html = (repo_root / "thermoai/web/index.html").read_text(encoding="utf-8")
    for dom_id in ("fMinDeltaT", "batchDetectRewardTp", "batchDetectPenalizeFp", "missedGeojsonRewardTp", "missedGeojsonPenalizeFp"):
        assert f'id="{dom_id}"' in html
    assert "openJobOnCanvasFromAnywhere(" in html
