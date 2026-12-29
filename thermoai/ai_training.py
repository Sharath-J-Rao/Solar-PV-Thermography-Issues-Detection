"""AI-assisted training recommendations with a strict, auditable boundary.

The provider sees aggregate dataset metadata only. It never reads imagery or
labels itself, and its output is constrained to a small training-parameter
allowlist before it can be persisted or used to start a human-approved run.
"""
from __future__ import annotations
import logging

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any


class AITrainingError(RuntimeError):
    """AI training guidance could not be created or validated."""


_PARAMETER_LIMITS = {
    "epochs": (1, 2000),
    # Hardware is not sent to the provider; keep generated values conservative.
    "batch": (1, 64),
    "imgsz_h": (64, 2048),
    "imgsz_w": (64, 2048),
}
_OUTPUT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["epochs", "batch", "imgsz_h", "imgsz_w", "rationale", "quality_warnings"],
    "properties": {
        "epochs": {"type": "integer", "minimum": 1, "maximum": 2000},
        "batch": {"type": "integer", "minimum": 1, "maximum": 64},
        "imgsz_h": {"type": "integer", "minimum": 64, "maximum": 2048},
        "imgsz_w": {"type": "integer", "minimum": 64, "maximum": 2048},
        "rationale": {"type": "string", "maxLength": 1200},
        "quality_warnings": {"type": "array", "items": {"type": "string", "maxLength": 300}, "maxItems": 12},
    },
}


def summarize_dataset(
    data_yaml: str | Path, *, allowed_root: str | Path | None = None, max_images: int = 100_000,
) -> dict[str, Any]:
    """Return aggregate class/label quality metrics without exposing file names."""
    from .filesystem import is_link_or_reparse_point, is_regular_nonsymlink_file
    from .training import _class_names, _dataset_root, _expand_image_entry, _safe_yaml_load, _image_label_path

    source_input = Path(data_yaml).expanduser()
    if is_link_or_reparse_point(source_input):
        raise AITrainingError("Dataset YAML must not be a symbolic link or Windows reparse point.")
    source = source_input.resolve(strict=True)
    if not is_regular_nonsymlink_file(source):
        raise AITrainingError("Dataset YAML must be a regular, non-linked file.")
    root_guard = Path(allowed_root).expanduser().resolve(strict=True) if allowed_root else None
    if root_guard is not None and not source.is_relative_to(root_guard):
        raise AITrainingError("Dataset YAML is outside the authorized data root.")
    config = _safe_yaml_load(source)
    class_names = _class_names(config, source)
    root = _dataset_root(config, source)
    train_entries = config.get("train")
    val_entries = config.get("val")
    if not train_entries or not val_entries:
        raise AITrainingError("Dataset YAML must define both train and val image sources.")
    try:
        train_images = _expand_image_entry(train_entries, root)
        val_images = _expand_image_entry(val_entries, root)
    except Exception as exc:
        raise AITrainingError(f"Could not inspect training dataset paths: {exc}") from exc
    total = len(train_images) + len(val_images)
    if total == 0:
        raise AITrainingError("The dataset has no training or validation images.")
    if total > max_images:
        raise AITrainingError(f"Dataset has {total} images; AI review is limited to {max_images} images per request.")

    class_counts = [0] * len(class_names)
    empty_label_files = 0
    missing_label_files = 0
    malformed_label_rows = 0
    content_digest = hashlib.sha256()
    for image_path in sorted(train_images, key=lambda path: str(path).casefold()):
        content_digest.update(b"train\0")
        _add_file_identity(content_digest, image_path)
    for image_path in sorted(val_images, key=lambda path: str(path).casefold()):
        content_digest.update(b"val\0")
        _add_file_identity(content_digest, image_path)
    for image_path in sorted([*train_images, *val_images], key=lambda path: str(path).casefold()):
        image_path = image_path.resolve(strict=True)
        if root_guard is not None and not image_path.is_relative_to(root_guard):
            raise AITrainingError("A dataset image path is outside the authorized data root.")
        label_path = _image_label_path(image_path)
        if not label_path.is_file():
            missing_label_files += 1
            content_digest.update(b"missing-label\0")
            continue
        if is_link_or_reparse_point(label_path):
            raise AITrainingError("Dataset label files must not be symbolic links or Windows reparse points.")
        label_path = label_path.resolve(strict=True)
        if root_guard is not None and not label_path.is_relative_to(root_guard):
            raise AITrainingError("A dataset label path is outside the authorized data root.")
        try:
            label_bytes = label_path.read_bytes()
            content_digest.update(label_bytes)
            lines = label_bytes.decode("utf-8-sig").splitlines()
        except OSError as exc:
            raise AITrainingError(f"Could not read a dataset label file: {exc}") from exc
        rows = [line.split() for line in lines if line.strip()]
        if not rows:
            empty_label_files += 1
        for row in rows:
            if len(row) != 9:
                malformed_label_rows += 1
                continue
            try:
                class_index = int(row[0])
            except ValueError:
                malformed_label_rows += 1
                continue
            if 0 <= class_index < len(class_counts):
                class_counts[class_index] += 1
            else:
                malformed_label_rows += 1

    # No raw paths, label contents, or images are sent to the AI provider.
    return {
        "class_count": len(class_names),
        "class_names": class_names,
        "train_image_count": len(train_images),
        "validation_image_count": len(val_images),
        "class_instance_counts": class_counts,
        "missing_label_file_count": missing_label_files,
        "empty_label_file_count": empty_label_files,
        "malformed_label_row_count": malformed_label_rows,
        "dataset_fingerprint": dataset_fingerprint(
            source, class_names, class_counts, len(train_images), len(val_images), content_digest.hexdigest(),
        ),
    }


