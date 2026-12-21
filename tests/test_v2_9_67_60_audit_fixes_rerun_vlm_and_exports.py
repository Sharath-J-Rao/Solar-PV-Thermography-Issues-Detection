"""Behavioral regression tests for v2.9.67.60 (cp0026) audit fixes & E2E validation tuple unwrap."""
from __future__ import annotations

from io import BytesIO
import json
import math
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import numpy as np
from PIL import Image
import tifffile
import torch

from thermoai.annotation import list_review_dataset_yamls, remove_confirmed_positive_feedback_for_detection
from thermoai.batch_detect_compare import export_batch_site
from thermoai.config import load_class_map
from thermoai.export import render_single_issue_marked_jpeg
from thermoai.folder_supervision import FolderMaskedE2ELoss
from thermoai.inference_job_runner import resolve_vram_aware_batch_size
from thermoai.missed_diagnostics import check_issue_in_raw_images
from thermoai.missed_geojson_import import import_missed_issues_from_geojson
from thermoai.store import SQLiteStore
from thermoai.vlm_review import (
    CropBounds,
    asset_polygon_to_qwen_bbox_2d,
    compute_qwen_canvas_padding,
    qwen_bbox_2d_to_asset_geometry,
    resolve_qwen_patch_multiple,
)
from thermoai.vlm_service import _parse_optional_vlm_json_block


def test_e2e_loss_unwraps_eval_validation_tuple_preds() -> None:
    """Reproduce and guard against `TypeError: tuple indices must be integers or slices, not str` during OBB eval/val."""
    class _BranchLossStub:
        def __init__(self, vals):
            self._vals = torch.tensor(vals, dtype=torch.float32)

        def loss(self, branch_preds, batch):
            assert isinstance(branch_preds, dict) and "boxes" in branch_preds
            return self._vals.sum(), self._vals.clone()

    base = SimpleNamespace(model=[SimpleNamespace(nc=41)])
    e2e = object.__new__(FolderMaskedE2ELoss)
    e2e.one2many = _BranchLossStub([1.2, 2.0, 0.2, 0.01])
    e2e.one2one = _BranchLossStub([0.6, 1.0, 0.1, 0.01])
    e2e.o2m = 0.8
    e2e.o2o = 0.2
    e2e._base_model_ref = lambda: base
    e2e._o2m_nonfinite_count = 0
    e2e._o2o_nonfinite_count = 0
    e2e._telemetry_call_count = 0
    e2e._telemetry_sample_interval = 25

    branch_dict = {
        "one2many": {"boxes": torch.zeros((1, 4, 10))},
        "one2one": {"boxes": torch.zeros((1, 4, 10))},
    }
    # 1. Train mode: dict input
    loss_train, items_train = e2e(branch_dict, {})
    assert torch.isfinite(loss_train).all() and items_train.shape == (4,)

    # 2. Eval / OBBValidator mode: 2-tuple (decoded_inference_tensor, raw_branch_dict)
    decoded_eval = torch.zeros((1, 300, 7), dtype=torch.float32)
    loss_val, items_val = e2e((decoded_eval, branch_dict), {})
    assert torch.allclose(loss_train, loss_val)
    assert torch.allclose(items_train, items_val)


def test_frontend_jsx_bindings_and_ortho_strip_wiring() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "React.Fragment" not in html
    assert "import_jsx_runtime.Fragment" in html
    assert "/issue-ortho-strip" in html

    dp_start = html.index("function DetectPage(")
    dp_end = html.index("\nfunction ", dp_start + 20)
    dp_body = html[dp_start:dp_end]
    assert 'label: jsxs("span"' not in dp_body
    assert 'import_jsx_runtime.jsxs("span"' in dp_body

    ds_src = (root / "thermoai/routes/detection_status.py").read_text(encoding="utf-8")
    assert '@router.get("/api/v1/detect/{job_id}/detections/{detection_id}/issue-ortho-strip")' in ds_src
    tjr_src = (root / "thermoai/training_job_runner.py").read_text(encoding="utf-8")
    assert "resolved_run_config.json" in tjr_src
    assert tjr_src.index("configured_seed =") < tjr_src.index("resolved_run_config.json")


