"""Regression guard for v2.9.67.56 (cp0022)."""
from __future__ import annotations

from pathlib import Path

from thermoai.feedback_manager import clear_all_reviewed_data


def test_safe_purge_all_dry_run_and_receipt(tmp_path: Path) -> None:
    rep = clear_all_reviewed_data(app_home=tmp_path, project_id="proj_test", dry_run=True)
    assert rep["dry_run"] is True
    assert rep["total_removed"] == 0
    assert rep["receipt_path"] is None

    rep_live = clear_all_reviewed_data(app_home=tmp_path, project_id="proj_test", dry_run=False)
    assert rep_live["receipt_path"] is not None
    assert Path(rep_live["receipt_path"]).is_file()
