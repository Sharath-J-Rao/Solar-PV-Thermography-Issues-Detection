"""Validation for prepared YOLO datasets and automatic folder-level supervision.

This module deliberately has no Torch/Ultralytics imports so the API can reject
invalid training inputs before launching a heavyweight worker process.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any


class SupervisionManifestError(ValueError):
    """Raised when prepared dataset metadata is missing or internally inconsistent."""


def _class_names(value: Any) -> list[str]:
    """Normalize class names using the same rules as training preparation."""
    from .config import ConfigError, normalize_dataset_class_names

    try:
        return normalize_dataset_class_names(value, source="Supervision manifest dataset YAML")
    except ConfigError as exc:
        raise SupervisionManifestError(str(exc)) from exc


def validate_manifest_payload(
    manifest: Any,
    *,
    expected_names: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Validate all mask references and the canonical class-index contract."""
    if not isinstance(manifest, dict):
        raise SupervisionManifestError("Supervision manifest root must be a JSON object")
    if manifest.get("schema_version") != "1.0.0":
        raise SupervisionManifestError(
            f"Unsupported supervision manifest schema: {manifest.get('schema_version')!r}; expected '1.0.0'"
        )

    try:
        class_count = manifest["class_count"]
        classes = manifest["classes"]
        image_groups = manifest["image_groups"]
        group_masks = manifest["group_masks"]
    except KeyError as exc:
        raise SupervisionManifestError(f"Supervision manifest is missing required field {exc.args[0]!r}") from exc

    if isinstance(class_count, bool) or not isinstance(class_count, int) or class_count != 41:
        raise SupervisionManifestError(f"Supervision manifest must declare the canonical 41 classes; found {class_count!r}")
    if not isinstance(classes, list) or len(classes) != class_count or any(not isinstance(name, str) or not name.strip() for name in classes):
        raise SupervisionManifestError("Supervision manifest 'classes' must contain 41 non-empty class names")
    if expected_names is not None and classes != list(expected_names):
        raise SupervisionManifestError("Supervision manifest class names/order do not match the canonical 41-class taxonomy")
    if not isinstance(image_groups, dict) or not image_groups:
        raise SupervisionManifestError("Supervision manifest 'image_groups' must be a non-empty object")
    if not isinstance(group_masks, dict) or not group_masks:
        raise SupervisionManifestError("Supervision manifest 'group_masks' must be a non-empty object")

    for image_key, group_id in image_groups.items():
        if not isinstance(image_key, str) or not image_key.strip():
            raise SupervisionManifestError("Supervision manifest contains an empty or non-string image path key")
        if not isinstance(group_id, str) or not group_id.strip():
            raise SupervisionManifestError(f"Image {image_key!r} has an invalid supervision group identifier")
        if group_id not in group_masks:
            raise SupervisionManifestError(f"Image {image_key!r} refers to missing supervision group {group_id!r}")

    group_class_names = manifest.get("group_class_names")
    if group_class_names is not None and not isinstance(group_class_names, dict):
        raise SupervisionManifestError("Supervision manifest 'group_class_names' must be an object when present")
    group_absent_masks = manifest.get("group_absent_masks")
    if group_absent_masks is not None:
        if not isinstance(group_absent_masks, dict):
            raise SupervisionManifestError("Supervision manifest 'group_absent_masks' must be an object when present")
        for group_id, absent_list in group_absent_masks.items():
            if group_id not in group_masks or not isinstance(absent_list, list):
                raise SupervisionManifestError(f"Invalid group_absent_masks entry for {group_id!r}")
            if any(isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < class_count for i in absent_list):
                raise SupervisionManifestError(f"Supervision group {group_id!r} has an invalid absent class index")
    group_negative_weights = manifest.get("group_negative_weights")
    if group_negative_weights is not None:
        if not isinstance(group_negative_weights, dict):
            raise SupervisionManifestError("Supervision manifest 'group_negative_weights' must be an object when present")
        for group_id, weight_val in group_negative_weights.items():
            if group_id not in group_masks or isinstance(weight_val, bool) or not isinstance(weight_val, (int, float)):
                raise SupervisionManifestError(f"Invalid group_negative_weights entry for {group_id!r}")
            if not math.isfinite(float(weight_val)) or not 0.1 <= float(weight_val) <= 10.0:
                raise SupervisionManifestError(f"Supervision group {group_id!r} has out-of-range negative BCE weight {weight_val!r}")
    group_module_types = manifest.get("group_module_types")
    if group_module_types is not None:
        if not isinstance(group_module_types, dict):
            raise SupervisionManifestError("Supervision manifest 'group_module_types' must be an object when present")
        if set(group_module_types) != set(group_masks):
            raise SupervisionManifestError("Supervision manifest module-type groups must exactly match group_masks")
        for group_id, module_type in group_module_types.items():
            if module_type not in {"crystalline_silicon", "thin_film", "other", "all"}:
                raise SupervisionManifestError(
                    f"Supervision group {group_id!r} has unsupported module type {module_type!r}"
                )
    for group_id, raw_mask in group_masks.items():
        if not isinstance(group_id, str) or not group_id.strip():
            raise SupervisionManifestError("Supervision manifest contains an empty group identifier")
        if not isinstance(raw_mask, list) or not raw_mask:
            raise SupervisionManifestError(f"Supervision group {group_id!r} must contain at least one known class")
        if any(isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < class_count for index in raw_mask):
            raise SupervisionManifestError(f"Supervision group {group_id!r} contains an invalid class index")
        if len(set(raw_mask)) != len(raw_mask):
            raise SupervisionManifestError(f"Supervision group {group_id!r} contains duplicate class indices")
        absent = (group_absent_masks or {}).get(group_id, [])
        if any(isinstance(i, bool) or not isinstance(i, int) for i in absent) or len(set(absent)) != len(absent) or not set(absent).issubset(raw_mask):
            raise SupervisionManifestError(f"Absent classes must be a unique subset of known classes in {group_id!r}")
        if group_class_names is not None:
            names = group_class_names.get(group_id)
            expected = [classes[index] for index in raw_mask]
            if names != expected:
                raise SupervisionManifestError(
                    f"Supervision group {group_id!r} class names do not match its class-index mask"
                )

    # HR-87-STAGE-FOCUS-ISOLATION-AND-LOSS-MASK: Validate optional stage focus isolation contract.
    stage_focus_class = manifest.get("stage_focus_class")
    stage_focus_groups = manifest.get("stage_focus_groups")
    if stage_focus_class is not None:
        if isinstance(stage_focus_class, bool) or not isinstance(stage_focus_class, int) or not 0 <= stage_focus_class < class_count:
            raise SupervisionManifestError(f"Invalid stage_focus_class {stage_focus_class!r} in supervision manifest")
    if stage_focus_groups is not None:
        if stage_focus_class is None:
            raise SupervisionManifestError("Supervision manifest defines stage_focus_groups without stage_focus_class")
        if not isinstance(stage_focus_groups, list):
            raise SupervisionManifestError("Supervision manifest 'stage_focus_groups' must be a list when present")
        for fg_id in stage_focus_groups:
            if not isinstance(fg_id, str) or fg_id not in group_masks:
                raise SupervisionManifestError(f"stage_focus_groups references unknown supervision group {fg_id!r}")
            if group_masks[fg_id] != [stage_focus_class]:
                raise SupervisionManifestError(
                    f"Focus stage group {fg_id!r} must isolate mask strictly to [{stage_focus_class}], found {group_masks[fg_id]!r}"
                )

    referenced_groups = set(image_groups.values())
    if not referenced_groups:
        raise SupervisionManifestError("No training images are assigned to supervision groups")
    return manifest


