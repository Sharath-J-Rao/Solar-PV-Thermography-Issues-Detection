"""Regression guards for v2.9.68.10 (cp0124) — HR-124 Cross-Layer Contract Audit (8 Live Crash & Param Fixes)."""
from __future__ import annotations

import io
import json
from pathlib import Path

from thermoai.mcp_server import JSONLAuditLog, SolarPVApiClient, SolarPVMCPService
from thermoai.settings import FIELDS


class _BytesResp:
    def __init__(self, raw: bytes, status: int = 200) -> None:
        self.status = status
        self._buf = io.BytesIO(raw)

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def test_hr124_mcp_log_text_fallback_worker_tail_and_set_active_model_payload(tmp_path: Path) -> None:
    calls: list[tuple[str, str, dict | None]] = []

    class _FakeOpener:
        def open(self, req, timeout=8.0):
            body = json.loads(req.data.decode("utf-8")) if req.data else None
            calls.append((req.get_method(), req.full_url, body))
            if "/api/v1/train/log" in req.full_url:
                raw_log = "\n".join(f"epoch {i} loss=0.5" for i in range(1, 26)).encode("utf-8")
                return _BytesResp(raw_log, 200)
            return _BytesResp(json.dumps({"ok": True}).encode("utf-8"), 200)

    client = SolarPVApiClient(
        api_url="http://127.0.0.1:8765",
        audit=JSONLAuditLog(tmp_path / "audit.jsonl"),
        opener=_FakeOpener(),
    )
    svc = SolarPVMCPService(client)

    # 1. set_active_model sends canonical weights_path (previously sent model_path -> HTTP 422!)
    svc.set_active_model("/models/best.pt", confirmed=True)
    assert calls[-1][0] == "POST"
    assert calls[-1][1].endswith("/api/v1/models/active")
    assert calls[-1][2] == {"weights_path": "/models/best.pt"}

    # 2. get_worker_logs sends kind= and tail= (previously sent ignored lines=!)
    svc.get_worker_logs(kind="detect", lines=75)
    assert "kind=detect" in calls[-1][1] and "tail=75" in calls[-1][1]

    # 3. get_training_log handles text/plain response cleanly (previously crashed with invalid JSON!)
    tlog = svc.get_training_log(run_name="run_1", job_id="job_1", lines=10)
    assert tlog["ok"] is True
    assert tlog["line_count"] == 10
    assert "epoch 25 loss=0.5" in tlog["content"]
    assert "epoch 1 loss=0.5" not in tlog["content"]


def test_hr124_api_and_feedback_cross_layer_contracts_and_no_stale_references() -> None:
    repo = Path(__file__).resolve().parents[1]
    api_src = (repo / "thermoai" / "api.py").read_text(encoding="utf-8")

    # 1. Never call resolve_configured_runs_dir() with 0 args
    assert "resolve_configured_runs_dir()" not in api_src
    # 2. Never import non-existent export_model_to_onnx
    assert "export_model_to_onnx" not in api_src
    assert "YOLO26OBBModel" in api_src and "exporter.export_onnx(" in api_src
    # 3. Never write non-existent settings section 'INFERENCE'
    assert '"INFERENCE"' not in FIELDS
    assert '{"INFERENCE":' not in api_src
    # 4. Ollama export passes canonical ollama_base_model / ollama_model_name
    assert '"ollama_base_model": ollama_base' in api_src
    assert '"ollama_model_name": ollama_name' in api_src
    # 5. set_active_model accepts weights_path OR model_path
    assert '(payload or {}).get("weights_path") or (payload or {}).get("model_path")' in api_src

    # 6. routes/feedback.py honors pools[] list aliases (no silent clear-all!)
    fb_src = (repo / "thermoai" / "routes" / "feedback.py").read_text(encoding="utf-8")
    assert '"confirmed_positives": "confirmed_tp_1x"' in fb_src
    assert '"hard_negatives": "hard_negative_2x"' in fb_src
    assert '"missed_issues": "missed_2x"' in fb_src