def test_vram_aware_batch_scaling_tiers() -> None:
    gib = 1024 ** 3
    assert resolve_vram_aware_batch_size(32, "cuda:0", total_vram_bytes=24 * gib) == 32
    assert resolve_vram_aware_batch_size(32, "cuda:0", total_vram_bytes=12 * gib) == 16
    assert resolve_vram_aware_batch_size(32, "cuda:0", total_vram_bytes=8 * gib) == 8
    assert resolve_vram_aware_batch_size(8, "cuda:0", total_vram_bytes=24 * gib) == 32
    assert resolve_vram_aware_batch_size(8, "cuda:0", total_vram_bytes=16 * gib) == 16
    assert resolve_vram_aware_batch_size(8, "cuda:0", total_vram_bytes=6 * gib) == 8
    assert resolve_vram_aware_batch_size(12, "cuda:0", total_vram_bytes=24 * gib) == 12
    assert resolve_vram_aware_batch_size(32, "cpu", total_vram_bytes=24 * gib) == 32


def test_tiff_strip_512_vs_unclipped_raw_frame(tmp_path: Path, monkeypatch) -> None:
    import thermoai.export as exp_mod
    from thermoai.ingest import AssetInspection

    tif_p = tmp_path / "large_ortho.tif"
    arr = np.full((1200, 1600, 3), 90, dtype=np.uint8)
    arr[680:720, 880:920, 0] = 245
    tifffile.imwrite(str(tif_p), arr)

    # Verify windowed GeoTIFF reader path requests ONLY a 512x512 window (never 1600x1200)
    read_calls: list[tuple[int, int, int, int]] = []

    def _fake_inspect(path, *, calculate_hash=False, **kw):
        return SimpleNamespace(width=1600, height=1200, kind="raster", sha256=None)

    from contextlib import contextmanager

    @contextmanager
    def _fake_window_reader(path, info):
        def _rw(x0, y0, w, h):
            read_calls.append((int(x0), int(y0), int(w), int(h)))
            sub = np.moveaxis(arr[y0:y0 + h, x0:x0 + w, :], 2, 0)
            valid = np.ones((h, w), dtype=bool)
            return sub, valid
        yield _rw, (0.0, 255.0)

    import thermoai.ingest as ing_mod
    import thermoai.inference as inf_mod
    monkeypatch.setattr(ing_mod, "inspect_asset", _fake_inspect)
    monkeypatch.setattr(inf_mod, "_open_asset_window_reader", _fake_window_reader)

    cmap = load_class_map()
    det = {
        "detection_id": "det-win-1",
        "class_index": 1,
        "marker_px": [900.0, 700.0],
        "polygon_px": [[880.0, 680.0], [920.0, 680.0], [920.0, 720.0], [880.0, 720.0]],
    }
    strip_bytes = exp_mod.render_single_issue_marked_jpeg(tif_p, det, cmap)
    assert read_calls == [(644, 444, 512, 512)], f"Expected exact 512x512 window read, got {read_calls}"
    with Image.open(BytesIO(strip_bytes)) as im:
        assert im.size == (512, 512)

    # Raw 640x512 drone thermal frame with crop_to_strip=False preserves full 640x512 dimensions
    raw_jpg_p = tmp_path / "DJI_0042_T.JPG"
    Image.new("RGB", (640, 512), (45, 25, 80)).save(raw_jpg_p, format="JPEG")
    full_raw_bytes = render_single_issue_marked_jpeg(
        raw_jpg_p,
        {"detection_id": "det-raw-1", "marker_px": [420.0, 260.0]},
        cmap,
        crop_to_strip=False,
    )
    with Image.open(BytesIO(full_raw_bytes)) as rim:
        assert rim.size == (640, 512)


