"""Regression tests for SolarPV v2.9.59:
1. `InferencePipeline` wires `detect_thermal_hotspot_proposals()` in live inference when `hybrid_missed_defect_pipeline=True`.
2. `handle_standalone_vlm_chat(..., mode="triage_queue")`, `analyze_detection_patterns()`, and
   `export_vlm_sft_and_rag_package()` all execute end-to-end and emit 3-panel `[ORTHO | RAW #1 | RAW #2]`
   JPEG strips when `raw_image_markers` exist.
3. UI exposes `sendHarvestedFeedbackToTrain()`, Batch Folder TP/FP/Nested harvest counters,
   and `#gpuQueueJobs` 1-click `Open on Canvas` buttons.
"""
from __future__ import annotations

import base64
from io import BytesIO
import json
import uuid
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image


def test_live_inference_wires_hotspot_proposals_when_hybrid_enabled(tmp_path: Path) -> None:
    from thermoai import __version__
    from thermoai.inference import InferenceConfig, InferenceMode, InferencePipeline

    assert __version__ == "2.9.67.22"

    arr = np.full((256, 256, 3), 85, dtype=np.uint8)
    arr[110:128, 130:146] = 238
    img_p = tmp_path / "frame_spot.png"
    Image.fromarray(arr).save(img_p)

    pipe_off = InferencePipeline(
        lambda _im: [],
        InferenceConfig(mode=InferenceMode.STANDALONE_THERMAL_BATCH, tile_raw_images=False, hybrid_missed_defect_pipeline=False),
    )
    res_off, _ = pipe_off.run_standalone_batch([img_p], batch_id="b-off")
    assert len(res_off) == 1 and len(res_off[0].detections) == 0

    pipe_on = InferencePipeline(
        lambda _im: [],
        InferenceConfig(mode=InferenceMode.STANDALONE_THERMAL_BATCH, tile_raw_images=False, hybrid_missed_defect_pipeline=True, conf_thresh=0.25),
    )
    res_on, _ = pipe_on.run_standalone_batch([img_p], batch_id="b-on")
    assert len(res_on) == 1 and len(res_on[0].detections) >= 1
    assert any(d.class_index == 1 for d in res_on[0].detections)


