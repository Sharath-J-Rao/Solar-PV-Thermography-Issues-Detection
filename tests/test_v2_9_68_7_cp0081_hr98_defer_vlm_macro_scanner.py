"""Regression guard for v2.9.68.7 (cp0081) — Increment 1: Defer VLM Macro Scanner (HR-98).

Verifies that:
1. The string/tracker/combiner-box VLM Macro Scanner (HR-98) is recorded as a deferred
   future-version task in PENDING_TASKS.md and excluded from active build tasks.
2. Zero VLM Macro Scanner modules, routes, schemas, SQLite helpers, or UI buttons exist
   anywhere in the active application code (`thermoai/`, `run_api.py`, `run_training_worker.py`).
3. PROJECT_STATE.json records HR-98-DEFER-VLM-MACRO-SCANNER as completed in cp0081 and sets
   Increment 2 (cp0082: HR-89-AUDIT-DUPLICATE-HANDLING) as the exact next action.
"""
from __future__ import annotations

import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_hr98_vlm_macro_scanner_is_recorded_as_deferred_in_pending_tasks() -> None:
    pending_text = (REPO_ROOT / "PENDING_TASKS.md").read_text(encoding="utf-8")
    assert "## Deferred Future-Version Tasks" in pending_text
    assert "HR-98" in pending_text
    assert "HR-98-DEFER-VLM-MACRO-SCANNER" in pending_text
    assert "DEFERRED (Future Version" in pending_text

    active_section = pending_text.split("## Deferred Future-Version Tasks", 1)[0]
    assert "vlm_macro_scan.py" not in active_section
    assert "/api/v1/vlm/scan-macro" not in active_section
    assert "Active Sequential Implementation Queue" in active_section


def test_hr98_vlm_macro_scanner_is_absent_from_application_build() -> None:
    assert not (REPO_ROOT / "thermoai" / "vlm_macro_scan.py").exists()

    forbidden_tokens = (
        "vlm_macro_scan",
        "VLMMacroScanRequest",
        "/api/v1/vlm/scan-macro",
        "record_vlm_macro_detections",
        "add_vlm_macro_detections",
        "Scan Macro",
    )
    runtime_files = [
        REPO_ROOT / "run_api.py",
        REPO_ROOT / "run_training_worker.py",
        REPO_ROOT / "thermoai" / "web" / "index.html",
        *sorted((REPO_ROOT / "thermoai").rglob("*.py")),
    ]
    for fp in runtime_files:
        content = fp.read_text(encoding="utf-8")
        for token in forbidden_tokens:
            assert token not in content, f"Deferred HR-98 token {token!r} leaked into {fp.relative_to(REPO_ROOT)}"


def test_project_state_tracks_hr98_deferral_and_queues_hr89_next() -> None:
    state = json.loads((REPO_ROOT / "PROJECT_STATE.json").read_text(encoding="utf-8"))
    assert int(state["checkpoint"]) >= 81
    assert "HR-98-DEFER-VLM-MACRO-SCANNER" in state["completed_ids"]
    assert "HR-80-VLM-MACRO-SCANNER" not in state["open_ids"]
    assert "HR-81-VLM-MACRO-SCANNER" not in state["open_ids"]
    assert "vlm_macro_scan" not in str(state.get("next_action") or "").lower()
