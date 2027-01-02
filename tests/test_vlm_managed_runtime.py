"""Focused unit tests for thermoai.vlm_managed_runtime."""
from __future__ import annotations

import json
import sys
import threading
import time
import types
from pathlib import Path

from thermoai import vlm_managed_runtime as vmr


class _FakeSettings:
    def __init__(self, vlm: dict):
        self._vlm = dict(vlm)

    def get(self):
        return {"VLM": dict(self._vlm)}

    def update(self, patch):
        self._vlm.update(patch.get("VLM", {}))


class _FakeManager:
    def __init__(self, app_home: Path, candidates: list[dict], vlm_settings: dict):
        self.hosted_mode = False
        self.app_home = app_home
        self._lock = threading.Lock()
        self._candidates = candidates
        self.settings_store = _FakeSettings(vlm_settings)
        self.fingerprinted = []

    def _load_vlm_registry_locked(self):
        return {"candidates": list(self._candidates)}

    def _evaluation_fingerprint(self, ws: Path):
        self.fingerprinted.append(threading.current_thread().name)
        return "fp-ok"


class _FakeProc:
    def __init__(self, pid: int = 4242):
        self.pid = pid
        self.alive = True

    def poll(self):
        return None if self.alive else 0


def test_select_candidate_prefers_selected_model(tmp_path: Path):
    ws_b = tmp_path / "vlm_candidates" / "cand_b"
    ws_b.mkdir(parents=True)
    (ws_b / "evaluation_report.json").write_text(json.dumps({
        "runtime_receipt": ["local", "http://127.0.0.1:8011/v1", "model-b"],
    }), encoding="utf-8")
    candidates = [
        {"workspace_dir": "cand_a", "model_tag": "model-a"},
        {"workspace_dir": "cand_b"},
    ]
    mgr = _FakeManager(tmp_path, candidates, {"Model": "model-b", "BaseUrl": "http://127.0.0.1:8011/v1"})
    picked = vmr._select_candidate(mgr, activate=False)
    assert picked is candidates[1]


def test_stop_managed_runtime_terminates_tracked_process(monkeypatch):
    killed = []
    fake_pt = types.SimpleNamespace(terminate_process_tree=lambda pid, grace_seconds=3.0: killed.append(pid))
    monkeypatch.setitem(sys.modules, "thermoai.process_tree", fake_pt)
    vmr._PROC = _FakeProc(9999)
    st = vmr.stop_managed_runtime()
    assert killed == [9999]
    assert st["status"] == "stopped"
    assert vmr._PROC is None


def test_fingerprint_runs_on_background_thread(tmp_path: Path, monkeypatch):
    ws = tmp_path / "vlm_candidates" / "cand_a"
    ws.mkdir(parents=True)
    (ws / "evaluation_report.json").write_text(json.dumps({
        "evaluation_source": "live_candidate",
        "acceptance_gate": {"passed": True},
        "candidate_fingerprint": "fp-ok",
        "evaluated_count": 2,
        "complete_ground_truth_count": 2,
        "runtime_receipt": ["local", "http://127.0.0.1:8012/v1", "model-a"],
    }), encoding="utf-8")
    mgr = _FakeManager(tmp_path, [{"workspace_dir": "cand_a", "model_tag": "model-a"}], {"Model": "model-a", "BaseUrl": "http://127.0.0.1:8012/v1"})
    monkeypatch.setattr(vmr, "_workspace", lambda m, name: (ws, {"heldout_eval_count": 2, "template": "qwen"}, {"base_model_name_or_path": "base"}))
    monkeypatch.setattr(vmr, "_request", lambda base, key, path, timeout=3: {"data": [{"id": "model-a"}]})

    st = vmr.ensure_selected_runtime(mgr, activate=False)
    assert st["status"] in {"starting", "ready"}
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and vmr.runtime_status().get("status") == "starting":
        time.sleep(0.05)
    assert vmr.runtime_status()["status"] == "ready"
    assert mgr.fingerprinted == ["vlm-managed-runtime"]
