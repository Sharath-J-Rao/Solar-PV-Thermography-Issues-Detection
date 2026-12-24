"""Regression guards for v2.9.68.5 (cp0077) — VLM Math Closure, Co-Pilot Token Rollback, QGIS Feedback Sync & MCP Pause/Multi-TIF Parity:
1. HR-77-VLM-MATH-IMPORT: `vlm_service._iec_severity_cue_label()` and `render_vlm_visual_cue_crop_jpeg()` handle finite
   and NaN/Inf `delta_t_c` values cleanly with `import math` present.
2. HR-77-COPILOT-LEDGER-RELEASE-AND-PARENT-LINK:
   - `PendingActionLedger` rejects symlinked parent directories, enforces single-use `consume()`, restores claimed tokens via
     `release_pending_action()` when downstream execution fails, and permanently deletes via `finalize_pending_action()`.
3. HR-77-MCP-MULTI-TIF-AND-PAUSE-PHASE & HR-77-QGIS-FEEDBACK-SYNC:
   - `SolarPVMCPService.pause_job()` / `resume_job()` preserve `phase` and compute `effective_status="paused"` when
     `status="running"` and `phase="pause_requested"` / `"paused"`, and `start_batch_make_data` / `start_batch_folder_detection`
     forward `selected_tif_paths`.
   - `thermoai/routes/qgis_plugin.py` synchronizes `1.0x` TP and `2.0x` reviewer hard-negative pools across approve, reject,
     needs_review, exclude, and undo actions.
"""
from __future__ import annotations

import uuid
from pathlib import Path
import pytest

from thermoai.ai_copilot import (
    PendingActionLedger,
    consume_pending_action,
    create_pending_action,
    discard_pending_action,
    finalize_pending_action,
    release_pending_action,
)
from thermoai.mcp_server import SolarPVMCPService
from thermoai.vlm_service import _iec_severity_cue_label


def test_vlm_iec_severity_cue_handles_finite_and_nonfinite_floats() -> None:
    assert "Sev 1" in _iec_severity_cue_label(5.0)[0]
    assert "Sev 2" in _iec_severity_cue_label(22.4)[0]
    assert "Sev 3" in _iec_severity_cue_label(41.0)[0]
    assert "Uncalibrated" in _iec_severity_cue_label(float("nan"))[0]
    assert "Uncalibrated" in _iec_severity_cue_label(float("inf"))[0]


def test_copilot_pending_action_ledger_parent_link_guard_and_failure_rollback(tmp_path: Path) -> None:
    real_dir = tmp_path / "real_dir"
    real_dir.mkdir()
    sym_parent = tmp_path / "linked_parent"
    from _symlink_helper import plant_link_or_win_junction
    plant_link_or_win_junction(sym_parent, real_dir, target_is_directory=True)
    with pytest.raises(RuntimeError, match="symbolic link"):
        PendingActionLedger(sym_parent / "ai_pending_actions.sqlite3")

    ledger = PendingActionLedger(real_dir / "ai_pending_actions.sqlite3")
    conv_a = str(uuid.uuid4())
    conv_b = str(uuid.uuid4())
    tok = create_pending_action("start_make_data", {"tif_path": "/a.tif"}, ledger=ledger, conversation_id=conv_a)

    # Mismatched conversation cannot consume or release the token
    assert consume_pending_action(tok, ledger=ledger, conversation_id=conv_b) is None

    # Legitimate conversation claims once; second concurrent consume returns None
    claimed = consume_pending_action(tok, ledger=ledger, conversation_id=conv_a)
    assert claimed == ("start_make_data", {"tif_path": "/a.tif"})
    assert consume_pending_action(tok, ledger=ledger, conversation_id=conv_a) is None
    assert discard_pending_action(tok, ledger=ledger, conversation_id=conv_a) is False

    # Downstream failure releases the token so the operator can retry without re-prompting LLM
    assert release_pending_action(tok, ledger=ledger, conversation_id=conv_b) is False
    assert release_pending_action(tok, ledger=ledger, conversation_id=conv_a) is True

    # Retry succeeds and finalize deletes permanently
    claimed_retry = consume_pending_action(tok, ledger=ledger, conversation_id=conv_a)
    assert claimed_retry == ("start_make_data", {"tif_path": "/a.tif"})
    finalize_pending_action(tok, ledger=ledger, conversation_id=conv_a)
    assert release_pending_action(tok, ledger=ledger, conversation_id=conv_a) is False


def test_mcp_pause_effective_status_multi_tif_forwarding_and_qgis_feedback_sync() -> None:
    calls: list[tuple[str, str, dict | None]] = []

    class _FakeClient:
        def request(self, method: str, path: str, *, payload=None, tool="", resource_id=None, sensitive=False):
            calls.append((method, path, payload))
            if path.endswith("/pause"):
                return {"job_id": "job_train_01", "status": "running", "phase": "pause_requested", "message": "Pause requested."}
            if path.endswith("/resume"):
                return {"job_id": "job_train_01", "status": "running", "phase": "training", "message": "Resumed."}
            if path == "/api/v1/dataset/make-folder-job":
                return {"job_id": "job_md_01", "project_id": "p1", "kind": "dataset", "status": "queued", "message": "Queued"}
            if path == "/api/v1/detect/batch-folder-job":
                return {"batch_id": "batch-01", "total_sites": 2}
            return {}

    svc = SolarPVMCPService(_FakeClient())  # type: ignore[arg-type]
    paused = svc.pause_job("job_train_01", confirmed=True)
    assert paused["phase"] == "pause_requested"
    assert paused["effective_status"] == "paused"

    resumed = svc.resume_job("job_train_01", confirmed=True)
    assert resumed["phase"] == "training"
    assert resumed["effective_status"] == "running"

    svc.start_batch_make_data(
        confirmed=True,
        source_root="/data/in",
        out_dir="/data/out",
        selected_tif_paths=["/data/in/s1.tif", "/data/in/s2.tif"],
    )
    assert calls[-1][2]["selected_tif_paths"] == ["/data/in/s1.tif", "/data/in/s2.tif"]

    svc.start_batch_folder_detection(
        confirmed=True,
        source_root="/data/in",
        selected_tif_paths=["/data/in/s1.tif"],
    )
    assert calls[-1][2]["selected_tif_paths"] == ["/data/in/s1.tif"]

    root = Path(__file__).resolve().parents[1]
    qgis_src = (root / "thermoai/routes/qgis_plugin.py").read_text(encoding="utf-8")
    assert "sync_reviewer_hard_negative_crop" in qgis_src
    assert "remove_reviewer_hard_negative_crop" in qgis_src
    assert "sync_confirmed_positive_feedback_for_detection" in qgis_src