def _add_file_identity(digest, path: Path) -> None:
    stat = path.stat()
    digest.update(str(path).encode("utf-8", errors="surrogatepass"))
    digest.update(f"\0{stat.st_size}\0{stat.st_mtime_ns}\0".encode("ascii"))


def dataset_fingerprint(
    source: Path, class_names: list[str], class_counts: list[int], train_count: int, val_count: int,
    content_fingerprint: str,
) -> str:
    """Execute dataset fingerprint."""
    digest = hashlib.sha256()
    digest.update(source.read_bytes())
    digest.update(json.dumps({"classes": class_names, "counts": class_counts,
                              "train": train_count, "val": val_count,
                              "dataset_content": content_fingerprint},
                             sort_keys=True, separators=(",", ":")).encode("utf-8"))
    return digest.hexdigest()


def _extract_ai_json_object(raw_text: str) -> Any:
    value = str(raw_text or "").strip()
    if value.startswith("```"):
        value = value.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", value, flags=re.DOTALL | re.IGNORECASE)
        if fenced:
            try:
                return json.loads(fenced.group(1).strip())
            except json.JSONDecodeError:
                logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 172")
        brace_pos = value.find("{")
        if brace_pos >= 0:
            parsed, _ = json.JSONDecoder().raw_decode(value[brace_pos:])
            return parsed
        raise


def validate_recommendation(value: Any) -> dict[str, Any]:
    """Reject extra fields, booleans, non-integers, and values outside YOLO bounds."""
    if not isinstance(value, dict):
        raise AITrainingError("AI response must be a JSON object.")
    expected = set(_OUTPUT_SCHEMA["required"])
    if set(value) != expected:
        raise AITrainingError("AI response fields do not match the supported recommendation schema.")
    result: dict[str, Any] = {}
    for name, (minimum, maximum) in _PARAMETER_LIMITS.items():
        item = value[name]
        if isinstance(item, bool) or not isinstance(item, int) or not minimum <= item <= maximum:
            raise AITrainingError(f"AI response contains an invalid {name} value.")
        result[name] = item
    rationale = value["rationale"]
    warnings = value["quality_warnings"]
    if not isinstance(rationale, str) or not rationale.strip() or len(rationale) > 1200:
        raise AITrainingError("AI response contains an invalid rationale.")
    if (not isinstance(warnings, list) or len(warnings) > 12
            or any(not isinstance(item, str) or len(item) > 300 for item in warnings)):
        raise AITrainingError("AI response contains invalid quality warnings.")
    result["rationale"] = rationale.strip()
    result["quality_warnings"] = [item.strip() for item in warnings]
    return result


