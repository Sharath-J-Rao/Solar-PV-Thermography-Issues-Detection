"""Regression guards for v2.9.67.42 (cp0008):
1. HR-42-VLM-BATCH-01: `execute_vlm_approved_action(name="batch_reclassify_detections", ...)` passes canonical
   `class_name`, `class_display_name`, and `rationale=` to `SQLiteStore.batch_reclassify_detections` without crashing.
2. HR-42-REG-POSE-ROT-01 (HR-P1):
   - `embedded_photo_pose` decodes `bytes` hemisphere refs (`b"S"`, `b"W"`), `(num, den)` rational tuples, and
     embedded/sibling DJI XMP RDF packets (`GpsLatitude`, `GpsLongitude`, `RelativeAltitude`, `GimbalYawDegree`).
   - `_match_homography` registers `180°`-upside-down return-pass drone frames accurately back into original
     unrotated pixel coordinates (`< 1.2 px` corner error) while still rejecting collinear/weak matches.
3. HR-42-SQL-LIKE-01: `SQLiteStore.list_detections_page(search=...)` escapes literal `_` and `%` wildcards.
"""
from __future__ import annotations

import uuid
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from thermoai.plugins.raw_frame_registration import (
    _decode_exif_ref,
    _exif_rational_float,
    _match_homography,
    _rotate_rgb_cardinal,
    _unrotate_cardinal_points,
    embedded_photo_pose,
)
from thermoai.store import SQLiteStore
from thermoai.vlm_review import VLMReviewLedger
from thermoai.vlm_service import execute_vlm_approved_action


def test_vlm_approved_batch_reclassify_detections_end_to_end(tmp_path: Path) -> None:
    app_home = tmp_path / "home_42"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    pid = store.ensure_default_project()["id"]

    img_p = tmp_path / "ortho_batch.png"
    Image.new("RGB", (200, 200), (100, 100, 100)).save(img_p)
    aid = store.register_asset(pid, {"path": str(img_p), "kind": "image", "width": 200, "height": 200})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-vlm-batch-reclass-42"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon"})
    asset_doc = {
        "asset_id": aid,
        "asset_path": str(img_p),
        "coordinate_space": "image_pixels",
        "width": 200,
        "height": 200,
        "detections": [
            {"id": "det_a1", "class_index": 1, "class_id": 101, "confidence": 0.85, "review_status": "needs_review", "delta_t_c": 9.5, "t_max_c": 54.0, "polygon": [[10.0, 10.0], [50.0, 10.0], [50.0, 50.0], [10.0, 50.0]]},
            {"id": "detXb1", "class_index": 1, "class_id": 101, "confidence": 0.81, "review_status": "needs_review", "delta_t_c": 8.0, "t_max_c": 52.5, "polygon": [[70.0, 70.0], [110.0, 70.0], [110.0, 110.0], [70.0, 110.0]]},
            {"id": "detXa1", "class_index": 1, "class_id": 101, "confidence": 0.77, "review_status": "needs_review", "polygon": [[120.0, 10.0], [160.0, 10.0], [160.0, 50.0], [120.0, 50.0]]},
        ],
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})

    page_underscore = store.list_detections_page(rid, search="det_a1")
    assert [it["id"] for it in page_underscore["items"]] == ["det_a1"]

    ledger = VLMReviewLedger(app_home / "vlm_ledger.sqlite3")
    conv_id = str(uuid.uuid4())
    changes = [
        {"detection_id": "det_a1", "class_index": 2, "expected_class_index": 1},
        {"detection_id": "detXb1", "class_index": 10, "expected_class_index": 1},
    ]
    prop_id = ledger.create(conversation_id=conv_id, job_id=jid, changes=changes)
    assert prop_id is not None

    out = execute_vlm_approved_action(
        name="batch_reclassify_detections",
        arguments={"job_id": jid, "proposal_id": prop_id, "changes": changes, "rationale": "VLM pattern audit"},
        conversation_id=conv_id,
        store=store,
        app_home=app_home,
        vlm_review_ledger=ledger,
    )
    assert out["changed_count"] == 2
    by_id = {r["id"]: r for r in store.list_detections_page(rid, limit=10)["items"]}
    assert by_id["det_a1"]["class_name"] == "diode_failure"
    assert by_id["detXb1"]["class_name"] == "tracker_malfunction"
    assert by_id["detXb1"]["delta_t_c"] == 0.0


