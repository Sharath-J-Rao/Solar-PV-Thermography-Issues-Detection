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


def _write_dataset(folder: Path, names: list[str], source_tag: str, count: int = 4) -> None:
    (folder / "images").mkdir(parents=True)
    (folder / "labels").mkdir()
    for index in range(count):
        stem = f"{source_tag}_{index:03d}"
        # Discovery validates paths and labels, not image decoding, so a tiny placeholder is enough.
        (folder / "images" / f"{stem}.png").write_bytes(b"test image placeholder")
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
    names = [item["name"] for item in sorted(taxonomy["classes"], key=lambda item: item["class_id"])]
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
    names = [item["name"] for item in sorted(taxonomy["classes"], key=lambda item: item["class_id"])]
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


def test_virtual_merge_rejects_full_taxonomy_in_different_order(tmp_path: Path) -> None:
    taxonomy = load_annotation_classes()
    names = [item["name"] for item in sorted(taxonomy["classes"], key=lambda item: item["class_id"])]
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


def test_default_tile_profile_is_640x512_and_yolo_canvas_is_1024() -> None:
    from thermoai.inference import InferenceConfig
    from thermoai.settings import defaults
    from thermoai.yolo26_obb import YOLO26OBBConfig
    from thermoai.dataset_builder import build_dataset_from_geojson

    assert defaults()["GENERAL"]["TileProfile"] == "640x512"
    assert (InferenceConfig().tile_width, InferenceConfig().tile_height) == (640, 512)
    # 640x512 is the tile shape; YOLO letterboxes/resizes each tile to its 1024x1024 model canvas.
    assert YOLO26OBBConfig().imgsz == (1024, 1024)
    import inspect
    params = inspect.signature(build_dataset_from_geojson).parameters
    assert params["tile_width"].default == 640
    assert params["tile_height"].default == 512
