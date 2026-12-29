"""Regression tests for candidate evaluation provenance and operator pattern decisions."""
from pathlib import Path
from types import SimpleNamespace
import json

import pytest

from thermoai import ai_provider, vlm_service
from thermoai.vlm_trainer import VLMTrainingManager, VLMTrainerError


def _workspace(tmp_path):
    """Build two held-out crops and one local candidate without loading torch."""
    ws = tmp_path / "candidate"
    ws.mkdir()
    (ws / "adapter_output").mkdir()
    (ws / "adapter_output" / "adapter_model.safetensors").write_bytes(b"test weights")
    (ws / "adapter_output" / "adapter_config.json").write_text("{}")
    rows = []
    lineage = []
    for i in range(2):
        name = f"crop{i}.jpg"
        (ws / name).write_bytes(b"test crop")
        rows.append({"id": str(i), "images": [name], "conversations": [{"from": "human", "value": "classify"}, {"from": "gpt", "value": '{"class_name":"hotspot"}'}]})
        lineage.append({"sample_id": str(i), "site_id": "B", "class_name": "hotspot"})
    (ws / "heldout_site_eval.jsonl").write_text("\n".join(map(json.dumps, rows)))
    (ws / "site_sample_lineage.json").write_text(json.dumps(lineage))
    (ws / "site_split.json").write_text(json.dumps({"train_site_ids": ["A"], "val_site_ids": ["B"], "leakage_verified": True}))
    manager = object.__new__(VLMTrainingManager)
    manager._resolve_target_vlm_workspace = lambda *a: ws
    return ws, manager


def test_supplied_and_partial_predictions_never_qualify(tmp_path, monkeypatch):
    ws, manager = _workspace(tmp_path)
    external = manager.evaluate_heldout_workspace({"predictions": [{"sample_id": str(i), "class_name": "hotspot"} for i in range(2)]})
    assert not external["acceptance_gate"]["passed"]
    monkeypatch.setattr(ai_provider, "chat", lambda *a, **kw: {"content": '{"class_name":"hotspot"}', "reported_model": "candidate", "provider": "local", "base_url": "http://127.0.0.1:8000/v1"})
    assert not manager.evaluate_heldout_workspace({"model_name": "candidate", "max_eval_samples": 1})["acceptance_gate"]["passed"]
    full = manager.evaluate_heldout_workspace({"model_name": "candidate"})
    assert full["acceptance_gate"]["passed"], full
    old = full["candidate_fingerprint"]
    (ws / "adapter_output" / "adapter_model.safetensors").write_bytes(b"changed")
    assert manager._evaluation_fingerprint(ws) != old
    with pytest.raises(VLMTrainerError, match="Minimum acceptance"):
        manager.evaluate_heldout_workspace({"model_name": "candidate", "min_accuracy": 0})


def test_pattern_review_only_excludes_explicit_rejects(tmp_path, monkeypatch):
    rows = [{"id": i, "review_status": "needs_review", "model_index": 0, "polygon": []} for i in ("keep", "reject", "uncertain")]
    store = SimpleNamespace(get_job_summary=lambda _: {"status": "completed", "run_id": "run"}, list_detections_page=lambda *a, **kw: {"items": rows, "next_cursor": "next"})
    monkeypatch.setattr(vlm_service, "append_vlm_conversation_message", lambda *a, **kw: None)
    captured = {}
    def analyze(**kw):
        captured.update(kw)
        return {"analysed_count": 3, "findings": [{"detection_id": row["id"], "review_decision": row["id"], "uncertain": row["id"] == "uncertain", "confidence": .9, "current_class_name": "hotspot"} for row in rows]}
    monkeypatch.setattr(vlm_service, "analyze_detection_patterns", analyze)
    monkeypatch.setattr(vlm_service, "stage_vlm_pending_action", lambda *a, **kw: kw)
    result = vlm_service._handle_vlm_triage_queue_stage(store=store, vlm_review_ledger=None, app_home=tmp_path, db_path=tmp_path, cid="cid", project_id="p", job_id="job", run_id="run", user_msg="Keep cell hotspots; reject reflections", module_type=None, providers=[SimpleNamespace(name="local", model="candidate")], pattern_review=True)
    assert "Keep cell hotspots" in captured["instruction"]
    assert result["next_review_cursor"] == "next"
    proposal = result["pending_actions"][0]["arguments"]
    assert proposal["pattern_only"] is True
    assert [x["detection_id"] for x in proposal["decisions"]] == ["reject"]
    calls = []
    store.list_detections_by_ids = lambda *_: [rows[1]]
    store.set_detection_excluded = lambda did, value: calls.append((did, value))
    vlm_service.execute_vlm_approved_action(name="batch_review_detections", arguments=proposal, conversation_id="cid", store=store, app_home=tmp_path, vlm_review_ledger=None)
    assert calls == [("reject", True)]
    rows[1]["review_status"] = "confirmed"
    with pytest.raises(vlm_service.VLMReviewError, match="changed since"):
        vlm_service.execute_vlm_approved_action(name="batch_review_detections", arguments=proposal, conversation_id="cid", store=store, app_home=tmp_path, vlm_review_ledger=None)
