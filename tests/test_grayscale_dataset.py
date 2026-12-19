from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import yaml
from PIL import Image

from thermoai.grayscale_dataset import create_grayscale_dataset_mirror
from thermoai.training import discover_dataset_yamls, _select_validation_source_folders


def _write_palette_image(path: Path, *, grayscale_palette: bool) -> None:
    image = Image.new("P", (12, 8))
    if grayscale_palette:
        palette = [component for value in range(256) for component in (value, value, value)]
        image.putdata([80] * (12 * 8))
    else:
        palette = [0, 0, 255] + [0, 0, 0] * 255
        image.putdata([0] * (12 * 8))
    image.putpalette(palette)
    image.save(path)


def test_grayscale_mirror_suffixes_images_labels_and_rewrites_dataset_references(tmp_path: Path) -> None:
    root = tmp_path / "Training Datasets"
    source = root / "poly" / "site_dataset"
    images = source / "images"
    labels = source / "labels"
    images.mkdir(parents=True)
    labels.mkdir()

    Image.new("RGB", (12, 8), (255, 0, 0)).save(images / "color.png")
    Image.new("L", (12, 8), 92).save(images / "already_gray.png")
    _write_palette_image(images / "palette_gray.png", grayscale_palette=True)
    _write_palette_image(images / "palette_color.png", grayscale_palette=False)
    for stem in ("color", "already_gray", "palette_gray", "palette_color"):
        (labels / f"{stem}.txt").write_text("0 0.1 0.1 0.4 0.1 0.4 0.4 0.1 0.4\n", encoding="utf-8")
    (images / "color.pgw").write_text("1\n0\n0\n-1\n0\n0\n", encoding="utf-8")
    (images / "color.prj").write_text("LOCAL_CS[\"test\"]", encoding="utf-8")
    (images / "color.png.aux.xml").write_text("<PAMDataset />", encoding="utf-8")
    (source / "data.yaml").write_text(
        f"path: {source.as_posix()}\ntrain: images\nval: images\nnc: 1\nnames: [hotspot]\n",
        encoding="utf-8",
    )
    (source / "train.txt").write_text("images/color.png\nimages/already_gray.png\n", encoding="utf-8")
    (source / "export_manifest.json").write_text(json.dumps({
        "tiles": [{"image": "images/color.png", "label": "labels/color.txt"}]
    }), encoding="utf-8")

    mirror_parent = root / "gray scale" / "poly"
    result = create_grayscale_dataset_mirror(source, mirror_parent)
    mirror = Path(result["dataset_dir"])

    assert mirror == mirror_parent / "site_dataset_gray"
    assert result["status"] == "created"
    assert result["images_total"] == 4
    assert result["images_converted"] == 2
    assert result["images_copied_already_grayscale"] == 2
    assert (mirror / "images" / "color_gray.png").is_file()
    assert (mirror / "images" / "already_gray_gray.png").read_bytes() == (images / "already_gray.png").read_bytes()
    assert (mirror / "images" / "palette_gray_gray.png").read_bytes() == (images / "palette_gray.png").read_bytes()
    assert (mirror / "images" / "color_gray.pgw").is_file()
    assert (mirror / "images" / "color_gray.prj").is_file()
    assert (mirror / "images" / "color_gray.png.aux.xml").is_file()
    assert (mirror / "labels" / "color_gray.txt").is_file()

    with Image.open(mirror / "images" / "color_gray.png") as gray_image:
        assert gray_image.mode == "L"
        assert gray_image.getpixel((0, 0)) in range(50, 100)
    with Image.open(mirror / "images" / "palette_color_gray.png") as gray_palette:
        assert gray_palette.mode == "L"

    mirror_yaml = yaml.safe_load((mirror / "data.yaml").read_text(encoding="utf-8"))
    assert Path(mirror_yaml["path"]).resolve() == mirror.resolve()
    assert (mirror / "train.txt").read_text(encoding="utf-8").splitlines() == [
        "images/color_gray.png", "images/already_gray_gray.png"
    ]
    manifest = json.loads((mirror / "export_manifest.json").read_text(encoding="utf-8"))
    assert manifest["tiles"][0]["image"] == "images/color_gray.png"
    assert manifest["tiles"][0]["label"] == "labels/color_gray.txt"


def test_grayscale_mirror_skips_complete_copy_and_repairs_incomplete_or_changed_source(tmp_path: Path) -> None:
    source = tmp_path / "Training Datasets" / "poly" / "site"
    (source / "images").mkdir(parents=True)
    (source / "labels").mkdir()
    Image.new("L", (8, 8), 44).save(source / "images" / "tile.png")
    (source / "labels" / "tile.txt").write_text("0 0.1 0.1 0.5 0.1 0.5 0.5 0.1 0.5\n")
    (source / "data.yaml").write_text(f"path: {source.as_posix()}\ntrain: images\nval: images\n")
    mirror_parent = tmp_path / "Training Datasets" / "gray scale" / "poly"

    first = create_grayscale_dataset_mirror(source, mirror_parent)
    second = create_grayscale_dataset_mirror(source, mirror_parent)
    assert first["status"] == "created"
    assert second["status"] == "skipped"

    (source / "images" / "tile_2.png").write_bytes((source / "images" / "tile.png").read_bytes())
    (source / "labels" / "tile_2.txt").write_text("0 0.2 0.2 0.6 0.2 0.6 0.6 0.2 0.6\n")
    repaired = create_grayscale_dataset_mirror(source, mirror_parent)
    assert repaired["status"] == "repaired"
    assert (Path(repaired["dataset_dir"]) / "images" / "tile_2_gray.png").is_file()
    assert (Path(repaired["dataset_dir"]) / "labels" / "tile_2_gray.txt").is_file()


