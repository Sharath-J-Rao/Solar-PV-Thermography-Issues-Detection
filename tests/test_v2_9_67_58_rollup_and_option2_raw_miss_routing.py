"""Regression guards for v2.9.67.58 (cp0024) cumulative rollup."""
from __future__ import annotations

import json
from pathlib import Path

from thermoai.feedback_manager import record_option2_raw_miss_routing
from thermoai.inference import InferenceConfig
from thermoai.settings import FIELDS


def test_cumulative_fixes_present() -> None:
    root = Path(__file__).resolve().parents[1]
    assert FIELDS["DETECTION"]["TileBatchSize"]["default"] == 32
    assert InferenceConfig().tile_batch_size == 32
    html = (root / "thermoai/web/index.html").read_text(encoding="utf-8")
    assert "setZoomItem" in html
    assert 'usePersistedState("det.batchSameClassOnly", true)' in html
    assert "Pass-2 min ΔT info" in html


def test_option2_raw_miss_routing_ledger(tmp_path: Path) -> None:
    rec = record_option2_raw_miss_routing(
        app_home=tmp_path,
        project_id="proj_poly",
        detection_id="det_99",
        raw_image_path="D:/raw/DJI_0042.JPG",
        class_name="hotspot",
        crop_path="D:/crops/DJI_0042_det_99.png",
    )
    assert rec["miss_scope"] == "raw_images_not_detected"
    assert rec["source_asset"] == "DJI_0042.JPG"
    ledger = tmp_path / "logs" / "option2_raw_miss_routing.jsonl"
    assert ledger.is_file()
    lines = [json.loads(ln) for ln in ledger.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 1 and lines[0]["retraining_pool"] == "missed_2x"
