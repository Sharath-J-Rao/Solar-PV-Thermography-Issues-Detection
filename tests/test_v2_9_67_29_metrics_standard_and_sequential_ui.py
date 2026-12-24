"""Regression guards for v2.9.67.65: Standard & Sequential Metrics wiring, epoch table, value-annotated charts, and interactive class-filtered mAP."""
from __future__ import annotations

from pathlib import Path


def test_metrics_view_standard_and_sequential_wiring_and_bold_elements() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    js = html[html.index("// src/lib/api.ts"):html.index("</script>", html.index("// src/main.tsx"))]

    # 1. Standard and Sequential mount with distinct keys & separate persisted state keys
    assert "key: `metrics-${subTab}`" in js
    assert 'const keyPrefix = isSeq ? "metrics.seq" : "metrics.std";' in js
    assert 'if (isLiveActive && liveIsSeq === isSeq)' in js
    assert "if (followLive && liveIsSeq === isSeq && live?.run_name)" in js

    # 2. Sequential Stage View (Auto-follow Active, native Epoch 1..N, Stage Summary)
    assert "SEQUENTIAL STAGE VIEW" in js
    assert "Auto-follow Active" in js
    assert "Stage Summary" in js
    assert "Each stage displays its own native Epoch 1..N" in js

    # 3. Epoch-wise table sits ABOVE the charts & preserves all loss/val/quality columns
    mv_js = js[js.index("function MetricsView("):js.index("function drawLineChart(")]
    pos_ep_tbl = mv_js.index("EPOCH METRICS · LIVE UPDATES")
    pos_charts = mv_js.index("TRAINING / VALIDATION LOSS")
    pos_cw = mv_js.index("CLASSWISE ACCURACY LOG & CLASS-FILTERED MAP")
    assert pos_ep_tbl < pos_charts < pos_cw, "Epoch table must appear above charts and classwise panel!"
    for col in ("TRAIN/BOX_LOSS", "TRAIN/CLS_LOSS", "TRAIN/DFL_LOSS", "PRECISION(B)", "RECALL(B)", "MAP50(B)", "MAP50-95(B)", "VAL/BOX_LOSS", "VAL/CLS_LOSS", "VAL/DFL_LOSS"):
        assert col in mv_js

    # 4. 6-series loss + 4-series quality charts with visible endpoint values & hover tooltip
    for s_lbl in ("train/box_loss", "train/cls_loss", "train/dfl_loss", "val/box_loss", "val/cls_loss", "val/dfl_loss", "precision", "recall", "mAP50", "mAP50-95"):
        assert s_lbl in mv_js
    assert "handleChartMouseMove" in mv_js
    chart_js = js[js.index("function drawLineChart("):js.index("function TrainingParamsView(")]
    assert "endLabels" in chart_js and "hoverIdx" in chart_js

    # 5. Classwise interactive checkboxes, dynamic 4 KPI cards, sort, progress bars, quick-select & existing download buttons preserved
    for elem in ("SELECTED MAP@50", "SELECTED MAP@50–95", "SELECTED PRECISION", "SELECTED RECALL", "Classes with instances", "All evaluated", "Export CSV", "Run ZIP", "Train Log", "Accuracy Log", "Sort: Class index", "fmtMetricBarPct"):
        assert elem in mv_js
