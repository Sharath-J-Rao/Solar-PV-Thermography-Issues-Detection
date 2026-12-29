"""Safe retention for application-owned temporary datasets, staged Co-Pilot inputs, and reviewed ZIPs."""
from __future__ import annotations
import logging

from datetime import datetime, timezone
from pathlib import Path
import json
import os
import re
import shutil
from typing import TYPE_CHECKING, Any

from .ai_attachments import DEFAULT_DETECTION_INPUT_RETENTION_DAYS, sweep_unreferenced_detection_inputs
from .filesystem import is_link_or_reparse_point, is_real_directory, is_regular_nonsymlink_file, open_regular_file_verified, reject_linked_path_components, PathBoundaryError

if TYPE_CHECKING:
    from .store import SQLiteStore

_ACTIVE_STATUSES = {"queued", "running", "cancelling", "interrupted"}


def _all_project_records(store: Any, record_type: str) -> list[tuple[str, dict[str, Any]]]:
    """Read records for every project; exceptions deliberately propagate (fail closed)."""
    output: list[tuple[str, dict[str, Any]]] = []
    for project in store.list_projects():
        project_id = str(project["id"])
        if record_type == "jobs" and hasattr(store, "list_jobs_for_retention"):
            records = store.list_jobs_for_retention(project_id)
        else:
            records = store.list_project_records(project_id, record_type)
        output.extend((project_id, item) for item in records)
    return output


def _managed_direct_child(root: Path, candidate: str | Path, prefix: str) -> Path | None:
    """Return a direct managed child only when all existing path components are real."""
    if not is_real_directory(root) or is_link_or_reparse_point(root):
        return None
    try:
        resolved_root = root.resolve(strict=True)
        raw = Path(candidate).expanduser()
        unresolved = raw if raw.is_absolute() else resolved_root / raw
        if is_link_or_reparse_point(unresolved):
            return None
        target = reject_linked_path_components(resolved_root, unresolved, label="Managed retention artifact")
        if target.parent != resolved_root or not target.name.casefold().startswith(prefix.casefold()):
            return None
        if is_link_or_reparse_point(target):
            return None
        return target
    except (OSError, RuntimeError, ValueError, PathBoundaryError):
        return None


def _collect_copilot_input_dir(copilot_inputs_root: Path, raw_ref: Any) -> Path | None:
    """If ``raw_ref`` resolves to or inside ``cache/ai_detection_inputs/<32-hex>``, return that folder."""
    if not raw_ref:
        return None
    try:
        resolved_root = copilot_inputs_root.resolve(strict=False)
        candidate = Path(str(raw_ref)).expanduser().resolve(strict=False)
        if candidate.parent == resolved_root:
            return candidate
        if resolved_root in candidate.parents:
            rel_parts = candidate.relative_to(resolved_root).parts
            if rel_parts:
                return resolved_root / rel_parts[0]
    except (OSError, RuntimeError, ValueError):
        return None
    return None


def _collect_referenced_top_entries(
    records: list[Any], target_root: Path, home: Path
) -> tuple[set[str], bool]:
    """Walk persisted JSON/SQLite records once to identify referenced upload entries under ``target_root``."""
    referenced: set[str] = set()
    preserve_all = False
    try:
        existing_children = {entry.name for entry in target_root.iterdir()}
    except OSError:
        return set(), True
    if not existing_children:
        return set(), False
    root_name = target_root.name

    def _walk(value: Any, depth: int = 0) -> None:
        nonlocal preserve_all
        if depth > 12:
            preserve_all = True
            return
        if isinstance(value, dict):
            for key, item in value.items():
                if key in {"detections", "polygon", "metrics", "epoch_history"}:
                    continue
                _walk(item, depth + 1)
        elif isinstance(value, (list, tuple)):
            for item in value:
                _walk(item, depth + 1)
        elif isinstance(value, str) and 0 < len(value) <= 4096:
            # Skip plain non-path tokens (statuses like "completed", class names, UUIDs) in O(1) without OS resolve() syscalls.
            if (
                "/" not in value
                and "\\" not in value
                and not value.startswith("~")
                and value != root_name
                and value not in existing_children
            ):
                return
            try:
                candidate = Path(value).expanduser()
                if not candidate.is_absolute():
                    candidate = home / candidate
                resolved = candidate.resolve(strict=False)
                if resolved == target_root:
                    preserve_all = True
                else:
                    relative = resolved.relative_to(target_root)
                    if relative.parts:
                        referenced.add(relative.parts[0])
            except (OSError, ValueError, RuntimeError):
                logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 114")

    for record in records:
        _walk(record)
        if preserve_all:
            break
    return referenced, preserve_all


