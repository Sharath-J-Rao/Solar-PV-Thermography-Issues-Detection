"""Regression tests for v2.9.28 VLM proposal rollback & JSON/16-bit crop fixes, Label Inspector image/PAM backup, and Annotation YAML/WKT fixes."""
from __future__ import annotations

import uuid
from pathlib import Path

import numpy as np


def test_vlm_parse_json_response_handles_surrounding_prose_and_fenced_blocks() -> None:
    from thermoai.vlm_review import _parse_json_response

    wrapped_fenced = (
        "Here is my visual inspection summary:\n"
        "```json\n"
        '{"items": [{"detection_id": "d-1", "matches_pattern": true, "pattern": "edge heat", '
        '"suggested_class": "Hotspot", "confidence": 0.91, "uncertain": false, "explanation": "clear"}]}\n'
        "```\nLet me know if you want another batch."
    )
    parsed1 = _parse_json_response(wrapped_fenced)
    assert len(parsed1["items"]) == 1
    assert parsed1["items"][0]["detection_id"] == "d-1"

    wrapped_raw = 'Analysis complete: {"items": [{"detection_id": "d-2", "matches_pattern": false}]} — end.'
    parsed2 = _parse_json_response(wrapped_raw)
    assert len(parsed2["items"]) == 1
    assert parsed2["items"][0]["detection_id"] == "d-2"


def test_vlm_proposal_release_consumed_restores_retry_when_store_commit_fails(tmp_path: Path) -> None:
    from thermoai.vlm_review import VLMReviewError, VLMReviewLedger

    ledger = VLMReviewLedger(tmp_path / "proposals.sqlite3")
    conv_id = str(uuid.uuid4())
    changes = [{"detection_id": "det-42", "class_index": 26, "expected_class_index": 5}]
    proposal_id = ledger.create(conversation_id=conv_id, job_id="job-99", changes=changes)
    assert proposal_id is not None

    ledger.validate(proposal_id, conversation_id=conv_id, job_id="job-99", changes=changes, consume=True)
    try:
        ledger.validate(proposal_id, conversation_id=conv_id, job_id="job-99", changes=changes, consume=True)
        raise AssertionError("Expected VLMReviewError while proposal is consumed")
    except VLMReviewError:
        pass

    ledger.release_consumed(proposal_id, conversation_id=conv_id, job_id="job-99")
    ledger.validate(proposal_id, conversation_id=conv_id, job_id="job-99", changes=changes, consume=True)


def test_16bit_thermal_png_crop_and_negative_preview_do_not_clip_to_solid_white(tmp_path: Path) -> None:
    import base64
    from io import BytesIO
    from PIL import Image
    from thermoai.negative_samples import preview_negative_source
    from thermoai.vlm_review import encode_crop_jpeg_bytes

    y_grid, x_grid = np.mgrid[0:120, 0:160]
    raw_u16 = (28000 + (x_grid * 30) + (y_grid * 15)).astype(np.uint16)
    png16 = tmp_path / "thermal_16bit.png"
    Image.fromarray(raw_u16, mode="I;16").save(png16)

    jpeg_bytes, bounds = encode_crop_jpeg_bytes(
        png16, {"polygon": [[30, 30], [120, 30], [120, 90], [30, 90]]}
    )
    assert (bounds.width, bounds.height) > (0, 0)
    with Image.open(BytesIO(jpeg_bytes)) as crop_im:
        arr = np.asarray(crop_im, dtype=np.uint8)
        assert float(arr.std()) > 25.0

    neg_prev = preview_negative_source(str(png16))
    assert neg_prev["width"] == 160 and neg_prev["height"] == 120
    prev_bytes = base64.b64decode(neg_prev["preview"].split(",", 1)[1])
    with Image.open(BytesIO(prev_bytes)) as prev_im:
        prev_arr = np.asarray(prev_im, dtype=np.uint8)
        assert float(prev_arr.std()) > 25.0


def test_label_inspector_clearing_boxes_backs_up_image_and_removes_png_aux_xml(tmp_path: Path) -> None:
    from PIL import Image
    from thermoai.labelinspector import BACKUP_DIR, SaveRequest, build_router

    ds_root = tmp_path / "dataset_inspect"
    (ds_root / "images").mkdir(parents=True)
    (ds_root / "labels").mkdir(parents=True)
    img_path = ds_root / "images" / "tile_001.png"
    Image.new("RGB", (64, 64), (40, 80, 120)).save(img_path)
    pam_sidecar = ds_root / "images" / "tile_001.png.aux.xml"
    pgw_sidecar = ds_root / "images" / "tile_001.pgw"
    pam_sidecar.write_text("<PAMDataset/>", encoding="utf-8")
    pgw_sidecar.write_text("0.05\n0\n0\n-0.05\n500000\n5000000\n", encoding="utf-8")
    lbl_path = ds_root / "labels" / "tile_001.txt"
    lbl_path.write_text("0 0.1 0.1 0.5 0.1 0.5 0.5 0.1 0.5\n", encoding="utf-8")
    (ds_root / "data.yaml").write_text("names:\n  0: hotspot\n", encoding="utf-8")

    router = build_router()
    save_endpoint = next(
        r.endpoint
        for r in router.routes
        if getattr(r, "path", "").endswith("/label") and "PUT" in getattr(r, "methods", set())
    )
    res = save_endpoint(SaveRequest(root=str(ds_root), image="images/tile_001.png", text=""))
    assert res["deleted"] is True
    assert not img_path.exists()
    assert not lbl_path.exists()
    assert not pam_sidecar.exists()
    assert not pgw_sidecar.exists()
    assert "images/tile_001.png.aux.xml" in res["deleted_sidecars"]
    assert "images/tile_001.pgw" in res["deleted_sidecars"]
    assert res["image_backup"] and (ds_root / res["image_backup"]).is_file()
    assert len(list((ds_root / BACKUP_DIR).rglob("tile_001.png.aux.xml"))) == 1


def test_annotation_yaml_quotes_special_paths_and_copilot_ui_monitors_chained_jobs() -> None:
    root = Path(__file__).resolve().parents[1]
    ann_src = (root / "thermoai" / "annotation.py").read_text(encoding="utf-8")
    assert "json.dumps(root.resolve().as_posix(), ensure_ascii=False)" in ann_src
    assert '"native_crs_wkt": getattr(info, "crs_wkt", None)' in ann_src

    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert "['start_training', 'train_from_make_data_job'].includes(action.tool)" in html
    assert "['start_detection', 'detect_from_training_job'].includes(action.tool)" in html
