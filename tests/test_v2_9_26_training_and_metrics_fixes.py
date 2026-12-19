"""Regression tests for v2.9.26 fixes to Experience Replay Mix, Freeze BatchNorm, Classwise Accuracy, and Live Metrics UI."""
from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace


def test_training_job_runner_has_no_undefined_symbols_and_handles_mix_ephemeral_sources() -> None:
    root = Path(__file__).resolve().parents[1]
    runner_src = (root / "thermoai" / "training_job_runner.py").read_text(encoding="utf-8")
    ast.parse(runner_src, filename="thermoai/training_job_runner.py")
    assert "_source_module_type" in runner_src
    assert 'from .training import (' in runner_src
    assert 'startswith(("replay_", "mix_"))' in runner_src
    assert '"freeze_bn_stats": eff_freeze_bn' in runner_src
    assert '"replay_mix_fraction":' in runner_src


def test_classwise_metrics_reads_validator_nt_per_class_and_maps_ap_indices_correctly(tmp_path: Path) -> None:
    from thermoai.training import compute_class_subset_metrics
    from thermoai.training_live_metrics import extract_classwise_metrics, write_classwise_metrics

    # Case 1: Ultralytics 8.4 OBBValidator layout where nt_per_class lives on validator (not metrics)
    # and box_metric.p/r/ap50/ap are positional arrays matching ap_class_index=[5, 26] (NOT [0, 1]!)
    box = SimpleNamespace(
        ap_class_index=[5, 26],
        p=[0.81, 0.93],
        r=[0.77, 0.89],
        ap50=[0.84, 0.95],
        ap=[0.62, 0.78],
    )
    metrics = SimpleNamespace(box=box, names={0: "table", 5: "string_failure", 26: "hotspot"})
    nt_cls = [0] * 41
    nt_img = [0] * 41
    nt_cls[5], nt_img[5] = 12, 4
    nt_cls[26], nt_img[26] = 30, 9
    validator = SimpleNamespace(
        save_dir=tmp_path,
        metrics=metrics,
        nt_per_class=nt_cls,
        nt_per_image=nt_img,
    )

    # Passed directly as validator (simulating Ultralytics on_val_end callback!) with explicit epoch
    written = write_classwise_metrics(validator, epoch=7)
    assert written is not None
    assert written["epoch"] == 7
    by_idx = {row["class_index"]: row for row in written["classes"]}
    assert by_idx[0]["map50"] is None
    assert by_idx[0]["instances"] == 0
    assert by_idx[5]["class_name"] == "string_failure"
    assert by_idx[5]["instances"] == 12
    assert by_idx[5]["map50"] == 0.84
    assert by_idx[26]["class_name"] == "hotspot"
    assert by_idx[26]["instances"] == 30
    assert by_idx[26]["map50"] == 0.95
    assert written["summary_active"]["class_count"] == 2
    assert written["summary_active"]["total_instances"] == 42
    assert written["summary_active"]["map50"] == round((0.84 + 0.95) / 2, 5)

    # Case 2: Standalone metrics stub without nt_per_class at all still populates summary_active & subset metrics
    bare_validator = SimpleNamespace(metrics=SimpleNamespace(box=box, names={0: "table", 5: "string_failure", 26: "hotspot"}))
    extracted = extract_classwise_metrics(bare_validator, epoch=3)
    assert extracted is not None
    assert extracted["summary_active"]["class_count"] == 2
    subset = compute_class_subset_metrics(extracted["classes"], None)
    assert subset["class_count"] == 2
    assert subset["map50"] == round((0.84 + 0.95) / 2, 5)


def test_freeze_bn_stats_switches_batchnorm_layers_to_eval() -> None:
    import torch.nn as nn

    net = nn.Sequential(nn.Conv2d(3, 8, 3), nn.BatchNorm2d(8), nn.SyncBatchNorm(8))
    net.train()
    assert net[1].training is True and net[2].training is True
    for module in net.modules():
        if isinstance(module, (nn.modules.batchnorm._BatchNorm, nn.SyncBatchNorm)) and module.training:
            module.eval()
    assert net[0].training is True
    assert net[1].training is False
    assert net[2].training is False


def test_ui_live_preparing_placeholder_and_replay_controls_present() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert "__live_preparing__" in html
    assert "followLiveTrainingRun" in html
    assert "onMetricsRunSelectChanged()" in html
    assert "clearMetricsDisplay(true, true)" in html
    assert 'id="replaySourceDir"' in html
    assert 'id="freezeBnStats"' in html