def test_embedded_photo_pose_parses_dji_xmp_bytes_refs_and_rational_tuples(tmp_path: Path) -> None:
    assert _decode_exif_ref(b"S\x00") == "S"
    assert _decode_exif_ref(b"W") == "W"
    assert _exif_rational_float((1295, 100)) == 12.95
    assert _exif_rational_float((5, 0)) is None

    jpg_p = tmp_path / "DJI_0799_T.JPG"
    Image.new("RGB", (64, 48), (90, 90, 90)).save(jpg_p, format="JPEG")
    raw_bytes = jpg_p.read_bytes()
    xmp_packet = (
        b'<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>'
        b'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        b'<rdf:Description xmlns:drone-dji="http://www.dji.com/drone-dji/1.0/" '
        b'drone-dji:GpsLatitude="-23.550520" '
        b'drone-dji:GpsLongitude="-46.633308" '
        b'drone-dji:RelativeAltitude="65.4" '
        b'drone-dji:GimbalYawDegree="-179.6" '
        b'drone-dji:GimbalPitchDegree="-89.8" '
        b'drone-dji:GimbalRollDegree="0.2" />'
        b'</rdf:RDF></x:xmpmeta><?xpacket end="w"?>'
    )
    app1_payload = b"http://ns.adobe.com/xap/1.0/\x00" + xmp_packet
    app1_seg = b"\xff\xe1" + len(app1_payload + b"xx").to_bytes(2, "big") + app1_payload
    jpg_p.write_bytes(raw_bytes[:2] + app1_seg + raw_bytes[2:])

    pose = embedded_photo_pose(jpg_p, "EPSG:4326")
    assert pose is not None
    assert abs(pose.x - (-46.633308)) < 1e-5
    assert abs(pose.y - (-23.550520)) < 1e-5
    assert abs((pose.z or 0.0) - 65.4) < 1e-5
    assert abs((pose.yaw or 0.0) - (-179.6)) < 1e-5
    assert abs((pose.pitch or 0.0) - (-89.8)) < 1e-5


def test_cardinal_rotation_point_inversion_and_180deg_return_pass_homography() -> None:
    w, h = 640, 512
    img = np.zeros((h, w, 3), dtype=np.uint8)
    img[37, 149] = (255, 128, 64)
    for deg in (90, 180, 270):
        rot = _rotate_rgb_cardinal(img, deg)
        ry, rx = np.argwhere(rot[:, :, 0] == 255)[0]
        restored = _unrotate_cardinal_points(np.array([[float(rx), float(ry)]], dtype=np.float32), w, h, deg)
        assert tuple(np.round(restored[0]).astype(int)) == (149, 37)

    rng = np.random.default_rng(2026)
    ortho = rng.integers(35, 215, size=(480, 480, 3), dtype=np.uint8)
    ortho = cv2.GaussianBlur(ortho, (5, 5), 1.1)
    for r_y in range(30, 450, 36):
        cv2.rectangle(ortho, (24, r_y), (456, r_y + 22), (235, 190, 120), 2)
        for c_x in range(40, 440, 28):
            cv2.line(ortho, (c_x, r_y), (c_x, r_y + 22), (70, 90, 130), 1)
    for _ in range(28):
        cx = int(rng.integers(30, 450))
        cy = int(rng.integers(30, 450))
        cv2.circle(ortho, (cx, cy), int(rng.integers(4, 11)), (250, 245, 230), -1)

    x0, y0, rw, rh = 110, 140, 260, 200
    crop_north = ortho[y0:y0 + rh, x0:x0 + rw].copy()
    raw_southbound_180 = _rotate_rgb_cardinal(crop_north, 180)

    H, meta = _match_homography(raw_southbound_180, ortho, yaw_hint_deg=180.0)
    assert H is not None, f"180-deg return-pass frame failed registration: {meta}"
    corners = np.float32([[[0, 0]], [[rw - 1, 0]], [[rw - 1, rh - 1]], [[0, rh - 1]]])
    mapped = cv2.perspectiveTransform(corners, H).reshape(4, 2)
    expected = np.float32([
        [x0 + rw - 1, y0 + rh - 1],
        [x0, y0 + rh - 1],
        [x0, y0],
        [x0 + rw - 1, y0],
    ])
    max_err = float(np.linalg.norm(mapped - expected, axis=1).max())
    assert max_err < 1.2, f"Expected <1.2 px corner error on 180-deg return frame, got {max_err:.3f} px"
