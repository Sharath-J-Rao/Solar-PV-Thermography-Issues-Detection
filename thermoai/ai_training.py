"""AI-assisted training recommendations with a strict, auditable boundary.

The provider sees aggregate dataset metadata only. It never reads imagery or
labels itself, and its output is constrained to a small training-parameter
allowlist before it can be persisted or used to start a human-approved run.
"""
from __future__ import annotations

import hashlib
import json
import os
import urllib.error
import urllib.request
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
    digest = hashlib.sha256()
    digest.update(source.read_bytes())
    digest.update(json.dumps({"classes": class_names, "counts": class_counts,
                              "train": train_count, "val": val_count,
                              "dataset_content": content_fingerprint},
                             sort_keys=True, separators=(",", ":")).encode("utf-8"))
    return digest.hexdigest()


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
    """Ask the configured OpenAI-compatible endpoint for bounded training guidance."""
    api_key = os.environ.get("SOLARPV_AI_API_KEY", "").strip()
    model = os.environ.get("SOLARPV_AI_MODEL", "").strip()
    endpoint = os.environ.get("SOLARPV_AI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    if not api_key or not model:
        raise AITrainingError("Configure SOLARPV_AI_API_KEY and SOLARPV_AI_MODEL to request AI guidance.")
    if not endpoint.startswith("https://") and not endpoint.startswith("http://127.0.0.1"):
        raise AITrainingError("AI provider URL must use HTTPS (or loopback for local providers).")

    payload = {
        "model": model,
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": (
                "You are a conservative YOLO oriented-box training advisor for solar PV thermography. "
                "Recommend only epochs, batch, imgsz_h, imgsz_w. Never recommend class remapping, data deletion, "
                "automatic model deployment, or training-label changes. Mention data-quality concerns. "
                "The caller will review and approve before any training starts."
            )},
            {"role": "user", "content": json.dumps({
                "dataset_summary": dataset_summary,
                "current_config": {key: value for key, value in current_config.items() if key in _PARAMETER_LIMITS},
            }, separators=(",", ":"))},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "solarpv_training_recommendation", "strict": True, "schema": _OUTPUT_SCHEMA},
        },
    }
    request = urllib.request.Request(
        f"{endpoint}/chat/completions", data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            response_value = json.loads(response.read(256 * 1024).decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AITrainingError(f"AI training recommendation provider failed: {type(exc).__name__}: {exc}") from exc
    try:
        raw = response_value["choices"][0]["message"]["content"]
        parsed = json.loads(raw)
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise AITrainingError("AI provider returned no valid structured recommendation.") from exc
    return validate_recommendation(parsed)


def request_training_chat(messages: list[dict[str, str]]) -> str:
    """Return text-only SolarPV guidance; this path has no tools or job controls."""
    api_key = os.environ.get("SOLARPV_AI_API_KEY", "").strip()
    model = os.environ.get("SOLARPV_AI_MODEL", "").strip()
    endpoint = os.environ.get("SOLARPV_AI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    if not api_key or not model:
        raise AITrainingError("Configure SOLARPV_AI_API_KEY and SOLARPV_AI_MODEL before using AI chat.")
    if not endpoint.startswith("https://") and not endpoint.startswith("http://127.0.0.1"):
        raise AITrainingError("AI provider URL must use HTTPS (or loopback for local providers).")
    if not messages or len(messages) > 12 or sum(len(item.get("content", "")) for item in messages) > 6000:
        raise AITrainingError("AI chat is limited to 12 short messages per request.")
    payload = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 900,
        "messages": [
            {"role": "system", "content": (
                "You are the SolarPV application's training and workflow help assistant. Give concise, practical "
                "guidance about solar PV thermography, YOLO oriented-box training, dataset preparation, review, "
                "and using this application. You are text-only and have no tools: never claim to inspect files, "
                "change settings, start/cancel jobs, or connect MCP clients. Never ask for API keys or secrets. "
                "If the user asks for an action, give the UI steps and explain that the user must perform it. "
                "Mention uncertainty and recommend checking real-site data before relying on accuracy claims."
            )},
            *messages,
        ],
    }
    request = urllib.request.Request(
        f"{endpoint}/chat/completions", data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            response_value = json.loads(response.read(128 * 1024).decode("utf-8"))
        content = response_value["choices"][0]["message"]["content"]
    except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError,
            KeyError, IndexError, TypeError) as exc:
        raise AITrainingError(f"AI chat provider failed: {type(exc).__name__}: {exc}") from exc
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
    summary = summarize_dataset(data_yaml, allowed_root=allowed_root)
    return summary, validate_recommendation(provider(summary, current_config))