def test_batch_rerun_replaces_feedback_zip_and_sqlite_records(tmp_path: Path) -> None:
    app_home = tmp_path / "app_home"
    app_home.mkdir()
    store = SQLiteStore(app_home / "hr.sqlite3")
    pid = store.ensure_default_project()["id"]

    ortho_p = tmp_path / "11A101.png"
    Image.new("RGB", (320, 320), (110, 110, 110)).save(ortho_p)
    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 320, "height": 320})

    cmap = load_class_map()
    diode_entry = next(v for v in cmap.model_by_index.values() if v["name"] == "diode_failure")
    geo_data = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
        "features": [
            {
                "type": "Feature",
                "id": "f1",
                "properties": {"class_name": "diode_failure"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[500060.0, 1434940.0], [500100.0, 1434940.0], [500100.0, 1434900.0], [500060.0, 1434900.0], [500060.0, 1434940.0]]],
                },
            }
        ],
    }

    req1 = {"mode": "orthomosaic_only", "module_type": "crystalline_silicon", "asset_path": str(ortho_p), "batch_id": "batch-run-1"}
    rid1 = store.create_run(pid, "ortho_only", req1)
    store.link_run_asset(rid1, aid, role="inference_input")
    jid1 = "job-batch-rerun-1"
    store.create_job(jid1, pid, rid1, "inference", req1)
    asset_doc_1 = {
        "asset_id": aid, "asset_path": str(ortho_p), "coordinate_space": "georeferenced",
        "crs": "EPSG:32643", "transform": [1.0, 0.0, 500000.0, 0.0, -1.0, 1435000.0],
        "width": 320, "height": 320, "detections": [],
    }
    store.persist_inference_result(jid1, {"module_type": "crystalline_silicon", "assets": [asset_doc_1]})
    store.update_job(jid1, status="running", phase="geojson_compare", result={"module_type": "crystalline_silicon", "assets": [asset_doc_1]})
    cmp1 = import_missed_issues_from_geojson(
        _batch_in_progress=True, store=store, app_home=app_home, job_id=jid1,
        asset_path=str(ortho_p), geojson_data=geo_data, review_geojson_only=True,
    )
    assert cmp1["imported_missed_count"] == 1
    zip1 = export_batch_site(store, app_home, pid, rid1, jid1, asset_doc_1, "11A101.png")
    store.update_job(jid1, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc_1], "image_detection_zip": zip1})

    missed_root = app_home / "reviewed_missed_issues" / pid
    tp_root = app_home / "reviewed_confirmed_positives" / pid
    exports_dir = app_home / "projects" / pid / "exports"
    assert len(list_review_dataset_yamls(missed_root)) == 1
    assert len(list_review_dataset_yamls(tp_root)) == 0
    zips_after_1 = list(exports_dir.glob("*_batch_detections.zip"))
    assert len(zips_after_1) == 1
    with ZipFile(zips_after_1[0], "r") as zf1:
        assert any("/issue_images/" in n for n in zf1.namelist())

    req2 = {"mode": "orthomosaic_only", "module_type": "crystalline_silicon", "asset_path": str(ortho_p), "batch_id": "batch-run-2"}
    rid2 = store.create_run(pid, "ortho_only", req2)
    store.link_run_asset(rid2, aid, role="inference_input")
    jid2 = "job-batch-rerun-2"
    store.create_job(jid2, pid, rid2, "inference", req2)
    asset_doc_2 = {
        **asset_doc_1,
        "detections": [
            {
                "id": "det-diode-hit",
                "class_index": int(diode_entry["model_index"]),
                "class_id": int(diode_entry["class_id"]),
                "confidence": 0.94,
                "polygon": [[60.0, 60.0], [100.0, 60.0], [100.0, 100.0], [60.0, 100.0]],
            }
        ],
    }
    store.persist_inference_result(jid2, {"module_type": "crystalline_silicon", "assets": [asset_doc_2]})
    store.update_job(jid2, status="running", phase="geojson_compare", result={"module_type": "crystalline_silicon", "assets": [asset_doc_2]})
    cmp2 = import_missed_issues_from_geojson(
        _batch_in_progress=True, store=store, app_home=app_home, job_id=jid2,
        asset_path=str(ortho_p), geojson_data=geo_data, review_geojson_only=False, reward_matched_positives=True,
    )
    assert cmp2["imported_missed_count"] == 0
    assert cmp2["confirmed_true_positive_count"] == 1
    zip2 = export_batch_site(store, app_home, pid, rid2, jid2, asset_doc_2, "11A101.png")
    store.update_job(jid2, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc_2], "image_detection_zip": zip2})

    assert len(list_review_dataset_yamls(missed_root)) == 0
    assert len(list_review_dataset_yamls(tp_root)) == 1
    zips_after_2 = list(exports_dir.glob("*_batch_detections.zip"))
    assert len(zips_after_2) == 1 and zips_after_2[0].name == zips_after_1[0].name
    assert store.get_job_summary(jid1) is None
    assert store.get_job_summary(jid2)["status"] == "completed"

    assert remove_confirmed_positive_feedback_for_detection(tp_root, job_id=jid2, detection_id="det-diode-hit", asset_path=ortho_p) is True
    assert len(list_review_dataset_yamls(tp_root)) == 0


