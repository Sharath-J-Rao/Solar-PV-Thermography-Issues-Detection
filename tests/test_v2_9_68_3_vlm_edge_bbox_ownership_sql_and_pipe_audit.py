"""Regression guards for v2.9.68.3 (cp0074) — VLM Tiny/Edge BBox Grounding, Fail-Closed Ownership, SQL Allowlists & Subprocess Pipe Reap."""
from __future__ import annotations

import ast
from pathlib import Path
from PIL import Image
import pytest

from thermoai.dataset_index import DatasetIndexService
from thermoai.store import SQLiteStore
from thermoai.vlm_review import (
    CropBounds,
    VLMReviewError,
    VLMReviewLedger,
    asset_polygon_to_qwen_bbox_2d,
    encode_crop_jpeg_bytes,
    padded_crop_bounds,
    qwen_bbox_2d_to_asset_geometry,
)
from thermoai.vlm_service import _lookup_detections_by_ids, execute_vlm_approved_action


def test_vlm_tiny_edge_crop_bbox2d_roundtrip_and_inbounds_clamping(tmp_path: Path) -> None:
    img_p = tmp_path / "corner_hotspot.png"
    im = Image.new("RGB", (100, 100), (40, 40, 40))
    for x in range(1, 5):
        for y in range(1, 5):
            im.putpixel((x, y), (250, 220, 180))
    im.save(img_p)

    poly_corner = [[1.0, 1.0], [5.0, 1.0], [5.0, 5.0], [1.0, 5.0]]
    raw_cb = padded_crop_bounds(poly_corner, 100, 100)
    assert raw_cb == CropBounds(0, 0, 6, 6)

    jpg_bytes, enc_cb = encode_crop_jpeg_bytes(img_p, {"polygon": poly_corner})
    assert len(jpg_bytes) > 64
    assert (enc_cb.left, enc_cb.top, enc_cb.right, enc_cb.bottom) == (0, 0, 6, 6)
    assert enc_cb == CropBounds(0, 0, 6, 6)
    el, et, er, eb = enc_cb.effective_window
    assert (er - el, eb - et) == (32, 32)
    assert el < 0 and et < 0

    bbox_0_1000 = asset_polygon_to_qwen_bbox_2d(poly_corner, enc_cb)
    assert 380 <= bbox_0_1000[0] <= 480 and 500 <= bbox_0_1000[2] <= 620

    mapped = qwen_bbox_2d_to_asset_geometry(bbox_0_1000, enc_cb)
    bx1, by1, bx2, by2 = mapped["box_xyxy_px"]
    assert abs(bx1 - 1.0) <= 0.6 and abs(by1 - 1.0) <= 0.6
    assert abs(bx2 - 5.0) <= 0.6 and abs(by2 - 5.0) <= 0.6

    edge_clamped = qwen_bbox_2d_to_asset_geometry([0, 0, 600, 600], enc_cb)
    assert all(0.0 <= float(pt[0]) <= 100.0 and 0.0 <= float(pt[1]) <= 100.0 for pt in edge_clamped["polygon"])