def request_recommendation(dataset_summary: dict[str, Any], current_config: dict[str, Any]) -> dict[str, Any]:
    """Ask the configured provider chain for bounded training guidance."""
    from .ai_provider import AIProviderError, chat
    messages = [
        {"role": "system", "content": (
            "You are a conservative YOLO oriented-box training advisor for solar PV thermography. "
            "Recommend only epochs, batch, imgsz_h and imgsz_w. Never recommend class remapping, data deletion, "
            "automatic model deployment, or training-label changes. Mention data-quality concerns. "
            "Return only one JSON object with exactly these keys: epochs, batch, imgsz_h, imgsz_w, rationale, quality_warnings."
        )},
        {"role": "user", "content": json.dumps({
            "dataset_summary": dataset_summary,
            "current_config": {key: value for key, value in current_config.items() if key in _PARAMETER_LIMITS},
        }, separators=(",", ":"))},
    ]
    try:
        response = chat(messages, max_tokens=1200, temperature=0.1)
    except AIProviderError as exc:
        raise AITrainingError(f"AI training recommendation provider failed: {exc}") from exc
    try:
        return validate_recommendation(_extract_ai_json_object(str(response.get("content") or "")))
    except (KeyError, TypeError, json.JSONDecodeError, AITrainingError) as exc:
        raise AITrainingError("AI provider returned no valid structured recommendation.") from exc

def request_training_chat(messages: list[dict[str, str]]) -> str:
    """Return SolarPV guidance through the configured provider chain."""
    from .ai_provider import AIProviderError, chat
    if not messages:
        raise AITrainingError("AI chat needs at least one user message.")
    try:
        response = chat([
            {"role": "system", "content": (
                "You are the SolarPV application's training and workflow help assistant. Give concise, practical "
                "guidance about solar PV thermography, YOLO oriented-box training, dataset preparation, review, "
                "and using this application. This chat is text-only and has no tools. Never claim to change "
                "settings or start/cancel jobs. Never ask for API keys or secrets. Mention uncertainty and "
                "recommend checking real-site data before relying on accuracy claims."
            )}, *messages,
        ], max_tokens=1200, temperature=0.2)
        content = response["content"]
    except AIProviderError as exc:
        raise AITrainingError(f"AI chat provider failed: {exc}") from exc
    if not isinstance(content, str) or not content.strip() or len(content) > 8000:
        raise AITrainingError("AI provider returned an empty or oversized chat response.")
    return content.strip()