def cleanup_managed_artifacts(
    app_home: str | Path,
    store: Any,
    *,
    now: datetime | None = None,
    virtual_merge_retention_days: int = 14,
    reviewed_zip_retention_days: int = 30,
    evidence_retention_days: int = 90,
    copilot_input_retention_days: int = DEFAULT_DETECTION_INPUT_RETENTION_DAYS,
    completed_upload_retention_days: int = 90,
    backup_retention_days: int = 90,
    hosted_data_root: str | Path | None = None,
) -> dict[str, Any]:
    """Delete only old, unreferenced generated artifacts under application-owned roots.

    If persisted references cannot be read, the sweep aborts without deleting anything.
    Original image-detection ZIPs, active/retryable job caches, referenced Co-Pilot detection
    inputs and current reviewed ZIPs are always retained.
    """
    if min(virtual_merge_retention_days, reviewed_zip_retention_days,
           evidence_retention_days, copilot_input_retention_days,
           completed_upload_retention_days, backup_retention_days) < 1:
        raise ValueError("Artifact retention periods must be at least one day.")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current_ts = current.timestamp()
    home_input = Path(app_home).expanduser().absolute()
    if is_link_or_reparse_point(home_input) or not is_real_directory(home_input):
        raise ValueError("Application retention root must be a real, non-linked directory.")
    home = home_input.resolve(strict=True)

    # Read required database references before touching the filesystem (fail closed).
    jobs = _all_project_records(store, "jobs")
    exports = _all_project_records(store, "exports")
    raw_hosted_root = hosted_data_root or os.environ.get("SOLARPV_DATA_ROOT", "").strip() or None
    upload_base_roots: list[tuple[Path, Path]] = [(home, home / "uploads")]
    if raw_hosted_root:
        h_cand = Path(raw_hosted_root).expanduser().absolute()
        if not is_link_or_reparse_point(h_cand) and is_real_directory(h_cand):
            h_res = h_cand.resolve(strict=True)
            if h_res != home:
                upload_base_roots.append((h_res, h_res / "uploads"))
    completed_roots = [(base_anchor, up_dir / "complete") for base_anchor, up_dir in upload_base_roots]
    plugin_upload_roots = [(base_anchor, in_up / "plugin") for base_anchor, in_up in upload_base_roots]
    upload_records = [row for _project, row in jobs + exports]
    has_completed_entries = any(cr.is_dir() and any(cr.iterdir()) for _anc, cr in completed_roots)
    has_plugin_entries = any(pr.is_dir() and any(pr.iterdir()) for _anc, pr in plugin_upload_roots)
    if has_completed_entries or has_plugin_entries:
        # Inspect every persisted path class before deleting anything; an unreadable
        # record must prevent deletion instead of making a referenced upload look orphaned.
        for record_type in ("assets", "datasets", "models", "runs", "run_datasets"):
            upload_records.extend(row for _project, row in _all_project_records(store, record_type))
        for filename in ("user_settings.json", "ui_state.json"):
            state_file = home / filename
            if not state_file.exists():
                continue
            if not is_regular_nonsymlink_file(state_file):
                raise ValueError("Persisted application state is unsafe; completed upload retention aborted.")
            with open_regular_file_verified(state_file) as state_stream:
                state_data = json.load(state_stream)
            upload_records.append(state_data)


    copilot_inputs_root = home / "cache" / "ai_detection_inputs"
    def safe_root(candidate: Path) -> bool:
        """Reject linked ancestors before any managed cleanup traversal."""
        try:
            reject_linked_path_components(home, candidate, label="Retention root")
            return is_real_directory(candidate)
        except (OSError, RuntimeError, ValueError, PathBoundaryError):
            return False

    has_copilot_inputs_dir = safe_root(copilot_inputs_root)
    referenced_copilot_inputs: set[Path] = set()
    if has_copilot_inputs_dir:
        if hasattr(store, "list_copilot_detection_input_references"):
            for raw_ref in store.list_copilot_detection_input_references():
                staged = _collect_copilot_input_dir(copilot_inputs_root, raw_ref)
                if staged is not None:
                    referenced_copilot_inputs.add(staged)
        else:
            for _project_id, run in _all_project_records(store, "runs"):
                config = run.get("config") if isinstance(run.get("config"), dict) else {}
                for raw_ref in (config.get("asset_path"), config.get("raw_folder_path")):
                    staged = _collect_copilot_input_dir(copilot_inputs_root, raw_ref)
                    if staged is not None:
                        referenced_copilot_inputs.add(staged)
            for _project_id, asset in _all_project_records(store, "assets"):
                staged = _collect_copilot_input_dir(copilot_inputs_root, asset.get("path"))
                if staged is not None:
                    referenced_copilot_inputs.add(staged)

    active_dataset_refs: set[Path] = set()
    active_job_ids: set[str] = set()
    current_reviewed_names: set[tuple[str, str]] = set()
    active_review_projects: set[str] = set()
    referenced_evidence: set[str] = set()
    for project_id, job in jobs:
        status = str(job.get("status") or "").casefold()
        request = job.get("request") if isinstance(job.get("request"), dict) else {}
        progress = job.get("progress") if isinstance(job.get("progress"), dict) else {}
        result_meta = job.get("result") if isinstance(job.get("result"), dict) else {}
        if status in _ACTIVE_STATUSES:
            jid_act = str(job.get("id") or job.get("job_id") or "").strip()
            if jid_act:
                active_job_ids.add(jid_act.casefold())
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
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/retention.py:246", exc_info=True)
                    continue
        if has_copilot_inputs_dir and (status in _ACTIVE_STATUSES or job.get("run_id")):
            for raw_ref in (
                request.get("asset_path"), request.get("raw_folder_path"),
                result_meta.get("asset_path"), result_meta.get("raw_folder_path"),
            ):
                staged = _collect_copilot_input_dir(copilot_inputs_root, raw_ref)
                if staged is not None:
                    referenced_copilot_inputs.add(staged)
        task = progress.get("review_image_zip") or result_meta.get("review_image_zip_task") or {}
        if isinstance(task, dict) and str(task.get("status") or "").casefold() in {"queued", "running"}:
            active_review_projects.add(project_id)
        evidence_ref = str(result_meta.get("image_detection_evidence_ref") or "").replace("\\", "/")
        if evidence_ref:
            referenced_evidence.add(evidence_ref)
        descriptor = result_meta.get("image_detection_zip") or {}
        if isinstance(descriptor, dict):
            storage_name = str(descriptor.get("storage_name") or "")
            if storage_name and "_reviewed_" in storage_name.casefold():
                current_reviewed_names.add((project_id, storage_name.casefold()))

    result: dict[str, Any] = {
        "virtual_merge_removed": [], "virtual_merge_preserved": [], "reviewed_zip_removed": [],
        "reviewed_zip_preserved": [], "evidence_removed": [], "evidence_preserved": [],
        "copilot_inputs_removed": [], "copilot_inputs_preserved": [],
        "completed_uploads_removed": [], "completed_uploads_preserved": [],
        "backups_removed": [], "backups_preserved": [],
        "errors": [], "aborted": False,
    }

    cache_root = home / "cache" / "datasets"
    if cache_root.exists():
        if not safe_root(cache_root):
            result["errors"].append("Dataset cache root is not a real directory; cleanup skipped.")
        else:
            try:
                cache_root_resolved = cache_root.resolve(strict=True)
                for candidate in cache_root_resolved.iterdir():
                    if not candidate.name.casefold().startswith(("virtual_merge_", "replay_", "mix_", "seq_")):
                        continue
                    managed = (
                        _managed_direct_child(cache_root_resolved, candidate, "virtual_merge_")
                        or _managed_direct_child(cache_root_resolved, candidate, "replay_")
                        or _managed_direct_child(cache_root_resolved, candidate, "mix_")
                        or _managed_direct_child(cache_root_resolved, candidate, "seq_")
                    )
                    if managed is None or not managed.exists() or not is_real_directory(managed):
                        continue
                    try:
                        mtime = managed.stat().st_mtime
                        if mtime > current_ts - virtual_merge_retention_days * 86400:
                            continue
                        resolved = managed.resolve(strict=True)
                        cand_low = managed.name.casefold()
                        owned_by_active_job = any(cand_low.endswith(f"_{ajid}") for ajid in active_job_ids)
                        if resolved in active_dataset_refs or owned_by_active_job:
                            result["virtual_merge_preserved"].append(str(resolved))
                            continue
                        shutil.rmtree(resolved)
                        result["virtual_merge_removed"].append(str(resolved))
                    except OSError as exc:
                        result["errors"].append(f"{candidate.name}: {exc}")
            except OSError as exc:
                result["errors"].append(f"Dataset cache scan failed: {exc}")

    if has_copilot_inputs_dir:
        copilot_removed, copilot_preserved, copilot_errors = sweep_unreferenced_detection_inputs(
            copilot_inputs_root,
            referenced_dirs=referenced_copilot_inputs,
            max_age_seconds=copilot_input_retention_days * 86400.0,
            now=current_ts,
        )
        result["copilot_inputs_removed"].extend(copilot_removed)
        result["copilot_inputs_preserved"].extend(copilot_preserved)
        result["errors"].extend(copilot_errors)

    evidence_cutoff = current_ts - evidence_retention_days * 86400
    evidence_roots = [home / "projects", home / "cache" / "inference_evidence"]
    for evidence_root in evidence_roots:
        if not safe_root(evidence_root):
            if evidence_root.exists():
                result["errors"].append(f"Evidence root is not a real directory; cleanup skipped: {evidence_root}")
            continue
        try:
            for project_dir in evidence_root.iterdir():
                if is_link_or_reparse_point(project_dir) or not is_real_directory(project_dir):
                    continue
                evidence_dir = project_dir / "evidence" / "inference" if evidence_root.name == "projects" else project_dir
                if not evidence_dir.exists() or is_link_or_reparse_point(evidence_dir) or not is_real_directory(evidence_dir):
                    continue
                try:
                    reject_linked_path_components(home, evidence_dir, label="Evidence retention directory")
                except (OSError, PathBoundaryError):
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/retention.py:339", exc_info=True)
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
        if not safe_root(project_root):
            continue
        managed = _managed_direct_child(project_root, export_path, "")
        if managed is None or not managed.name.casefold().endswith(".zip"):
            continue
        key = (project_id, managed.name.casefold())
        if key in current_reviewed_names or project_id in active_review_projects:
            result["reviewed_zip_preserved"].append(str(managed))
            continue
        try:
            if not managed.exists():
                store.delete_export_record(str(export.get("id") or ""), expected_path=managed)
                continue
            if not is_regular_nonsymlink_file(managed) or managed.stat().st_mtime > cutoff:
                continue
            managed.unlink()
            store.delete_export_record(str(export.get("id") or ""), expected_path=managed)
            result["reviewed_zip_removed"].append(str(managed))
        except OSError as exc:
            result["errors"].append(f"{managed.name}: {exc}")


    # Completed browser uploads live in a dedicated application-owned directory.
    # Protect every referenced top-level file/folder, including paths embedded
    # in job results and browser state. If a job is active, defer the entire
    # completed-upload sweep so a newly selected input cannot be deleted.
    def safe_anchor_root(anchor: Path, candidate: Path) -> bool:
        try:
            reject_linked_path_components(anchor, candidate, label="Retention upload root")
            return is_real_directory(candidate)
        except (OSError, RuntimeError, ValueError, PathBoundaryError):
            return False

    for comp_anchor, completed_root in completed_roots:
        if not completed_root.exists():
            continue
        if not safe_anchor_root(comp_anchor, completed_root):
            result["errors"].append("Completed upload root is unsafe; cleanup skipped.")
        else:
            completed_resolved = completed_root.resolve(strict=True)
            has_active_job = any(
                str(job.get("status") or "").casefold() in _ACTIVE_STATUSES
                for _project, job in jobs
            )
            referenced_names, found_root_ref = _collect_referenced_top_entries(
                upload_records, completed_resolved, home
            )
            preserve_all_uploads = has_active_job or found_root_ref

            cutoff_upload = current_ts - completed_upload_retention_days * 86400
            for candidate in completed_resolved.iterdir():
                managed = _managed_direct_child(completed_resolved, candidate, "")
                if managed is None or candidate.name.startswith("."):
                    continue
                # Single-file uploads are named by the 32-character upload ID.
                # Folder uploads are the only directories directly under this root.
                if is_regular_nonsymlink_file(managed):
                    if not re.match(r"^[0-9a-f]{32}_", managed.name):
                        continue
                    try:
                        last_modified = managed.stat().st_mtime
                    except OSError:
                        logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/retention.py:425", exc_info=True)
                        continue
                elif is_real_directory(managed) and not is_link_or_reparse_point(managed):
                    # Only the upload service's ownership marker permits folder cleanup.
                    # A user-created directory under /complete is never an inferred upload.
                    ownership_marker = managed / ".solarpv-completed-upload"
                    if not is_regular_nonsymlink_file(ownership_marker):
                        continue
                    try:
                        with open_regular_file_verified(ownership_marker) as marker_stream:
                            if marker_stream.read(80) not in (
                                b"SolarPV completed browser-folder upload v1\n",
                                b"SolarPV completed browser-folder upload v1\\n",
                            ):
                                continue
                    except OSError:
                        logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/retention.py:440", exc_info=True)
                        continue
                    # Refuse to remove huge trees or anything with linked entries.
                    # Check all descendant mtimes, not just the top-level folder.
                    last_modified = managed.stat().st_mtime
                    count = 0
                    unsafe = False
                    try:
                        for directory, directories, files in os.walk(managed, followlinks=False):
                            for name in directories + files:
                                count += 1
                                member = Path(directory) / name
                                if count > 4096 or is_link_or_reparse_point(member):
                                    unsafe = True
                                    break
                                last_modified = max(last_modified, member.stat().st_mtime)
                            if unsafe:
                                break
                    except OSError:
                        unsafe = True
                    if unsafe:
                        result["completed_uploads_preserved"].append(str(managed))
                        continue
                else:
                    continue
                if last_modified >= cutoff_upload:
                    continue
                if preserve_all_uploads or managed.name in referenced_names:
                    result["completed_uploads_preserved"].append(str(managed))
                    continue
                try:
                    if is_real_directory(managed):
                        shutil.rmtree(managed)
                    else:
                        managed.unlink()
                    result["completed_uploads_removed"].append(str(managed))
                except OSError as exc:
                    result["errors"].append(f"Completed upload {managed.name}: {exc}")

    for plug_anchor, plugin_upload_root in plugin_upload_roots:
        if not plugin_upload_root.exists():
            continue
        if not safe_anchor_root(plug_anchor, plugin_upload_root):
            result["errors"].append("Plugin upload root is unsafe; cleanup skipped.")
        else:
            plugin_resolved = plugin_upload_root.resolve(strict=True)
            has_active_plugin_job = any(
                str(job.get("status") or "").casefold() in _ACTIVE_STATUSES
                for _project, job in jobs
            )
            plugin_refs, found_plugin_root_ref = _collect_referenced_top_entries(
                upload_records, plugin_resolved, home
            )
            preserve_plugin_uploads = has_active_plugin_job or found_plugin_root_ref

            cutoff_plugin = current_ts - completed_upload_retention_days * 86400
            for candidate in plugin_resolved.iterdir():
                managed = _managed_direct_child(plugin_resolved, candidate, "")
                if managed is None or not re.fullmatch(r"[0-9a-f]{32}", managed.name):
                    continue
                if not is_real_directory(managed) or is_link_or_reparse_point(managed):
                    continue
                marker = managed / ".solarpv-plugin-upload"
                if not is_regular_nonsymlink_file(marker):
                    continue
                try:
                    with open_regular_file_verified(marker) as m_stream:
                        if m_stream.read(64) != b"SolarPV plugin upload v1\n":
                            continue
                    last_modified = managed.stat().st_mtime
                    scanned_entries = 0
                    overflow_plugin = False
                    for walk_root, walk_dirs, walk_files in os.walk(managed, topdown=True, followlinks=False):
                        wr_p = Path(walk_root)
                        safe_dirs: list[str] = []
                        for d_name in walk_dirs:
                            scanned_entries += 1
                            if scanned_entries > 4096:
                                overflow_plugin = True
                                break
                            dp = wr_p / d_name
                            if not is_link_or_reparse_point(dp):
                                safe_dirs.append(d_name)
                                last_modified = max(last_modified, dp.stat().st_mtime)
                        walk_dirs[:] = safe_dirs
                        if overflow_plugin:
                            break
                        for f_name in walk_files:
                            scanned_entries += 1
                            if scanned_entries > 4096:
                                overflow_plugin = True
                                break
                            fp_item = wr_p / f_name
                            if not is_link_or_reparse_point(fp_item):
                                last_modified = max(last_modified, fp_item.stat().st_mtime)
                        if overflow_plugin:
                            break
                    if overflow_plugin:
                        result["completed_uploads_preserved"].append(str(managed))
                        result["errors"].append(f"Plugin upload {managed.name} exceeds 4096 entries; skipped.")
                        continue
                except OSError:
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/retention.py:541", exc_info=True)
                    continue
                if last_modified >= cutoff_plugin:
                    continue
                if preserve_plugin_uploads or managed.name in plugin_refs:
                    result["completed_uploads_preserved"].append(str(managed))
                    continue
                try:
                    shutil.rmtree(managed)
                    result["completed_uploads_removed"].append(str(managed))
                except OSError as exc:
                    result["errors"].append(f"Plugin upload {managed.name}: {exc}")

    # Retain at least two most recent managed application backups regardless of
    # age. Never touch user-named ZIPs, linked entries, or backups outside /backups.
    backup_root = home / "backups"
    if backup_root.exists():
        if not safe_root(backup_root):
            result["errors"].append("Backup retention root is unsafe; cleanup skipped.")
        else:
            candidates = []
            for candidate in backup_root.glob("application-backup-*.zip"):
                try:
                    if is_regular_nonsymlink_file(candidate):
                        candidates.append((candidate.stat().st_mtime, candidate))
                except OSError:
                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/retention.py:566", exc_info=True)
                    continue
            candidates.sort(key=lambda item: item[0], reverse=True)
            cutoff_backup = current_ts - backup_retention_days * 86400
            for index, (mtime, candidate) in enumerate(candidates):
                if index < 2 or mtime >= cutoff_backup:
                    result["backups_preserved"].append(str(candidate))
                    continue
                try:
                    candidate.unlink()
                    result["backups_removed"].append(str(candidate))
                except OSError as exc:
                    result["errors"].append(f"Backup {candidate.name}: {exc}")

    result["removed_count"] = (
        len(result["virtual_merge_removed"]) + len(result["reviewed_zip_removed"])
        + len(result["evidence_removed"]) + len(result["copilot_inputs_removed"])
        + len(result["completed_uploads_removed"]) + len(result["backups_removed"])
    )
    result["preserved_count"] = (
        len(result["virtual_merge_preserved"]) + len(result["reviewed_zip_preserved"])
        + len(result["evidence_preserved"]) + len(result["copilot_inputs_preserved"])
        + len(result["completed_uploads_preserved"]) + len(result["backups_preserved"])
    )
    return result