def test_same_class_guard_and_option2_raw_miss_wiring(tmp_path: Path) -> None:
    app_home = tmp_path / "home_sc"
    app_home.mkdir()
    store = SQLiteStore(app_home / "sc.sqlite3")
    pid = store.ensure_default_project()["id"]
    ortho_p = tmp_path / "sc_ortho.png"
    Image.new("RGB", (256, 256), (100, 100, 100)).save(ortho_p)

    raw_dir = tmp_path / "raw_frames"
    raw_dir.mkdir()
    raw_img = raw_dir / "DJI_0101.JPG"
    raw_arr = np.full((512, 640, 3), 50, dtype=np.uint8)
    raw_arr[100:140, 100:140, :] = 220
    Image.fromarray(raw_arr).save(raw_img, format="JPEG")

    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 256, "height": 256})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon", "conf": 0.25})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-same-cls-guard"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_only", "module_type": "crystalline_silicon", "conf": 0.25})

    cmap = load_class_map()
    hs_entry = next(v for v in cmap.model_by_index.values() if v["name"] == "hotspot")
    asset_doc = {
        "asset_id": aid,
        "asset_path": str(ortho_p),
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": [1.0, 0.0, 500000.0, 0.0, -1.0, 1435000.0],
        "width": 256,
        "height": 256,
        "detections": [
            {
                "id": "det-miscls-1",
                "class_index": int(hs_entry["model_index"]),
                "class_id": int(hs_entry["class_id"]),
                "confidence": 0.88,
                "polygon": [[40.0, 40.0], [90.0, 40.0], [90.0, 90.0], [40.0, 90.0]],
            }
        ],
    }
    res_doc = {
        "module_type": "crystalline_silicon",
        "assets": [asset_doc],
        "registration": {
            "registration_attempts": [
                {
                    "image_path": str(raw_img),
                    "image_name": raw_img.name,
                    "status": "registered",
                    "width": 640,
                    "height": 512,
                    "homography": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
                }
            ]
        },
    }
    store.persist_inference_result(jid, res_doc)
    store.update_job(jid, status="completed", phase="completed", result=res_doc)

    rep = import_missed_issues_from_geojson(
        store=store,
        app_home=app_home,
        job_id=jid,
        asset_path=str(ortho_p),
        geojson_data={
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
            "features": [
                {
                    "type": "Feature",
                    "properties": {"class_name": "diode_failure"},
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [[[500040.0, 1434960.0], [500090.0, 1434960.0], [500090.0, 1434910.0], [500040.0, 1434910.0], [500040.0, 1434960.0]]],
                    },
                }
            ],
        },
        match_same_class_only=True,
        review_geojson_only=False,
        penalize_unmatched_false_positives=True,
    )
    assert rep["imported_missed_count"] == 1
    assert rep["penalized_false_positive_count"] == 0

    chk = check_issue_in_raw_images(
        app_home=app_home,
        store=store,
        job_id=jid,
        polygon=[[100.0, 100.0], [140.0, 100.0], [140.0, 140.0], [100.0, 140.0]],
        class_index=int(hs_entry["model_index"]),
        detection_id="det-miscls-1",
        asset_path=str(ortho_p),
        raw_folder_path=str(raw_dir),
        probe_model=False,
    )
    assert "option2_raw_miss_routing" in chk
    routing = chk["option2_raw_miss_routing"]
    assert routing["source_asset"] == "DJI_0101.JPG"
    assert Path(routing["crop_path"]).is_file()
    assert (app_home / "logs" / "option2_raw_miss_routing.jsonl").is_file()


