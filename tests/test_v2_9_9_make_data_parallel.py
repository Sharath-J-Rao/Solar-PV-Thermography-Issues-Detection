"""Regression tests for v2.9.9 Make Data parallel execution and strict technology filtering."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from shapely.geometry import box, mapping

from thermoai.dataset_builder import build_datasets_from_folder, discover_orthomosaic_geojson_pairs
from thermoai.training import prepare_virtual_dataset


def _write_site(folder: Path, class_name: str, count: int = 4) -> None:
    rasterio = pytest.importorskip("rasterio")
    from affine import Affine

    folder.mkdir(parents=True, exist_ok=True)
    raster_path = folder / "Orthomosaic.tif"
    transform = Affine(1, 0, 500000, 0, -1, 2000)
    with rasterio.open(
        raster_path, "w", driver="GTiff", width=1280, height=1024,
        count=3, dtype="uint8", crs="EPSG:32632", transform=transform,
    ) as ds:
        ds.write(np.random.default_rng(42).integers(70, 110, (3, 1024, 1280), dtype="uint8"))
    features = []
    for idx in range(count):
        x0 = 500040 + (idx * 300)
        features.append({
            "type": "Feature",
            "id": f"feat-{idx}",
            "properties": {"class_name": class_name},
            "geometry": mapping(box(x0, 1850, x0 + 30, 1880)),
        })
    (folder / "Issues.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": features}),
        encoding="utf-8",
    )


def test_discovery_prunes_opposite_module_technology(tmp_path: Path) -> None:
    incoming = tmp_path / "Incoming"
    for rel in ("poly/site_p1", "poly/site_p2", "thin_film/site_tf1"):
        f = incoming / rel
        f.mkdir(parents=True)
        (f / "Ortho.tif").write_bytes(b"II*\x00")
        (f / "Issues.geojson").write_text(
            json.dumps({"type": "FeatureCollection", "features": []}),
            encoding="utf-8",
        )
    poly_only = discover_orthomosaic_geojson_pairs(incoming, target_module_type="crystalline_silicon")
    assert len(poly_only["pairs"]) == 2
    assert all("poly" in p["relative_folder"] for p in poly_only["pairs"])
    assert len(poly_only["filtered_technology_folders"]) == 1

    tf_only = discover_orthomosaic_geojson_pairs(incoming, target_module_type="thin_film")
    assert len(tf_only["pairs"]) == 1
    assert all("thin_film" in p["relative_folder"] for p in tf_only["pairs"])
    assert len(tf_only["filtered_technology_folders"]) == 1


def test_selecting_poly_excludes_thin_film_and_vice_versa(tmp_path: Path) -> None:
    pytest.importorskip("rasterio")
    incoming = tmp_path / "Incoming"
    _write_site(incoming / "poly" / "site_poly_1", "diode_failure")
    _write_site(incoming / "poly" / "site_poly_2", "hotspot")
    _write_site(incoming / "thin_film" / "site_tf_1", "cell_failure")

    out_poly = tmp_path / "OutPoly"
    res_poly = build_datasets_from_folder(
        incoming, out_poly,
        tile_width=640, tile_height=512, overlap=0.2,
        geojson_crs="EPSG:32632", module_type="crystalline_silicon",
        create_grayscale_mirror=True,
    )
    assert res_poly["status"] == "completed"
    assert res_poly["built_count"] == 2
    assert res_poly["module_types"] == ["crystalline_silicon"]
    assert not (out_poly / "thin_film").exists()
    assert len(res_poly["filtered_technology_folders"]) >= 1

    out_tf = tmp_path / "OutTF"
    res_tf = build_datasets_from_folder(
        incoming, out_tf,
        tile_width=640, tile_height=512, overlap=0.2,
        geojson_crs="EPSG:32632", module_type="thin_film",
    )
    assert res_tf["status"] == "completed"
    assert res_tf["built_count"] == 1
    assert res_tf["module_types"] == ["thin_film"]
    assert not (out_tf / "poly").exists()


def test_prepare_virtual_dataset_skips_opposite_technology_before_load(tmp_path: Path) -> None:
    pytest.importorskip("rasterio")
    incoming = tmp_path / "Incoming"
    _write_site(incoming / "poly" / "p1", "diode_failure", count=3)
    _write_site(incoming / "thin_film" / "t1", "cell_failure", count=3)
    datasets_root = tmp_path / "Datasets"
    build_datasets_from_folder(
        incoming, datasets_root,
        tile_width=640, tile_height=512, overlap=0.2, geojson_crs="EPSG:32632",
    )
    merged_poly = prepare_virtual_dataset(
        datasets_root, tmp_path / "cache_p", technology_filter="crystalline_silicon",
    )
    assert all(s["module_type"] == "crystalline_silicon" for s in merged_poly["sources"])
    assert "diode_failure" in merged_poly["class_counts"]
    assert "cell_failure" not in merged_poly["class_counts"]
