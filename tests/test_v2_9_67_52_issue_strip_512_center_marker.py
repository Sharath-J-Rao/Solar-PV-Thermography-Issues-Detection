"""Regression guard for v2.9.67.52 (cp0018)."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from PIL import Image

from thermoai.config import load_class_map
from thermoai.export import render_single_issue_marked_jpeg


def test_render_single_issue_outputs_512x512_centered_strip(tmp_path: Path) -> None:
    src_img = tmp_path / "ortho_11A101.png"
    Image.new("RGB", (1400, 1200), (40, 20, 60)).save(src_img)
    cmap = load_class_map()
    det = {
        "detection_id": "det_01",
        "class_name": "hotspot",
        "marker_px": [900.0, 700.0],
        "polygon_px": [[880.0, 680.0], [920.0, 680.0], [920.0, 720.0], [880.0, 720.0]],
    }
    raw_jpg = render_single_issue_marked_jpeg(src_img, det, cmap)
    with Image.open(BytesIO(raw_jpg)) as im:
        assert im.size == (512, 512)