def create_training_recommendation(
    data_yaml: str | Path,
    current_config: dict[str, Any],
    *,
    provider=request_recommendation,
    allowed_root: str | Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Execute create training recommendation."""
    summary = summarize_dataset(data_yaml, allowed_root=allowed_root)
    return summary, validate_recommendation(provider(summary, current_config))


_EXPERIMENT_PLAN_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["experiments", "rationale"],
    "properties": {
        "experiments": {
            "type": "array", "minItems": 2, "maxItems": 4,
            "items": {
                "type": "object", "additionalProperties": False,
                "required": ["name", "epochs", "batch", "imgsz_h", "imgsz_w", "rationale"],
                "properties": {
                    "name": {"type": "string", "minLength": 3, "maxLength": 80},
                    "epochs": {"type": "integer", "minimum": 1, "maximum": 2000},
                    "batch": {"type": "integer", "minimum": 1, "maximum": 64},
                    "imgsz_h": {"type": "integer", "minimum": 64, "maximum": 2048},
                    "imgsz_w": {"type": "integer", "minimum": 64, "maximum": 2048},
                    "rationale": {"type": "string", "minLength": 1, "maxLength": 800},
                },
            },
        },
        "rationale": {"type": "string", "minLength": 1, "maxLength": 1200},
    },
}


def validate_experiment_plan(value: Any, current_config: dict[str, Any]) -> dict[str, Any]:
    """Validate a small, bounded set of parameter-only training experiments."""
    if not isinstance(value, dict) or set(value) != {"experiments", "rationale"}:
        raise AITrainingError("AI experiment plan must contain exactly experiments and rationale.")
    raw = value.get("experiments")
    if not isinstance(raw, list) or not 2 <= len(raw) <= 4:
        raise AITrainingError("An AI experiment plan must contain 2–4 candidates.")
    rationale = value.get("rationale")
    if not isinstance(rationale, str) or not rationale.strip() or len(rationale) > 1200:
        raise AITrainingError("AI experiment plan rationale is invalid.")
    candidates = []
    fingerprints: set[tuple[int, int, int, int]] = set()
    names: set[str] = set()
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict) or set(item) != {"name", "epochs", "batch", "imgsz_h", "imgsz_w", "rationale"}:
            raise AITrainingError(f"Experiment candidate {index} has unsupported fields.")
        name = item["name"]
        reason = item["rationale"]
        if not isinstance(name, str) or not 3 <= len(name.strip()) <= 80:
            raise AITrainingError(f"Experiment candidate {index} has an invalid name.")
        if name.casefold() in names:
            raise AITrainingError("Experiment candidate names must be unique.")
        names.add(name.casefold())
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 800:
            raise AITrainingError(f"Experiment candidate {index} has an invalid rationale.")
        config = validate_recommendation({
            "epochs": item["epochs"], "batch": item["batch"],
            "imgsz_h": item["imgsz_h"], "imgsz_w": item["imgsz_w"],
            "rationale": reason, "quality_warnings": [],
        })
        key = tuple(config[name] for name in ("epochs", "batch", "imgsz_h", "imgsz_w"))
        if key in fingerprints:
            raise AITrainingError("Experiment candidates must use distinct parameter combinations.")
        fingerprints.add(key)
        candidates.append({
            "name": name.strip(), "configuration": config,
            "rationale": reason.strip(), "index": index,
        })
    baseline = tuple(
        int(current_config.get(name, -1))
        if isinstance(current_config.get(name, -1), int) and not isinstance(current_config.get(name, -1), bool)
        else -1
        for name in ("epochs", "batch", "imgsz_h", "imgsz_w")
    )
    if all(tuple(item["configuration"][name] for name in ("epochs", "batch", "imgsz_h", "imgsz_w")) == baseline
           for item in candidates):
        raise AITrainingError("Experiment plan must explore at least one configuration beyond the current baseline.")
    return {"experiments": candidates, "rationale": rationale.strip()}


def request_experiment_plan(
    dataset_summary: dict[str, Any], current_config: dict[str, Any],
    *, provider=None, previous_comparison: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Ask the configured provider for 2–4 conservative parameter-only experiments."""
    from .ai_provider import AIProviderError, chat

    caller = provider or chat
    messages = [
        {"role": "system", "content": (
            "You are a conservative YOLO oriented-box training experiment planner for solar-PV thermography. "
            "The only controllable fields are epochs, batch, imgsz_h and imgsz_w. Do not change taxonomy, data, "
            "labels, optimizer, loss weights, augmentation, directories, or deployment state. Propose 2–4 distinct "
            "experiments suited to the camera-native tile profile and available dataset. Return JSON only with "
            "experiments:[{name,epochs,batch,imgsz_h,imgsz_w,rationale}] and rationale."
        )},
        {"role": "user", "content": json.dumps({
            "dataset_summary": dataset_summary,
            "current_config": {key: current_config.get(key) for key in _PARAMETER_LIMITS},
            "previous_comparison": previous_comparison if isinstance(previous_comparison, dict) else None,
        }, separators=(",", ":"))},
    ]
    try:
        response = caller(messages, max_tokens=2000, temperature=0.1)
        parsed = _extract_ai_json_object(str(response.get("content") or ""))
        return validate_experiment_plan(parsed, current_config)
    except AIProviderError as exc:
        raise AITrainingError(f"AI experiment planner provider failed: {exc}") from exc
    except (KeyError, TypeError, json.JSONDecodeError, AITrainingError) as exc:
        raise AITrainingError(f"AI provider returned an invalid experiment plan: {exc}") from exc


def _metric_value(final: dict[str, Any], candidates: tuple[str, ...]) -> float | None:
    lookup = {str(key).strip().casefold(): value for key, value in final.items()}
    for candidate in candidates:
        value = lookup.get(candidate.casefold())
        if isinstance(value, bool):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/ai_training.py:379", exc_info=True)
            continue
        if math.isfinite(number) and 0.0 <= number <= 1.0:
            return number
    return None


def compare_validation_runs(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Rank completed training results only when validation metrics and a model artifact exist."""
    if not isinstance(runs, list) or not 2 <= len(runs) <= 12:
        raise AITrainingError("Compare between 2 and 12 completed training runs.")
    candidates = []
    shared_dataset_fingerprint: str | None = None
    for item in runs:
        if not isinstance(item, dict) or item.get("status") != "completed":
            raise AITrainingError("Only completed training jobs can be compared.")
        metrics = item.get("metrics")
        if not isinstance(metrics, dict) or not metrics.get("metrics_available"):
            raise AITrainingError(f"Training job {item.get('job_id')} has no recorded validation metrics.")
        final = metrics.get("final") if isinstance(metrics.get("final"), dict) else {}
        map_score = _metric_value(final, (
            "metrics/mAP50-95(B)", "metrics/mAP50-95", "mAP50-95(B)", "mAP50-95",
        ))
        map50 = _metric_value(final, ("metrics/mAP50(B)", "metrics/mAP50", "mAP50(B)", "mAP50"))
        precision = _metric_value(final, ("metrics/precision(B)", "metrics/precision", "precision(B)", "precision"))
        recall = _metric_value(final, ("metrics/recall(B)", "metrics/recall", "recall(B)", "recall"))
        metadata = metrics.get("metadata") if isinstance(metrics.get("metadata"), dict) else {}
        dataset = metadata.get("dataset") if isinstance(metadata.get("dataset"), dict) else {}
        try:
            validation_count = int(dataset.get("validation_image_count", dataset.get("val_image_count", dataset.get("val_images", 0))) or 0)
        except (TypeError, ValueError):
            validation_count = 0
        dataset_fingerprint = str(item.get("dataset_fingerprint") or "")
        if not dataset_fingerprint:
            raise AITrainingError(
                f"Training job {item.get('job_id')} has no verifiable dataset fingerprint; it cannot be compared."
            )
        if shared_dataset_fingerprint is None:
            shared_dataset_fingerprint = dataset_fingerprint
        elif dataset_fingerprint != shared_dataset_fingerprint:
            raise AITrainingError(
                "Training jobs use different dataset fingerprints. Compare models only when the same dataset and labels were used."
            )
        if map_score is None or validation_count < 1:
            raise AITrainingError(
                f"Training job {item.get('job_id')} has no verifiable validation mAP50-95 or validation images; it cannot be selected."
            )
        if not item.get("model_id") or not item.get("model_path") or not item.get("model_sha256"):
            raise AITrainingError(
                f"Training job {item.get('job_id')} has no verified best-checkpoint artifact; it cannot be selected."
            )
        candidates.append({
            "job_id": str(item.get("job_id")), "run_id": item.get("run_id"),
            "model_id": str(item["model_id"]), "model_path": str(item["model_path"]),
            "model_sha256": str(item["model_sha256"]),
            "validation_image_count": validation_count,
            "dataset_fingerprint": dataset_fingerprint,
            "metrics": {"map50_95": map_score, "map50": map50, "precision": precision, "recall": recall},
        })
    candidates.sort(
        key=lambda item: (item["metrics"]["map50_95"],
                          item["metrics"]["map50"] if item["metrics"]["map50"] is not None else -1.0,
                          item["metrics"]["precision"] if item["metrics"]["precision"] is not None else -1.0,
                          item["metrics"]["recall"] if item["metrics"]["recall"] is not None else -1.0),
        reverse=True,
    )
    return {
        "status": "validation_compared",
        "dataset_fingerprint": shared_dataset_fingerprint,
        "ranking": candidates,
        "recommended_candidate": candidates[0],
        "deployment_allowed": False,
        "selection_policy": "Validation-metric recommendation only. Deployment/model promotion is a separate, explicit approval workflow.",
    }


def summarize_training_sources(
    dataset_parent: str | Path, *, allowed_root: str | Path | None = None,
    include_training_only: bool = False, validation_fraction: float = 0.2,
    split_strategy: str = "image", split_seed: int = 42,
    validation_dataset_dir: str | Path | None = None,
    negative_samples: list[dict[str, str]] | None = None,
    max_images: int = 100_000,
) -> dict[str, Any]:
    """Fingerprint every source data.yaml under a training parent without modifying files.

    Unlike a single-YAML advisor summary, this supports the multi-folder parent workflow.
    Only aggregate counts and a stable fingerprint are returned to the AI provider.
    """
    try:
        validation_fraction = float(validation_fraction)
    except (TypeError, ValueError, OverflowError) as exc:
        raise AITrainingError("Validation fraction must be between 5% and 50%.") from exc
    if not 0.05 <= validation_fraction <= 0.5:
        raise AITrainingError("Validation fraction must be between 5% and 50%.")
    from .filesystem import is_link_or_reparse_point
    from .training import _image_label_path, _load_source, discover_dataset_yamls
    from .config import canonical_class_entries

    parent_input = Path(dataset_parent).expanduser()
    if is_link_or_reparse_point(parent_input):
        raise AITrainingError("Dataset parent must not be a symbolic link or Windows reparse point.")
    try:
        parent = parent_input.resolve(strict=True)
    except OSError as exc:
        raise AITrainingError(f"Dataset parent folder is unavailable: {exc}") from exc
    if not parent.is_dir():
        raise AITrainingError("Dataset parent must be a directory.")
    root_guard = Path(allowed_root).expanduser().resolve(strict=True) if allowed_root else None
    if root_guard is not None and not parent.is_relative_to(root_guard):
        raise AITrainingError("Dataset parent is outside the authorized data root.")

    try:
        yaml_paths = discover_dataset_yamls(parent)
    except Exception as exc:
        raise AITrainingError(f"Could not discover source datasets: {exc}") from exc
    if not yaml_paths:
        raise AITrainingError("No source data.yaml files were found under the selected dataset parent.")
    if split_strategy not in {"image", "source_folder", "testing_dataset"}:
        raise AITrainingError("Split strategy must be image, source_folder, or testing_dataset.")
    if split_strategy == "testing_dataset":
        val_dir_text = str(validation_dataset_dir or "").strip()
        if not val_dir_text:
            raise AITrainingError("Select a testing dataset folder to use for validation.")
        val_input = Path(val_dir_text).expanduser()
        if is_link_or_reparse_point(val_input):
            raise AITrainingError("Testing dataset folder must not be a symbolic link or Windows reparse point.")
        try:
            val_parent = val_input.resolve(strict=True)
        except OSError as exc:
            raise AITrainingError(f"Testing dataset folder is unavailable: {exc}") from exc
        if root_guard is not None and not val_parent.is_relative_to(root_guard):
            raise AITrainingError("Testing dataset folder is outside the authorized data root.")
        val_yamls = discover_dataset_yamls(val_parent)
        if not val_yamls:
            raise AITrainingError("No data.yaml files were found inside the selected testing dataset folder.")
        val_set = set(val_yamls)
        yaml_paths = [p for p in yaml_paths if p not in val_set] + val_yamls
    if isinstance(split_seed, bool) or not isinstance(split_seed, int) or not 0 <= split_seed <= 2147483647:
        raise AITrainingError("Split seed is outside the supported range.")
    if negative_samples is not None and (
        not isinstance(negative_samples, list) or len(negative_samples) > max_images
    ):
        raise AITrainingError("Negative-sample list exceeds the AI planning limit.")

    expected_names = [str(item["name"]) for item in canonical_class_entries()]
    class_counts = [0] * len(expected_names)
    digest = hashlib.sha256()
    seen_images: set[Path] = set()
    total_images = 0
    missing_label_files = 0
    empty_label_files = 0
    included_sources = 0
    included_yaml_paths: list[Path] = []

    for yaml_path in yaml_paths:
        yaml_path = yaml_path.resolve(strict=True)
        if is_link_or_reparse_point(yaml_path) or (root_guard is not None and not yaml_path.is_relative_to(root_guard)):
            raise AITrainingError("A source dataset YAML is linked or outside the authorized data root.")
        try:
            source = _load_source(yaml_path)
        except Exception as exc:
            raise AITrainingError(f"Could not inspect source dataset '{yaml_path.name}': {exc}") from exc
        if source.get("training_only") and not include_training_only:
            continue
        names = [str(value) for value in source.get("names") or []]
        if names != expected_names:
            raise AITrainingError(
                f"Source dataset '{yaml_path.name}' does not use the complete canonical 41-class order."
            )
        included_sources += 1
        included_yaml_paths.append(yaml_path)
        yaml_bytes = yaml_path.read_bytes()
        digest.update(b"yaml\0")
        digest.update(len(yaml_bytes).to_bytes(8, "big"))
        digest.update(yaml_bytes)

        for image_path in source.get("images") or []:
            image_path = Path(image_path).resolve(strict=True)
            if image_path in seen_images:
                continue
            seen_images.add(image_path)
            if is_link_or_reparse_point(image_path) or (root_guard is not None and not image_path.is_relative_to(root_guard)):
                raise AITrainingError("A source image is linked or outside the authorized data root.")
            _add_file_identity(digest, image_path)
            label_path = _image_label_path(image_path)
            if not label_path.is_file():
                missing_label_files += 1
                digest.update(b"missing-label\0")
                continue
            if is_link_or_reparse_point(label_path):
                raise AITrainingError("Dataset label files must not be symbolic links or Windows reparse points.")
            label_path = label_path.resolve(strict=True)
            if root_guard is not None and not label_path.is_relative_to(root_guard):
                raise AITrainingError("A dataset label file is outside the authorized data root.")
            raw = label_path.read_bytes()
            digest.update(b"label\0")
            digest.update(len(raw).to_bytes(8, "big"))
            digest.update(raw)
            rows = [line.split() for line in raw.decode("utf-8-sig").splitlines() if line.strip() and not line.lstrip().startswith("#")]
            if not rows:
                empty_label_files += 1
            for row in rows:
                if len(row) != 9:
                    raise AITrainingError(f"Source label file '{label_path.name}' contains a malformed OBB row.")
                class_index = int(row[0])
                if not 0 <= class_index < len(class_counts):
                    raise AITrainingError("Source label file contains a class index outside the canonical taxonomy.")
                class_counts[class_index] += 1
            total_images += 1
            if total_images > max_images:
                raise AITrainingError(f"Dataset has more than {max_images} labeled images; AI planning is bounded.")

    if included_sources == 0 or total_images == 0:
        raise AITrainingError("No eligible labeled source images were found for AI training planning.")
    negative_category_counts: dict[str, int] = {}
    negative_count = 0
    negative_rows = []
    for entry in negative_samples or []:
        if not isinstance(entry, dict):
            raise AITrainingError("Negative-sample registration contains an invalid entry.")
        try:
            image_path = Path(str(entry.get("path") or "")).expanduser().resolve(strict=True)
            category = str(entry.get("category") or "other").strip().casefold()
            source_folder = str(entry.get("source") or "")
        except (OSError, RuntimeError, ValueError) as exc:
            raise AITrainingError("A registered negative-sample image is unavailable.") from exc
        if is_link_or_reparse_point(image_path) or not image_path.is_file():
            raise AITrainingError("Registered negative-sample images must be regular, non-linked files.")
        stat = image_path.stat()
        negative_rows.append((str(image_path).casefold(), category, source_folder, image_path, stat.st_size, stat.st_mtime_ns))
    negative_rows.sort(key=lambda item: item[0])
    for _key, category, source_folder, image_path, _size_bytes, _mtime_ns in negative_rows:
        digest.update(b"negative\0")
        digest.update(category.encode("utf-8", errors="replace"))
        digest.update(b"\0")
        digest.update(source_folder.casefold().encode("utf-8", errors="replace"))
        digest.update(b"\0")
        _add_file_identity(digest, image_path)
        negative_category_counts[category] = negative_category_counts.get(category, 0) + 1
        negative_count += 1
    identity = {
        "sources": [str(path.relative_to(parent)) for path in sorted(included_yaml_paths, key=lambda p: str(p).casefold())],
        "classes": expected_names, "counts": class_counts,
        "include_training_only": bool(include_training_only),
        "validation_fraction": validation_fraction,
        "split_strategy": split_strategy, "split_seed": split_seed,
        "negative_sample_count": negative_count,
        "negative_category_counts": negative_category_counts,
        "content_digest": digest.hexdigest(),
    }
    fingerprint = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    if total_images + negative_count > max_images:
        raise AITrainingError(f"Dataset plus registered negative samples exceeds the {max_images}-image AI planning limit.")
    estimated_validation = max(1, int(round(total_images * float(validation_fraction))))
    return {
        "class_count": len(expected_names),
        "class_names": expected_names,
        "source_dataset_count": included_sources,
        "train_image_count": total_images - estimated_validation,
        "validation_image_count": estimated_validation,
        "source_image_count": total_images,
        "class_instance_counts": class_counts,
        "missing_label_file_count": missing_label_files,
        "empty_label_file_count": empty_label_files,
        "dataset_fingerprint": fingerprint,
        "validation_fraction_requested": float(validation_fraction),
        "validation_count_is_estimate": True,
        "training_only_sources_included": bool(include_training_only),
        "negative_sample_count": negative_count,
        "negative_category_counts": negative_category_counts,
        "split_strategy": split_strategy,
        "split_seed": split_seed,
    }
