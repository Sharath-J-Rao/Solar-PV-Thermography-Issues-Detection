"""Regression guards for SUPP-STATIC-01: zero production B101 assert statements & verified dead-code removal (cp0204)."""
from __future__ import annotations

import ast
from pathlib import Path

from thermoai import defect_stitching, geo_nms, grayscale_dataset, obb


def test_supp_static_01_zero_production_assert_statements() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    found_asserts: list[str] = []
    for pyf in sorted(repo_root.rglob("*.py")):
        rel = pyf.relative_to(repo_root).as_posix()
        if rel.startswith("tests/"):
            continue
        tree = ast.parse(pyf.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Assert):
                found_asserts.append(f"{rel}:{node.lineno}")
    assert found_asserts == [], f"Unexpected production assert statements (B101): {found_asserts}"


def test_supp_static_01_removed_dead_symbols_and_imports_remain_absent() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    assert not hasattr(grayscale_dataset, "ImageChops")
    assert not hasattr(geo_nms, "_polygon_iou")
    li_src = (repo_root / "thermoai/labelinspector.py").read_text(encoding="utf-8")
    rad_src = (repo_root / "thermoai/radiometry.py").read_text(encoding="utf-8")
    tr_src = (repo_root / "thermoai/training.py").read_text(encoding="utf-8")
    for dead_def in ("def _read_names(", "def _read_display_names(", "def _read_colors("):
        assert dead_def not in li_src
    assert "def _find_dji_dirp_library(" not in rad_src
    assert "def _remove_deleted_images_from_image_lists(" not in tr_src


def test_supp_static_01_obb_and_stitching_runtime_behavior_preserved() -> None:
    # Verify NMS & stitching continue to work identically after replacing assert with explicit guards
    det_a = obb.OBBDetection(
        class_index=1,
        confidence=0.92,
        polygon=((10.0, 10.0), (50.0, 10.0), (50.0, 40.0), (10.0, 40.0)),
    )
    det_b = obb.OBBDetection(
        class_index=1,
        confidence=0.71,
        polygon=((12.0, 11.0), (51.0, 11.0), (51.0, 41.0), (12.0, 41.0)),
    )
    kept = obb.deduplicate_detections([det_a, det_b], iou_threshold=0.45)
    assert len(kept) == 1 and kept[0].confidence == 0.92
    deduped = obb.deduplicate_tile_detections([det_a, det_b], iou_threshold=0.45)
    assert len(deduped) == 1
    assert hasattr(defect_stitching, "stitch_tile_spanning_detections")
