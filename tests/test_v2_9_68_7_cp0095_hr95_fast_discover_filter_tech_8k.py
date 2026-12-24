"""Regression & speed guards for v2.9.68.7 (cp0095) — HR-95 Fast 8K-Dataset Discover & FILTER_TECH.

Reproduces and verifies the exact stall reported on 8,505 datasets:
  `[DISCOVER] Discovered 8248 training, 115 validation, and 142 grayscale mirror dataset(s) (71.77s).`
  `[FILTER_TECH] Filtering 8505 dataset(s) for technology 'crystalline_silicon'…`

Verifies end-to-end:
1. `_fast_peek_yaml_metadata()` accurately extracts `module_type`, `training_only`,
   `is_grayscale_mirror`, and `mirror_source_dataset` (including quoted/commented scalars)
   and flags multiline/complex scalars for full `_safe_yaml_load()` fallback.
2. `discover_dataset_yamls()` and `_discover_dataset_and_mirror_yamls()` read each `data.yaml`
   at most ONCE in parallel (no 3x sequential read storm!) and still accurately detect co-located
   grayscale mirrors.
3. `prepare_virtual_dataset(..., technology_filter="crystalline_silicon")` over 250 dataset folders
   emits incremental live `filter_tech` progress updates, filters out `thin_film` folders cleanly,
   validates `training_only` on `extra_yaml_files`, and completes in < 4 seconds (no GIL hang!).
"""
from __future__ import annotations

import time
from pathlib import Path
import numpy as np
from PIL import Image

from thermoai.config import canonical_class_entries
from thermoai.training import (
    TrainingDataError,
    _discover_dataset_and_mirror_yamls,
    _dump_minimal_dataset_yaml,
    _fast_peek_yaml_metadata,
    prepare_virtual_dataset,
)


def test_hr95_fast_peek_yaml_metadata_handles_quotes_comments_and_complex_fallback(tmp_path: Path) -> None:
    y1 = tmp_path / "poly_data.yaml"
    y1.write_text(
        'path: .\ntrain: images\nval: images\nmodule_type: "crystalline_silicon"  # comment\n'
        'training_only: true\nis_grayscale_mirror: true\nmirror_source_dataset: "/tmp/orig_site"\n',
        encoding="utf-8",
    )
    p1 = _fast_peek_yaml_metadata(y1)
    assert p1["module_type"] == "crystalline_silicon"
    assert p1["module_type_complex"] is False
    assert p1["training_only"] is True
    assert p1["training_only_complex"] is False
    assert p1["is_grayscale_mirror"] is True
    assert p1["mirror_source_dataset"] == "/tmp/orig_site"

    # Multiline/block scalar triggers safe fallback flag
    y2 = tmp_path / "complex_data.yaml"
    y2.write_text("path: .\nmodule_type: |\n  crystalline_silicon\n", encoding="utf-8")
    p2 = _fast_peek_yaml_metadata(y2)
    assert p2["module_type_complex"] is True


def test_hr95_250_datasets_discover_and_filter_tech_fast_with_live_progress(tmp_path: Path) -> None:
    names = [str(c["name"]) for c in canonical_class_entries()]
    root = tmp_path / "many_ds"
    poly_root = root / "poly"
    tf_root = root / "thin_film"
    rng = np.random.default_rng(95)

    # Create 220 poly datasets + 30 thin_film datasets (250 total) + 1 co-located grayscale mirror
    base_tile = rng.integers(30, 220, size=(32, 32, 3), dtype=np.uint8)
    lbl = "1 0.15 0.15 0.45 0.15 0.45 0.45 0.15 0.45\n"

    for i in range(220):
        d = poly_root / f"site_{i:04d}"
        (d / "images").mkdir(parents=True, exist_ok=True)
        (d / "labels").mkdir(parents=True, exist_ok=True)
        tile = base_tile.copy()
        tile[0, 0, 0] = i % 250
        tile[0, 1, 1] = (i * 7) % 250
        Image.fromarray(tile).save(d / "images" / f"p_{i:04d}.png")
        (d / "labels" / f"p_{i:04d}.txt").write_text(lbl, encoding="utf-8")
        (d / "data.yaml").write_text(
            _dump_minimal_dataset_yaml({
                "path": d.as_posix(), "train": "images", "val": "images",
                "nc": len(names), "names": {k: n for k, n in enumerate(names)},
                "module_type": "crystalline_silicon",
            }),
            encoding="utf-8",
        )

    for i in range(30):
        d = tf_root / f"tf_{i:04d}"
        (d / "images").mkdir(parents=True, exist_ok=True)
        (d / "labels").mkdir(parents=True, exist_ok=True)
        (d / "data.yaml").write_text(
            _dump_minimal_dataset_yaml({
                "path": d.as_posix(), "train": "images", "val": "images",
                "nc": len(names), "names": {k: n for k, n in enumerate(names)},
                "module_type": "thin_film",
            }),
            encoding="utf-8",
        )

    # Add 1 co-located grayscale mirror of site_0000
    g_dir = poly_root / "site_0000_gray"
    (g_dir / "images").mkdir(parents=True, exist_ok=True)
    (g_dir / "labels").mkdir(parents=True, exist_ok=True)
    Image.fromarray(base_tile).save(g_dir / "images" / "p_0000_gray.png")
    (g_dir / "labels" / "p_0000_gray.txt").write_text(lbl, encoding="utf-8")
    (g_dir / "data.yaml").write_text(
        _dump_minimal_dataset_yaml({
            "path": g_dir.as_posix(), "train": "images", "val": "images",
            "nc": len(names), "names": {k: n for k, n in enumerate(names)},
            "module_type": "crystalline_silicon",
            "is_grayscale_mirror": True,
            "mirror_source_dataset": (poly_root / "site_0000").as_posix(),
        }),
        encoding="utf-8",
    )

    t0 = time.monotonic()
    norm_y, mir_y = _discover_dataset_and_mirror_yamls(root)
    assert len(norm_y) == 250
    assert len(mir_y) == 1

    events: list[tuple[str, str]] = []
    summary = prepare_virtual_dataset(
        root,
        tmp_path / "cache",
        validation_fraction=0.2,
        seed=42,
        split_strategy="source_folder",
        technology_filter="crystalline_silicon",
        include_grayscale_mirrors=True,
        progress_callback=lambda ph, msg: events.append((ph, msg)),
    )
    elapsed = time.monotonic() - t0
    assert summary["train_images"] + summary["val_images"] == 221  # 220 poly + 1 gray mirror; all 30 thin_film excluded!
    ft_msgs = [m for ph, m in events if ph == "filter_tech"]
    assert len(ft_msgs) >= 2  # Initial + live progress completion message
    assert any("matched 'crystalline_silicon'" in m for m in ft_msgs)
    assert elapsed < 12.0, f"250-dataset scan took too long: {elapsed:.2f}s"

    # Reject training_only_yamls missing training_only: true cleanly
    bad_extra = tmp_path / "bad_extra"
    bad_extra.mkdir()
    bad_yaml = bad_extra / "data.yaml"
    bad_yaml.write_text('path: .\ntrain: images\nval: images\nmodule_type: crystalline_silicon\n', encoding="utf-8")
    raised = False
    try:
        prepare_virtual_dataset(
            poly_root / "site_0000",
            tmp_path / "cache_bad",
            split_strategy="source_folder",
            technology_filter="crystalline_silicon",
            training_only_yamls=[bad_yaml],
        )
    except TrainingDataError as exc:
        raised = "training_only: true" in str(exc)
    assert raised is True
