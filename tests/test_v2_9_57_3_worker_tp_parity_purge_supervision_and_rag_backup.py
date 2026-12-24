"""Regression tests for SolarPV v2.9.59 (Cycle 19 connected-component audit fixes)."""
from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from PIL import Image


def test_training_worker_loads_confirmed_positives_and_supervision_validates_negative_weights() -> None:
    from thermoai.config import canonical_class_entries
    from thermoai.supervision import SupervisionManifestError, validate_manifest_payload

    root = Path(__file__).resolve().parents[1]
    tjr_src = (root / "thermoai/training_job_runner.py").read_text(encoding="utf-8")
    assert 'tp_root = app_home / "reviewed_confirmed_positives" / training_project["id"]' in tjr_src
    assert "list_review_dataset_yamls(review_root) + list_review_dataset_yamls(tp_root)" in tjr_src

    names = [str(c["name"]) for c in canonical_class_entries()]
    valid_manifest = {
        "schema_version": "1.0.0",
        "class_count": 41,
        "classes": names,
        "group_masks": {"g_pos": [1], "hard_negative_2x": list(range(41))},
        "group_absent_masks": {"g_pos": [], "hard_negative_2x": list(range(41))},
        "group_negative_weights": {"g_pos": 1.0, "hard_negative_2x": 2.0},
        "group_module_types": {"g_pos": "crystalline_silicon", "hard_negative_2x": "all"},
        "image_groups": {"/tmp/a.png": "g_pos", "/tmp/hn.png": "hard_negative_2x"},
    }
    validated = validate_manifest_payload(valid_manifest, expected_names=names)
    assert validated["group_negative_weights"]["hard_negative_2x"] == 2.0

    bad_manifest = {**valid_manifest, "group_negative_weights": {"hard_negative_2x": -2.0}}
    with pytest.raises(SupervisionManifestError, match="out-of-range negative BCE weight"):
        validate_manifest_payload(bad_manifest, expected_names=names)


def test_rejecting_or_excluding_auto_confirmed_tp_purges_confirmed_positive_training_tile(tmp_path: Path) -> None:
    from thermoai.annotation import list_review_dataset_yamls, remove_confirmed_positive_feedback_for_detection
    from thermoai.missed_geojson_import import import_missed_issues_from_geojson
    from thermoai.store import SQLiteStore
    from thermoai.vlm_review import VLMReviewLedger
    from thermoai.vlm_service import execute_vlm_approved_action

    app_home = tmp_path / "home_57_3"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    ortho_p = tmp_path / "ortho_tp_purge.png"
    Image.new("RGB", (300, 300), (115, 115, 115)).save(ortho_p)
    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 300, "height": 300})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-tp-purge-573"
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
            {"id": "det-tp-1", "class_index": 1, "class_id": 101, "confidence": 0.90, "polygon": [[20.0, 20.0], [60.0, 20.0], [60.0, 60.0], [20.0, 60.0]]},
            {"id": "det-tp-2", "class_index": 1, "class_id": 101, "confidence": 0.87, "polygon": [[120.0, 20.0], [160.0, 20.0], [160.0, 60.0], [120.0, 60.0]]},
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
                {"type": "Feature", "properties": {"class_name": "hotspot"}, "geometry": {"type": "Polygon", "coordinates": [[[500120.0, 1434980.0], [500160.0, 1434980.0], [500160.0, 1434940.0], [500120.0, 1434940.0], [500120.0, 1434980.0]]]}},
            ],
        },
        reward_matched_positives=True,
    )
    assert rep["confirmed_true_positive_count"] == 2
    tp_root = app_home / "reviewed_confirmed_positives" / pid
    assert len(list_review_dataset_yamls(tp_root)) == 2

    removed_1 = remove_confirmed_positive_feedback_for_detection(
        tp_root, job_id=jid, detection_id="det-tp-1", asset_path=ortho_p
    )
    assert removed_1 is True
    assert len(list_review_dataset_yamls(tp_root)) == 1

    ledger = VLMReviewLedger(app_home / "vlm_review_proposals.sqlite3")
    execute_vlm_approved_action(
        name="review_detection",
        arguments={"job_id": jid, "detection_id": "det-tp-2", "status": "rejected", "exclude": True, "notes": "Glare on re-check"},
        conversation_id="00000000-0000-0000-0000-000000000001",
        store=store,
        app_home=app_home,
        vlm_review_ledger=ledger,
    )
    assert list_review_dataset_yamls(tp_root) == []


def test_backup_and_restore_preserves_custom_vlm_rag_site_rules(tmp_path: Path) -> None:
    from thermoai.backup import create_backup_file, restore_backup_file
    from thermoai.hybrid_pipeline import HybridRAGStore
    from thermoai.store import SQLiteStore

    home = tmp_path / "backup_home"
    home.mkdir()
    store = SQLiteStore(home / "data" / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    plain_zip = create_backup_file(store, home, tmp_path / "plain_backup.zip")
    with zipfile.ZipFile(plain_zip, "r") as zf:
        assert not any(n.startswith("vlm_rag/") for n in zf.namelist())

    rag = HybridRAGStore(home)
    rag.upsert_rule(pid, title="Site Stow Angle Rule", guidance="Confirm tracker malfunction when 1P row runs +4C warm.", classes=["tracker_malfunction"])
    rules_file = rag._rules_file(pid)
    assert rules_file.is_file()

    rag_zip = create_backup_file(store, home, tmp_path / "rag_backup.zip")
    try:
        with zipfile.ZipFile(rag_zip, "r") as zf:
            assert f"vlm_rag/{rules_file.name}" in zf.namelist()
        rules_file.unlink()
        assert not rules_file.exists()

        res = restore_backup_file(store, home, rag_zip)
        assert res["restored"] is True
        assert rules_file.is_file()
        restored_titles = {r["title"] for r in HybridRAGStore(home).list_rules(pid)}
        assert "Site Stow Angle Rule" in restored_titles

        restore_backup_file(store, home, plain_zip)
        assert not rules_file.exists()
    finally:
        plain_zip.unlink(missing_ok=True)
        rag_zip.unlink(missing_ok=True)