def clear_application_cache(
    app_home: Path,
    store: SQLiteStore | None = None,
    *,
    include_old_zips: bool = True,
    include_pip_cache: bool = False,
) -> dict[str, Any]:
    """Remove all old cached/temp files and optional old `.zip` archives while preserving DB, models, runs, and harvested feedback."""
    import gc

    home = Path(app_home).expanduser().resolve()
    removed_files = 0
    removed_dirs = 0
    removed_zips = 0
    reclaimed_bytes = 0
    errors: list[str] = []
    categories: dict[str, dict[str, int]] = {
        "cache": {"files": 0, "bytes": 0},
        "old_zips": {"files": 0, "bytes": 0},
        "temp_uploads": {"files": 0, "bytes": 0},
    }

    def _safe_delete_entry(target: Path, bucket: str, *, is_zip: bool = False) -> None:
        nonlocal removed_files, removed_dirs, removed_zips, reclaimed_bytes
        try:
            if is_link_or_reparse_point(target):
                return
            if target.is_file():
                sz = int(target.stat().st_size)
                target.unlink(missing_ok=True)
                removed_files += 1
                reclaimed_bytes += sz
                if is_zip:
                    removed_zips += 1
                categories[bucket]["files"] += 1
                categories[bucket]["bytes"] += sz
            elif target.is_dir():
                dir_bytes = 0
                dir_files = 0
                for child in list(target.rglob("*")):
                    if is_link_or_reparse_point(child):
                        continue
                    if child.is_file():
                        try:
                            dir_bytes += int(child.stat().st_size)
                            dir_files += 1
                        except OSError:
                            logging.getLogger(__name__).debug("Skipped stat on %s during clear_application_cache", child)
                shutil.rmtree(target)
                removed_dirs += 1
                removed_files += dir_files
                reclaimed_bytes += dir_bytes
                categories[bucket]["files"] += dir_files
                categories[bucket]["bytes"] += dir_bytes
        except OSError as exc:
            errors.append(f"{target.name}: {exc}")

    # 1. Remove ALL old files & folders inside app_home/cache/ (preserving cache/pip unless include_pip_cache=True)
    cache_dir = home / "cache"
    if cache_dir.is_dir() and not is_link_or_reparse_point(cache_dir):
        for entry in list(cache_dir.iterdir()):
            if not include_pip_cache and entry.name.casefold() == "pip":
                continue
            _safe_delete_entry(entry, "cache", is_zip=entry.suffix.lower() == ".zip")

    # 2. Remove ALL old temporary uploads, staging folders, and root .restore-upload-*.zip files
    for tmp_dir in (home / "tmp", home / "uploads" / "chunked"):
        if tmp_dir.is_dir() and not is_link_or_reparse_point(tmp_dir):
            for entry in list(tmp_dir.iterdir()):
                _safe_delete_entry(entry, "temp_uploads", is_zip=entry.suffix.lower() == ".zip")
    for root_tmp in list(home.glob(".restore-upload-*.zip")):
        _safe_delete_entry(root_tmp, "temp_uploads", is_zip=True)

    # 3. Remove ALL old generated .zip export & backup archives (on-demand ZIPs regenerate cleanly on download)
    if include_old_zips:
        zip_dirs: list[Path] = [
            home / "backups",
            home / "exports",
            home / "support_bundles",
        ]
        projects_dir = home / "projects"
        if projects_dir.is_dir() and not is_link_or_reparse_point(projects_dir):
            for proj in list(projects_dir.iterdir()):
                if proj.is_dir() and not is_link_or_reparse_point(proj):
                    zip_dirs.append(proj / "exports")
        for zdir in zip_dirs:
            if not zdir.is_dir() or is_link_or_reparse_point(zdir):
                continue
            for zf in list(zdir.iterdir()):
                if zf.is_file() and not is_link_or_reparse_point(zf) and zf.suffix.lower() in {".zip", ".tmp"}:
                    _safe_delete_entry(zf, "old_zips", is_zip=zf.suffix.lower() == ".zip")

    # 4. Flush in-memory raster & GPU caches cleanly
    try:
        from .inference import clear_cached_in_memory_orthomosaic
        clear_cached_in_memory_orthomosaic()
    except Exception:
        logging.getLogger(__name__).debug("In-memory orthomosaic flush skipped during clear_application_cache", exc_info=True)
    gc.collect()
    try:
        import torch as _t_cc
        if _t_cc.cuda.is_available():
            _t_cc.cuda.empty_cache()
    except Exception:
        logging.getLogger(__name__).debug("CUDA cache flush skipped during clear_application_cache", exc_info=True)

    reclaimed_mb = reclaimed_bytes / (1024 * 1024)
    return {
        "ok": True,
        "status": "completed",
        "removed_files": removed_files,
        "removed_dirs": removed_dirs,
        "removed_zips": removed_zips,
        "reclaimed_bytes": reclaimed_bytes,
        "categories": categories,
        "errors": errors[:25],
        "message": (
            f"Cache cleared · Removed {removed_files} old file(s) "
            f"({removed_zips} old .zip archive(s), {removed_dirs} folder(s)) · "
            f"Reclaimed {reclaimed_mb:.2f} MB."
        ),
    }


