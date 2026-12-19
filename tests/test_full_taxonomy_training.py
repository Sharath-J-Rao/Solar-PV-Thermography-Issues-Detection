from __future__ import annotations

import json
from pathlib import Path

import pytest
import rasterio
import yaml
from affine import Affine
from pyproj import Transformer
from shapely.geometry import box, mapping

from thermoai.annotation import load_annotation_classes
from thermoai.config import class_map_from_names
from thermoai.dataset_builder import build_dataset_from_geojson
from thermoai.training import TrainingDataError, prepare_virtual_dataset

ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize(
    "class_name",
    [
        "tracker_malfunction",
        "string_failure",
        "string_reverse_polarity",
        "table_disorientation",
    ],
)
def test_seam_spanning_operational_classes_are_clipped_and_retained(class_name: str) -> None:
    from shapely.geometry import box as make_box
    from thermoai.dataset_builder import _components_for_tile

    # The issue crosses an internal tile edge at x=100, but remains wholly inside
    # the original raster (width=200). The visible half must be labelled in this tile.
    polygon = make_box(90, 20, 110, 40)
    components, unsafe_partial = _components_for_tile(
        polygon, class_name, make_box(0, 0, 100, 100),
        min_area_px=4.0, source_width=200, source_height=100,
    )

    assert unsafe_partial is False
    assert len(components) == 1
    assert components[0].area == pytest.approx(200.0)
    assert make_box(0, 0, 100, 100).covers(components[0])


def test_non_spanning_issue_class_still_blocks_unsafe_partial_tile() -> None:
    from shapely.geometry import box as make_box
    from thermoai.dataset_builder import _components_for_tile

    polygon = make_box(90, 20, 110, 40)
    components, unsafe_partial = _components_for_tile(
        polygon, "hotspot", make_box(0, 0, 100, 100),
        min_area_px=4.0, source_width=200, source_height=100,
    )

    assert components == []
    assert unsafe_partial is True


@pytest.mark.parametrize(
    "class_name",
    [
        "tracker_malfunction",
        "string_failure",
        "string_reverse_polarity",
        "table_disorientation",
    ],
)
def test_seam_spanning_classes_are_not_clipped_beyond_source_raster_edge(class_name: str) -> None:
    from shapely.geometry import box as make_box
    from thermoai.dataset_builder import _components_for_tile

    polygon = make_box(90, 20, 110, 40)
    components, unsafe_partial = _components_for_tile(
        polygon, class_name, make_box(0, 0, 100, 100),
        min_area_px=4.0, source_width=100, source_height=100,
    )

    assert components == []
    assert unsafe_partial is True


def _write_dataset(folder: Path, names: list[str], source_tag: str, count: int = 4) -> None:
    (folder / "images").mkdir(parents=True)
    (folder / "labels").mkdir()
    for index in range(count):
        stem = f"{source_tag}_{index:03d}"
        # Use real grayscale PNGs so training-mode inspection and OpenCV loader tests
        # exercise the same file formats that are used by customer datasets.
        from PIL import Image
        Image.new("L", (32, 24), 96 + index).save(folder / "images" / f"{stem}.png")
        (folder / "labels" / f"{stem}.txt").write_text(
            "0 0.10 0.10 0.20 0.10 0.20 0.20 0.10 0.20\n", encoding="utf-8"
        )
    yaml_names = "\n".join(f"  {idx}: {name}" for idx, name in enumerate(names))
    (folder / "data.yaml").write_text(
        f"path: {folder.as_posix()}\ntrain: images\nval: images\nnc: {len(names)}\nnames:\n{yaml_names}\n",
        encoding="utf-8",
    )


def test_dataset_class_map_keeps_full_qc_class_ids_and_yaml_order() -> None:
    taxonomy = load_annotation_classes()
    names = [item["name"] for item in sorted(taxonomy["classes"], key=lambda item: item["model_index"])]
    class_map = class_map_from_names(names)

    assert len(names) == 41
    assert len(class_map.model_by_index) == 41
    assert class_map.model_class(0)["class_id"] == 100
    assert class_map.model_class(1)["name"] == "hotspot"
    assert class_map.model_class(2)["name"] == "diode_failure"
    assert class_map.model_class(2)["class_id"] == 102
    assert class_map.model_class(40)["class_id"] == 325


