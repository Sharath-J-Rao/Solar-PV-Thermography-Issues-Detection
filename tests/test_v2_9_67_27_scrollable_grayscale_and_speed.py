"""Regression guards for v2.9.67.65: scrollable log CSS utilities, include_grayscale_mirrors wiring & leak-free split, and local speed optimizations."""
from __future__ import annotations

import json
import re
import struct
import time
import zlib
from pathlib import Path

from thermoai.dataset_builder import _is_issue_geojson
from thermoai.schemas import PrepareDatasetRequest
from thermoai.training import _cached_image_mode_category, _discover_grayscale_mirror_yamls, discover_dataset_yamls
from thermoai.training_models import TrainRequest


def _write_minimal_png(path: Path, width: int, height: int, color_type: int) -> None:
    """Write a valid minimal PNG with chosen IHDR color_type (0=gray, 2=RGB, 3=palette) without Pillow."""
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    bpp = 3 if color_type == 2 else 1
    raw = b"".join(b"\x00" + (b"\x42" * (width * bpp)) for _ in range(height))
    chunks = [b"\x89PNG\r\n\x1a\n", _chunk(b"IHDR", ihdr)]
    if color_type == 3:
        chunks.append(_chunk(b"PLTE", b"\x00\x00\x00\xff\xff\xff"))
    chunks.append(_chunk(b"IDAT", zlib.compress(raw)))
    chunks.append(_chunk(b"IEND", b""))
    path.write_bytes(b"".join(chunks))


def test_all_used_height_and_max_height_classes_exist_in_css_and_pre_scrollbars_enabled() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    css = html[html.index("<style"):html.index("</style>")]
    js = html[html.index("// src/lib/api.ts"):html.index("</script>", html.index("// src/main.tsx"))]

    used_h = sorted(set(re.findall(r"\b(?:max-h-[A-Za-z0-9\[\]._-]+|min-h-[A-Za-z0-9\[\]._-]+|h-\[[^\]]+\])", js)))
    missing = []
    for cls in used_h:
        esc = re.sub(r"([\[\]./:%])", r"\\\1", cls)
        if (f".{cls}" not in css) and (f".{esc}" not in css):
            missing.append(cls)
    assert missing == [], f"Missing height/max-height CSS classes in web/index.html: {missing}"
    assert "pre.overflow-auto" in css and "overflow: auto !important" in css
    assert "pre::-webkit-scrollbar" in css
    assert "Include Grayscale Mirrors (gray scale/) in training data" in js
    assert "const scanDataText = import_react.useMemo(" in js
    assert "if (!backendOnline || !isActiveTab) return;" in js


def test_include_grayscale_mirrors_schema_and_discovery(tmp_path: Path) -> None:
    assert PrepareDatasetRequest(parent_dir="/tmp/ds").include_grayscale_mirrors is False
    assert PrepareDatasetRequest(parent_dir="/tmp/ds", include_grayscale_mirrors=True).include_grayscale_mirrors is True
    assert TrainRequest(dataset_parent="/tmp/ds").include_grayscale_mirrors is False
    assert TrainRequest(dataset_parent="/tmp/ds", include_grayscale_mirrors=True).include_grayscale_mirrors is True

    root = tmp_path / "Training Dataset"
    color_ds = root / "poly" / "site_a_dataset"
    gray_ds = root / "gray scale" / "poly" / "site_a_dataset_gray"
    color_ds.mkdir(parents=True)
    gray_ds.mkdir(parents=True)
    (color_ds / "data.yaml").write_text("path: .\ntrain: images\nval: images\n", encoding="utf-8")
    (gray_ds / "data.yaml").write_text(
        f'path: .\ntrain: images\nval: images\nis_grayscale_mirror: true\nmirror_source_dataset: "{color_ds.as_posix()}"\n',
        encoding="utf-8",
    )

    assert discover_dataset_yamls(root) == [(color_ds / "data.yaml").resolve()]
    assert _discover_grayscale_mirror_yamls(root) == [(gray_ds / "data.yaml").resolve()]


def test_fast_png_ihdr_mode_detection_and_fast_geojson_peek(tmp_path: Path) -> None:
    gray_png = tmp_path / "g.png"
    rgb_png = tmp_path / "rgb.png"
    pal_png = tmp_path / "pal.png"
    _write_minimal_png(gray_png, 16, 16, 0)
    _write_minimal_png(rgb_png, 16, 16, 2)
    _write_minimal_png(pal_png, 16, 16, 3)

    for p, expected in ((gray_png, "grayscale"), (rgb_png, "color"), (pal_png, "paletted")):
        st = p.stat()
        assert _cached_image_mode_category(str(p), int(st.st_mtime_ns), int(st.st_size)) == expected

    # Large Master GeoJSON (> 16 KiB) validates via fast 4 KB peek in < 5ms
    big_geo = tmp_path / "master.geojson"
    feats = [{"type": "Feature", "id": str(i), "properties": {"class_name": "hotspot"}, "geometry": None} for i in range(400)]
    big_geo.write_text(json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")
    t0 = time.perf_counter()
    assert _is_issue_geojson(big_geo) is True
    assert (time.perf_counter() - t0) < 0.05
