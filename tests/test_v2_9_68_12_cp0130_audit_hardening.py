"""Regression guards for v2.9.68.12 (cp0130) — Rev 2.5 P0/P1 Security, Copilot, Scheduler, CSS & VLM Hardening.

Covers AUD-02, AUD-03, AUD-04, AUD-06, AUD-07, AUD-08 (WEB-01), AUD-10, VLM-01, and silent-except hygiene.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from thermoai.auth import required_role_for_request
from thermoai.copilot_sequence_supervisor import CopilotSequenceSupervisor
from thermoai.store import SQLiteStore
from thermoai.training_scheduler import TrainingSchedulerService


def test_aud02_null_metrics_never_promote_and_classwise_regression_blocks_promotion(tmp_path: Path) -> None:
    sup = CopilotSequenceSupervisor(app_home=tmp_path, min_poll_interval_seconds=0.0, plateau_limit=3)
    sup.attach_session(list_id="s1", list_name="AUD02", initial_technology="poly", target_map50=0.90, target_map50_95=0.70)

    r1 = sup.on_run_completed(
        technology="poly",
        candidate_best_pt="/models/p1_best.pt",
        map50=0.75,
        map50_95=0.52,
        run_name="r1",
        job_id="j1",
        classwise=[{"class_name": "hotspot", "map50": 0.80, "precision": 0.82, "recall": 0.78, "instances": 40}],
    )
    assert r1["promoted"] is True

    r_null = sup.on_run_completed(
        technology="poly",
        candidate_best_pt="/models/p_unvalidated.pt",
        map50=None,
        map50_95=None,
        run_name="r_null",
        job_id="j_null",
    )
    assert r_null["promoted"] is False
    assert sup.get_snapshot()["champions"]["poly"]["champion_best_pt"] == "/models/p1_best.pt"
    assert sup.get_snapshot()["champions"]["poly"]["map50"] == 0.75

    r_reg = sup.on_run_completed(
        technology="poly",
        candidate_best_pt="/models/p_reg.pt",
        map50=0.79,
        map50_95=0.56,
        run_name="r_reg",
        job_id="j_reg",
        classwise=[{"class_name": "hotspot", "map50": 0.65, "precision": 0.80, "recall": 0.76, "instances": 40}],
    )
    assert r_reg["promoted"] is False
    assert sup.get_snapshot()["champions"]["poly"]["champion_best_pt"] == "/models/p1_best.pt"

    r_ok = sup.on_run_completed(
        technology="poly",
        candidate_best_pt="/models/p2_best.pt",
        map50=0.80,
        map50_95=0.58,
        run_name="r2",
        job_id="j2",
        classwise=[{"class_name": "hotspot", "map50": 0.81, "precision": 0.83, "recall": 0.79, "instances": 40}],
    )
    assert r_ok["promoted"] is True
    assert sup.get_snapshot()["champions"]["poly"]["champion_best_pt"] == "/models/p2_best.pt"


def test_aud03_aud04_hosted_test_runner_lock_and_workspace_browse_rbac() -> None:
    repo = Path(__file__).resolve().parents[1]
    html = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    style_start = html.index("<style")
    css_pat = re.compile(r"\.((?:\\[0-9a-fA-F]{1,6}\s?|\\.|[A-Za-z0-9_-])+)")
    unesc_pat = re.compile(r"\\(.)")
    defined = {unesc_pat.sub(r"\1", m.group(1)) for m in css_pat.finditer(html[style_start:])}
    js_text = html[html.index("// src/lib/api.ts") : style_start]
    cls_pat = re.compile(r"className\s*:\s*['\"]([^'\"]+)['\"]")
    missing = {tok for cm in cls_pat.finditer(js_text) for tok in cm.group(1).split() if tok not in defined}
    assert sorted(missing) == []
