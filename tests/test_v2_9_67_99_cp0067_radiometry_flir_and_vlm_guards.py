"""Regression guards for v2.9.67.99 (cp0067) — Radiometry, FLIR & VLM Action Hardening."""
from __future__ import annotations

import struct
from pathlib import Path
from PIL import Image

from thermoai.flir_radiometry import split_flir_seq_frames
from thermoai.radiometry import reconcile_multiframe_glare_temperatures
from thermoai.store import SQLiteStore
from thermoai.vlm_review import VLMReviewError, VLMReviewLedger
from thermoai.vlm_service import (
    consume_vlm_pending_action,
    execute_vlm_approved_action,
    release_vlm_pending_action,
    stage_vlm_pending_action,
)


def test_multiframe_glare_reconciliation_preserves_multi_view_hot_consensus_and_rejects_true_single_spike() -> None:
    real_fault_views = [
        {"t_max_c": 46.0, "t_min_c": 40.0, "t_ref_c": 40.0, "delta_t_c": 6.0, "measurement_state": "radiometric_calibrated", "measurement_quality": "peer_module"},
        {"t_max_c": 57.8, "t_min_c": 40.2, "t_ref_c": 40.2, "delta_t_c": 17.6, "measurement_state": "radiometric_calibrated", "measurement_quality": "peer_module"},
        {"t_max_c": 58.2, "t_min_c": 40.0, "t_ref_c": 40.0, "delta_t_c": 18.2, "measurement_state": "radiometric_calibrated", "measurement_quality": "peer_module"},
        {"t_max_c": 58.5, "t_min_c": 39.8, "t_ref_c": 39.8, "delta_t_c": 18.7, "measurement_state": "radiometric_calibrated", "measurement_quality": "peer_module"},
    ]
    res_fault = reconcile_multiframe_glare_temperatures(real_fault_views)
    assert res_fault["measurement_quality"].endswith("_multiview_verified")
    assert 57.5 <= float(res_fault["t_max_c"]) <= 58.5
    assert float(res_fault["delta_t_c"]) >= 17.5

    glare_views = [
        {"t_max_c": 42.0, "t_min_c": 39.8, "t_ref_c": 39.8, "delta_t_c": 2.2, "measurement_state": "radiometric_calibrated", "measurement_quality": "peer_module"},
        {"t_max_c": 43.2, "t_min_c": 40.0, "t_ref_c": 40.0, "delta_t_c": 3.2, "measurement_state": "radiometric_calibrated", "measurement_quality": "peer_module"},
        {"t_max_c": 43.6, "t_min_c": 40.2, "t_ref_c": 40.2, "delta_t_c": 3.4, "measurement_state": "radiometric_calibrated", "measurement_quality": "peer_module"},
        {"t_max_c": 68.0, "t_min_c": 40.0, "t_ref_c": 40.0, "delta_t_c": 28.0, "measurement_state": "radiometric_calibrated", "measurement_quality": "peer_module"},
    ]
    res_glare = reconcile_multiframe_glare_temperatures(glare_views)
    assert res_glare["measurement_quality"].endswith("_multiview_glare_rejected")
    assert abs(float(res_glare["t_max_c"]) - 43.2) < 1e-6
    assert abs(float(res_glare["t_min_c"]) - 40.0) < 1e-6


def test_flir_seq_splitter_stem_sanitization_and_symlink_rejection(tmp_path: Path) -> None:
    def _fake_fff_frame(fill_byte: bytes) -> bytes:
        hdr = bytearray(128)
        hdr[0:4] = b"FFF\x00"
        struct.pack_into("<II", hdr, 24, 64, 2)
        return bytes(hdr) + (fill_byte * 64)

    seq_file = tmp_path / "weird..name$seq.seq"
    seq_file.write_bytes(_fake_fff_frame(b"A") + _fake_fff_frame(b"B"))

    out_dir = tmp_path / "frames_out"
    frames = split_flir_seq_frames(seq_file, out_dir)
    assert len(frames) == 2
    assert all(f.parent == out_dir and "$" not in f.name for f in frames)

    outside = tmp_path / "outside_dir"
    outside.mkdir()
    sym_out = tmp_path / "sym_frames"
    from _symlink_helper import plant_link_or_win_junction
    plant_link_or_win_junction(sym_out, outside, target_is_directory=True)
    blocked = False
    try:
        split_flir_seq_frames(seq_file, sym_out)
    except ValueError:
        blocked = True
    assert blocked is True


