"""Safe, compressed storage for source-image inference evidence kept outside SQLite job JSON."""
from __future__ import annotations
import logging

import copy
import gzip
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

_TOKEN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class InferenceEvidenceError(RuntimeError):
    """Raised when inference evidence cannot be safely persisted or retrieved."""


def _safe_token(value: str, label: str) -> str:
    token = str(value or "").strip()
    if not _TOKEN.fullmatch(token):
        raise InferenceEvidenceError(f"Invalid {label} for inference evidence storage.")
    return token


def _reject_linked_components(root: Path, target: Path) -> None:
    """Reject symlinked existing components below the application data root."""
    current = root
    if current.is_symlink():
        raise InferenceEvidenceError("Inference evidence root cannot be a symbolic link.")
    for part in target.relative_to(root).parts:
        current = current / part
        if current.is_symlink():
            raise InferenceEvidenceError("Inference evidence path cannot contain symbolic links.")


def evidence_relative_path(project_id: str, job_id: str) -> str:
    """Return durable project-scoped evidence storage, outside disposable cache roots."""
    project = _safe_token(project_id, "project ID")
    job = _safe_token(job_id, "job ID")
    return (Path("projects") / project / "evidence" / "inference" / f"{job}.json.gz").as_posix()


def legacy_evidence_relative_path(project_id: str, job_id: str) -> str:
    """Legacy cache location accepted for jobs created by earlier releases."""
    project = _safe_token(project_id, "project ID")
    job = _safe_token(job_id, "job ID")
    return (Path("cache") / "inference_evidence" / project / f"{job}.json.gz").as_posix()


def write_image_detection_evidence(
    app_home: str | Path, project_id: str, job_id: str, assets: list[dict[str, Any]]
) -> str:
    """Atomically store raw-frame pixel detections as a gzip JSON sidecar."""
    if not isinstance(assets, list):
        raise InferenceEvidenceError("Image detection evidence must be a list.")
    home = Path(app_home).expanduser().resolve()
    relative = evidence_relative_path(project_id, job_id)
    target = (home / relative).resolve(strict=False)
    if not target.is_relative_to(home):
        raise InferenceEvidenceError("Inference evidence path escaped the application directory.")
    _reject_linked_components(home, target)
    target.parent.mkdir(parents=True, exist_ok=True)
    _reject_linked_components(home, target)
    payload = json.dumps(assets, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{job_id}.", suffix=".tmp", dir=target.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as raw_stream:
            with gzip.GzipFile(fileobj=raw_stream, mode="wb", compresslevel=6, mtime=0) as stream:
                stream.write(payload)
            raw_stream.flush()
            os.fsync(raw_stream.fileno())
        _reject_linked_components(home, target)
        from .core.filesystem import atomic_replace_with_retry
        atomic_replace_with_retry(temporary, target)
        return relative
    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 82")
        raise


def read_image_detection_evidence(
    app_home: str | Path, project_id: str, job_id: str, relative_path: str
) -> list[dict[str, Any]]:
    """Read evidence only from the exact project/job sidecar expected by the caller."""
    expected_paths = {
        evidence_relative_path(project_id, job_id),
        legacy_evidence_relative_path(project_id, job_id),
    }
    normalized_reference = str(relative_path or "").replace("\\", "/")
    if normalized_reference not in expected_paths:
        raise InferenceEvidenceError("Inference evidence reference does not match the requested project and job.")
    home = Path(app_home).expanduser().resolve()
    target = home / normalized_reference
    _reject_linked_components(home, target)
    try:
        resolved = target.resolve(strict=True)
        if not resolved.is_relative_to(home) or not resolved.is_file():
            raise InferenceEvidenceError("Inference evidence file is unavailable.")
        with gzip.open(resolved, "rt", encoding="utf-8") as stream:
            payload = json.load(stream)
    except (OSError, EOFError, gzip.BadGzipFile, UnicodeError, json.JSONDecodeError) as exc:
        raise InferenceEvidenceError(f"Could not read inference evidence: {type(exc).__name__}: {exc}") from exc
    if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
        raise InferenceEvidenceError("Inference evidence payload has an invalid structure.")
    return payload


def compact_inference_result(
    result: dict[str, Any], app_home: str | Path, project_id: str, job_id: str
) -> dict[str, Any]:
    """Compact geometry payloads only after durable DB persistence has completed.

    Map detections are already authoritative in SQLite. Raw-frame pixel evidence is
    moved to a compressed, atomically written sidecar; if that write fails, the raw
    evidence remains inline so a later review ZIP rebuild cannot silently lose it.
    """
    if not isinstance(result, dict):
        raise InferenceEvidenceError("Inference result must be an object before compaction.")
    compacted = copy.deepcopy(result)
    source_evidence = compacted.get("image_detection_assets")
    evidence_compacted = False
    if isinstance(source_evidence, list) and source_evidence:
        try:
            relative_path = write_image_detection_evidence(
                app_home, project_id, job_id, source_evidence
            )
            compacted["image_detection_evidence_ref"] = relative_path
            compacted["image_detection_asset_count"] = len(source_evidence)
            compacted.pop("image_detection_assets", None)
            evidence_compacted = True
        except Exception as exc:
            # A sidecar failure must never discard source-frame pixel evidence.
            compacted["image_detection_evidence_error"] = f"{type(exc).__name__}: {exc}"

    for asset in compacted.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        detections = asset.pop("detections", None)
        if isinstance(detections, list):
            asset["detection_count"] = len(detections)

    compacted["detections_compacted"] = True
    compacted["result_storage_schema"] = 2
    compacted["source_image_evidence_compacted"] = evidence_compacted
    return compacted