def test_virtual_merge_uses_all_classes_and_stratifies_each_source(tmp_path: Path) -> None:
    taxonomy = load_annotation_classes()
    names = [item["name"] for item in sorted(taxonomy["classes"], key=lambda item: item["model_index"])]
    parent = tmp_path / "datasets"
    _write_dataset(parent / "site_a", names, "a")
    _write_dataset(parent / "site_b", names, "b")

    result = prepare_virtual_dataset(parent, tmp_path / "cache", validation_fraction=0.25, seed=17)
    config = yaml.safe_load(Path(result["data_yaml"]).read_text(encoding="utf-8"))

    assert config["nc"] == 41
    assert list(config["names"].values()) == names
    assert result["train_images"] == 6
    assert result["val_images"] == 2
    assert len(result["sources"]) == 2
    assert all(source["train_images"] == 3 and source["val_images"] == 1 for source in result["sources"])
    assert all(Path(path).is_file() for path in Path(result["train_list"]).read_text().splitlines())


def test_poly_and_thin_film_sources_receive_distinct_supervision_masks(tmp_path: Path) -> None:
    taxonomy = load_annotation_classes()
    names = [item["name"] for item in sorted(taxonomy["classes"], key=lambda item: item["model_index"])]
    parent = tmp_path / "Training Data" / "Datasets"
    _write_dataset(parent / "poly" / "poly_site", names, "poly")
    _write_dataset(parent / "thin_film" / "thin_site", names, "thin")

    result = prepare_virtual_dataset(parent, tmp_path / "cache", validation_fraction=0.25, seed=19)
    manifest = json.loads(Path(result["supervision_manifest"]).read_text(encoding="utf-8"))
    groups_by_type = {
        module_type: {group_id for group_id, value in manifest["group_module_types"].items() if value == module_type}
        for module_type in ("crystalline_silicon", "thin_film")
    }

    assert groups_by_type["crystalline_silicon"]
    assert groups_by_type["thin_film"]
    assert groups_by_type["crystalline_silicon"].isdisjoint(groups_by_type["thin_film"])
    assert all(
        Path(source["dataset"]).parent.name in {"poly", "thin_film"}
        for source in manifest["source_folders"]
    )



def test_virtual_merge_accepts_grayscale_and_paletted_png_sources(tmp_path: Path) -> None:
    from PIL import Image

    taxonomy = load_annotation_classes()
    names = [item["name"] for item in sorted(taxonomy["classes"], key=lambda item: item["model_index"])]
    parent = tmp_path / "datasets"
    gray_folder = parent / "gray_site"
    palette_folder = parent / "palette_site"
    for folder in (gray_folder, palette_folder):
        (folder / "images").mkdir(parents=True)
        (folder / "labels").mkdir()
        for index in range(2):
            stem = f"sample_{index}"
            if folder == gray_folder:
                Image.new("L", (32, 24), 80 + index).save(folder / "images" / f"{stem}.png")
            else:
                palette = Image.new("P", (32, 24))
                colors = [value for i in range(256) for value in (i, 0, 255 - i)]
                palette.putpalette(colors)
                palette.putdata([32 + index] * (32 * 24))
                palette.save(folder / "images" / f"{stem}.png")
            (folder / "labels" / f"{stem}.txt").write_text(
                "0 0.10 0.10 0.20 0.10 0.20 0.20 0.10 0.20\n", encoding="utf-8"
            )
        yaml_names = "\n".join(f"  {idx}: {name}" for idx, name in enumerate(names))
        (folder / "data.yaml").write_text(
            f"path: {folder.as_posix()}\ntrain: images\nval: images\nnc: {len(names)}\nnames:\n{yaml_names}\n",
            encoding="utf-8",
        )

    result = prepare_virtual_dataset(parent, tmp_path / "cache", validation_fraction=0.25, seed=23)
    by_dataset = {Path(item["dataset"]).name: item["image_modes"] for item in result["sources"]}
    assert by_dataset["gray_site"]["grayscale"] == 2
    assert by_dataset["palette_site"]["paletted"] == 2
    manifest = json.loads((Path(result["dataset_dir"]) / "dataset_manifest.json").read_text(encoding="utf-8"))
    assert manifest["training_image_mode_counts"]["grayscale"] == 2
    assert manifest["training_image_mode_counts"]["paletted"] == 2
    assert "three-channel" in manifest["training_image_loader_note"]


