from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import rasterio
import yaml
from affine import Affine
from fastapi.testclient import TestClient
from shapely.geometry import box, mapping

from thermoai.api import create_app
from thermoai.dataset_builder import build_datasets_from_folder, discover_orthomosaic_geojson_pairs
from thermoai.training import discover_dataset_yamls
from thermoai.module_types import MODULE_TYPE_EXCLUDED_CLASS_NAMES


def _write_source_pair(folder: Path, tag: str) -> None:
    """Create a small georeferenced orthomosaic and matching classified issue JSON."""
    folder.mkdir(parents=True, exist_ok=True)
    raster_path = folder / "Orthomosaic.tif"
    transform = Affine(1, 0, 500000, 0, -1, 1000)
    with rasterio.open(
        raster_path, "w", driver="GTiff", width=640, height=512,
        count=3, dtype="uint8", crs="EPSG:32632", transform=transform,
    ) as dataset:
        dataset.write(np.zeros((3, 512, 640), dtype="uint8"))
    issue_path = folder / "Issues.json"
    issue_path.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature", "id": tag,
            "properties": {"class_name": "dirt"},
            "geometry": mapping(box(500020, 920, 500040, 940)),
        }],
    }), encoding="utf-8")


def test_batch_builder_recursively_creates_one_dataset_per_source_folder(tmp_path: Path) -> None:
    source_root = tmp_path / "Training Data" / "Incoming"
    _write_source_pair(source_root / "poly" / "site_a", "a")
    _write_source_pair(source_root / "thin_film" / "region_b" / "block_01", "b")
    (source_root / "unrelated" ).mkdir(parents=True)
    (source_root / "unrelated" / "metadata.json").write_text('{"camera": "test"}', encoding="utf-8")

    found = discover_orthomosaic_geojson_pairs(source_root)
    assert len(found["pairs"]) == 2
    assert {Path(item["source_folder"]).name for item in found["pairs"]} == {"site_a", "block_01"}

    output_root = tmp_path / "generated datasets"
    result = build_datasets_from_folder(source_root, output_root, tile_width=640, tile_height=512,
                                        overlap=0.2, geojson_crs="EPSG:32632", create_grayscale_mirror=True)

    assert result["status"] == "completed"
    assert result["discovered_count"] == 2
    assert result["built_count"] == 2
    assert result["failed_count"] == 0
    dataset_dirs = [Path(item["dataset_dir"]) for item in result["datasets"]]
    assert all((folder / "data.yaml").is_file() for folder in dataset_dirs)
    gray_dirs = [Path(item["grayscale_dataset_dir"]) for item in result["datasets"]]
    assert all(folder.is_dir() and (folder / "data.yaml").is_file() for folder in gray_dirs)
    assert all(folder.name.endswith("_gray") for folder in gray_dirs)
    assert all((folder / "images").is_dir() and (folder / "labels").is_dir() for folder in gray_dirs)
    assert len(result["grayscale_mirrors"]) == 2
    assert len({folder.name for folder in dataset_dirs}) == 2
    assert {Path(item["dataset_dir"]).parent.name for item in result["datasets"]} == {"poly", "thin_film"}
    assert {item["module_type"] for item in result["datasets"]} == {"crystalline_silicon", "thin_film"}
    for item in result["datasets"]:
        data = yaml.safe_load(Path(item["data_yaml"]).read_text(encoding="utf-8"))
        assert data["module_type"] == item["module_type"]
        assert set(data["known_absent_classes"]) == set(MODULE_TYPE_EXCLUDED_CLASS_NAMES[item["module_type"]])
    assert len(discover_dataset_yamls(output_root)) == 2


def test_single_make_dataset_api_also_creates_grayscale_mirror(tmp_path: Path) -> None:
    source = tmp_path / "incoming" / "poly_site"
    _write_source_pair(source, "single")
    output_root = tmp_path / "Training Datasets"
    client = TestClient(create_app(tmp_path / "single-make-api.sqlite"))

    response = client.post("/api/v1/dataset/make", json={
        "tif_path": str(source / "Orthomosaic.tif"),
        "geojson_path": str(source / "Issues.json"),
        "out_dir": str(output_root),
        "tile_width": 640, "tile_height": 512, "overlap": 0.2,
        "geojson_crs": "EPSG:32632", "module_type": "crystalline_silicon",
        "create_grayscale_mirror": True,
    })
    assert response.status_code == 200, response.text
    result = response.json()
    original = Path(result["dataset_dir"])
    gray = Path(result["grayscale_dataset_dir"])
    assert original.parent == output_root / "poly"
    assert gray == output_root / "gray scale" / "poly" / f"{original.name}_gray"
    assert (gray / "data.yaml").is_file()
    assert len(list((gray / "images").glob("*.png"))) == result["tiles_written"]
    assert len(list((gray / "labels").glob("*.txt"))) == result["tiles_written"]


def test_batch_pair_discovery_does_not_guess_ambiguous_pairs(tmp_path: Path) -> None:
    folder = tmp_path / "incoming" / "ambiguous"
    _write_source_pair(folder, "one")
    # A second raster with a different stem makes the single Issues.json ambiguous.
    (folder / "Second.tif").write_bytes(b"not a real raster")

    result = discover_orthomosaic_geojson_pairs(tmp_path / "incoming")

    assert result["pairs"] == []
    assert len(result["skipped_folders"]) == 1
    assert "Ambiguous pairing" in result["skipped_folders"][0]["reason"]