def cleanup_finished_detection_uploads(app_home: str | Path, store: Any, *,
                                        hosted_data_root: str | Path | None = None,
                                        now: datetime | None = None) -> dict[str, Any]:
    """Expire only managed browser imagery thirty minutes after its last successful use."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    cutoff = current.timestamp() - 1800
    anchor = Path(hosted_data_root or app_home).expanduser().absolute()
    root = anchor / "uploads" / "complete"
    staging = anchor / "uploads" / "staging"
    report: dict[str, Any] = {"removed": [], "preserved": [], "errors": []}
    if not is_real_directory(root):
        return report
    reject_linked_path_components(anchor, root, label="Detection upload expiry root")
    # Defer while browser upload sessions may be publishing files.
    if staging.exists() and (not is_real_directory(staging) or any(staging.iterdir())):
        return report
    jobs = _all_project_records(store, "jobs")
    # No deletion while any job can be using uploaded imagery, including retries.
    if any(str(j.get("status") or "").casefold() in _ACTIVE_STATUSES for _, j in jobs):
        return report
    suffixes = {".tif", ".tiff", ".btf", ".jpg", ".jpeg", ".png", ".bmp", ".webp", ".fff", ".seq"}
    latest: dict[Path, float] = {}
    protected: set[Path] = set()
    raw_archives: set[Path] = set()
    for _, job in jobs:
        req = job.get("request") or {}
        if not isinstance(req, dict):
            continue
        is_complete = job.get("kind") == "inference" and job.get("status") == "completed"
        try:
            end = datetime.fromisoformat(str(job.get("ended_at") or "").replace("Z", "+00:00")).timestamp()
        except (ValueError, TypeError, OverflowError):
            end = float("inf")
        for key in ("asset_path", "raw_folder_path"):
            value = req.get(key)
            if not value:
                continue
            item = _managed_direct_child(root, Path(str(value)), "")
            if item is None:
                continue
            if key == "raw_folder_path" and item.suffix.casefold() == ".zip":
                raw_archives.add(item)
            if not is_complete:
                protected.add(item)
            else:
                latest[item] = max(latest.get(item, 0), end)
    # Protect registered training/model/export paths, not historical detection inputs.
    other = [row for kind in ("datasets", "models", "exports", "run_datasets")
             for _, row in _all_project_records(store, kind)]
    reserved, all_reserved = _collect_referenced_top_entries(other, root.resolve(), Path(app_home))
    if all_reserved:
        return report
    for path, ended in latest.items():
        if ended > cutoff or path in protected or path.name in reserved:
            report["preserved"].append(str(path))
            continue
        try:
            if is_regular_nonsymlink_file(path):
                if not re.match(r"^[0-9a-f]{32}_", path.name) or (path.suffix.casefold() not in suffixes and path not in raw_archives):
                    continue
                members = [path]
            elif is_real_directory(path):
                marker = path / ".solarpv-completed-upload"
                if not is_regular_nonsymlink_file(marker):
                    continue
                with open_regular_file_verified(marker) as f:
                    if f.read(80) != b"SolarPV completed browser-folder upload v1\n":
                        continue
                members = []
                unsafe = False
                for directory, dirs, files in os.walk(path, followlinks=False):
                    for name in dirs + files:
                        entry = Path(directory) / name
                        if is_link_or_reparse_point(entry) or entry.stat().st_mtime > ended:
                            unsafe = True
                            break
                        if entry.suffix.casefold() in suffixes and is_regular_nonsymlink_file(entry):
                            members.append(entry)
                    if unsafe:
                        break
                if unsafe:
                    continue
            else:
                continue
            if any(member.stat().st_mtime > ended for member in members):
                continue
            # Re-check job state before destructive action; retained outputs and original paths stay intact.
            if any(str(j.get("status") or "").casefold() in _ACTIVE_STATUSES
                   for _, j in _all_project_records(store, "jobs")):
                return report
            if staging.exists() and any(staging.iterdir()):
                return report
            for member in members:
                reject_linked_path_components(root, member, label="Expired browser imagery")
                if is_regular_nonsymlink_file(member):
                    member.unlink()
                    report["removed"].append(str(member))
        except (OSError, ValueError, PathBoundaryError) as exc:
            report["errors"].append(f"{path.name}: {exc}")
    return report