def test_vlm_pending_token_release_and_run_ownership_and_batch_reclassify_tech_rules(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    store = SQLiteStore(home / "app.sqlite3")
    ledger = VLMReviewLedger(home / "vlm_ledger.sqlite3")
    pid = store.ensure_default_project()["id"]

    cid = "11111111-2222-3333-4444-555555555555"
    staged = stage_vlm_pending_action(ledger.path, conversation_id=cid, tool="review_detection", summary="Confirm", arguments={"job_id": "j1", "detection_id": "d1"})
    tok = staged["token"]
    assert consume_vlm_pending_action(ledger.path, token=tok, conversation_id=cid) is not None
    assert consume_vlm_pending_action(ledger.path, token=tok, conversation_id=cid) is None
    assert release_vlm_pending_action(ledger.path, token=tok, conversation_id=cid) is True
    assert consume_vlm_pending_action(ledger.path, token=tok, conversation_id=cid) is not None

    img_p = tmp_path / "poly_site.png"
    Image.new("RGB", (120, 120), (100, 100, 100)).save(img_p)
    aid = store.register_asset(pid, {"path": str(img_p), "kind": "image", "width": 120, "height": 120})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-poly-vlm"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon", "consolidate_technology_classes": True})
    det_payload = {
        "id": "det-poly-1",
        "detection_id": "det-poly-1",
        "model_index": 2,
        "class_index": 2,
        "class_id": 102,
        "class_name": "diode_failure",
        "class_display_name": "Bypass Diode Active",
        "confidence": 0.82,
        "polygon": [[10.0, 10.0], [40.0, 10.0], [40.0, 40.0], [10.0, 40.0]],
        "polygon_px": [[10.0, 10.0], [40.0, 10.0], [40.0, 40.0], [10.0, 40.0]],
    }
    store.persist_inference_result(jid, {
        "module_type": "crystalline_silicon",
        "assets": [{"asset_id": aid, "asset_path": str(img_p), "coordinate_space": "image_pixels", "width": 120, "height": 120, "detections": [det_payload]}],
    })
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [{"asset_id": aid, "asset_path": str(img_p), "detection_count": 1}]})
    persisted_id = store.list_detections_page(rid, limit=5)["items"][0]["id"]

    foreign_blocked = False
    try:
        execute_vlm_approved_action(
            name="review_detection",
            arguments={"job_id": jid, "detection_id": "foreign-det-999", "status": "confirmed"},
            conversation_id=cid,
            store=store,
            app_home=home,
            vlm_review_ledger=ledger,
        )
    except VLMReviewError:
        foreign_blocked = True
    assert foreign_blocked is True

    bad_changes = [{"detection_id": persisted_id, "class_index": 21, "expected_class_index": 2}]
    prop_bad = ledger.create(conversation_id=cid, job_id=jid, changes=bad_changes)
    tech_blocked = False
    try:
        execute_vlm_approved_action(
            name="batch_reclassify_detections",
            arguments={"job_id": jid, "proposal_id": prop_bad, "changes": bad_changes},
            conversation_id=cid,
            store=store,
            app_home=home,
            vlm_review_ledger=ledger,
        )
    except VLMReviewError:
        tech_blocked = True
    assert tech_blocked is True

    pid_changes = [{"detection_id": persisted_id, "class_index": 7, "expected_class_index": 2}]
    prop_ok = ledger.create(conversation_id=cid, job_id=jid, changes=pid_changes)
    res_reclass = execute_vlm_approved_action(
        name="batch_reclassify_detections",
        arguments={"job_id": jid, "proposal_id": prop_ok, "changes": pid_changes},
        conversation_id=cid,
        store=store,
        app_home=home,
        vlm_review_ledger=ledger,
    )
    assert isinstance(res_reclass, dict) and (res_reclass.get("changed_count") == 1 or res_reclass.get("updated_count") == 1 or len(res_reclass.get("results") or []) == 1)
    updated_det = store.list_detections_page(rid, limit=5)["items"][0]
    assert updated_det["class_name"] == "hotspot"
    assert int(updated_det["model_index"]) == 1
