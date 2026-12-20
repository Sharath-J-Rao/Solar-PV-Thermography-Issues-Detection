"""Regression tests for SolarPV v2.9.59 (Cycle 18 connected-component audit fixes)."""
from __future__ import annotations

import inspect
import json
import zipfile
from pathlib import Path

import numpy as np
import tifffile
from PIL import Image


def test_hard_negative_2x_crop_export_works_on_georeferenced_png_and_tifffile_geotiff(tmp_path: Path) -> None:
    from thermoai import __version__
    from thermoai.missed_geojson_import import import_missed_issues_from_geojson
    from thermoai.negative_samples import NegativeSampleStore, export_excluded_detection_crops
    from thermoai.store import SQLiteStore

    assert __version__ == "2.9.67.22"

    app_home = tmp_path / "home_57_2"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    ortho_png = tmp_path / "site_geo.png"
    Image.new("RGB", (300, 300), (110, 110, 110)).save(ortho_png)
    aid = store.register_asset(pid, {"path": str(ortho_png), "kind": "image", "width": 300, "height": 300})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-hn-png-572"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    asset_doc = {
        "asset_id": aid,
        "asset_path": str(ortho_png),
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": [1.0, 0.0, 500000.0, 0.0, -1.0, 1435000.0],
        "width": 300,
        "height": 300,
        "detections": [
            {"id": "det-fp-png", "class_index": 1, "class_id": 101, "confidence": 0.64, "polygon": [[180.0, 180.0], [230.0, 180.0], [230.0, 230.0], [180.0, 230.0]]},
        ],
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})

    rep = import_missed_issues_from_geojson(
        store=store,
        app_home=app_home,
        job_id=jid,
        asset_path=str(ortho_png),
        geojson_data={
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
            "features": [{
                "type": "Feature",
                "properties": {"class_name": "hotspot"},
                "geometry": {"type": "Polygon", "coordinates": [[[500020.0, 1434980.0], [500050.0, 1434980.0], [500050.0, 1434950.0], [500020.0, 1434950.0], [500020.0, 1434980.0]]]},
            }],
        },
        reward_matched_positives=True,
        penalize_unmatched_false_positives=True,
    )
    assert rep["penalized_false_positive_count"] == 1
    neg_imgs = NegativeSampleStore(app_home / "negative_samples" / "negative_samples.json").collect_images()
    assert len(neg_imgs) == 1
    assert neg_imgs[0].get("hard_negative") == "1"
    assert Path(neg_imgs[0]["path"]).is_file()

    tif_p = tmp_path / "ortho_uint16.tif"
    arr16 = np.linspace(4000, 9000, 160 * 160, dtype=np.uint16).reshape(160, 160)
    tifffile.imwrite(str(tif_p), arr16)
    hn_tif_out = tmp_path / "hn_tif_out"
    res_tif = export_excluded_detection_crops(
        [{
            "id": "det-fp-tif",
            "asset_path": str(tif_p),
            "excluded": True,
            "excluded_at": "2026-12-19T08:00:00Z",
            "review_status": "rejected",
            "geometry": {"polygon": [[40, 40], [90, 40], [90, 90], [40, 90]], "coordinate_space": "georeferenced"},
        }],
        hn_tif_out,
        run_id="run-tif",
        module_type="thin_film",
    )
    assert res_tif["exported_count"] == 1
    assert (hn_tif_out / res_tif["exported"][0]["crop"]).is_file()


def test_vlm_sft_package_uses_qwen2_5_vl_template_pid_alias_and_bundles_ollama_modelfile(tmp_path: Path) -> None:
    from thermoai.hybrid_pipeline import HybridRAGStore, export_vlm_sft_and_rag_package
    from thermoai.store import SQLiteStore

    app_home = tmp_path / "home_sft_572"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]
    HybridRAGStore(app_home).upsert_rule(pid, title="Weekend Site Glare Rule", guidance="Reject 1-frame specular reflection.", classes=["hotspot"])

    img_p = tmp_path / "pid_panel.png"
    Image.new("RGB", (200, 200), (140, 110, 90)).save(img_p)
    aid = store.register_asset(pid, {"path": str(img_p), "kind": "image", "width": 200, "height": 200})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-pid-sft"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    asset_doc = {
        "asset_id": aid,
        "asset_path": str(img_p),
        "coordinate_space": "image_pixels",
        "width": 200,
        "height": 200,
        "detections": [{
            "id": "det-pid-1",
            "class_index": 7,
            "class_id": 107,
            "confidence": 0.91,
            "review_status": "confirmed",
            "polygon": [[30.0, 30.0], [90.0, 30.0], [90.0, 90.0], [30.0, 90.0]],
        }],
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})

    zip_p = export_vlm_sft_and_rag_package(store=store, app_home=app_home, project_id=pid, job_id=jid)
    with zipfile.ZipFile(zip_p, "r") as zf:
        names = set(zf.namelist())
        assert "Modelfile.ollama" in names
        lora_py = zf.read("train_vlm_lora.py").decode("utf-8")
        assert ('"--template", "qwen3_vl"' in lora_py or '"--template", "qwen2_vl"' in lora_py) and "qwen-vl-utils" in lora_py
        modelfile = zf.read("Modelfile.ollama").decode("utf-8")
        assert ("FROM qwen3-vl:8b-instruct" in modelfile or "FROM qwen2.5vl:7b" in modelfile) and "Weekend Site Glare Rule" in modelfile
        sft_line = json.loads(zf.read("qwen2_5_vl_sharegpt_sft.jsonl").decode("utf-8").strip().splitlines()[0])
        gpt_target = json.loads(sft_line["conversations"][1]["value"])
        assert gpt_target["class_name"] == "potential_induced_degradation"
        assert gpt_target["display_name"] == "Suspected Crack Module"


def test_batch_detect_forwards_hybrid_params_and_single_site_geojson_import_ui_handoff() -> None:
    from thermoai.batch_detect_compare import run_batch_folder_detect_and_compare

    sig = inspect.signature(run_batch_folder_detect_and_compare)
    assert sig.parameters["hybrid_missed_defect_pipeline"].default is False
    assert sig.parameters["pass2_conf_floor"].default == 0.12
    assert sig.parameters["pass2_min_delta_t_c"].default == 2.5

    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "Hybrid Pass-2 + Thermal String-Hot &amp; Hotspot Recovery" in html
    assert html.count("sendHarvestedFeedbackToTrain()") >= 3