def test_virtual_training_manifest_aggregates_verified_source_gsd(tmp_path: Path) -> None:
    taxonomy = load_annotation_classes()
    names = [item["name"] for item in sorted(taxonomy["classes"], key=lambda item: item["model_index"])]
    parent = tmp_path / "datasets"
    for folder, tag, gsd in (("site_a", "a", 0.04), ("site_b", "b", 0.08)):
        dataset = parent / folder
        _write_dataset(dataset, names, tag)
        data_yaml = dataset / "data.yaml"
        config = yaml.safe_load(data_yaml.read_text(encoding="utf-8"))
        config["solar_pv_gsd"] = {
            "x_m_per_px": gsd, "y_m_per_px": gsd,
            "mean_m_per_px": gsd, "method": "test_metadata",
        }
        data_yaml.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    result = prepare_virtual_dataset(parent, tmp_path / "cache", validation_fraction=0.25, seed=31)
    manifest = json.loads((Path(result["dataset_dir"]) / "dataset_manifest.json").read_text(encoding="utf-8"))

    assert result["training_gsd"]["source_count"] == 2
    assert result["training_gsd"]["median_m_per_px"] == pytest.approx(0.06)
    assert manifest["training_gsd"]["median_m_per_px"] == pytest.approx(0.06)


def test_virtual_merge_rejects_full_taxonomy_in_different_order(tmp_path: Path) -> None:
    taxonomy = load_annotation_classes()
    names = [item["name"] for item in sorted(taxonomy["classes"], key=lambda item: item["model_index"])]
    reordered = names.copy()
    reordered[1], reordered[2] = reordered[2], reordered[1]
    parent = tmp_path / "datasets"
    _write_dataset(parent / "site_a", names, "a")
    _write_dataset(parent / "site_b", reordered, "b")

    with pytest.raises(TrainingDataError, match="Class order differs"):
        prepare_virtual_dataset(parent, tmp_path / "cache")


def test_make_dataset_preserves_adjacent_classified_features_and_valid_obb_rows(tmp_path: Path) -> None:
    raster_path = tmp_path / "orthomosaic.tif"
    geojson_path = tmp_path / "issues.geojson"
    output_dir = tmp_path / "out"

    transform = Affine(1, 0, 500000, 0, -1, 1000)
    with rasterio.open(
        raster_path,
        "w",
        driver="GTiff",
        width=640,
        height=512,
        count=3,
        dtype="uint8",
        crs="EPSG:32632",
        transform=transform,
    ) as dataset:
        dataset.write(__import__("numpy").zeros((3, 512, 640), dtype="uint8"))

    to_wgs84 = Transformer.from_crs("EPSG:32632", "EPSG:4326", always_xy=True)
    # These two boxes are adjacent objects and have different defect labels.
    map_polygons = [
        ("issue-a", "hotspot", box(500050, 910, 500070, 930)),
        ("issue-b", "diode_failure", box(500071, 910, 500091, 930)),
    ]
    features = []
    for feature_id, class_name, polygon in map_polygons:
        rings = []
        for x, y in polygon.exterior.coords:
            lon, lat = to_wgs84.transform(x, y)
            rings.append([lon, lat])
        features.append({
            "type": "Feature",
            "id": feature_id,
            "properties": {"class_name": class_name},
            "geometry": {"type": "Polygon", "coordinates": [rings]},
        })
    geojson_path.write_text(json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8")

    result = build_dataset_from_geojson(raster_path, geojson_path, output_dir, tile_width=640, tile_height=512)
    data = yaml.safe_load(Path(result["data_yaml"]).read_text(encoding="utf-8"))
    label_file = next(Path(result["dataset_dir"]).glob("labels/*.txt"))
    rows = [line.split() for line in label_file.read_text(encoding="utf-8").splitlines() if line.strip()]

    assert data["nc"] == 41
    assert data["names"][1] == "hotspot"
    assert data["names"][2] == "diode_failure"
    assert result["classes_used"] == ["hotspot", "diode_failure"]
    assert len(rows) == 2, "Two adjacent source features must remain two independent object labels"
    assert {int(row[0]) for row in rows} == {1, 2}
    assert all(len(row) == 9 for row in rows), "YOLO-OBB labels must contain class + 4 XY pairs"
    assert len({row[0] for row in rows}) == 2
    image_path = next(Path(result["dataset_dir"]).glob("images/*.png"))
    assert image_path.with_suffix(".pgw").is_file()
    assert image_path.with_suffix(".prj").is_file()
    assert image_path.with_suffix(image_path.suffix + ".aux.xml").is_file()
    with rasterio.open(image_path) as tile_ds:
        assert tile_ds.crs.to_epsg() == 32632
        assert tile_ds.transform == transform


def test_training_and_make_dataset_features_are_visible_in_ui() -> None:
    from thermoai.ui import render_ui_html

    html = render_ui_html()
    assert "Make Dataset" in html
    assert "Metrics" in html
    assert "datasetParent" in html
    assert "full configured qc taxonomy" in html.lower() or "stable class-id order" in html.lower()


def test_cross_tile_dedup_removes_repeated_detection_but_keeps_neighbouring_defects() -> None:
    from thermoai.obb import OBBDetection, deduplicate_tile_detections

    duplicate_a = OBBDetection(((10, 10), (30, 10), (30, 30), (10, 30)), 0.91, 2, "tile-a")
    duplicate_b = OBBDetection(((10, 10), (30, 10), (30, 30), (10, 30)), 0.86, 2, "tile-b")
    adjacent = OBBDetection(((31, 10), (51, 10), (51, 30), (31, 30)), 0.88, 2, "tile-c")

    result = deduplicate_tile_detections([duplicate_a, duplicate_b, adjacent], iou_threshold=0.45)

    assert result == [duplicate_a, adjacent]


def test_make_dataset_accepts_issue_coordinates_in_orthomosaic_crs(tmp_path: Path) -> None:
    raster_path = tmp_path / "utm_ortho.tif"
    geojson_path = tmp_path / "utm_issues.geojson"
    transform = Affine(1, 0, 500000, 0, -1, 1000)
    with rasterio.open(raster_path, "w", driver="GTiff", width=640, height=512,
                       count=3, dtype="uint8", crs="EPSG:32632", transform=transform) as ds:
        ds.write(__import__("numpy").zeros((3, 512, 640), dtype="uint8"))
    polygon = box(500020, 920, 500040, 940)
    geojson_path.write_text(json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"class_name": "hotspot"},
        "geometry": mapping(polygon),
    }]}), encoding="utf-8")
    result = build_dataset_from_geojson(raster_path, geojson_path, tmp_path / "out",
                                        geojson_crs="EPSG:32632")
    manifest = json.loads((Path(result["dataset_dir"]) / "export_manifest.json").read_text())
    assert manifest["issue_geojson_crs"] == "EPSG:32632"
    assert manifest["geometry_processing_crs"] == "EPSG:32632"
    assert result["orthomosaic_crs"] == "EPSG:32632"


