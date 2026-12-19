"""Regression tests for v2.9.29 zero-TP & final_eval classwise metrics syncing, MCP head_object/queue_limit fixes, AI advisor prose-JSON parsing, and stitched defect provenance."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace


def test_classwise_metrics_emits_zero_scores_on_zero_tp_early_epochs(tmp_path: Path) -> None:
    """When Ultralytics skips metrics.process() on 0-TP epochs (ap_class_index=[]), active val classes must emit 0.0 instead of None."""
    from thermoai.training import read_run_metrics
    from thermoai.training_live_metrics import write_classwise_metrics

    # Simulate Epoch 1 where validator has ground-truth instances for classes 5 and 26,
    # but 0 true positives so Ultralytics left box.ap_class_index / p / r / ap50 / ap empty!
    empty_box = SimpleNamespace(ap_class_index=[], p=[], r=[], ap50=[], ap=[])
    metrics = SimpleNamespace(box=empty_box, names={})
    nt_cls = [0] * 41
    nt_img = [0] * 41
    nt_cls[5], nt_img[5] = 8, 3
    nt_cls[26], nt_img[26] = 19, 7
    validator = SimpleNamespace(
        save_dir=tmp_path,
        metrics=metrics,
        nt_per_class=nt_cls,
        nt_per_image=nt_img,
    )

    payload = write_classwise_metrics(validator, epoch=1)
    assert payload is not None
    assert payload["epoch"] == 1
    by_idx = {row["class_index"]: row for row in payload["classes"]}
    # Canonical 41-class names fallback kicked in even though metrics.names was empty
    assert by_idx[5]["class_name"] == "string_failure"
    assert by_idx[5]["instances"] == 8
    assert by_idx[5]["map50"] == 0.0
    assert by_idx[5]["map50_95"] == 0.0
    assert by_idx[26]["class_name"] == "end_brace_hot"
    assert by_idx[26]["instances"] == 19
    assert by_idx[26]["map50"] == 0.0
    # Unlabelled validation class remains None (unevaluated)
    assert by_idx[0]["instances"] == 0
    assert by_idx[0]["map50"] is None
    assert payload["summary_active"]["class_count"] == 2
    assert payload["summary_active"]["total_instances"] == 27
    assert payload["summary_active"]["map50"] == 0.0

    loaded = read_run_metrics(tmp_path)
    assert loaded["classwise"] is not None
    assert loaded["classwise"]["summary_active"]["class_count"] == 2
    assert loaded["classwise"]["summary_active"]["map50"] == 0.0


def test_mcp_head_object_and_get_accelerator_queue_and_classwise_metrics_summary(tmp_path: Path) -> None:
    from thermoai.mcp_server import JSONLAuditLog, SolarPVApiClient, SolarPVMCPService, _copilot_approval_message

    class _FakeResp:
        status = 200
        def __init__(self, data):
            self._raw = json.dumps(data).encode("utf-8")
        def __enter__(self):
            return self
        def __exit__(self, *_a):
            return False
        def read(self, limit=-1):
            return self._raw[:limit]

    class _CaptureOpener:
        def __init__(self, payloads):
            self.payloads = list(payloads)
            self.calls = []
        def open(self, req, timeout):
            self.calls.append((req.get_method(), req.full_url, req.data))
            return _FakeResp(self.payloads.pop(0))

    opener = _CaptureOpener([
        {"queued_count": 1, "active_count": 1, "jobs": [{"job_id": "j1", "queue_position": 1}]},
        {"scheme": "s3", "bucket": "pv-bucket", "key": "ortho.tif", "size_bytes": 1024},
        {
            "status": "running",
            "run_name": "pv_run_live",
            "metrics": {
                "run_name": "pv_run_live",
                "epochs_recorded": 3,
                "metrics_available": True,
                "rows": [{"epoch": 3, "metrics/mAP50(B)": 0.74}],
                "final": {"epoch": 3, "metrics/mAP50(B)": 0.74},
                "classwise": {
                    "epoch": 3,
                    "updated_utc": "2026-12-17T06:00:00.000+00:00",
                    "summary_active": {"class_count": 2, "total_instances": 30, "map50": 0.74, "map50_95": 0.51},
                    "classes": [{"class_index": 26, "class_name": "hotspot", "instances": 30, "map50": 0.74, "map50_95": 0.51}],
                },
            },
        },
    ])
    svc = SolarPVMCPService(SolarPVApiClient("http://127.0.0.1:8765", audit=JSONLAuditLog(tmp_path), opener=opener))

    q = svc.get_accelerator_queue(limit=25)
    assert q["queued_count"] == 1
    assert opener.calls[0][1] == "http://127.0.0.1:8765/api/v1/queue/accelerator?limit=25"

    h = svc.head_object("s3://pv-bucket/ortho.tif")
    assert h["bucket"] == "pv-bucket"
    assert json.loads(opener.calls[1][2].decode("utf-8")) == {"uri": "s3://pv-bucket/ortho.tif"}

    live = svc.get_live_training_metrics()
    assert live["metrics"]["classwise"]["epoch"] == 3
    assert live["metrics"]["classwise"]["summary_active"]["map50"] == 0.74
    assert live["metrics"]["classwise"]["classes"][0]["class_name"] == "hotspot"

    msg1 = _copilot_approval_message({"tool": "review_detection", "arguments": {"job_id": "j1", "detection_id": "d9", "status": "confirmed", "exclude": True}})
    assert "d9" in msg1 and "confirmed" in msg1 and "exclude" in msg1
    msg2 = _copilot_approval_message({"tool": "batch_review_detections", "arguments": {"job_id": "j1", "decisions": [{"detection_id": "d1", "status": "rejected", "exclude": True}]}})
    assert "Batch review 1 detections" in msg2 and "rejected+exclude: 1" in msg2


def test_ai_training_extract_json_handles_prose_and_stitching_merges_frames_and_temps() -> None:
    from thermoai.ai_training import _extract_ai_json_object
    from thermoai.defect_stitching import stitch_tile_spanning_detections
    from thermoai.obb import OBBDetection

    wrapped = "Recommended settings below:\n```json\n{\"epochs\": 120, \"batch\": 8}\n```\nDone."
    assert _extract_ai_json_object(wrapped) == {"epochs": 120, "batch": 8}

    d1 = OBBDetection(
        polygon=((10.0, 10.0), (90.0, 10.0), (90.0, 25.0), (10.0, 25.0)),
        confidence=0.88,
        class_index=5,  # string_failure
        source_id="r0000_c0000",
        source_detection_id="f1-001",
        source_frame_id="frameA",
        source_frame_aliases=("frameB",),
        t_max_c=58.2,
        delta_t_c=14.0,
    )
    d2 = OBBDetection(
        polygon=((93.0, 10.0), (170.0, 10.0), (170.0, 25.0), (93.0, 25.0)),
        confidence=0.82,
        class_index=5,
        source_id="r0000_c0001",
        source_detection_id="f3-002",
        source_frame_id="frameC",
        t_max_c=63.9,
        delta_t_c=19.7,
    )
    stitched = stitch_tile_spanning_detections([d1, d2], class_names_by_index={5: "string_failure"})
    assert len(stitched) == 1
    merged = stitched[0]
    assert merged.stitched_fragment_count == 2
    assert merged.consensus_frame_count == 3
    assert set(merged.source_frame_aliases) == {"frameB", "frameC"}
    assert merged.t_max_c == 63.9
    assert merged.delta_t_c == 19.7


def test_final_eval_save_dir_priority_and_ui_auto_classwise_selection_present() -> None:
    root = Path(__file__).resolve().parents[1]
    yolo_src = (root / "thermoai" / "yolo26_obb.py").read_text(encoding="utf-8")
    assert 'getattr(trainer_obj, "save_dir", None) or mirror_path or getattr(cb_source, "save_dir", None)' in yolo_src
    runner_src = (root / "thermoai" / "training_job_runner.py").read_text(encoding="utf-8")
    assert runner_src.count("mirror_metrics_dir=run_dir") >= 3
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert "classwiseUserCustomSelection" in html
    assert "cw.summary_active || null" in html