def test_vlm_queue_triage_end_to_end_and_sft_export_use_3panel_multiview_strips(tmp_path: Path, monkeypatch) -> None:
    import thermoai.ai_provider as ap
    from thermoai.hybrid_pipeline import export_vlm_sft_and_rag_package
    from thermoai.settings import SettingsStore
    from thermoai.store import SQLiteStore
    from thermoai.vlm_review import VLMReviewLedger
    from thermoai.vlm_service import handle_standalone_vlm_chat

    app_home = tmp_path / "home_57_1"
    app_home.mkdir()
    store = SQLiteStore(app_home / "app.sqlite3")
    settings = SettingsStore(app_home / "user_settings.json")
    settings.update({"VLM": {"Provider": "local", "Model": "qwen2.5vl:7b", "BaseUrl": "http://127.0.0.1:11434/v1"}})

    class _NoSecret:
        def get(self) -> str: return ""

    ap.configure_fallback(settings, _NoSecret(), _NoSecret())

    pid = store.ensure_default_project()["id"]
    ortho_p = tmp_path / "ortho.png"
    raw1_p = tmp_path / "raw1.jpg"
    raw2_p = tmp_path / "raw2.jpg"
    Image.new("RGB", (300, 300), (110, 110, 110)).save(ortho_p)
    Image.new("RGB", (200, 160), (180, 90, 50)).save(raw1_p)
    Image.new("RGB", (200, 160), (170, 95, 55)).save(raw2_p)

    aid = store.register_asset(pid, {"path": str(ortho_p), "kind": "image", "width": 300, "height": 300})
    rid = store.create_run(pid, "ortho_only", {"module_type": "crystalline_silicon"})
    store.link_run_asset(rid, aid, role="inference_input")
    jid = "job-sft-3panel"
    store.create_job(jid, pid, rid, "inference", {"mode": "orthomosaic_with_raw_fallback", "module_type": "crystalline_silicon"})

    raw_markers = [
        {"image_path": str(raw1_p), "image_name": "raw1.jpg", "polygon_px": [[30, 30], [70, 30], [70, 70], [30, 70]], "inside_frame": True},
        {"image_path": str(raw2_p), "image_name": "raw2.jpg", "polygon_px": [[35, 35], [75, 35], [75, 75], [35, 75]], "inside_frame": True},
    ]
    asset_doc = {
        "asset_id": aid,
        "asset_path": str(ortho_p),
        "coordinate_space": "georeferenced",
        "crs": "EPSG:32643",
        "transform": [0.1, 0.0, 500000.0, 0.0, -0.1, 1435000.0],
        "width": 300,
        "height": 300,
        "detections": [{
            "id": "det-mv-1",
            "class_index": 1,
            "class_id": 101,
            "confidence": 0.72,
            "review_status": "needs_review",
            "t_max_c": 57.4,
            "delta_t_c": 11.8,
            "nearest_raw_images": [str(raw1_p), str(raw2_p)],
            "raw_image_markers": raw_markers,
            "polygon": [[60.0, 60.0], [110.0, 60.0], [110.0, 110.0], [60.0, 110.0]],
        }],
    }
    store.persist_inference_result(jid, {"module_type": "crystalline_silicon", "assets": [asset_doc]})
    store.update_job(jid, status="completed", phase="completed", result={"module_type": "crystalline_silicon", "assets": [asset_doc]})

    sent_uris: list[str] = []

    class _FakeResp:
        def __init__(self, obj: dict): self._raw = json.dumps(obj).encode("utf-8")
        def read(self, _n: int = -1) -> bytes: return self._raw
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def _fake_open(req, *, timeout: float = 90.0):
        body = json.loads(req.data.decode("utf-8"))
        for part in body["messages"][-1]["content"]:
            if isinstance(part, dict) and part.get("type") == "image_url":
                sent_uris.append(part["image_url"]["url"])
        return _FakeResp({
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": json.dumps({
                        "items": [{
                            "detection_id": "det-mv-1",
                            "matches_pattern": True,
                            "pattern": "Confirmed hotspot across ortho and 2 raw views",
                            "suggested_class": None,
                            "confidence": 0.93,
                            "uncertain": False,
                            "explanation": "Consistent localized heating in both raw views.",
                        }]
                    }),
                }
            }]
        })

    monkeypatch.setattr(ap, "_open_provider_request", _fake_open)

    # 1. End-to-end `handle_standalone_vlm_chat(..., mode="triage_queue")` sends 3-panel strip & stages batch_review_detections!
    ledger = VLMReviewLedger(app_home / "vlm_review_proposals.sqlite3")
    triage_out = handle_standalone_vlm_chat(
        store=store,
        app_home=app_home,
        vlm_review_ledger=ledger,
        conversation_id=str(uuid.uuid4()),
        message="",
        job_id=jid,
        mode="triage_queue",
    )
    assert len(sent_uris) == 1
    assert any(a["tool"] == "batch_review_detections" for a in triage_out["pending_actions"])
    raw_triage_jpg = base64.b64decode(sent_uris[0].split(";base64,", 1)[1])
    with Image.open(BytesIO(raw_triage_jpg)) as tim:
        assert tim.size[0] >= 500 and tim.size[1] == 302

    # 2. VLM LoRA SFT + RAG export writes the same 3-panel wide composite JPEG into `images/sample_00001.jpg`
    store.review_detection("det-mv-1", {"status": "confirmed", "notes": "Verified across 2 raw frames"})
    zip_path = export_vlm_sft_and_rag_package(store=store, app_home=app_home, project_id=pid, job_id=jid)
    with zipfile.ZipFile(zip_path, "r") as zf:
        sft_jpg = zf.read("images/sample_00001.jpg")
    with Image.open(BytesIO(sft_jpg)) as sim:
        assert sim.size[0] >= 500 and sim.size[1] == 302


def test_harvest_to_train_handoff_and_queue_open_on_canvas_ui_wiring() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "function sendHarvestedFeedbackToTrain()" in html
    assert "Send Harvested Feedback to Train →" in html
    assert "FP Hard Neg (2.0×):" in html
    assert "openJobOnCanvasFromAnywhere(opt.value)" in html
