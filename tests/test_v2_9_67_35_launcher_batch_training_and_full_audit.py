"""Regression guards for v2.9.67.65: Launcher pip-check/Fast-Upgrade, Pretrained OBB transfer, Batch pruning, and 0 missing CSS across entire bundle."""
from __future__ import annotations

import re
from pathlib import Path

from thermoai.batch_detect_compare import discover_batch_detect_pairs
from thermoai.deployment import evaluate_pip_check_output
from thermoai.yolo26_obb import YOLO26OBBConfig


def test_launcher_pip_check_ignores_stderr_warnings_with_external_conflicts() -> None:
    pip_out = (
        "WARNING: Ignoring invalid distribution -illow (C:\\Users\\WS14\\venv\\Lib\\site-packages)\n"
        "DEPRECATION: Legacy editable install warning\n"
        "llamafactory 0.9.4 has requirement gradio<5.0,>=4.0, but you have gradio 5.9.0.\n"
    )
    ok, detail = evaluate_pip_check_output(
        1, pip_out, managed_distributions={"drone-thermoai-engine", "fastapi", "pillow", "numpy"}
    )
    assert ok is True, detail
    assert "ignored unrelated third-party" in detail


def test_batch_discovery_prunes_exports_runs_images_and_grayscale_dirs(tmp_path: Path) -> None:
    site = tmp_path / "poly" / "Site_A"
    site.mkdir(parents=True)
    (site / "ortho.tif").write_bytes(b"II*\x00")
    (site / "issues.geojson").write_text('{"type":"FeatureCollection","features":[]}', encoding="utf-8")
    for ignored in ("exports", "images", "runs", "cache", "gray scale", ".building_tmp"):
        sub = tmp_path / "poly" / ignored
        sub.mkdir(parents=True)
        (sub / "tile_01.tif").write_bytes(b"II*\x00")
    disc = discover_batch_detect_pairs(tmp_path)
    assert disc["pair_count"] == 1
    assert Path(disc["pairs"][0]["tif_path"]).name == "ortho.tif"


def test_zero_missing_css_classes_across_entire_32k_bundle() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    style_start = html.index("<style")
    style_text = html[style_start:]
    js_text = html[html.index("// src/lib/api.ts"):style_start]

    defined = set()
    for m in re.finditer(r"\.((?:\\[0-9a-fA-F]{1,6}\s?|\\.|[A-Za-z0-9_-])+)", style_text):
        defined.add(re.sub(r"\\(.)", r"\1", m.group(1)))

    missing = set()
    for cm in re.finditer(r'className\s*:\s*["\']([^"\']+)["\']', js_text):
        for tok in cm.group(1).split():
            if tok not in defined:
                missing.add(tok)
    assert sorted(missing) == [], f"Undefined CSS selectors in index.html: {sorted(missing)}"
    assert YOLO26OBBConfig().pretrained_backbone is True
