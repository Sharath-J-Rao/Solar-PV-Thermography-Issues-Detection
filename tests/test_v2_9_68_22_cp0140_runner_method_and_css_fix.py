"""Regression guards for v2.9.68.22 (cp0140) — InferenceJobRunner.run_detection_job Binding, VLM Module Scope & CSS Parity."""
from __future__ import annotations

from pathlib import Path

from thermoai.inference_job_runner import (
    InferenceJobRunner,
    _VALID_VLM_ACTIONS,
    _VLM_HIGH_CONFUSION_CLASSES,
    run_automated_vlm_review_on_assets,
)
from thermoai.worker_runtime import create_inference_runtime


def test_cp0140_inference_job_runner_method_binding_and_vlm_module_scope(tmp_path: Path) -> None:
    assert hasattr(InferenceJobRunner, "run_detection_job")
    assert callable(getattr(InferenceJobRunner, "run_detection_job"))
    assert "hotspot" in _VLM_HIGH_CONFUSION_CLASSES
    assert "reclassified" in _VALID_VLM_ACTIONS
    assert callable(run_automated_vlm_review_on_assets)

    runtime = create_inference_runtime(tmp_path / "runtime.sqlite3")
    assert isinstance(runtime.state.inference_job_runner, InferenceJobRunner)
    assert runtime.state.inference_service.run_detection_job == runtime.state.inference_job_runner.run_detection_job
    runtime.state.store.close_pooled_connections()


def test_cp0140_max_w_92_css_utility_present() -> None:
    repo = Path(__file__).resolve().parents[1]
    html = (repo / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    css = html[html.index("<style"):]
    assert r".max-w-\[92\%\]" in css
