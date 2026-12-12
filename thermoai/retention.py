"""Safe retention for application-owned temporary datasets and reviewed ZIPs."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import logging
import os
import shutil
from typing import Any

from .filesystem import is_link_or_reparse_point, is_real_directory, is_regular_nonsymlink_file

_ACTIVE_STATUSES = {"queued", "running", "cancelling", "interrupted"}


def _all_project_records(store: Any, record_type: str) -> list[tuple[str, dict[str, Any]]]:
    """Read records for every project; exceptions deliberately propagate (fail closed)."""
    output: list[tuple[str, dict[str, Any]]] = []
    for project in store.list_projects():
        project_id = str(project["id"])
        output.extend((project_id, item) for item in store.list_project_records(project_id, record_type))
    return output


def _managed_direct_child(root: Path, candidate: str | Path, prefix: str) -> Path | None:
    """Return a direct managed child only when all existing path components are real."""
    if not is_real_directory(root) or is_link_or_reparse_point(root):
        return None
    try:
        resolved_root = root.resolve(strict=True)
        raw = Path(candidate).expanduser()
        target = (raw if raw.is_absolute() else resolved_root / raw).resolve(strict=False)
        if target.parent != resolved_root or not target.name.casefold().startswith(prefix.casefold()):
            return None
        if is_link_or_reparse_point(target):
            return None
        return target
    except (OSError, RuntimeError, ValueError):
        return None


def cleanup_managed_artifacts(
    app_home: str | Path,
    store: Any,
    *,
    now: datetime | None = None,
    virtual_merge_retention_days: int = 14,
    reviewed_zip_retention_days: int = 30,
    evidence_retention_days: int = 90,
) -> dict[str, Any]:
    """Delete only old, unreferenced generated artifacts under application-owned roots.

    If persisted references cannot be read, the sweep aborts without deleting anything.
    Original image-detection ZIPs, active/retryable job caches and current reviewed ZIPs
    are always retained.
    """
    if min(virtual_merge_retention_days, reviewed_zip_retention_days, evidence_retention_days) < 1:
        raise ValueError("Artifact retention periods must be at least one day.")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current_ts = current.timestamp()
    home = Path(app_home).expanduser().resolve(strict=True)

    # Read all required database references before touching the filesystem.
    jobs = _all_project_records(store, "jobs")
    exports = _all_project_records(store, "exports")

    active_dataset_refs: set[Path] = set()
    current_reviewed_names: set[tuple[str, str]] = set()
    active_review_projects: set[str] = set()
    referenced_evidence: set[str] = set()
    for project_id, job in jobs:
        status = str(job.get("status") or "").casefold()
        request = job.get("request") if isinstance(job.get("request"), dict) else {}
        progress = job.get("progress") if isinstance(job.get("progress"), dict) else {}
        result = job.get("result") if isinstance(job.get("result"), dict) else {}
        if status in _ACTIVE_STATUSES:
            for raw_ref in (
                request.get("prepared_dataset_dir"), request.get("data_yaml"),
                progress.get("virtual_dataset_dir"), progress.get("virtual_dataset_yaml"),
            ):
                if not raw_ref:
                    continue
                try:
                    reference = Path(str(raw_ref)).expanduser().resolve(strict=False)
                    reference_dir = reference.parent if reference.name.casefold() == "data.yaml" else reference
                    active_dataset_refs.add(reference_dir)
                except (OSError, RuntimeError, ValueError):
                    # A malformed reference should not broaden deletion; fail safe by
                    # preserving any candidate with the same lexical location later.
                    continue
        task = progress.get("review_image_zip") or result.get("review_image_zip_task") or {}
        if isinstance(task, dict) and str(task.get("status") or "").casefold() in {"queued", "running"}:
            active_review_projects.add(project_id)
        evidence_ref = str(result.get("image_detection_evidence_ref") or "").replace("\\", "/")
        if evidence_ref:
            referenced_evidence.add(evidence_ref)
        descriptor = result.get("image_detection_zip") or {}
        if isinstance(descriptor, dict):
            storage_name = str(descriptor.get("storage_name") or "")
            if storage_name and "_reviewed_" in storage_name.casefold():
                current_reviewed_names.add((project_id, storage_name.casefold()))

    result: dict[str, Any] = {
        "virtual_merge_removed": [], "virtual_merge_preserved": [], "reviewed_zip_removed": [],
        "reviewed_zip_preserved": [], "evidence_removed": [], "evidence_preserved": [],
        "errors": [], "aborted": False,
    }

    cache_root = home / "cache" / "datasets"
    if cache_root.exists():
        if not is_real_directory(cache_root):
            result["errors"].append("Dataset cache root is not a real directory; cleanup skipped.")
        else:
            try:
                cache_root_resolved = cache_root.resolve(strict=True)
                for candidate in cache_root_resolved.iterdir():
                    if not candidate.name.casefold().startswith("virtual_merge_"):
                        continue
                    managed = _managed_direct_child(cache_root_resolved, candidate, "virtual_merge_")
                    if managed is None or not managed.exists() or not is_real_directory(managed):
                        continue
                    try:
                        mtime = managed.stat().st_mtime
                        if mtime > current_ts - virtual_merge_retention_days * 86400:
                            continue
                        resolved = managed.resolve(strict=True)
                        if resolved in active_dataset_refs:
                            result["virtual_merge_preserved"].append(str(resolved))
                            continue
                        shutil.rmtree(resolved)
                        result["virtual_merge_removed"].append(str(resolved))
                    except OSError as exc:
                        result["errors"].append(f"{candidate.name}: {exc}")
            except OSError as exc:
                result["errors"].append(f"Dataset cache scan failed: {exc}")

    # Evidence sidecars are durable project assets. Never remove a sidecar that
    # is referenced by any saved job; prune only old, unreferenced generated files.
    evidence_cutoff = current_ts - evidence_retention_days * 86400
    evidence_roots = [home / "projects", home / "cache" / "inference_evidence"]
    for evidence_root in evidence_roots:
        if not evidence_root.exists():
            continue
        if is_link_or_reparse_point(evidence_root) or not is_real_directory(evidence_root):
            result["errors"].append(f"Evidence root is not a real directory; cleanup skipped: {evidence_root}")
            continue
        try:
            for project_dir in evidence_root.iterdir():
                if is_link_or_reparse_point(project_dir) or not is_real_directory(project_dir):
                    continue
                evidence_dir = project_dir / "evidence" / "inference" if evidence_root.name == "projects" else project_dir
                if not evidence_dir.exists() or is_link_or_reparse_point(evidence_dir) or not is_real_directory(evidence_dir):
                    continue
                for candidate in evidence_dir.glob("*.json.gz"):
                    if is_link_or_reparse_point(candidate) or not is_regular_nonsymlink_file(candidate):
                        continue
                    try:
                        relative = candidate.resolve(strict=True).relative_to(home).as_posix()
                        if relative in referenced_evidence or candidate.stat().st_mtime > evidence_cutoff:
                            result["evidence_preserved"].append(relative)
                            continue
                        candidate.unlink()
                        result["evidence_removed"].append(relative)
                    except OSError as exc:
                        result["errors"].append(f"{candidate.name}: {exc}")
        except OSError as exc:
            result["errors"].append(f"Evidence scan failed for {evidence_root}: {exc}")

    cutoff = current_ts - reviewed_zip_retention_days * 86400
    for project_id, export in exports:
        if str(export.get("export_type") or "") != "image_detection_zip":
            continue
        export_path = Path(str(export.get("path") or ""))
        if export_path.suffix.casefold() != ".zip" or "_reviewed_" not in export_path.name.casefold():
            continue
        project_root = home / "projects" / project_id / "exports"
        managed = _managed_direct_child(project_root, export_path, "")
        if managed is None or not managed.name.casefold().endswith(".zip"):
            continue
        key = (project_id, managed.name.casefold())
        if key in current_reviewed_names or project_id in active_review_projects:
            result["reviewed_zip_preserved"].append(str(managed))
            continue
        try:
            if not managed.exists():
                # Stale database rows can be removed only for the exact recorded export.
                store.delete_export_record(str(export.get("id") or ""), expected_path=managed)
                continue
            if not is_regular_nonsymlink_file(managed) or managed.stat().st_mtime > cutoff:
                continue
            managed.unlink()
            store.delete_export_record(str(export.get("id") or ""), expected_path=managed)
            result["reviewed_zip_removed"].append(str(managed))
        except OSError as exc:
            result["errors"].append(f"{managed.name}: {exc}")

    result["removed_count"] = (len(result["virtual_merge_removed"]) + len(result["reviewed_zip_removed"])
                              + len(result["evidence_removed"]))
    result["preserved_count"] = (len(result["virtual_merge_preserved"]) + len(result["reviewed_zip_preserved"])
                                 + len(result["evidence_preserved"]))
    return result
