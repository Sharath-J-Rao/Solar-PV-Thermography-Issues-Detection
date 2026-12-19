"""Regression tests for v2.9.10 12h run-history filtering/pruning and live-run UI indicators."""
from __future__ import annotations

import os
import time
from pathlib import Path

from thermoai.training import list_training_runs, prune_training_runs
from thermoai.ui import render_ui_html


def _create_dummy_run(root: Path, name: str, age_hours: float) -> Path:
    run_dir = root / name
    run_dir.mkdir(parents=True, exist_ok=True)
    csv_file = run_dir / "results.csv"
    csv_file.write_text("epoch,metrics/mAP50(B)\n1,0.45\n2,0.52\n", encoding="utf-8")
    target_mtime = time.time() - (age_hours * 3600.0)
    os.utime(csv_file, (target_mtime, target_mtime))
    os.utime(run_dir, (target_mtime, target_mtime))
    return run_dir


def test_list_and_prune_training_runs_protects_live_run_and_filters_12h(tmp_path: Path) -> None:
    runs_root = tmp_path / "runs" / "obb"
    _create_dummy_run(runs_root, "Run_Old_20h", age_hours=20.0)
    _create_dummy_run(runs_root, "Run_Recent_2h", age_hours=2.0)
    _create_dummy_run(runs_root, "Run_Live_18h", age_hours=18.0)

    recent = list_training_runs(
        runs_root,
        max_age_hours=12.0,
        active_run_name="Run_Live_18h",
        active_status="running",
    )
    names = [r["run_name"] for r in recent]
    assert names[0] == "Run_Live_18h"
    assert recent[0]["is_live"] is True
    assert recent[0]["status"] == "running"
    assert "Run_Recent_2h" in names
    assert "Run_Old_20h" not in names

    pruned = prune_training_runs(
        runs_root,
        older_than_hours=12.0,
        active_run_name="Run_Live_18h",
    )
    assert pruned["removed_runs"] == ["Run_Old_20h"]
    assert "Run_Live_18h" in pruned["skipped_active"]
    assert (runs_root / "Run_Live_18h").is_dir()
    assert (runs_root / "Run_Recent_2h").is_dir()
    assert not (runs_root / "Run_Old_20h").exists()


def test_ui_exposes_live_hero_12h_filter_and_clear_controls() -> None:
    render_ui_html.cache_clear()
    html = render_ui_html()
    for token in (
        "metricsLiveHero",
        "btnJumpToLiveRun",
        "metricsSubTabLiveBadge",
        "metricsAgeFilter",
        "metricsAutoPrune12h",
        "pruneTrainingRunHistory",
        "detHistoryAgeFilter",
        "clearOldDetectionHistory",
    ):
        assert token in html, f"Missing UI token: {token}"