def test_batch_builder_rejects_output_nested_inside_source_root(tmp_path: Path) -> None:
    source_root = tmp_path / "incoming"
    _write_source_pair(source_root / "site_a", "a")

    try:
        build_datasets_from_folder(source_root, source_root / "generated")
    except ValueError as exc:
        assert "outside the selected source folder" in str(exc)
    else:
        raise AssertionError("Output inside the source root must be rejected")


def test_folder_make_dataset_api_routes_to_batch_builder(tmp_path: Path, monkeypatch) -> None:
    import thermoai.dataset_builder as builder

    calls = []
    monkeypatch.setattr(builder, "build_datasets_from_folder", lambda source_root, out_dir, **kwargs: (
        calls.append((source_root, out_dir, kwargs)) or {"status": "completed", "built_count": 1}
    ))
    client = TestClient(create_app(tmp_path / "batch-api.sqlite"))
    response = client.post("/api/v1/dataset/make-folder", json={
        "source_root": str(tmp_path / "input"), "out_dir": str(tmp_path / "output"),
        "tile_width": 640, "tile_height": 512, "overlap": 0.2, "module_type": "thin_film",
    })

    assert response.status_code == 200
    assert response.json()["built_count"] == 1
    assert calls and calls[0][0] == str(tmp_path / "input")
    assert calls[0][1] == str(tmp_path / "output")
    assert calls[0][2]["module_type"] == "thin_film"


def test_folder_builder_uses_explicit_fallback_for_untyped_source_folders(tmp_path: Path) -> None:
    source_root = tmp_path / "incoming"
    _write_source_pair(source_root / "site_a", "a")
    result = build_datasets_from_folder(
        source_root, tmp_path / "Training Data" / "Datasets", module_type="crystalline_silicon",
        tile_width=640, tile_height=512, geojson_crs="EPSG:32632",
    )
    assert result["built_count"] == 1
    dataset_path = Path(result["datasets"][0]["dataset_dir"])
    assert dataset_path.parent.name == "poly"


def test_folder_builder_refuses_untyped_source_without_technology_choice(tmp_path: Path) -> None:
    source_root = tmp_path / "incoming"
    _write_source_pair(source_root / "site_a", "a")
    try:
        build_datasets_from_folder(source_root, tmp_path / "output")
    except ValueError as exc:
        assert "choose a default technology" in str(exc)
    else:
        raise AssertionError("Unclassified source folders must not be guessed as a module technology")


def test_make_dataset_disk_preflight_rejects_before_output_creation(tmp_path: Path, monkeypatch) -> None:
    from thermoai.dataset_builder import DatasetBuildError, build_dataset_from_geojson
    from thermoai.storage_guard import InsufficientDiskSpace

    source = tmp_path / "incoming" / "site_a"
    _write_source_pair(source, "a")
    output_root = tmp_path / "generated"

    def reject_low_space(*_args, **_kwargs):
        raise InsufficientDiskSpace("Insufficient disk space for Make Dataset raster tile generation")

    monkeypatch.setattr("thermoai.storage_guard.require_disk_space", reject_low_space)
    try:
        build_dataset_from_geojson(
            source / "Orthomosaic.tif", source / "Issues.json", output_root,
            tile_width=640, tile_height=512, geojson_crs="EPSG:32632",
            module_type="crystalline_silicon",
        )
    except DatasetBuildError as exc:
        assert "Insufficient disk space" in str(exc)
    else:
        raise AssertionError("Make Dataset must reject low disk space before creating output")
    # The transactional wrapper may create the parent directory, but it must
    # remove its staging folder and leave no partially published dataset.
    assert output_root.is_dir()
    assert all(path.name.endswith(".publish.lock") for path in output_root.iterdir())  # Persistent lock inode prevents cross-process replacement races.


def test_make_dataset_manifest_records_disk_estimate(tmp_path: Path) -> None:
    from thermoai.dataset_builder import build_dataset_from_geojson

    source = tmp_path / "incoming" / "site_a"
    _write_source_pair(source, "a")
    result = build_dataset_from_geojson(
        source / "Orthomosaic.tif", source / "Issues.json", tmp_path / "generated",
        tile_width=640, tile_height=512, geojson_crs="EPSG:32632",
        module_type="crystalline_silicon",
    )
    import json
    manifest = json.loads(Path(result["manifest_path"]).read_text(encoding="utf-8"))
    estimate = manifest["disk_space_preflight"]
    assert estimate["candidate_tile_count"] >= 1
    assert estimate["estimated_required_bytes"] > estimate["estimated_rgb_png_bytes"]
    assert estimate["safety_reserve_bytes"] >= 0
    # The source defect must retain one parent identity even if Make Dataset
    # emits a separate local OBB label for each tile fragment.
    groups = manifest["logical_defect_groups"]
    assert "a" in groups
    assert groups["a"]["fragment_count"] >= 1
    assert groups["a"]["tile_ids"]
    import yaml
    generated_yaml = yaml.safe_load(Path(result["data_yaml"]).read_text(encoding="utf-8"))
    assert generated_yaml["solar_pv_gsd"]["mean_m_per_px"] > 0