def test_vlm_canvas_padding_roundtrip_rotated_obb_and_nested_json() -> None:
    assert resolve_qwen_patch_multiple("qwen2.5vl:7b") == 28
    assert resolve_qwen_patch_multiple("Qwen/Qwen2.5-VL-7B-Instruct") == 28
    assert resolve_qwen_patch_multiple("Qwen/Qwen3-VL-8B-Instruct") == 32
    assert resolve_qwen_patch_multiple(None) == 32

    bounds = CropBounds(100, 200, 240, 312)
    layout = compute_qwen_canvas_padding(bounds.width, bounds.height, patch_multiple=32)
    assert (layout["canvas_w"], layout["canvas_h"], layout["pad_x"], layout["pad_y"]) == (160, 128, 10, 8)

    orig_poly = [[120.0, 220.0], [210.0, 220.0], [210.0, 290.0], [120.0, 290.0]]
    bbox_2d = asset_polygon_to_qwen_bbox_2d(orig_poly, bounds, patch_multiple=32)
    recovered = qwen_bbox_2d_to_asset_geometry(bbox_2d, bounds, patch_multiple=32)
    assert abs(recovered["box_xyxy_px"][0] - 120.0) <= 1.0
    assert abs(recovered["box_xyxy_px"][1] - 220.0) <= 1.0
    assert abs(recovered["box_xyxy_px"][2] - 210.0) <= 1.0
    assert abs(recovered["box_xyxy_px"][3] - 290.0) <= 1.0

    ang = math.radians(30.0)
    ux, uy = math.cos(ang), math.sin(ang)
    vx, vy = -uy, ux
    cx, cy, hu, hv = 300.0, 400.0, 40.0, 20.0
    rot_ref = [
        [cx - hu * ux - hv * vx, cy - hu * uy - hv * vy],
        [cx + hu * ux - hv * vx, cy + hu * uy - hv * vy],
        [cx + hu * ux + hv * vx, cy + hu * uy + hv * vy],
        [cx - hu * ux + hv * vx, cy - hu * uy + hv * vy],
    ]
    rot_bounds = CropBounds(200, 300, 400, 500)
    rot_bbox = asset_polygon_to_qwen_bbox_2d(rot_ref, rot_bounds, patch_multiple=32)
    rot_refined = qwen_bbox_2d_to_asset_geometry(rot_bbox, rot_bounds, patch_multiple=32, reference_polygon=rot_ref)
    p0, p1 = rot_refined["polygon"][0], rot_refined["polygon"][1]
    refined_angle = abs(math.degrees(math.atan2(p1[1] - p0[1], p1[0] - p0[0]))) % 90.0
    assert abs(refined_angle - 30.0) <= 1.5

    raw_vlm = (
        "<think>Checking sub-cell hot pattern...</think>\n"
        "Localized cell hotspot confirmed on row 4.\n"
        "```json\n"
        '{"verdict": "accurate", "suggested_class": "hotspot", "bbox_2d": [210, 180, 780, 810], '
        '"telemetry": {"delta_t_c": 14.2, "iec_tier": {"severity": 2}}, "confidence": 0.94}\n'
        "```"
    )
    prose, parsed_json = _parse_optional_vlm_json_block(raw_vlm)
    assert "Localized cell hotspot confirmed" in prose
    assert parsed_json["verdict"] == "accurate"
    assert parsed_json["telemetry"]["iec_tier"]["severity"] == 2
    assert parsed_json["bbox_2d"] == [210, 180, 780, 810]
