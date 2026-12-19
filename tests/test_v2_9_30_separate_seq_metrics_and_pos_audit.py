"""Regression tests for v2.9.30 separate Standard vs Sequential Metrics subtabs/stage-epochs and Cycle 5 POS/XML/XMP & radiometry cache audit fixes."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np


def test_sequential_vs_standard_runs_have_distinct_flags_and_native_per_stage_epochs(tmp_path: Path) -> None:
    from thermoai.training import list_training_runs, read_run_metrics

    runs_root = tmp_path / "runs" / "obb"
    std_dir = runs_root / "pv_standard_run_01"
    std_dir.mkdir(parents=True)
    (std_dir / "results.csv").write_text("epoch,train/box_loss,metrics/mAP50(B)\n1,0.92,0.44\n2,0.81,0.57\n", encoding="utf-8")
    (std_dir / "run_metadata.json").write_text(json.dumps({"sequential_class_finetuning": False, "status": "completed"}), encoding="utf-8")

    seq_dir = runs_root / "pv_sequential_run_01"
    st1 = seq_dir / "stage_01_cls_5"
    st2 = seq_dir / "stage_final_consolidation"
    st1.mkdir(parents=True)
    st2.mkdir(parents=True)
    (seq_dir / "run_metadata.json").write_text(json.dumps({"sequential_class_finetuning": True, "status": "completed"}), encoding="utf-8")
    (st1 / "results.csv").write_text("epoch,train/box_loss,metrics/mAP50(B)\n1,0.88,0.41\n2,0.72,0.63\n", encoding="utf-8")
    (st1 / "classwise_metrics.json").write_text(json.dumps({
        "epoch": 2,
        "updated_utc": "2026-12-17T07:00:00.000+00:00",
        "stage": {"index": 1, "total": 2, "class_index": 5, "label": "string_failure"},
        "classes": [{"class_index": 5, "class_name": "string_failure", "images": 4, "instances": 11, "present": True, "precision": 0.8, "recall": 0.75, "map50": 0.63, "map50_95": 0.42}],
    }), encoding="utf-8")
    (st2 / "results.csv").write_text("epoch,train/box_loss,metrics/mAP50(B)\n1,0.65,0.71\n2,0.59,0.77\n", encoding="utf-8")
    (st2 / "classwise_metrics.json").write_text(json.dumps({
        "epoch": 2,
        "updated_utc": "2026-12-17T07:05:00.000+00:00",
        "stage": {"index": 2, "total": 2, "class_index": -1, "label": "All-class consolidation"},
        "classes": [{"class_index": 5, "class_name": "string_failure", "images": 4, "instances": 11, "present": True, "precision": 0.86, "recall": 0.82, "map50": 0.77, "map50_95": 0.55}],
    }), encoding="utf-8")

    listed = {r["run_name"]: r for r in list_training_runs(runs_root)}
    assert listed["pv_standard_run_01"]["is_sequential"] is False
    assert listed["pv_standard_run_01"]["stage_count"] == 0
    assert listed["pv_sequential_run_01"]["is_sequential"] is True
    assert listed["pv_sequential_run_01"]["stage_count"] == 2

    std_m = read_run_metrics(std_dir)
    assert std_m["is_sequential"] is False
    assert std_m["stages"] == []
    assert [r["epoch"] for r in std_m["rows"]] == [1, 2]

    seq_m = read_run_metrics(seq_dir)
    assert seq_m["is_sequential"] is True
    assert seq_m["stage_count"] == 2
    assert len(seq_m["stages"]) == 2
    assert seq_m["stages"][0]["label"] == "string_failure"
    assert [r["epoch"] for r in seq_m["stages"][0]["rows"]] == [1, 2]
    assert seq_m["stages"][0]["classwise"]["summary_active"]["map50"] == 0.63
    assert seq_m["stages"][1]["label"] == "All-class consolidation"
    assert [r["epoch"] for r in seq_m["stages"][1]["rows"]] == [1, 2]
    assert seq_m["stages"][1]["classwise"]["summary_active"]["map50"] == 0.77


def test_ui_exposes_separate_standard_and_sequential_metrics_subtabs_and_stage_selector() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="metricsSubTab"' in html
    assert 'id="seqMetricsSubTab"' in html
    assert "showTrainSubtab('sequential_metrics')" in html
    assert 'id="seqStageBar"' in html
    assert 'id="seqStageSelect"' in html
    assert "openActiveMetricsSubtab()" in html
    assert "_resolveSequentialStageView" in html


def test_pos_whitespace_short_headers_metashape_xml_lonlat_and_xmp_hemisphere_parsing(tmp_path: Path) -> None:
    from thermoai.plugins.raw_frame_registration import load_camera_pose_index

    ws_pos = tmp_path / "poses_short.txt"
    ws_pos.write_text(
        "Image Name Latitude Longitude Altitude\n"
        "DJI_0001_T.JPG 12.9716 77.5946 118.4\n",
        encoding="utf-8",
    )
    idx1, summary1 = load_camera_pose_index(ws_pos, target_crs="EPSG:32643")
    assert summary1["pose_records"] == 1
    pose1 = idx1["dji_0001_t.jpg"]
    assert pose1 is not None
    assert 700000.0 < pose1.x < 850000.0
    assert 1300000.0 < pose1.y < 1550000.0

    xml_pos = tmp_path / "cameras.xml"
    xml_pos.write_text(
        '<document><chunk><cameras>'
        '<camera id="0" label="DJI_0002_T.JPG"><reference lon="77.5946" lat="12.9716" alt="120.0"/></camera>'
        '</cameras></chunk></document>',
        encoding="utf-8",
    )
    idx2, summary2 = load_camera_pose_index(xml_pos, target_crs="EPSG:32643")
    assert summary2["pose_records"] == 1
    pose2 = idx2["dji_0002_t.jpg"]
    assert pose2 is not None
    assert 700000.0 < pose2.x < 850000.0

    xmp_pos = tmp_path / "DJI_0003_T.JPG.xmp"
    xmp_pos.write_text(
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description GPSLatitude="23,33.0S" GPSLongitude="46,38.0W" RelativeAltitude="95.0"/>'
        '</rdf:RDF></x:xmpmeta>',
        encoding="utf-8",
    )
    idx3, summary3 = load_camera_pose_index(xmp_pos, target_crs="EPSG:4326")
    assert summary3["pose_records"] == 1
    pose3 = idx3["dji_0003_t.jpg"]
    assert pose3 is not None
    assert round(pose3.y, 3) == -23.550
    assert round(pose3.x, 3) == -46.633


def test_radiometry_extract_celsius_map_caches_repeated_reads(tmp_path: Path) -> None:
    from PIL import Image
    from thermoai.radiometry import extract_celsius_map

    tif_path = tmp_path / "frame_celsius.tif"
    arr = np.full((32, 32), 48.25, dtype=np.float32)
    Image.fromarray(arr, mode="F").save(tif_path)

    first = extract_celsius_map(tif_path)
    second = extract_celsius_map(tif_path)
    assert first is not None and second is not None
    assert first[0] is second[0]
    assert float(first[0][10, 10]) == 48.25
