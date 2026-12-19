"""Framework-independent training job execution runner.

This module contains the long-running training workflow only. HTTP route dispatch,
request preflight, and worker process orchestration remain in the API layer.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import os
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .filesystem import PathBoundaryError, resolve_within_root
from .settings import FIELDS, SettingsError, resolve_training_workers, training_overrides
from .store import StoreError


def _write_run_metadata(path: Path, metadata: dict[str, Any]) -> None:
    """Publish a complete JSON snapshot without exposing partially written metadata."""
    fd, name = tempfile.mkstemp(prefix=".run-metadata-", suffix=".tmp", dir=path.parent)
    staged = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(metadata, handle, indent=2)
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def _is_cuda_training_device(device: Any, cuda_available: bool) -> bool:
    """Return whether the resolved training device selects CUDA."""
    if not cuda_available or isinstance(device, bool):
        return False
    if isinstance(device, int):
        return device >= 0
    if not isinstance(device, str):
        return False
    value = device.strip().casefold()
    if value in {"", "auto", "cuda"}:
        return True
    if value in {"cpu", "mps", "npu"}:
        return False
    if value.isdigit():
        return True
    if value.startswith("cuda:"):
        return value[5:].isdigit()
    parts = value.split(",")
    return len(parts) > 1 and all(part.strip().isdigit() for part in parts)


def _cuda_device_index(device: Any, current_index: int) -> int:
    """Resolve the first CUDA index for accurate run metadata, falling back to current device."""
    if isinstance(device, bool):
        return int(current_index)
    if isinstance(device, int):
        return device if device >= 0 else int(current_index)
    if isinstance(device, str):
        value = device.strip().casefold()
        if value.startswith("cuda:"):
            value = value[5:]
        if "," in value:
            value = value.split(",", 1)[0].strip()
        if value.isdigit():
            return int(value)
    return int(current_index)


def _checkpoint_deterministic_setting(resume_dir: Path | None) -> bool | None:
    """Read the deterministic flag from an Ultralytics run args.yaml, without following links."""
    if resume_dir is None:
        return None
    args_path = resume_dir / "args.yaml"
    try:
        if args_path.is_symlink() or not args_path.is_file():
            return None
        raw_text = args_path.read_text(encoding="utf-8-sig")
        try:
            import yaml
            values = yaml.safe_load(raw_text)
            if isinstance(values, dict) and isinstance(values.get("deterministic"), bool):
                return values["deterministic"]
            return None
        except ImportError:
            for line in raw_text.splitlines():
                m = re.match(r"^\s*deterministic\s*:\s*(true|false)\s*(?:#.*)?$", line, flags=re.IGNORECASE)
                if m:
                    return m.group(1).lower() == "true"
            return None
    except Exception:
        return None


def _effective_ignore_warmup(requested: int | None, metadata: dict[str, Any]) -> int | None:
    value = requested if requested is not None else metadata.get("incomplete_label_warmup_epochs")
    if value is not None and (type(value) is not int or not 0 <= value <= 200):
        raise ValueError("Saved ignore-mask warmup must be an integer from 0 to 200 or null")
    return value

def execute_training_job(
    request: Any,
    *,
    services: Any,
    http_exception_cls: type[Exception],
) -> dict[str, Any]:
    """Execute the persisted training workflow through an explicit service object."""
    app_home = services.app_home
    settings = services.settings
    store = services.store
    negative_sample_store = services.negative_sample_store
    normalize_legacy_virtual_dataset_request = services.normalize_legacy_virtual_dataset_request
    resolve_configured_runs_dir = services.resolve_configured_runs_dir
    update_training_snapshot = services.update_training_snapshot
    HTTPException = http_exception_cls  # API-compatible error contract without importing FastAPI

    request = normalize_legacy_virtual_dataset_request(request)
    from .yolo26_obb import YOLO26OBBAdapter, YOLO26OBBConfig, YOLO26OBBError
    from .training import (TrainingDataError, read_run_metrics, prepare_virtual_dataset,
                           _safe_yaml_load, _class_names)
    from .config import class_map_from_names, validate_class_names

    if not services.training_run_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A training run is already active. Wait for it to finish before starting another.")
    adapter = None  # May fail before model construction.
    run_name = ""
    initial_metadata: dict[str, Any] | None = None
    log_path: Path | None = None
    run_dir: Path | None = None
    virtual_dataset_dir: Path | None = None
    preview_dataset_dir: Path | None = None
    virtual_dataset_manifest: dict[str, Any] | None = None
    lineage_source_records: list[dict[str, Any]] = []
    auto_clear_dataset_cache = True
    cache_cleanup: dict[str, Any] = {"enabled": False, "cleared": False}
    try:
        worker_context = services.context.model_dump()
        training_project = next(
            (item for item in store.list_projects() if item["id"] == worker_context.get("project_id")), None
        )
        if training_project is None:
            raise StoreError("The training worker project no longer exists")
        training_run_id = str(worker_context.get("run_id") or "")
        training_job_id = str(worker_context.get("job_id") or "")
        persistent_job = store.get_job(training_job_id)
        if not training_run_id or not persistent_job or persistent_job.get("run_id") != training_run_id:
            raise StoreError("The training worker context does not match its persistent run/job record")
        services.active_training_job_id = training_job_id
    except Exception as exc:
        services.training_run_lock.release()
        raise HTTPException(status_code=500, detail=f"Could not attach to persistent training record: {exc}") from exc

    def cleanup_virtual_dataset_cache() -> dict[str, Any]:
        """Remove only this request's preview and run-owned virtual datasets."""
        if not auto_clear_dataset_cache:
            return {"enabled": False, "cleared": False,
                    "reason": "Automatic dataset-cache cleanup is disabled in settings."}
        cache_root = app_home / "cache" / "datasets"
        cache_root.mkdir(parents=True, exist_ok=True)
        cache_root = cache_root.resolve(strict=True)
        targets = []
        if virtual_dataset_dir is not None:
            targets.append(("training", virtual_dataset_dir))
        if preview_dataset_dir is not None and preview_dataset_dir != virtual_dataset_dir:
            targets.append(("preview", preview_dataset_dir))
        if not targets:
            return {"enabled": True, "cleared": False,
                    "reason": "No generated virtual dataset cache was associated with this run."}
        cleared: list[str] = []
        missing: list[str] = []
        errors: list[str] = []
        preserved_for_other_jobs: list[str] = []
        # A preview cache can be referenced by an older queued, interrupted,
        # or restart-recovered request. Never remove a directory while another
        # retryable job record still points into it. New requests are normalized
        # to the original dataset parent, but this protects legacy records too.
        referenced_by_other_jobs: set[Path] = set()
        try:
            other_jobs = store.list_project_records(training_project["id"], "jobs")
        except Exception:
            other_jobs = []
            logging.exception("Could not inspect persisted jobs before dataset-cache cleanup; preserving caches")
            # Fail closed: cleanup is deferred if reference inspection fails.
            return {"enabled": True, "cleared": False,
                    "reason": "Cache cleanup deferred because other persisted job references could not be checked."}
        for other_job in other_jobs:
            if str(other_job.get("id") or other_job.get("job_id") or "") == training_job_id:
                continue
            if str(other_job.get("status") or "").casefold() not in {"queued", "running", "cancelling", "interrupted"}:
                continue
            request_data = other_job.get("request") if isinstance(other_job.get("request"), dict) else {}
            progress_data = other_job.get("progress") if isinstance(other_job.get("progress"), dict) else {}
            possible_refs = (
                request_data.get("prepared_dataset_dir"),
                request_data.get("data_yaml"),
                progress_data.get("virtual_dataset_dir"),
                progress_data.get("virtual_dataset_yaml"),
            )
            for raw_ref in possible_refs:
                if not raw_ref:
                    continue
                try:
                    reference = Path(str(raw_ref)).expanduser().resolve()
                except (OSError, RuntimeError, ValueError):
                    continue
                ref_dir = reference.parent if reference.name.casefold() == "data.yaml" else reference
                if ref_dir.parent == cache_root and ref_dir.name.startswith("virtual_merge_"):
                    referenced_by_other_jobs.add(ref_dir)
        for label, raw_target in targets:
            try:
                target = resolve_within_root(
                    cache_root, raw_target, label=f"{label.title()} virtual dataset", must_exist=False
                )
            except PathBoundaryError as exc:
                errors.append(f"{label}: {exc}")
                continue
            if target.parent != cache_root or not target.name.startswith("virtual_merge_"):
                errors.append(f"{label}: path is not a direct generated virtual-merge child")
                continue
            if target in referenced_by_other_jobs:
                preserved_for_other_jobs.append(str(target))
                continue
            if not target.exists():
                missing.append(str(target))
                continue
            try:
                shutil.rmtree(target)
                cleared.append(str(target))
            except OSError as cleanup_error:
                errors.append(f"{label}: {cleanup_error}")
        return {
            "enabled": True,
            "cleared": bool(cleared),
            "paths": cleared,
            "missing_paths": missing,
            "preserved_for_other_jobs": preserved_for_other_jobs,
            "reason": "; ".join(errors) if errors else None,
        }

    def persist_training_dataset_lineage(connection=None) -> dict[str, Any]:
        """Link verified source folders, reviewed corrections and negative samples to this run."""
        linked_sources = 0
        linked_reviewed = 0
        linked_negatives = 0
        source_metadata: list[dict[str, Any]] = []
        review_root = (app_home / "reviewed_missed_issues" / training_project["id"]).resolve()
        replay_cache_root = (app_home / "cache" / "datasets").resolve()
        for source_record in lineage_source_records:
            source_dir = Path(str(source_record.get("dataset") or "")).expanduser().resolve()
            source_yaml = Path(str(source_record.get("yaml") or "")).expanduser().resolve()
            if replay_cache_root in source_dir.parents and source_dir.name.startswith(("replay_", "mix_")):
                continue
            if source_record.get("reviewed_missed_issues"):
                # Reuse the existing project-level Reviewed Missed Issues record.
                existing = next((item for item in store.list_project_records(training_project["id"], "datasets", connection=connection)
                                 if Path(str(item.get("path") or "")).resolve() == review_root), None)
                review_dataset_id = (str(existing["id"]) if existing else store.register_dataset(
                    training_project["id"], "Reviewed Missed Issues", review_root,
                    connection=connection,
                    taxonomy_profile=dataset_class_map.profile,
                    summary={"kind": "reviewed_missed_issues", "training_only": True},
                ))
                store.link_run_dataset(
                    training_run_id, review_dataset_id, role="reviewed_missed_issues",
                    connection=connection,
                    metadata={"training_only": True, "source_dataset": str(source_dir),
                              "source_yaml": str(source_yaml),
                              "image_count": int(source_record.get("images", 0) or 0),
                              "active_classes": list(source_record.get("active_classes") or [])},
                )
                linked_reviewed += 1
            else:
                source_dataset_id = store.register_dataset(
                    training_project["id"], source_dir.name or "Training source dataset", source_dir,
                    connection=connection,
                    taxonomy_profile=dataset_class_map.profile,
                    summary={"source_yaml": str(source_yaml),
                             "training_only": bool(source_record.get("training_only", False)),
                             "split": source_record.get("split"),
                             "active_classes": list(source_record.get("active_classes") or []),
                             "image_count": int(source_record.get("images", 0) or 0)},
                )
                store.link_run_dataset(
                    training_run_id, source_dataset_id, role="source",
                    connection=connection,
                    metadata={"source_yaml": str(source_yaml), "split": source_record.get("split"),
                              "active_classes": list(source_record.get("active_classes") or []),
                              "image_count": int(source_record.get("images", 0) or 0)},
                )
                linked_sources += 1
            source_metadata.append({"dataset": str(source_dir), "yaml": str(source_yaml),
                                    "reviewed_missed_issues": bool(source_record.get("reviewed_missed_issues")),
                                    "split": source_record.get("split")})

        if virtual_dataset_manifest:
            for negative_source in virtual_dataset_manifest.get("negative_sources") or []:
                if not isinstance(negative_source, dict) or not negative_source.get("folder"):
                    continue
                negative_dir = Path(str(negative_source["folder"])).expanduser().resolve()
                if not negative_dir.is_dir():
                    continue
                negative_dataset_id = store.register_dataset(
                    training_project["id"], negative_dir.name or "Negative Samples", negative_dir,
                    connection=connection,
                    taxonomy_profile=dataset_class_map.profile,
                    summary={"kind": "negative_samples", "category": negative_source.get("category"),
                             "image_count": int(negative_source.get("images", 0) or 0)},
                )
                store.link_run_dataset(
                    training_run_id, negative_dataset_id, role="negative_samples",
                    connection=connection,
                    metadata={"category": negative_source.get("category"),
                              "image_count": int(negative_source.get("images", 0) or 0)},
                )
                linked_negatives += 1
        return {"source_datasets_linked": linked_sources,
                "reviewed_missed_issue_sources_linked": linked_reviewed,
                "negative_sample_sources_linked": linked_negatives,
                "sources": source_metadata}

    is_seq_request = bool(getattr(request, "sequential_class_finetuning", False))
    update_training_snapshot(status="preparing", run_name=None, run_dir=None, metrics=None,
                             started_utc=None, ended_utc=None, error=None, cache_cleanup=None,
                             sequential_class_finetuning=is_seq_request)
    try:
        # New GUI clients submit the durable source parent, never a temporary
        # virtual_merge data.yaml. Older clients may still submit only the cached
        # YAML. If that cache has expired, reconstruct the parent from the source
        # records in the server-generated preparation summary and build a fresh merge.
        dataset_parent_value = str(request.dataset_parent or "").strip() or None
        data_yaml_value = str(request.data_yaml or "").strip() or None
        dataset_summary = request.prepared_dataset_summary or {}
        if dataset_parent_value and data_yaml_value:
            raise ValueError("Provide either the real dataset parent folder or a standalone data.yaml, not both")
        if not dataset_parent_value and not data_yaml_value:
            raise ValueError("Select the real source dataset parent folder and click Scan & prepare before training")
        if not dataset_parent_value and data_yaml_value:
            candidate_yaml = Path(data_yaml_value).expanduser().resolve()
            if not candidate_yaml.is_file():
                raise TrainingDataError(
                    f"Dataset YAML does not exist: {candidate_yaml}. If this was a prepared virtual merge, "
                    "rescan the original Datasets parent folder; the app cannot safely infer an unrelated "
                    "standalone YAML path."
                )

        all_saved_settings = settings.get()
        saved = all_saved_settings["TRAINING"]
        # Resolve omitted dimensions from the same width×height profile as inference.
        if request.imgsz_h is None or request.imgsz_w is None:
            profile = str(all_saved_settings.get("GENERAL", {}).get("TileProfile", "1024x1024"))
            try:
                profile_width, profile_height = (int(value) for value in profile.split("x", 1))
                if min(profile_width, profile_height) < 64:
                    raise ValueError("Tile dimensions must be at least 64 pixels")
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Invalid saved tile profile: {profile!r}") from exc
            request = request.model_copy(update={
                "imgsz_h": request.imgsz_h if request.imgsz_h is not None else profile_height,
                "imgsz_w": request.imgsz_w if request.imgsz_w is not None else profile_width,
            })

        auto_clear_dataset_cache = bool(
            all_saved_settings.get("PATHS", {}).get("AutoClearDatasetCacheAfterRun", True)
        )
        if request.params:
            from .settings import coerce

            for key, value in request.params.items():
                if key not in FIELDS["TRAINING"]:
                    raise SettingsError(f"Unknown training setting: {key}")
                saved[key] = coerce(FIELDS["TRAINING"][key], value)

        if dataset_parent_value:
            selected_parent = Path(dataset_parent_value).expanduser().resolve()
            cache_parent = (app_home / "cache" / "datasets").resolve()
            is_cache_path = False
            try:
                selected_parent.relative_to(cache_parent)
                is_cache_path = True
            except ValueError:
                pass
            if is_cache_path or selected_parent.name.casefold().startswith("virtual_merge_"):
                raise TrainingDataError(
                    "A temporary virtual_merge cache folder was selected as the dataset source. "
                    "Select the original Datasets parent folder (for example, Training Data\\Datasets) instead; "
                    "the app will generate a fresh virtual merge for this run."
                )
            dataset_parent_value = str(selected_parent)
            # The UI preview is disposable. Validate its path only for cleanup;
            # training always receives a fresh run-owned virtual dataset.
            if request.prepared_dataset_dir:
                try:
                    cache_root = app_home / "cache" / "datasets"
                    cache_root.mkdir(parents=True, exist_ok=True)
                    cache_root = cache_root.resolve(strict=True)
                    preview_dataset_dir = resolve_within_root(
                        cache_root, request.prepared_dataset_dir, label="Prepared preview dataset", must_exist=False
                    )
                    if preview_dataset_dir.parent != cache_root or not preview_dataset_dir.name.startswith("virtual_merge_"):
                        raise TrainingDataError("Prepared preview dataset path is outside the generated dataset cache")
                    if not preview_dataset_dir.exists():
                        preview_dataset_dir = None
                except PathBoundaryError as exc:
                    raise TrainingDataError("Prepared preview dataset path is invalid or outside the application cache") from exc
            include_reviewed = bool(
                request.include_reviewed_missed_issues
                or dataset_summary.get("reviewed_missed_issues_included", False)
            )
            review_yamls = []
            if include_reviewed:
                from .annotation import list_review_dataset_yamls
                review_root = app_home / "reviewed_missed_issues" / training_project["id"]
                tp_root = app_home / "reviewed_confirmed_positives" / training_project["id"]
                review_yamls = list_review_dataset_yamls(review_root) + list_review_dataset_yamls(tp_root)
                if not review_yamls:
                    raise TrainingDataError(
                        "Include Reviewed Feedback is enabled, but no reviewed confirmed-positive or missed-issue datasets are available. "
                        "Save or import reviewed feedback first, then scan the dataset again."
                    )
            from .config import canonical_class_entries
            from .training import IMAGE_EXTENSIONS, collect_replay_bank_yamls, discover_dataset_yamls, update_replay_bank
            canonical_names = [str(item["name"]) for item in canonical_class_entries()]
            replay_bank_stage = app_home / "cache" / "datasets" / f"replay_{training_job_id}"
            active_hashes: set[str] = set()
            src_count_est = 0
            tech_filter = str(getattr(request, "technology_filter", "all") or "all")
            replay_mix_frac = max(0.0, min(0.30, float(getattr(request, "replay_mix_fraction", 0.0) or 0.0)))
            needs_replay_scan = bool(
                (replay_mix_frac > 0.0 and str(getattr(request, "replay_source_dir", None) or "").strip())
            )
            replay_bank_dir = app_home / "replay_bank"
            has_replay_bank = replay_bank_dir.is_dir() and any(replay_bank_dir.glob("class_*/images/*"))
            candidate_imgs: list[Path] = []
            if has_replay_bank or needs_replay_scan:
                try:
                    from .training import _read_split_image_paths as _scan_split_paths
                    seen_cand_p: set[Path] = set()
                    scan_roots = [Path(dataset_parent_value)]
                    if request.validation_dataset_dir and str(request.validation_dataset_dir).strip():
                        val_r = Path(str(request.validation_dataset_dir)).expanduser()
                        if val_r.is_dir():
                            scan_roots.append(val_r)
                    for s_root in scan_roots:
                        for y_cand in discover_dataset_yamls(s_root):
                            for sp_k in ("train", "val"):
                                for sp_im in _scan_split_paths(y_cand, sp_k):
                                    if sp_im.is_file() and sp_im.suffix.lower() in IMAGE_EXTENSIONS and sp_im not in seen_cand_p:
                                        seen_cand_p.add(sp_im)
                                        candidate_imgs.append(sp_im)
                            img_folder = y_cand.parent / "images"
                            if img_folder.is_dir():
                                for img_p in img_folder.rglob("*"):
                                    if img_p.is_file() and img_p.suffix.lower() in IMAGE_EXTENSIONS and img_p not in seen_cand_p:
                                        seen_cand_p.add(img_p)
                                        candidate_imgs.append(img_p)
                    src_count_est = len(candidate_imgs)
                    if (has_replay_bank or needs_replay_scan) and candidate_imgs:
                        from concurrent.futures import ThreadPoolExecutor as _HashPool
                        def _short_sha(ip: Path) -> str:
                            h_obj = __import__("hashlib").sha256()
                            with ip.open("rb") as fh:
                                for chk in iter(lambda: fh.read(1024 * 1024), b""):
                                    h_obj.update(chk)
                            return h_obj.hexdigest()[:16]
                        with _HashPool(max_workers=min(8, max(1, os.cpu_count() or 4))) as _hp:
                            active_hashes.update(_hp.map(_short_sha, candidate_imgs))
                except Exception:
                    pass
            replay_yamls: list[Path] = []
            mix_yamls: list[Path] = []
            mix_stage_dir = app_home / "cache" / "datasets" / f"mix_{training_job_id}"
            try:
                bank_ratio = max(0.12, replay_mix_frac) if replay_mix_frac > 0.0 else 0.12
                bank_per_cls = max(3, int(round(24 * replay_mix_frac * 2))) if replay_mix_frac > 0.0 else 3
                replay_yamls = collect_replay_bank_yamls(
                    app_home / "replay_bank",
                    replay_bank_stage,
                    canonical_names,
                    exclude_sha256=active_hashes,
                    current_train_count=src_count_est,
                    technology_filter=tech_filter,
                    max_total_ratio=bank_ratio,
                    max_per_class_per_run=bank_per_cls,
                    seed=request.split_seed,
                )
                raw_replay_src = str(getattr(request, "replay_source_dir", None) or "").strip()
                if replay_mix_frac > 0.0 and raw_replay_src:
                    import hashlib as _mix_hashlib
                    import random as _mix_rng
                    import yaml as _mix_yaml
                    from .filesystem import is_link_or_reparse_point
                    from .training import (
                        _classes_in_label_file,
                        _image_label_path,
                        _read_split_image_paths,
                        _source_module_type,
                    )

                    raw_mix_path = Path(raw_replay_src).expanduser()
                    if is_link_or_reparse_point(raw_mix_path):
                        raise TrainingDataError("Replay source folder cannot be a symbolic link or reparse point.")
                    mix_src_root = raw_mix_path.resolve(strict=True)
                    if not mix_src_root.is_dir():
                        raise TrainingDataError(f"Replay source folder does not exist: {mix_src_root}")
                    primary_root = Path(dataset_parent_value).resolve()
                    if mix_src_root != primary_root:
                        excluded_paths: set[Path] = {p.resolve() for p in candidate_imgs}
                        for primary_y in discover_dataset_yamls(primary_root):
                            for sp_key in ("train", "val"):
                                excluded_paths.update(p.resolve() for p in _read_split_image_paths(primary_y, sp_key))
                        if request.validation_dataset_dir:
                            val_check_root = Path(str(request.validation_dataset_dir)).expanduser().resolve()
                            if val_check_root.is_dir():
                                for val_y in discover_dataset_yamls(val_check_root):
                                    for sp_key in ("train", "val"):
                                        excluded_paths.update(p.resolve() for p in _read_split_image_paths(val_y, sp_key))

                        def _img_short_sha(ip: Path) -> str:
                            digest = _mix_hashlib.sha256()
                            with ip.open("rb") as stream:
                                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                                    digest.update(chunk)
                            return digest.hexdigest()[:16]

                        if not active_hashes and candidate_imgs:
                            for c_img in candidate_imgs:
                                try:
                                    active_hashes.add(_img_short_sha(c_img))
                                except OSError:
                                    pass

                        mix_stage_dir.mkdir(parents=True, exist_ok=True)
                        cand_yamls = [
                            y for y in discover_dataset_yamls(mix_src_root)
                            if y.parent.resolve() != primary_root and primary_root not in y.resolve().parents
                        ]
                        for y_idx, y_item in enumerate(cand_yamls):
                            y_cfg = _safe_yaml_load(y_item)
                            src_mod_type = _source_module_type(y_cfg, y_item)
                            if tech_filter in {"crystalline_silicon", "thin_film"} and src_mod_type != tech_filter:
                                continue
                            raw_pool = _read_split_image_paths(y_item, "train")
                            imgs_pool: list[Path] = []
                            for im in raw_pool:
                                resolved_im = im.resolve()
                                if resolved_im in excluded_paths or not resolved_im.is_file():
                                    continue
                                if not _image_label_path(resolved_im).is_file() or not _classes_in_label_file(resolved_im):
                                    continue
                                try:
                                    im_sha = _img_short_sha(resolved_im)
                                except OSError:
                                    continue
                                if im_sha in active_hashes:
                                    continue
                                imgs_pool.append(resolved_im)
                            if not imgs_pool:
                                continue
                            pick_n = max(1, int(round(len(imgs_pool) * replay_mix_frac)))
                            picked = _mix_rng.Random(int(request.split_seed) + y_idx).sample(
                                imgs_pool, min(len(imgs_pool), pick_n)
                            )
                            excluded_paths.update(picked)
                            sub_d = mix_stage_dir / f"mix_{y_idx:03d}"
                            sub_d.mkdir(parents=True, exist_ok=True)
                            (sub_d / "train.txt").write_text(
                                "\n".join(ip.as_posix() for ip in picked) + "\n", encoding="utf-8"
                            )
                            (sub_d / "val.txt").write_text("", encoding="utf-8")
                            sub_yaml = sub_d / "data.yaml"
                            sub_cfg: dict[str, Any] = {
                                "path": str(sub_d),
                                "train": "train.txt",
                                "val": "val.txt",
                                "nc": len(canonical_names),
                                "names": {i: n for i, n in enumerate(canonical_names)},
                                "module_type": src_mod_type,
                                "training_only": True,
                            }
                            folder_cls_union: set[int] = set()
                            for full_im in raw_pool:
                                if full_im.is_file() and _image_label_path(full_im).is_file():
                                    folder_cls_union.update(_classes_in_label_file(full_im))
                            if isinstance(y_cfg.get("known_active_classes"), list):
                                for ka in y_cfg["known_active_classes"]:
                                    if isinstance(ka, int) and not isinstance(ka, bool) and 0 <= ka < len(canonical_names):
                                        folder_cls_union.add(ka)
                            if folder_cls_union:
                                sub_cfg["known_active_classes"] = sorted(folder_cls_union)
                            if y_cfg.get("known_absent_classes"):
                                sub_cfg["known_absent_classes"] = y_cfg["known_absent_classes"]
                            if y_cfg.get("remapped_absent_classes"):
                                sub_cfg["remapped_absent_classes"] = y_cfg["remapped_absent_classes"]
                            sub_yaml.write_text(_mix_yaml.safe_dump(sub_cfg, sort_keys=False), encoding="utf-8")
                            mix_yamls.append(sub_yaml)

                prepared = prepare_virtual_dataset(
                    dataset_parent_value,
                    app_home / "cache" / "datasets",
                    expected_dataset_yamls=request.expected_dataset_yamls,
                    validation_fraction=request.validation_fraction,
                    seed=request.split_seed,
                    split_strategy=request.split_strategy,
                    technology_filter=tech_filter,
                    validation_dataset_dir=request.validation_dataset_dir,
                    negative_samples=negative_sample_store().collect_images(),
                    training_only_yamls=[*review_yamls, *replay_yamls, *mix_yamls],
                )
            finally:
                shutil.rmtree(mix_stage_dir, ignore_errors=True)
                shutil.rmtree(replay_bank_stage, ignore_errors=True)
            prepared["reviewed_missed_issues_included"] = bool(review_yamls)
            prepared["reviewed_missed_issue_dataset_yamls"] = [str(path) for path in review_yamls]
            prepared["replay_bank_included"] = bool(replay_yamls)
            prepared["replay_mix_included"] = bool(mix_yamls)
            prepared["replay_mix_fraction"] = replay_mix_frac
            data_yaml = Path(prepared["data_yaml"]).resolve()
            try:
                update_replay_bank(app_home / "replay_bank", data_yaml, seed=request.split_seed)
            except Exception:
                logging.exception("Could not update persistent replay bank for %s", training_job_id)
            virtual_dataset_dir = Path(prepared["dataset_dir"]).resolve()
            dataset_summary = prepared
            # Persist the durable source parent and the job-owned cache path so
            # diagnostics/recovery never mistake the temporary YAML for source data.
            current_job = store.get_job(training_job_id) or {}
            job_progress = dict(current_job.get("progress") or {})
            job_progress.update({
                "dataset_source_parent": str(dataset_parent_value),
                "validation_dataset_dir": str(request.validation_dataset_dir) if request.validation_dataset_dir else None,
                "virtual_dataset_dir": str(virtual_dataset_dir),
                "virtual_dataset_yaml": str(data_yaml),
                "virtual_dataset_owner_job_id": training_job_id,
            })
            store.update_job(training_job_id, progress=job_progress,
                             phase="dataset_prepared",
                             message="Fresh virtual training dataset prepared from the selected source folder.")
        else:
            data_yaml = Path(str(data_yaml_value)).expanduser().resolve()
            if not data_yaml.is_file():
                raise TrainingDataError(
                    f"Standalone dataset YAML does not exist: {data_yaml}. Browse to the original data.yaml or select its dataset parent folder."
                )
            dataset_summary = dataset_summary or {"data_yaml": str(data_yaml), "virtual_merge": False}
            if request.prepared_dataset_dir:
                # Legacy prepared cache path remains supported only while it exists.
                try:
                    cache_root = resolve_within_root(
                        app_home, Path("cache") / "datasets", label="Dataset cache root", must_exist=True
                    )
                    candidate_dir = resolve_within_root(
                        cache_root, request.prepared_dataset_dir, label="Prepared dataset path", must_exist=True
                    )
                    data_yaml = resolve_within_root(
                        candidate_dir, data_yaml, label="Prepared dataset YAML", must_exist=True
                    )
                except PathBoundaryError as exc:
                    raise TrainingDataError(
                        "Prepared virtual dataset cache has expired or is outside the application cache. "
                        "Select the real dataset parent folder and scan again."
                    ) from exc
                if candidate_dir.parent != cache_root or not candidate_dir.name.startswith("virtual_merge_") or not candidate_dir.is_dir() or not data_yaml.is_file():
                    raise TrainingDataError("Prepared virtual dataset cache has expired or is invalid; select the real dataset parent and scan again")
                virtual_dataset_dir = candidate_dir
                dataset_summary.update({"virtual_merge": True, "dataset_dir": str(candidate_dir),
                                        "data_yaml": str(data_yaml), "positive_source_images_copied": False})
            else:
                # Older callers sometimes sent only the temporary data.yaml, without
                # the parent directory field. Recognize an extant app-owned cache so
                # its manifest/lineage and run-scoped cleanup are still applied.
                try:
                    cache_root = app_home / "cache" / "datasets"
                    cache_root.mkdir(parents=True, exist_ok=True)
                    cache_root = cache_root.resolve(strict=True)
                    cached_yaml = resolve_within_root(
                        cache_root, data_yaml, label="Legacy virtual dataset YAML", must_exist=True
                    )
                    if (cached_yaml.name.casefold() == "data.yaml"
                            and cached_yaml.parent.parent == cache_root
                            and cached_yaml.parent.name.startswith("virtual_merge_")):
                        virtual_dataset_dir = cached_yaml.parent
                        dataset_summary.update({"virtual_merge": True,
                                                 "dataset_dir": str(virtual_dataset_dir),
                                                 "data_yaml": str(cached_yaml),
                                                 "positive_source_images_copied": False})
                        data_yaml = cached_yaml
                except PathBoundaryError:
                    # External standalone YAMLs without a supervision_manifest are auto-prepared via prepare_virtual_dataset
                    # so single-folder datasets still get folder-level supervision masks and a disjoint train/val split.
                    raw_ext_cfg = _safe_yaml_load(data_yaml)
                    if isinstance(raw_ext_cfg, dict) and not raw_ext_cfg.get("supervision_manifest"):
                        prep_ext = prepare_virtual_dataset(
                            data_yaml.parent,
                            app_home / "cache" / "datasets",
                            expected_dataset_yamls=[str(data_yaml)],
                            validation_fraction=request.validation_fraction,
                            seed=request.split_seed,
                            split_strategy=request.split_strategy,
                            technology_filter=str(getattr(request, "technology_filter", "all") or "all"),
                            validation_dataset_dir=request.validation_dataset_dir,
                            negative_samples=negative_sample_store().collect_images(),
                        )
                        data_yaml = Path(prep_ext["data_yaml"]).resolve()
                        virtual_dataset_dir = Path(prep_ext["dataset_dir"]).resolve()
                        dataset_summary = prep_ext

        # Record a real split only for application-prepared virtual datasets; an external YAML
        # may define its own split and must not be mislabeled as image-level or source-folder.
        split_strategy_used = (
            str(dataset_summary.get("split_strategy", request.split_strategy))
            if dataset_summary.get("virtual_merge") else "external_data_yaml"
        )

        # The virtual dataset manifest is server-generated and stored beside the
        # validated cached data.yaml. Use it as the source of truth for lineage;
        # never trust a source-folder list supplied by the browser.
        if virtual_dataset_dir is not None:
            manifest_path = resolve_within_root(
                virtual_dataset_dir, "dataset_manifest.json",
                label="Prepared dataset manifest", must_exist=True,
            )
            if manifest_path.is_symlink() or not manifest_path.is_file():
                raise TrainingDataError("Prepared virtual dataset manifest is missing or unsafe; scan the dataset again.")
            try:
                virtual_dataset_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise TrainingDataError(f"Prepared virtual dataset manifest is invalid: {exc}") from exc
            if not isinstance(virtual_dataset_manifest, dict) or not isinstance(virtual_dataset_manifest.get("sources"), list):
                raise TrainingDataError("Prepared virtual dataset manifest has no valid source lineage list.")
            lineage_source_records = [item for item in virtual_dataset_manifest["sources"] if isinstance(item, dict)]
            review_root = (app_home / "reviewed_missed_issues" / training_project["id"]).resolve()
            replay_cache_root = (app_home / "cache" / "datasets").resolve()
            for source_record in lineage_source_records:
                source_dir = Path(str(source_record.get("dataset") or "")).expanduser().resolve()
                source_yaml = Path(str(source_record.get("yaml") or "")).expanduser().resolve()
                is_ephemeral_replay = replay_cache_root in source_dir.parents and source_dir.name.startswith(("replay_", "mix_"))
                if is_ephemeral_replay:
                    continue
                if not source_dir.is_dir() or not source_yaml.is_file():
                    raise TrainingDataError(
                        f"A source dataset referenced by the prepared manifest is missing: {source_record.get('dataset')}"
                    )
                try:
                    source_yaml.relative_to(source_dir)
                except ValueError as exc:
                    raise TrainingDataError("A source dataset YAML points outside its source dataset folder.") from exc
                if source_record.get("reviewed_missed_issues"):
                    if not source_record.get("training_only"):
                        raise TrainingDataError("Reviewed Missed Issues must remain training-only and cannot enter validation.")
                    try:
                        source_dir.relative_to(review_root)
                    except ValueError as exc:
                        raise TrainingDataError("Reviewed Missed Issues source path is outside this project's reviewed dataset folder.") from exc
            dataset_summary = {
                **dataset_summary,
                "sources": lineage_source_records,
                "reviewed_missed_issues_included": any(bool(item.get("reviewed_missed_issues")) for item in lineage_source_records),
                "reviewed_missed_issues_images": int(virtual_dataset_manifest.get("reviewed_missed_issues_images", 0) or 0),
                "negative_sources": list(virtual_dataset_manifest.get("negative_sources") or []),
            }

        # The model output width and class semantics must exactly match the dataset YAML.
        # Never silently train a 4-class model against the full 41-class QC taxonomy.
        dataset_config = _safe_yaml_load(data_yaml)
        if not dataset_summary.get("training_gsd"):
            from .gsd import load_dataset_gsd, summarize_training_gsd
            standalone_gsd = load_dataset_gsd(data_yaml, dataset_config)
            if standalone_gsd:
                dataset_summary["training_gsd"] = summarize_training_gsd([
                    {"dataset_dir": data_yaml.parent, "yaml_path": data_yaml, "gsd": standalone_gsd}
                ])
        dataset_class_names = _class_names(dataset_config, data_yaml)
        validate_class_names(dataset_class_names, source=f"dataset YAML {data_yaml}")
        dataset_class_map = class_map_from_names(dataset_class_names)

        over = training_overrides(saved)
        # Preserve the resolved device even when Resume replaces the ordinary
        # Ultralytics overrides with its checkpoint-resume argument.
        training_device = over.get("device", "cpu")
        # Fail before training begins if the selected CUDA backend lacks native NMS.
        if _is_cuda_training_device(training_device, True):
            try:
                import torch
                import torchvision
                if not torch.cuda.is_available():
                    raise RuntimeError("CUDA is unavailable")
                index = _cuda_device_index(training_device, torch.cuda.current_device())
                device = torch.device(f"cuda:{index}")
                boxes = torch.tensor([[0., 0., 2., 2.]], device=device)
                scores = torch.tensor([0.9], device=device)
                if torchvision.ops.nms(boxes, scores, 0.5).tolist() != [0]:
                    raise RuntimeError("Unexpected CUDA NMS result")
            except Exception as exc:
                raise YOLO26OBBError(
                    "CUDA TorchVision NMS is unavailable. Close SolarPV and run "
                    "Install_Training_Components.bat to repair the GPU dependencies."
                ) from exc
        effective_workers = resolve_training_workers(saved, training_device)
        variant = request.variant or saved["Variant"]
        from .yolo26_obb import SUPPORTED_VARIANTS
        if variant not in SUPPORTED_VARIANTS:
            raise YOLO26OBBError(
                f"Unsupported model variant {variant!r}. Choose one of: {', '.join(SUPPORTED_VARIANTS)}."
            )
        epochs = request.epochs or int(over.get("epochs", saved["Epochs"]))
        batch = request.batch or int(over.get("batch", saved["Batch"]))
        # Auto workers must fit at least one queued batch per worker in host RAM.
        # Reserve half the input budget for validation and other loader buffers.
        if saved.get("AutoWorkers", True) and effective_workers > 0:
            from .training_performance import available_host_memory_bytes
            available_ram = available_host_memory_bytes()
            if available_ram is not None:
                queue_budget = min(1024**3, max(0, available_ram // 20))
                batch_bytes = max(1, batch * request.imgsz_h * request.imgsz_w * 6)
                effective_workers = min(effective_workers, queue_budget // batch_bytes)
        if os.name == "nt" and max(int(request.imgsz_h or 640), int(request.imgsz_w or 640)) >= 960:
            effective_workers = min(int(effective_workers), 2)
        over.pop("epochs", None)
        over.pop("batch", None)

        runs_dir = resolve_configured_runs_dir(saved["RunsDir"])
        runs_dir.mkdir(parents=True, exist_ok=True)
        base_name = re.sub(r"[^A-Za-z0-9._-]+", "_", str(saved["RunName"] or "pv_yolo26m_obb"))
        if base_name == "pv_yolo26m_obb":
            base_name = f"pv_{variant.replace('-', '_')}"
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        resume_dir: Path | None = None
        if saved["ResumeFromLast"]:
            candidates = [
                item for item in runs_dir.iterdir()
                if item.is_dir() and (item.name == base_name or item.name.startswith(f"{base_name}_"))
                and (item / "weights" / "last.pt").is_file()
            ]
            if not candidates:
                raise YOLO26OBBError(
                    f"Cannot resume: no run beginning '{base_name}' with weights/last.pt was found in {runs_dir}"
                )
            resume_dir = max(candidates, key=lambda item: item.stat().st_mtime)
            run_name = resume_dir.name
        else:
            run_name = f"{base_name}_{stamp}"
        run_dir = runs_dir / run_name
        log_dir = app_home / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"training_{run_name}_{stamp}.log"
        configured_deterministic = bool(saved.get("Deterministic", False))
        checkpoint_deterministic = _checkpoint_deterministic_setting(resume_dir)
        effective_deterministic = (
            checkpoint_deterministic if checkpoint_deterministic is not None else configured_deterministic
        )
        deterministic_source = (
            "resume_checkpoint" if checkpoint_deterministic is not None
            else "settings" if resume_dir is None
            else "settings_fallback_checkpoint_args_unavailable"
        )

        configured_seed = int(over.get("seed", 42))
        weights = None
        if resume_dir is not None:
            weights = resume_dir / "weights" / "last.pt"
            over = {"resume": True}
        elif saved["FineTune"]:
            if not saved["BaseModel"]:
                raise YOLO26OBBError("Fine-tune is on but no Base model weights file is set")
            weights = saved["BaseModel"]

        if resume_dir is None and bool(getattr(request, "thermal_aug", False)):
            over.setdefault("hsv_h", 0.0)
            over.setdefault("hsv_s", 0.15)
            over.setdefault("degrees", 0.0)
            over.setdefault("flipud", 0.0)

        resumed_meta: dict[str, Any] = {}
        if resume_dir is not None and (resume_dir / "run_metadata.json").is_file():
            try:
                resumed_meta = json.loads((resume_dir / "run_metadata.json").read_text(encoding="utf-8"))
            except Exception:
                resumed_meta = {}
        eff_se = bool(getattr(request, "se_attention", False)) or bool(resumed_meta.get("se_attention", False))
        eff_nwd = bool(getattr(request, "nwd_loss", False)) or bool(resumed_meta.get("nwd_loss", False))
        eff_inc = bool(getattr(request, "incomplete_label_ignore", False)) or bool(
            resumed_meta.get("incomplete_label_ignore", False)
        )
        eff_warmup = _effective_ignore_warmup(getattr(request, "incomplete_label_warmup_epochs", None), resumed_meta)
        eff_freeze_bn = bool(getattr(request, "freeze_bn_stats", False)) or bool(
            resumed_meta.get("freeze_bn_stats", False)
        )
        cfg = YOLO26OBBConfig(
            device=training_device,
            variant=variant,
            imgsz=(request.imgsz_h, request.imgsz_w),
            rect=bool(saved["Rect"]),
            seed=configured_seed,
            se_attention=eff_se,
            nwd_loss=eff_nwd,
            incomplete_label_ignore=eff_inc,
            incomplete_label_warmup_epochs=eff_warmup,
            freeze_bn_stats=eff_freeze_bn,
        )
        adapter = YOLO26OBBAdapter(
            cfg,
            class_map=dataset_class_map,
            model_yaml_dir=app_home / "cache" / "model_yamls",
        )
        adapter.build_model(
            weights=weights,
            allow_legacy_finetune=bool(saved['FineTune']) and resume_dir is None,
            strict_variant=bool(request.variant and resume_dir is None),
        )
        if weights is not None and adapter.config.variant != variant:
            variant = adapter.config.variant
            cfg = adapter.config
        if weights is not None:
            checkpoint_names = adapter.class_names
            if checkpoint_names != dataset_class_names:
                from .config import DEFAULT_CLASSES_PATH, load_class_map, canonical_class_entries
                legacy_map = load_class_map(DEFAULT_CLASSES_PATH.with_name("classes_v1.json"))
                legacy_names = [legacy_map.model_by_index[i]["name"] for i in range(len(legacy_map.model_by_index))]
                current_names = [item["name"] for item in canonical_class_entries()]
                if list(checkpoint_names) != legacy_names or list(dataset_class_names) != current_names:
                    raise YOLO26OBBError("Selected checkpoint has an incompatible class mapping.")
                if resume_dir is not None:
                    raise YOLO26OBBError(
                        "This checkpoint uses the previous Clip Boundary taxonomy. "
                        "Select FineTune with these weights instead of ResumeFromLast to train Combiner Box Offline."
                    )
                # Same 41 output indices: transfer weights into a fresh training run.
                # Ultralytics assigns dataset names when constructing the training model.
        over.pop("rect", None)
        over.pop("seed", None)
        over.pop("amp", None)
        over.pop("workers", None)

        root_logger = logging.getLogger()
        file_handler = logging.FileHandler(log_path, encoding="utf-8")
        file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root_logger.addHandler(file_handler)
        started_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
        hardware_metadata: dict[str, Any] = {}
        try:
            import torch
            hardware_metadata["torch_version"] = str(torch.__version__)
            hardware_metadata["cuda_runtime_version"] = str(torch.version.cuda or "")
            hardware_metadata["cuda_available"] = bool(torch.cuda.is_available())
            if _is_cuda_training_device(training_device, bool(torch.cuda.is_available())):
                device_index = _cuda_device_index(training_device, torch.cuda.current_device())
                properties = torch.cuda.get_device_properties(device_index)
                hardware_metadata.update({
                    "gpu_name": str(properties.name),
                    "gpu_total_memory_bytes": int(properties.total_memory),
                    "gpu_compute_capability": f"{properties.major}.{properties.minor}",
                })
        except Exception as hardware_exc:
            hardware_metadata["hardware_probe_error"] = str(hardware_exc)[:400]

        initial_metadata = {
            **hardware_metadata,
            "run_name": run_name, "variant": variant, "started_utc": started_utc,
            "data_yaml": str(data_yaml.resolve()), "dataset_parent": str(dataset_parent_value or ""),
            "dataset": dataset_summary,
            "training_gsd": dataset_summary.get("training_gsd"),
            "epochs_requested": epochs, "batch": batch,
            "optimizer_requested": str(over.get("optimizer", saved.get("Optimizer", "auto"))),
            "training_device": str(training_device),
            "amp_enabled": bool(saved.get("AMP", False)),
            "workers_effective": int(effective_workers),
            "workers_auto": bool(saved.get("AutoWorkers", True)),
            "workers_manual_setting": int(saved.get("Workers", 0) or 0),
            "deterministic": effective_deterministic,
            "deterministic_setting": configured_deterministic,
            "deterministic_source": deterministic_source,
            "deterministic_cuda_performance_note": None,
            "cache_setting": str(saved.get("Cache", "False")),
            "split_strategy": split_strategy_used,
            "technology_filter": str(getattr(request, "technology_filter", "all") or "all"),
            "se_attention": eff_se,
            "nwd_loss": eff_nwd,
            "incomplete_label_ignore": eff_inc,
            "incomplete_label_warmup_epochs": eff_warmup,
            "freeze_bn_stats": eff_freeze_bn,
            "replay_mix_fraction": max(0.0, min(0.30, float(getattr(request, "replay_mix_fraction", 0.0) or 0.0))),
            "thermal_aug": bool(getattr(request, "thermal_aug", False)),
            "sequential_class_finetuning": bool(getattr(request, "sequential_class_finetuning", False)),
            "focus_classes": (sorted({int(c) for c in request.focus_classes}) if getattr(request, "focus_classes", None) else None),
            "log_file": log_path.name,
            "image_size_hw": [request.imgsz_h, request.imgsz_w],
            "class_map_hash": dataset_class_map.hash,
            "class_map_schema_version": dataset_class_map.schema_version,
            "class_map_profile": dataset_class_map.profile,
            "num_classes": len(dataset_class_map.model_by_index),
            "run_dir": str(run_dir.resolve()),
            "install_folder": str(app_home), "status": "running",
        }
        cuda_training = _is_cuda_training_device(
            training_device, bool(hardware_metadata.get("cuda_available", False))
        )
        if cuda_training and effective_deterministic:
            if resume_dir is not None and checkpoint_deterministic is True:
                performance_note = (
                    "The resumed checkpoint was created with deterministic=True. Ultralytics 8.4.231 "
                    "restores that checkpoint setting and does not allow deterministic to be changed by "
                    "resume overrides. Start a new run from checkpoint weights to switch to faster "
                    "non-deterministic CUDA kernels."
                )
            else:
                performance_note = (
                    "Deterministic CUDA algorithms are enabled and can reduce throughput. Disable "
                    "Deterministic in Training Parameters when exact run-to-run reproducibility is not required."
                )
            initial_metadata["deterministic_cuda_performance_note"] = performance_note
            logging.getLogger(__name__).warning(performance_note)
        run_dir.mkdir(parents=True, exist_ok=True)
        from .training_preflight import run_production_training_preflight
        pf_rec = run_production_training_preflight(app_home=app_home, data_yaml=data_yaml, variant=variant, requested_device=str(training_device), split_strategy=split_strategy_used, technology_filter=str(getattr(request, "technology_filter", "all") or "all"), base_weights=weights)
        _write_run_metadata(run_dir / "preflight_receipt.json", pf_rec)
        if pf_rec.get("overall_status") == "FAIL":
            raise TrainingDataError("Production training preflight gate failed: " + "; ".join(f"{g['gate']}: {g['detail']}" for g in pf_rec.get("gates", []) if g.get("status") == "FAIL"))
        initial_metadata["preflight_receipt_sha256"] = pf_rec.get("receipt_sha256")
        _write_run_metadata(run_dir / "run_metadata.json", initial_metadata)
        update_training_snapshot(
            status="running", run_name=run_name, run_dir=str(run_dir.resolve()),
            started_utc=started_utc, ended_utc=None, error=None,
            epochs_requested=epochs, variant=variant,
            sequential_class_finetuning=bool(getattr(request, "sequential_class_finetuning", False) and resume_dir is None),
            auto_clear_dataset_cache=auto_clear_dataset_cache, cache_cleanup=None,
        )
        def publish_training_pause_state(state: str) -> None:
            """Persist cooperative pause acknowledgement from the worker process."""
            try:
                current_job = store.get_job_status(training_job_id)
                if not current_job or current_job.get("status") not in {"queued", "running"}:
                    return
                progress = dict(current_job.get("progress") or {})
                progress.update({
                    "pause_state": state,
                    "pause_updated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                })
                if state == "paused":
                    phase, message = "paused", "Training is paused safely between batches."
                elif state == "running":
                    phase, message = "training", "Training resumed after the pause request."
                elif state == "cancelling":
                    phase, message = "cancelling", "Cancellation requested while training was paused."
                else:
                    phase, message = "training_control_error", "A training control signal became unsafe; stopping this run."
                store.update_job(training_job_id, phase=phase, message=message, progress=progress)
                update_training_snapshot(status=("paused" if state == "paused" else "running"),
                                         pause_state=state)
            except Exception:
                logging.exception("Could not persist training pause state %s for %s", state, training_job_id)

        def _handle_cancellation() -> dict[str, Any]:
            ended_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
            try:
                partial_metrics = read_run_metrics(run_dir)
            except Exception:
                partial_metrics = None
            cache_cleanup = cleanup_virtual_dataset_cache()
            cancelled_metadata = {**initial_metadata, "ended_utc": ended_utc, "status": "cancelled",
                                  "cancellation_requested": True, "partial_metrics_available": bool(partial_metrics)}
            _write_run_metadata(run_dir / "run_metadata.json", cancelled_metadata)
            dataset_record_path = request.dataset_parent or str(data_yaml)
            with store.transaction() as connection:
                dataset_id = store.register_dataset(
                    training_project["id"], Path(dataset_record_path).name or "Training dataset",
                    dataset_record_path, connection=connection, taxonomy_profile=dataset_class_map.profile,
                    summary={**dataset_summary, "class_count": len(dataset_class_map.model_by_index),
                             "class_map_hash": dataset_class_map.hash, "split_strategy": split_strategy_used},
                )
                store.link_run_dataset(training_run_id, dataset_id, role="training",
                                       connection=connection,
                                       metadata={"split_strategy": split_strategy_used,
                                                 "cancelled": True, "data_yaml": str(data_yaml)})
                dataset_lineage = persist_training_dataset_lineage(connection)
                cancelled_result = {"status": "cancelled", "run_name": run_name,
                                    "run_dir": str(run_dir.resolve()), "dataset_id": dataset_id,
                                    "partial_metrics": partial_metrics, "cache_cleanup": cache_cleanup,
                                    "dataset_lineage": dataset_lineage,
                                    "cancellation_requested": True}
                store.update_job(training_job_id, status="cancelled", phase="cancelled",
                                 message="Training stopped at a safe batch/epoch boundary.",
                                 result=cancelled_result, connection=connection)
            update_training_snapshot(status="cancelled", run_name=run_name, run_dir=str(run_dir.resolve()),
                                     ended_utc=ended_utc, metrics=partial_metrics,
                                     cache_cleanup=cache_cleanup, error=None)
            return {**cancelled_result, "job_id": training_job_id, "run_id": training_run_id,
                    "project_id": training_project["id"], "started_utc": started_utc,
                    "ended_utc": ended_utc}

        try:
            with log_path.open("a", encoding="utf-8") as log_handle, redirect_stdout(log_handle), redirect_stderr(log_handle):
                if getattr(request, "sequential_class_finetuning", False) and resume_dir is None:
                    from .training import discover_present_classes_in_dataset, stage_class_virtual_dataset

                    from .module_types import ALL_STAGE1_REMAPPED_SOURCE_CLASSES, MODULE_TYPE_EXCLUDED_CLASS_NAMES
                    raw_present = discover_present_classes_in_dataset(data_yaml)
                    t_excl = MODULE_TYPE_EXCLUDED_CLASS_NAMES.get(tech_filter, frozenset()) if tech_filter in {"crystalline_silicon", "thin_film"} else frozenset()
                    present_classes = [
                        c for c in raw_present
                        if 0 <= int(c) < len(dataset_class_names)
                        and dataset_class_names[int(c)] not in ALL_STAGE1_REMAPPED_SOURCE_CLASSES
                        and dataset_class_names[int(c)] not in t_excl
                    ] or raw_present
                    if getattr(request, "focus_classes", None):
                        from .module_types import consolidate_focus_class_indices
                        norm_focus = consolidate_focus_class_indices(
                            [int(c) for c in request.focus_classes],
                            str(getattr(request, "technology_filter", "all") or "all"),
                            consolidate=True,
                        ) or []
                        focus_set = {int(c) for c in norm_focus if 0 <= int(c) < len(dataset_class_names)}
                        present_classes = [c for c in present_classes if c in focus_set]
                    if not present_classes:
                        raise TrainingDataError("Sequential per-class fine-tuning found no labelled classes in the training dataset.")
                    replay_frac = max(0.15, float(getattr(request, "focus_replay_fraction", 0.15) or 0.15))
                    current_weights = weights
                    total_stages = len(present_classes) + 1  # +1 for mandatory all-class consolidation pass
                    stage_cache_root = app_home / "cache" / "datasets" / f"seq_{training_job_id}"
                    last_stage_dir: Path | None = None
                    try:
                        for stage_idx, cls_idx in enumerate(present_classes, start=1):
                            cancel_file_value = worker_context.get("cancel_file")
                            if cancel_file_value and Path(cancel_file_value).is_file():
                                break
                            stage_info = stage_class_virtual_dataset(
                                data_yaml,
                                cls_idx,
                                stage_cache_root / f"stage_{stage_idx:02d}_cls_{cls_idx}",
                                replay_fraction=replay_frac,
                                seed=configured_seed + stage_idx,
                            )
                            stage_msg = f"Stage {stage_idx}/{total_stages}: {stage_info['target_class_name']} (class {cls_idx}, {stage_info['focus_train_count']} focus + {stage_info['replay_train_count']} replay)"
                            store.update_job(
                                training_job_id,
                                phase="training",
                                message=stage_msg,
                            )
                            update_training_snapshot(
                                status="running",
                                phase="training",
                                message=stage_msg,
                                run_name=run_name,
                                run_dir=str(run_dir.resolve()),
                            )
                            stage_name = f"{run_name}/stage_{stage_idx:02d}_cls_{cls_idx}"
                            stage_dir = runs_dir / stage_name
                            stage_dir.mkdir(parents=True, exist_ok=True)
                            adapter.build_model(
                                weights=current_weights,
                                allow_legacy_finetune=bool(saved["FineTune"]) and stage_idx == 1,
                                strict_variant=bool(request.variant),
                            )
                            adapter.train(
                                Path(stage_info["data_yaml"]),
                                epochs=epochs,
                                batch=batch,
                                project=str(runs_dir),
                                name=stage_name,
                                exist_ok=True,
                                **over,
                                amp=bool(saved.get("AMP", False)),
                                workers=effective_workers,
                                cancel_file=worker_context.get("cancel_file"),
                                pause_file=worker_context.get("pause_file"),
                                on_pause_state=publish_training_pause_state,
                                mirror_metrics_dir=run_dir,
                                stage_info={
                                    "index": stage_idx,
                                    "total": total_stages,
                                    "class_index": int(cls_idx),
                                    "label": str(stage_info["target_class_name"]),
                                },
                            )
                            best_candidate = stage_dir / "weights" / "best.pt"
                            last_candidate = stage_dir / "weights" / "last.pt"
                            if best_candidate.is_file():
                                current_weights = best_candidate
                            elif last_candidate.is_file():
                                current_weights = last_candidate
                            last_stage_dir = stage_dir

                        cancel_file_value = worker_context.get("cancel_file")
                        if not (cancel_file_value and Path(cancel_file_value).is_file()):
                            # Mandatory all-class consolidation pass so earlier classes stay sharp.
                            consolidation_epochs = max(1, min(epochs, max(1, epochs // 3)))
                            consolidation_msg = f"Stage {total_stages}/{total_stages}: All-class consolidation pass ({consolidation_epochs} epoch(s))"
                            store.update_job(
                                training_job_id,
                                phase="training",
                                message=consolidation_msg,
                            )
                            update_training_snapshot(
                                status="running",
                                phase="training",
                                message=consolidation_msg,
                                run_name=run_name,
                                run_dir=str(run_dir.resolve()),
                            )
                            final_name = f"{run_name}/stage_final_consolidation"
                            final_dir = runs_dir / final_name
                            final_dir.mkdir(parents=True, exist_ok=True)
                            adapter.build_model(
                                weights=current_weights,
                                allow_legacy_finetune=False,
                                strict_variant=bool(request.variant),
                            )
                            adapter.train(
                                data_yaml,
                                epochs=consolidation_epochs,
                                batch=batch,
                                project=str(runs_dir),
                                name=final_name,
                                exist_ok=True,
                                **over,
                                amp=bool(saved.get("AMP", False)),
                                workers=effective_workers,
                                cancel_file=worker_context.get("cancel_file"),
                                pause_file=worker_context.get("pause_file"),
                                on_pause_state=publish_training_pause_state,
                                mirror_metrics_dir=run_dir,
                                stage_info={
                                    "index": total_stages,
                                    "total": total_stages,
                                    "class_index": -1,
                                    "label": "All-class consolidation",
                                },
                            )
                            last_stage_dir = final_dir

                        if last_stage_dir is not None and (last_stage_dir / "weights").is_dir():
                            (run_dir / "weights").mkdir(parents=True, exist_ok=True)
                            for wf in ("best.pt", "last.pt"):
                                src_w = last_stage_dir / "weights" / wf
                                if src_w.is_file():
                                    shutil.copy2(src_w, run_dir / "weights" / wf)
                            for artifact_item in last_stage_dir.iterdir():
                                if (
                                    artifact_item.is_file()
                                    and not artifact_item.is_symlink()
                                    and artifact_item.name != "run_metadata.json"
                                    and artifact_item.suffix.lower() in {".csv", ".json", ".yaml", ".png", ".jpg"}
                                ):
                                    shutil.copy2(artifact_item, run_dir / artifact_item.name)
                    finally:
                        shutil.rmtree(stage_cache_root, ignore_errors=True)
                else:
                    adapter.train(
                        data_yaml,
                        epochs=epochs,
                        batch=batch,
                        project=str(runs_dir),
                        name=run_name,
                        # run_name contains microseconds and run_dir is pre-created for live metadata.
                        # exist_ok=True keeps Ultralytics writing to the exact directory polled by the API.
                        exist_ok=True,
                        **over,
                        amp=bool(saved.get("AMP", False)),
                        workers=effective_workers,
                        cancel_file=worker_context.get("cancel_file"),
                        pause_file=worker_context.get("pause_file"),
                        on_pause_state=publish_training_pause_state,
                        mirror_metrics_dir=run_dir,
                    )
        finally:
            try:
                root_logger.removeHandler(file_handler)
                file_handler.close()
            except Exception:
                pass
        if log_path.is_file():
            shutil.copy2(log_path, run_dir / "training.log")
        cancel_file_value = worker_context.get("cancel_file")
        cancellation_requested = bool(cancel_file_value and Path(cancel_file_value).is_file())
        if cancellation_requested:
            return _handle_cancellation()
        trainer = getattr(adapter.model, "trainer", None)
        optimizer_object = getattr(trainer, "optimizer", None)
        # Ultralytics keeps args.optimizer as the requested value (often "auto").
        # Record the actual instantiated optimizer class instead, including Auto resolution.
        actual_optimizer = (
            type(optimizer_object).__name__
            if optimizer_object is not None
            else str(over.get("optimizer", saved.get("Optimizer", "auto")))
        )
        best_weights = run_dir / "weights" / "best.pt"
        last_weights = run_dir / "weights" / "last.pt"
        # A successful run must produce a nonempty checkpoint.
        def usable_checkpoint(path: Path) -> bool:
            return path.is_file() and not path.is_symlink() and path.stat().st_size > 0

        selected_weights = next((p for p in (best_weights, last_weights) if usable_checkpoint(p)), None)
        if selected_weights is None:
            raise RuntimeError("Training returned without a nonempty best.pt or last.pt checkpoint.")
        models_dir = app_home / "models"
        models_dir.mkdir(parents=True, exist_ok=True)
        model_target = models_dir / f"{run_name}_{selected_weights.stem}.pt"
        # Stage on the destination filesystem; publish only a complete checkpoint.
        fd, staged_name = tempfile.mkstemp(prefix=".checkpoint-", suffix=".tmp", dir=models_dir)
        os.close(fd)
        staged_model = Path(staged_name)
        try:
            shutil.copy2(selected_weights, staged_model)
            os.replace(staged_model, model_target)
        finally:
            staged_model.unlink(missing_ok=True)
        model_copy = str(model_target.resolve())
        metadata = {
            **initial_metadata,
            "status": "completed",
            "model_config_yaml": str(adapter.generated_yaml_path) if adapter.generated_yaml_path else None,
            "optimizer_resolved": actual_optimizer,
            "model_copy": model_copy,
        }
        metrics = read_run_metrics(run_dir)
        cache_cleanup = cleanup_virtual_dataset_cache()
        run_bundle_zip: dict[str, Any] | None = None
        try:
            from .training_preflight import create_training_run_bundle_zip
            _write_run_metadata(run_dir / "run_metadata.json", metadata)
            run_bundle_zip = create_training_run_bundle_zip(run_dir, include_weights=True)
            metadata["bundle_zip"] = run_bundle_zip
        except Exception:
            logging.debug("Training run bundle ZIP generation skipped safely", exc_info=True)
        ended_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
        model_artifact = Path(model_copy)
        precomputed_model_sha256 = store._file_sha256(model_artifact)
        # Commit model, dataset lineage and terminal job state together.
        with store.transaction() as connection:
            dataset_record_path = request.dataset_parent or str(data_yaml)
            dataset_id = store.register_dataset(
                training_project["id"], Path(dataset_record_path).name or "Training dataset",
                dataset_record_path, connection=connection, taxonomy_profile=dataset_class_map.profile,
                summary={**dataset_summary, "class_count": len(dataset_class_map.model_by_index),
                         "class_map_hash": dataset_class_map.hash,
                         "split_strategy": split_strategy_used},
            )
            store.link_run_dataset(
                training_run_id, dataset_id, role="training",
                connection=connection,
                metadata={"split_strategy": split_strategy_used,
                          "class_map_hash": dataset_class_map.hash,
                          "data_yaml": str(Path(data_yaml).resolve())},
            )
            dataset_lineage = persist_training_dataset_lineage(connection)
            model_id = store.register_model_version(
                training_project["id"], model_artifact.stem, model_artifact,
                connection=connection,
                sha256=precomputed_model_sha256,
                framework="ultralytics-yolo26-obb", variant=variant, dataset_id=dataset_id,
                taxonomy_profile=dataset_class_map.profile, class_map_sha256=dataset_class_map.hash,
                metadata={"training_run_id": training_run_id, "training_job_id": training_job_id,
                          "optimizer_requested": str(over.get("optimizer", saved.get("Optimizer", "auto"))),
                          "optimizer_resolved": actual_optimizer, "split_strategy": split_strategy_used,
                          "num_classes": len(dataset_class_map.model_by_index),
                          "training_gsd": dataset_summary.get("training_gsd"),
                          "run_metadata_path": str((run_dir / "run_metadata.json").resolve())},
            )
            store.link_run_model(training_run_id, model_id, output_path=run_dir, connection=connection)
            metadata["ended_utc"] = ended_utc
            _write_run_metadata(run_dir / "run_metadata.json", metadata)
            training_result = {"run_name": run_name, "run_dir": str(run_dir.resolve()),
                               "model_id": model_id, "dataset_id": dataset_id,
                               "model_path": model_copy, "metrics": metrics,
                               "variant": variant, "optimizer_requested": str(over.get("optimizer", saved.get("Optimizer", "auto"))),
                               "optimizer_resolved": actual_optimizer, "split_strategy": split_strategy_used,
                               "dataset_lineage": dataset_lineage}
            store.update_job(training_job_id, status="completed", phase="completed",
                             message="Training completed.", result=training_result, connection=connection)
        update_training_snapshot(
            status="completed", run_name=run_name, run_dir=str(run_dir.resolve()),
            ended_utc=ended_utc, metrics=metrics, cache_cleanup=cache_cleanup, error=None,
        )
        return {
            "status": "completed",
            "run_id": training_run_id,
            "job_id": training_job_id,
            "project_id": training_project["id"],
            "dataset_id": dataset_id,
            "model_id": model_id,
            "variant": variant,
            "optimizer_requested": str(over.get("optimizer", saved.get("Optimizer", "auto"))),
            "optimizer_resolved": actual_optimizer,
            "split_strategy": split_strategy_used,
            "epochs": epochs,
            "run_name": run_name,
            "run": str(run_dir.resolve()),
            "model_path": model_copy,
            "model_config_yaml": str(adapter.generated_yaml_path) if adapter.generated_yaml_path else None,
            "log_path": str((run_dir / "training.log").resolve()) if (run_dir / "training.log").is_file() else str(log_path.resolve()),
            "metrics": metrics,
            "cache_cleanup": cache_cleanup,
            "started_utc": started_utc,
            "ended_utc": ended_utc,
        }
    except Exception as exc:
        cancel_file_value = worker_context.get("cancel_file") if isinstance(worker_context, dict) else None
        if (cancel_file_value and Path(cancel_file_value).is_file()
                and initial_metadata is not None and run_dir is not None and data_yaml is not None):
            try:
                if log_path is not None and log_path.is_file():
                    shutil.copy2(log_path, run_dir / "training.log")
                return _handle_cancellation()
            except Exception:
                logging.exception("Could not finalize cancelled training job %s", training_job_id)
        cache_cleanup = cleanup_virtual_dataset_cache()
        if initial_metadata is not None and run_dir is not None:
            try:
                failed_metadata = {
                    **initial_metadata,
                    "status": "failed",
                    "ended_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "error": f"{type(exc).__name__}: {exc}",
                }
                _write_run_metadata(run_dir / "run_metadata.json", failed_metadata)
            except OSError:
                logging.warning("Could not persist failed run metadata", exc_info=True)
        update_training_snapshot(
            status="failed", run_name=run_name or None,
            run_dir=str(run_dir.resolve()) if run_dir is not None else None,
            ended_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            error=f"{type(exc).__name__}: {exc}", cache_cleanup=cache_cleanup,
        )
        if log_path is not None:
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                with log_path.open("a", encoding="utf-8") as handle:
                    handle.write(f"\nTRAINING ERROR: {type(exc).__name__}: {exc}\n")
            except OSError:
                logging.warning("Could not append the training failure to log %s", log_path, exc_info=True)
        try:
            store.update_job(training_job_id, status="failed", phase="failed",
                             message="Training failed.", error={"type": type(exc).__name__, "message": str(exc)})
        except Exception:
            logging.exception("Could not persist failed training job %s", training_job_id)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        # Release persistent loader workers before dropping the adapter's model reference.
        # Cleanup failures must not overwrite the original training outcome.
        if adapter is not None:
            trainer = getattr(adapter.model, "trainer", None)
            for loader in (getattr(trainer, "train_loader", None), getattr(trainer, "test_loader", None)):
                try:
                    close_loader = getattr(loader, "close", None)
                    if callable(close_loader):
                        close_loader()
                except Exception:
                    logging.warning("Could not close training DataLoader", exc_info=True)
            try:
                adapter.close()
            except Exception:
                logging.warning("Could not close training adapter", exc_info=True)
        if services.active_training_job_id == training_job_id:
            services.active_training_job_id = None
        if services.training_run_lock.locked():
            services.training_run_lock.release()