def load_manifest_file(
    manifest_path: str | Path,
    *,
    expected_names: list[str] | tuple[str, ...] | None = None,
    max_bytes: int = 256 * 1024 * 1024,
) -> dict[str, Any]:
    """Read and validate a manifest with a size guard and contextual errors."""
    path = Path(manifest_path).expanduser().resolve()
    try:
        size = path.stat().st_size
        if size <= 0 or size > max_bytes:
            raise SupervisionManifestError(
                f"Supervision manifest size must be between 1 byte and {max_bytes:,} bytes; found {size:,}"
            )
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except SupervisionManifestError:
        raise
    except (OSError, json.JSONDecodeError) as exc:
        raise SupervisionManifestError(f"Cannot read supervision manifest {path}: {exc}") from exc
    return validate_manifest_payload(payload, expected_names=expected_names)


def validate_training_artifacts(data_yaml_path: str | Path) -> tuple[dict[str, Any], dict[str, Any], Path]:
    """Validate dataset YAML and referenced manifest before starting Ultralytics."""
    data_path = Path(data_yaml_path).expanduser().resolve()
    try:
        import yaml
        data_config = yaml.safe_load(data_path.read_text(encoding="utf-8-sig"))
    except ImportError:
        try:
            from .training import _safe_yaml_load
            data_config = _safe_yaml_load(data_path)
        except Exception as exc:
            raise SupervisionManifestError(f"Cannot read prepared training data.yaml {data_path}: {exc}") from exc
    except Exception as exc:
        raise SupervisionManifestError(f"Cannot read prepared training data.yaml {data_path}: {exc}") from exc
    if not isinstance(data_config, dict):
        raise SupervisionManifestError("Prepared training data.yaml must contain a YAML object")

    from .config import canonical_class_entries

    canonical_names = [str(item["name"]) for item in canonical_class_entries()]
    names = _class_names(data_config.get("names"))
    class_count = data_config.get("nc")
    if isinstance(class_count, bool) or not isinstance(class_count, int) or class_count != 41:
        raise SupervisionManifestError(f"Prepared training data.yaml must declare nc: 41; found {class_count!r}")
    if names != canonical_names:
        raise SupervisionManifestError("Prepared training data.yaml class names/order do not match the canonical 41-class taxonomy")

    manifest_value = data_config.get("supervision_manifest")
    if not isinstance(manifest_value, str) or not manifest_value.strip():
        raise SupervisionManifestError(
            "Folder-level supervision metadata is missing. Use Train → Scan & prepare to derive automatic source-folder masks."
        )
    manifest_path = Path(manifest_value).expanduser()
    if not manifest_path.is_absolute():
        manifest_path = data_path.parent / manifest_path
    manifest_path = manifest_path.resolve()
    manifest = load_manifest_file(manifest_path, expected_names=canonical_names)
    if manifest["class_count"] != class_count:
        raise SupervisionManifestError("Supervision manifest class count does not match the dataset YAML")
    return data_config, manifest, manifest_path
