from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from thermoai.config import canonical_class_entries
from thermoai.supervision import (
    SupervisionManifestError,
    load_manifest_file,
    validate_manifest_payload,
    validate_training_artifacts,
)
from thermoai.training import folder_supervision_group_id


@pytest.fixture()
def canonical_names() -> list[str]:
    return [item["name"] for item in canonical_class_entries()]


def _payload(names: list[str]) -> dict:
    mask = [0, 3, 7]
    return {
        "schema_version": "1.0.0",
        "class_count": 41,
        "classes": names,
        "group_masks": {"mask_a": mask},
        "group_class_names": {"mask_a": [names[index] for index in mask]},
        "image_groups": {"/datasets/site_a/images/one.png": "mask_a"},
        "source_folders": [],
        "negative_group": None,
        "split_strategy": "image",
    }


def test_valid_manifest_has_consistent_class_masks(canonical_names: list[str]) -> None:
    result = validate_manifest_payload(_payload(canonical_names), expected_names=canonical_names)
    assert result["class_count"] == 41
    assert result["group_masks"]["mask_a"] == [0, 3, 7]


def test_same_mask_has_distinct_augmentation_groups_for_poly_and_thin_film() -> None:
    mask = [0, 3, 7]
    poly_group = folder_supervision_group_id("crystalline_silicon", mask)
    thin_film_group = folder_supervision_group_id("thin_film", mask)
    assert poly_group != thin_film_group
    assert poly_group.startswith("crystalline_silicon_mask_")
    assert thin_film_group.startswith("thin_film_mask_")


@pytest.mark.parametrize("mutate, message", [
    (lambda p: p.update(schema_version="9.0.0"), "schema"),
    (lambda p: p.update(class_count=40), "41 classes"),
    (lambda p: p["image_groups"].update({"/x.png": "missing"}), "missing supervision group"),
    (lambda p: p["group_masks"].update({"mask_a": [0, 41]}), "invalid class index"),
    (lambda p: p["group_masks"].update({"mask_a": [0, 0]}), "duplicate class indices"),
    (lambda p: p["group_class_names"].update({"mask_a": ["wrong"]}), "do not match"),
])
def test_invalid_manifest_payload_is_rejected(canonical_names: list[str], mutate, message: str) -> None:
    payload = _payload(canonical_names)
    mutate(payload)
    with pytest.raises(SupervisionManifestError, match=message):
        validate_manifest_payload(payload, expected_names=canonical_names)


def test_manifest_file_rejects_non_object_json(tmp_path: Path) -> None:
    path = tmp_path / "manifest.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(SupervisionManifestError, match="root must be a JSON object"):
        load_manifest_file(path)


def test_training_yaml_rejects_noncanonical_class_order(tmp_path: Path, canonical_names: list[str]) -> None:
    names = canonical_names.copy()
    names[1], names[2] = names[2], names[1]
    manifest = tmp_path / "supervision_manifest.json"
    manifest.write_text(json.dumps(_payload(names)), encoding="utf-8")
    data_yaml = tmp_path / "data.yaml"
    data_yaml.write_text(yaml.safe_dump({
        "nc": 41,
        "names": names,
        "supervision_manifest": str(manifest),
    }), encoding="utf-8")
    with pytest.raises(SupervisionManifestError, match="canonical 41-class taxonomy"):
        validate_training_artifacts(data_yaml)


def test_training_yaml_resolves_relative_manifest_paths(tmp_path: Path, canonical_names: list[str]) -> None:
    manifest = tmp_path / "supervision_manifest.json"
    manifest.write_text(json.dumps(_payload(canonical_names)), encoding="utf-8")
    data_yaml = tmp_path / "data.yaml"
    data_yaml.write_text(yaml.safe_dump({
        "nc": 41,
        "names": {index: name for index, name in enumerate(canonical_names)},
        "supervision_manifest": manifest.name,
    }), encoding="utf-8")
    _, payload, resolved = validate_training_artifacts(data_yaml)
    assert payload["class_count"] == 41
    assert resolved == manifest.resolve()