def test_default_tile_profile_matches_native_1024_model_canvas() -> None:
    from thermoai.inference import InferenceConfig
    from thermoai.settings import defaults
    from thermoai.yolo26_obb import YOLO26OBBConfig
    from thermoai.dataset_builder import build_dataset_from_geojson

    assert defaults()["GENERAL"]["TileProfile"] == "1024x1024"
    assert (InferenceConfig().tile_width, InferenceConfig().tile_height) == (1024, 1024)
    assert YOLO26OBBConfig().imgsz == (1024, 1024)
    import inspect
    params = inspect.signature(build_dataset_from_geojson).parameters
    assert params["tile_width"].default == 1024
    assert params["tile_height"].default == 1024


def test_virtual_dataset_disk_preflight_rejects_before_creating_cache(tmp_path: Path, monkeypatch) -> None:
    from thermoai.storage_guard import InsufficientDiskSpace

    taxonomy = load_annotation_classes()
    names = [item["name"] for item in sorted(taxonomy["classes"], key=lambda item: item["model_index"])]
    parent = tmp_path / "datasets"
    _write_dataset(parent / "site_a", names, "a", count=4)
    negative = tmp_path / "negative.png"
    negative.write_bytes(b"curated negative background image")
    output = tmp_path / "cache"

    def reject_low_space(*_args, **_kwargs):
        raise InsufficientDiskSpace("Insufficient disk space for training dataset preparation")

    monkeypatch.setattr("thermoai.storage_guard.require_disk_space", reject_low_space)
    with pytest.raises(TrainingDataError, match="Insufficient disk space"):
        prepare_virtual_dataset(
            parent, output, negative_samples=[{"path": str(negative), "category": "tracker_shadow"}],
        )
    assert not output.exists()


def test_testing_dataset_used_as_validation(tmp_path: Path) -> None:
    taxonomy = load_annotation_classes()
    names = [item["name"] for item in sorted(taxonomy["classes"], key=lambda item: item["model_index"])]
    train_parent = tmp_path / "train_datasets"
    test_parent = tmp_path / "test_datasets"
    _write_dataset(train_parent / "site_train", names, "tr")
    _write_dataset(test_parent / "site_test", names, "te")

    result = prepare_virtual_dataset(
        train_parent,
        tmp_path / "cache",
        split_strategy="testing_dataset",
        validation_dataset_dir=test_parent,
    )

    assert result["split_strategy"] == "testing_dataset"
    assert result["split_strategy_label"] == "Testing dataset as validation"
    assert result["train_images"] == 4
    assert result["val_images"] == 4
    train_lines = Path(result["train_list"]).read_text(encoding="utf-8").splitlines()
    val_lines = Path(result["val_list"]).read_text(encoding="utf-8").splitlines()
    assert len(train_lines) == 4 and all("site_train" in line for line in train_lines)
    assert len(val_lines) == 4 and all("site_test" in line for line in val_lines)
