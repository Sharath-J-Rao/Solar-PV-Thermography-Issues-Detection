"""Regression test for v2.9.12 multi-pair same-name TIFF/JSON discovery."""
from __future__ import annotations

import json
from pathlib import Path

from thermoai.dataset_builder import discover_orthomosaic_geojson_pairs


def test_multipair_same_name_folder_discovers_all_pairs(tmp_path: Path) -> None:
    site = tmp_path / "Training Data - 2" / "King mountain september"
    site.mkdir(parents=True)
    for stem in ("11A101", "11A102", "11A103"):
        (site / f"{stem}.tif").write_bytes(b"II*\x00")
        (site / f"{stem}.json").write_text(
            json.dumps({"type": "FeatureCollection", "features": []}),
            encoding="utf-8",
        )
    found = discover_orthomosaic_geojson_pairs(tmp_path / "Training Data - 2")
    assert len(found["pairs"]) == 3
    paired_stems = sorted(Path(p["tif_path"]).stem for p in found["pairs"])
    assert paired_stems == ["11A101", "11A102", "11A103"]