def test_training_dataset_discovery_excludes_mirror_from_normal_root_but_can_select_it(tmp_path: Path) -> None:
    root = tmp_path / "Training Datasets"
    normal = root / "poly" / "site"
    gray = root / "gray scale" / "poly" / "site_gray"
    normal.mkdir(parents=True)
    gray.mkdir(parents=True)
    (normal / "data.yaml").write_text("path: .\ntrain: images\nval: images\n")
    (gray / "data.yaml").write_text("path: .\ntrain: images\nval: images\n")

    assert discover_dataset_yamls(root) == [(normal / "data.yaml").resolve()]
    assert discover_dataset_yamls(root / "gray scale") == [(gray / "data.yaml").resolve()]


def test_source_folder_holdout_applies_same_fraction_per_technology_and_preserves_technology_class_coverage(tmp_path: Path) -> None:
    sources = []
    images = []
    # Unequal source counts should receive the same requested proportion independently.
    for technology, count in (("crystalline_silicon", 5), ("thin_film", 3)):
        for index in range(count):
            folder = tmp_path / technology / f"site_{index}"
            sources.append({
                "dataset_dir": folder,
                "module_type": technology,
                "training_only": False,
                "folder_known_classes": [0],
            })
            images.append([folder / "images" / "tile.png"])

    selected, summary = _select_validation_source_folders(sources, images, 0.34, 123)
    breakdown = summary["technology_breakdown"]
    assert breakdown["crystalline_silicon"]["requested_validation_folders"] == 2
    assert breakdown["crystalline_silicon"]["selected_validation_folders"] == 2
    assert breakdown["thin_film"]["requested_validation_folders"] == 1
    assert breakdown["thin_film"]["selected_validation_folders"] == 1
    assert len(selected) == 3
    assert summary["training_class_coverage_preserved"] is True

    # Thin-film class index 1 must not count as a Poly class source.
    mixed_sources = [
        {"dataset_dir": tmp_path / "poly_unique_0", "module_type": "crystalline_silicon", "training_only": False, "folder_known_classes": [4]},
        {"dataset_dir": tmp_path / "poly_unique_1", "module_type": "crystalline_silicon", "training_only": False, "folder_known_classes": [5]},
        {"dataset_dir": tmp_path / "thin_0", "module_type": "thin_film", "training_only": False, "folder_known_classes": [4]},
        {"dataset_dir": tmp_path / "thin_1", "module_type": "thin_film", "training_only": False, "folder_known_classes": [4]},
    ]
    mixed_images = [[item["dataset_dir"] / "tile.png"] for item in mixed_sources]
    selected, summary = _select_validation_source_folders(mixed_sources, mixed_images, 0.5, 5)
    assert selected
    assert all(mixed_sources[index]["module_type"] == "thin_film" for index in selected)
    assert summary["technology_breakdown"]["crystalline_silicon"]["selected_validation_folders"] == 0
    assert summary["technology_breakdown"]["thin_film"]["selected_validation_folders"] == 1


def test_opencv_training_decode_expands_grayscale_and_palette_images_to_three_channels(tmp_path: Path) -> None:
    cv2 = pytest.importorskip("cv2")
    gray_path = tmp_path / "gray.png"
    palette_path = tmp_path / "palette.png"
    Image.new("L", (16, 10), 90).save(gray_path)
    _write_palette_image(palette_path, grayscale_palette=False)

    gray = cv2.imread(str(gray_path), cv2.IMREAD_COLOR)
    palette = cv2.imread(str(palette_path), cv2.IMREAD_COLOR)
    assert gray is not None and gray.shape == (10, 16, 3)
    assert palette is not None and palette.shape == (8, 12, 3)


def test_default_training_batch_and_presets_are_eight() -> None:
    from thermoai.settings import PRESETS, SCHEMA

    batch_fields = [
        field for section in SCHEMA if section["id"] == "TRAINING"
        for group in section["groups"] for field in group["fields"]
        if field["key"] == "Batch"
    ]
    assert len(batch_fields) == 1
    assert batch_fields[0]["default"] == 8
    assert all(int(preset["Batch"]) == 8 for preset in PRESETS.values())

    training_fields = {
        field["key"]: field
        for section in SCHEMA if section["id"] == "TRAINING"
        for group in section["groups"] for field in group["fields"]
    }
    assert training_fields["HSV_H"]["default"] == 0.0
    assert training_fields["HSV_S"]["default"] == 0.0
    assert training_fields["HSV_V"]["default"] == 0.2
    for preset in PRESETS.values():
        assert float(preset["HSV_H"]) == 0.0
        assert float(preset["HSV_S"]) == 0.0
        assert float(preset["HSV_V"]) == 0.2
