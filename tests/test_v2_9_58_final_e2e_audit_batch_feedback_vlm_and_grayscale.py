"""End-to-end A–Z regression tests for SolarPV v2.9.59."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image


def test_auto_batch_geojson_only_review_tags_detected_vs_missed_without_auto_fp_penalty(tmp_path: Path) -> None:
    from thermoai.feedback_manager import clear_harvested_feedback, list_harvested_feedback
    from thermoai.missed_geojson_import import import_missed_issues_from_geojson
    from thermoai.store import SQLiteStore


    app_home = tmp_path / "home_58"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    ortho_p = tmp_path / "ortho_58.png"
    Image.new("RGB", (320, 320), (115, 115, 115)).save(ortho_p)
    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 320, "height": 320})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-batch-58"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})

    asset_doc = {
        "asset_id": aid,
        "asset_path": str(ortho_p),
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": [1.0, 0.0, 500000.0, 0.0, -1.0, 1435000.0],
        "width": 320,
        "height": 320,
        "detections": [
            {"id": "yolo-hit", "class_index": 1, "class_id": 101, "confidence": 0.86, "polygon": [[20.0, 20.0], [60.0, 20.0], [60.0, 60.0], [20.0, 60.0]]},
            {"id": "yolo-extra", "class_index": 1, "class_id": 101, "confidence": 0.74, "polygon": [[220.0, 220.0], [260.0, 220.0], [260.0, 260.0], [220.0, 260.0]]},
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
                {"type": "Feature", "properties": {"class_name": "diode_failure"}, "geometry": {"type": "Polygon", "coordinates": [[[500110.0, 1434980.0], [500150.0, 1434980.0], [500150.0, 1434940.0], [500110.0, 1434940.0], [500110.0, 1434980.0]]]}},
            ],
        },
        review_geojson_only=True,
        reward_matched_positives=True,
        penalize_unmatched_false_positives=False,
    )
    assert rep["review_geojson_only"] is True
    assert rep["matched_geojson_imported_count"] == 1
    assert rep["imported_missed_count"] == 1
    assert rep["penalized_false_positive_count"] == 0

    active = store.list_detections(rid, include_retired=False, include_excluded=True)
    assert len(active) == 2
    det_notes = [str(r.get("notes") or "") for r in active]
    assert any("[Detected by Model" in n for n in det_notes)
    assert any("[Missed by Model]" in n for n in det_notes)

    fb = list_harvested_feedback(app_home=app_home, project_id=pid)
    assert fb["counts"] == {"missed_2x": 1, "confirmed_tp_1x": 1, "hard_negative_2x": 0, "total": 2}

    cleared = clear_harvested_feedback(app_home=app_home, project_id=pid, target="all")
    assert cleared["counts"]["total"] == 0


def test_human_review_only_2x_hard_negative_sync_and_undo_cleanup(tmp_path: Path) -> None:
    from thermoai.feedback_manager import delete_single_feedback_item, list_harvested_feedback
    from thermoai.negative_samples import NegativeSampleStore, remove_reviewer_hard_negative_crop, sync_reviewer_hard_negative_crop
    from thermoai.store import SQLiteStore

    app_home = tmp_path / "home_hn_58"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    img_p = tmp_path / "raw_hn.png"
    Image.new("RGB", (240, 240), (130, 120, 110)).save(img_p)
    aid = store.register_asset(pid, {"path": str(img_p), "kind": "image", "width": 240, "height": 240})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-human-hn-58"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    asset_doc = {
        "asset_id": aid,
        "asset_path": str(img_p),
        "coordinate_space": "image_pixels",
        "width": 240,
        "height": 240,
        "detections": [
            {"id": "det-user-fp", "class_index": 1, "class_id": 101, "confidence": 0.63, "polygon": [[40.0, 40.0], [100.0, 40.0], [100.0, 100.0], [40.0, 100.0]]},
        ],
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})

    store.review_detection("det-user-fp", {"status": "rejected", "notes": "Reviewer verified false positive"})
    assert sync_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=jid, detection_id="det-user-fp") is True
    neg_imgs = NegativeSampleStore(app_home / "negative_samples" / "negative_samples.json").collect_images()
    assert len(neg_imgs) == 1 and neg_imgs[0].get("hard_negative") == "1"
    assert neg_imgs[0]["negative_class_indices"] == [1] and neg_imgs[0]["negative_weight"] == 2.0
    assert Path(neg_imgs[0]["asset_path"]).resolve() == img_p.resolve()

    fb = list_harvested_feedback(app_home=app_home, project_id=pid)
    assert fb["counts"]["hard_negative_2x"] == 1
    hn_item_id = fb["items"][0]["item_id"]

    assert delete_single_feedback_item(app_home=app_home, project_id=pid, bucket="hard_negative_2x", item_id=hn_item_id) is True
    assert NegativeSampleStore(app_home / "negative_samples" / "negative_samples.json").collect_images() == []

    assert sync_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=jid, detection_id="det-user-fp") is True
    assert remove_reviewer_hard_negative_crop(store=store, app_home=app_home, job_id=jid, detection_id="det-user-fp") is True
    assert NegativeSampleStore(app_home / "negative_samples" / "negative_samples.json").collect_images() == []


def test_strict_vlm_copilot_isolation_live_email_geojson_hydration_and_grayscale_option3(tmp_path: Path, monkeypatch) -> None:
    import socket
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("104.18.7.192", 443))] if host == "api.openai.com" else [])
    for env_k in ("SOLARPV_AI_PROVIDER", "SOLARPV_AI_API_KEY", "SOLARPV_AI_MODEL", "SOLARPV_AI_BASE_URL", "SOLARPV_VLM_PROVIDER", "SOLARPV_VLM_API_KEY", "SOLARPV_VLM_MODEL", "SOLARPV_VLM_BASE_URL"):
        monkeypatch.delenv(env_k, raising=False)
    import thermoai.ai_provider as ap
    from thermoai.email_delivery import _hydrate_compacted_email_assets
    from thermoai.inference import InferenceConfig, InferenceMode, InferencePipeline
    from thermoai.settings import SettingsStore
    from thermoai.store import SQLiteStore

    app_home = tmp_path / "home_iso_58"
    app_home.mkdir()
    settings = SettingsStore(app_home / "user_settings.json")
    settings.update({
        "AI_COPILOT": {"Provider": "openai", "Model": "gpt-4o-mini"},
        "VLM": {"Provider": "openai", "Model": "", "BaseUrl": ""},
    })

    class _DummySecret:
        def get(self) -> str: return "sk-copilot-only"

    class _EmptySecret:
        def get(self) -> str: return ""

    ap.configure_fallback(settings, _DummySecret(), _EmptySecret())
    assert len(ap.configured_providers(target="copilot")) == 1
    assert ap.configured_providers(target="vlm") == []
    assert ap.configured_providers(target="vlm_strict") == []

    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]
    ortho_p = tmp_path / "email_ortho.png"
    Image.new("RGB", (200, 200), (100, 100, 100)).save(ortho_p)
    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 200, "height": 200})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-email-58"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    stale_asset = {
        "asset_id": aid,
        "asset_path": str(ortho_p),
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": [1.0, 0.0, 500000.0, 0.0, -1.0, 1435000.0],
        "width": 200,
        "height": 200,
        "detections": [
            {"id": "d-keep", "class_index": 1, "class_id": 101, "confidence": 0.9, "polygon": [[10, 10], [40, 10], [40, 40], [10, 40]]},
            {"id": "d-reject-later", "class_index": 1, "class_id": 101, "confidence": 0.8, "polygon": [[70, 70], [95, 70], [95, 95], [70, 95]]},
        ],
    }
    store.persist_inference_result(jid, {"detections_compacted": False, "assets": [stale_asset]})
    store.review_detection("d-reject-later", {"status": "rejected", "notes": "Rejected in review"})
    hydrated = _hydrate_compacted_email_assets([stale_asset], result={"detections_compacted": False}, store=store, run_id=rid)
    assert [d["id"] for d in hydrated[0]["detections"]] == ["d-keep"]

    ironbow_p = tmp_path / "ironbow_frame.png"
    ironbow_arr = np.zeros((128, 128, 3), dtype=np.uint8)
    ironbow_arr[:, :, 0] = 210
    ironbow_arr[:, :, 1] = 55
    ironbow_arr[:, :, 2] = 130
    Image.fromarray(ironbow_arr).save(ironbow_p)

    seen_gray_flags: list[bool] = []

    def _inspect_det(im_arr: np.ndarray):
        seen_gray_flags.append(bool(np.array_equal(im_arr[:, :, 0], im_arr[:, :, 1]) and np.array_equal(im_arr[:, :, 1], im_arr[:, :, 2])))
        return []

    pipe_gray = InferencePipeline(
        _inspect_det,
        InferenceConfig(mode=InferenceMode.STANDALONE_THERMAL_BATCH, tile_raw_images=False, force_grayscale=True),
    )
    pipe_gray.run_standalone_batch([ironbow_p], batch_id="b-gray")
    assert seen_gray_flags == [True]