def test_vlm_fail_closed_job_ownership_duplicate_id_chunking_tech_exclusion_and_feedback_sync(tmp_path: Path) -> None:
    home = tmp_path / "app_home"
    home.mkdir()
    store = SQLiteStore(home / "app.sqlite3")
    ledger = VLMReviewLedger(home / "vlm_ledger.sqlite3")
    pid = store.ensure_default_project()["id"]

    img_p = tmp_path / "poly_ortho.png"
    Image.new("RGB", (128, 128), (90, 90, 90)).save(img_p)
    aid = store.register_asset(pid, {"path": str(img_p), "kind": "image", "width": 128, "height": 128})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-vlm-sec-74"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    det_doc = {
        "id": "det-sec-1",
        "class_index": 1,
        "class_id": 101,
        "confidence": 0.86,
        "polygon": [[20.0, 20.0], [60.0, 20.0], [60.0, 60.0], [20.0, 60.0]],
    }
    store.persist_inference_result(jid, {
        "module_type": "crystalline_silicon",
        "assets": [{"asset_id": aid, "asset_path": str(img_p), "coordinate_space": "image_pixels", "width": 128, "height": 128, "detections": [det_doc]}],
    })
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [{"asset_id": aid, "asset_path": str(img_p), "detection_count": 1}]})
    cid = "11111111-2222-3333-4444-555555555555"

    dup_query = [" det-sec-1 ", "det-sec-1", *[f"nonexistent-{i}" for i in range(300)]]
    found_dup = _lookup_detections_by_ids(store, rid, dup_query)
    assert len(found_dup) == 1 and found_dup[0]["id"] == "det-sec-1"

    for bad_jid in ("", "unknown-job-999"):
        with pytest.raises(VLMReviewError, match="Inference job not found"):
            execute_vlm_approved_action(
                name="review_detection",
                arguments={"job_id": bad_jid, "detection_id": "det-sec-1", "status": "rejected", "exclude": True},
                conversation_id=cid, store=store, app_home=home, vlm_review_ledger=ledger,
            )
        with pytest.raises(VLMReviewError, match="Inference job not found"):
            execute_vlm_approved_action(
                name="batch_review_detections",
                arguments={"job_id": bad_jid, "decisions": [{"detection_id": "det-sec-1", "status": "rejected", "exclude": True}]},
                conversation_id=cid, store=store, app_home=home, vlm_review_ledger=ledger,
            )

    rows_now = _lookup_detections_by_ids(store, rid, ["det-sec-1"])
    assert len(rows_now) == 1 and rows_now[0]["excluded"] is False

    with pytest.raises(VLMReviewError, match="not applicable to crystalline_silicon"):
        execute_vlm_approved_action(
            name="reclassify_detection",
            arguments={"job_id": jid, "detection_id": "det-sec-1", "class_index": 21},
            conversation_id=cid, store=store, app_home=home, vlm_review_ledger=ledger,
        )
    with pytest.raises(VLMReviewError, match="not applicable to crystalline_silicon"):
        execute_vlm_approved_action(
            name="refine_detection_bbox",
            arguments={"job_id": jid, "detection_id": "det-sec-1", "class_index": 21, "polygon": [[22.0, 22.0], [58.0, 22.0], [58.0, 58.0], [22.0, 58.0]]},
            conversation_id=cid, store=store, app_home=home, vlm_review_ledger=ledger,
        )

    execute_vlm_approved_action(
        name="review_detection",
        arguments={"job_id": jid, "detection_id": "det-sec-1", "status": "rejected", "exclude": True, "notes": "Sun glare"},
        conversation_id=cid, store=store, app_home=home, vlm_review_ledger=ledger,
    )
    hn_root = home / "negative_samples" / "hard_negatives"
    assert any(hn_root.rglob("*.png")), "Expected reviewer hard-negative PNG crop on VLM rejection"

    execute_vlm_approved_action(
        name="review_detection",
        arguments={"job_id": jid, "detection_id": "det-sec-1", "status": "confirmed", "exclude": False, "notes": "Verified hotspot"},
        conversation_id=cid, store=store, app_home=home, vlm_review_ledger=ledger,
    )
    after_confirm = _lookup_detections_by_ids(store, rid, ["det-sec-1"])[0]
    assert after_confirm["review_status"] == "confirmed"
    assert after_confirm["excluded"] is False
    assert not any(hn_root.rglob("*.png")), "Stale hard-negative crop must be removed once detection is confirmed"


def test_dataset_index_zero_dynamic_sql_and_tunnel_pipe_reap(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    di_src = (root / "thermoai/dataset_index.py").read_text(encoding="utf-8")
    tree = ast.parse(di_src, filename="dataset_index.py")
    joined_execs = [
        n.lineno for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in {"execute", "executemany"}
        and n.args and isinstance(n.args[0], ast.JoinedStr)
    ]
    assert joined_execs == [], f"Expected 0 JoinedStr SQL queries in dataset_index.py, found lines {joined_execs}"

    store = SQLiteStore(tmp_path / "idx.sqlite3")
    scan_dir = tmp_path / "scan_root"
    scan_dir.mkdir()
    f1 = scan_dir / "a.geojson"
    f1.write_text('{"type":"FeatureCollection","features":[]}', encoding="utf-8")
    svc = DatasetIndexService(store)
    svc.scan(scan_dir)
    assert svc.list_files(scan_dir, include_missing=False)["total"] == 1
    f1.unlink()
    svc.scan(scan_dir)
    assert svc.list_files(scan_dir, include_missing=False)["total"] == 0
    assert svc.list_files(scan_dir, include_missing=True)["total"] == 1

    si_src = (root / "thermoai/routes/system_integrations.py").read_text(encoding="utf-8")
    assert si_src.count("proc.wait(timeout=2.0)") >= 4
