"""Regression guards for in-bounds GeoJSON deduplication, same-named orthomosaics, Master GeoJSON Make Data UI, and grayscale mirror guards."""
from __future__ import annotations

import json
import re
from pathlib import Path

from thermoai.dataset_builder import (
    _build_unique_dataset_name,
    _compute_in_bounds_geojson_sha256,
)
from thermoai.grayscale_dataset import _rewrite_manifest, _rewrite_yaml
from thermoai.training import discover_dataset_yamls


def test_in_bounds_geojson_hash_distinguishes_different_defects_and_catches_duplicates() -> None:
    from types import SimpleNamespace

    class _IdentityTransform:
        def __mul__(self, pt):
            return (float(pt[0]), float(pt[1]))

    class _FakePoly:
        def __init__(self, coords):
            self.exterior = SimpleNamespace(coords=coords)
            xs = [c[0] for c in coords]
            ys = [c[1] for c in coords]
            self.bounds = (min(xs), min(ys), max(xs), max(ys))

    class _FakeCrs:
        is_geographic = False
        def to_string(self):
            return "EPSG:32632"

    t = _IdentityTransform()
    c = _FakeCrs()
    p_a = _FakePoly([(10.0, 10.0), (20.0, 10.0), (20.0, 20.0), (10.0, 20.0), (10.0, 10.0)])
    p_b = _FakePoly([(50.0, 50.0), (60.0, 50.0), (60.0, 60.0), (50.0, 60.0), (50.0, 50.0)])

    sha_a1 = _compute_in_bounds_geojson_sha256([(1, 1, "hotspot", "f1", p_a)], t, c)
    sha_a2 = _compute_in_bounds_geojson_sha256([(1, 1, "hotspot", "renamed_id", p_a)], t, c)
    sha_b = _compute_in_bounds_geojson_sha256([(1, 1, "hotspot", "f1", p_b)], t, c)

    assert sha_a1 == sha_a2, "Identical in-bounds GeoJSON defects must match even if feature ID changes"
    assert sha_a1 != sha_b, "Different in-bounds GeoJSON defects must produce distinct hashes"


def test_same_named_orthomosaic_with_different_geojson_disambiguates_output_dir(tmp_path: Path) -> None:
    out_parent = tmp_path / "poly"
    existing = out_parent / "Orthomosaic_dataset"
    existing.mkdir(parents=True)
    (existing / "export_manifest.json").write_text(
        json.dumps({"issue_geojson_sha256": "a" * 64, "in_bounds_geojson_sha256": "1" * 64}),
        encoding="utf-8",
    )

    # Same orthomosaic filename (`Orthomosaic.tif`) with DIFFERENT GeoJSON hash -> must produce unique folder name!
    alt_name = _build_unique_dataset_name(
        "Orthomosaic_dataset",
        out_parent,
        geojson_sha="b" * 64,
        tif_path=tmp_path / "site_b" / "Orthomosaic.tif",
        allow_disambiguate=False,
    )
    assert alt_name != "Orthomosaic_dataset"
    assert alt_name.startswith("Orthomosaic_") and alt_name.endswith("_dataset")
    assert "bbbbbbbb" in alt_name

    # Exact same GeoJSON hash without disambiguation keeps original name so duplicate check catches it
    same_name = _build_unique_dataset_name(
        "Orthomosaic_dataset",
        out_parent,
        geojson_sha="a" * 64,
        tif_path=tmp_path / "site_a" / "Orthomosaic.tif",
        allow_disambiguate=False,
    )
    assert same_name == "Orthomosaic_dataset"


def test_grayscale_mirror_metadata_and_colocated_discovery_guard(tmp_path: Path) -> None:
    root = tmp_path / "Datasets"
    color_ds = root / "poly" / "site_a_dataset"
    colocated_gray = root / "poly" / "site_a_dataset_gray"
    nested_gray_root = root / "gray scale" / "poly" / "site_a_dataset_gray"
    standalone_gray = tmp_path / "OnlyGray" / "site_solo_gray"
    for d in (color_ds, colocated_gray, nested_gray_root, standalone_gray):
        d.mkdir(parents=True)

    (color_ds / "data.yaml").write_text("path: .\ntrain: images\nval: images\n", encoding="utf-8")
    (color_ds / "export_manifest.json").write_text(json.dumps({"tiles": []}), encoding="utf-8")

    # Verify _rewrite_yaml and _rewrite_manifest stamp explicit mirror flags
    _rewrite_yaml(color_ds / "data.yaml", colocated_gray / "data.yaml", colocated_gray, source_dir=color_ds)
    _rewrite_manifest(
        color_ds / "export_manifest.json",
        colocated_gray / "export_manifest.json",
        "_gray",
        source_dir=color_ds,
        target_dir=colocated_gray,
    )
    gray_yaml_txt = (colocated_gray / "data.yaml").read_text(encoding="utf-8")
    assert "is_grayscale_mirror: true" in gray_yaml_txt
    assert "mirror_source_dataset:" in gray_yaml_txt
    gray_manifest = json.loads((colocated_gray / "export_manifest.json").read_text(encoding="utf-8"))
    assert gray_manifest["is_grayscale_mirror"] is True

    # Also test nested `gray scale/` and standalone mirror
    _rewrite_yaml(color_ds / "data.yaml", nested_gray_root / "data.yaml", nested_gray_root, source_dir=color_ds)
    _rewrite_yaml(color_ds / "data.yaml", standalone_gray / "data.yaml", standalone_gray, source_dir=color_ds)

    # Normal root skips both `gray scale/` AND co-located `_gray` mirror when `color_ds` is present
    assert discover_dataset_yamls(root) == [(color_ds / "data.yaml").resolve()]
    # Selecting `gray scale/` directly discovers its grayscale dataset
    assert discover_dataset_yamls(root / "gray scale") == [(nested_gray_root / "data.yaml").resolve()]
    # Selecting a standalone `_gray` mirror without its source discovers it cleanly
    assert discover_dataset_yamls(tmp_path / "OnlyGray") == [(standalone_gray / "data.yaml").resolve()]


def test_make_dataset_ui_exposes_master_geojson_and_fixes_tile_setter_bug() -> None:
    root = Path(__file__).resolve().parents[1]
    html = (root / "thermoai" / "web" / "index.html").read_text(encoding="utf-8")
    app_js = html[html.index("// src/lib/api.ts"):html.index("</script>", html.index("// src/main.tsx"))]

    md_start = app_js.index("function MakeDatasetView(")
    md_end = app_js.index("function LabelInspectorView(")
    md_js = app_js[md_start:md_end]
    assert "setUserTouchedTrainTile" not in md_js, "Undeclared setUserTouchedTrainTile must be replaced with setUserTouchedTiling in MakeDatasetView"
    assert "setUserTouchedTiling(true)" in app_js
    assert 'id: "mdMasterGeo"' in app_js
    assert "setFolderMasterGeojson" in app_js
    assert "Master GeoJSON (optional — shared across orthomosaics)" in app_js
