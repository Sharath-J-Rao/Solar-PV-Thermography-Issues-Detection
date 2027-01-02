"""Framework-independent training job execution runner.

This module contains the long-running training workflow only. HTTP route dispatch,
request preflight, and worker process orchestration remain in the API layer.
"""
from __future__ import annotations
from thermoai.core.typing_utils import dict_or_empty

import json
import logging
import re
import shutil
import os
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from contextlib import contextmanager as _tjr_contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .filesystem import PathBoundaryError, resolve_within_root
from .settings import FIELDS, SettingsError, resolve_training_workers, training_overrides
from .store import StoreError


def _reconcile_completed_training_metadata(
    metadata: dict[str, Any],
    *,
    run_dir: Path,
    trainer: Any,
    metrics: dict[str, Any] | None,
    requested_epochs: int,
    selected_weights: Path,
    selected_sha256: str,
) -> dict[str, Any]:
    """Reconcile requested vs completed CSV/trainer epochs, stop reason & checkpoint hashes (B-1-20-T audit closure)."""
    from .core.hashing import sha256_file

    out = dict(metadata)
    req_ep = max(1, int(requested_epochs))
    csv_rows = 0
    if isinstance(metrics, dict):
        hist = metrics.get("history") or metrics.get("epochs")
        if isinstance(hist, list):
            csv_rows = len(hist)
        elif isinstance(metrics.get("epoch_count"), int):
            csv_rows = int(metrics["epoch_count"])
    csv_path = run_dir / "results.csv"
    if csv_rows == 0 and csv_path.is_file():
        try:
            lines = [ln for ln in csv_path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
            csv_rows = max(0, len(lines) - 1)
        except OSError:
            csv_rows = 0

    trainer_ep: int | None = None
    stopper_triggered = False
    max_time_reached = False
    trainer_stopped = False
    if trainer is not None:
        raw_ep = getattr(trainer, "epoch", None)
        if isinstance(raw_ep, int) and raw_ep >= 0:
            trainer_ep = raw_ep + 1
        stopper = getattr(trainer, "stopper", None)
        stopper_triggered = bool(getattr(stopper, "possible_stop", False))
        trainer_stopped = bool(getattr(trainer, "stop", False))
        t_lim = getattr(getattr(trainer, "args", None), "time", None)
        t_start = getattr(trainer, "train_time_start", None)
        if t_lim and t_start:
            try:
                import time as _time
                max_time_reached = (_time.time() - float(t_start)) >= (float(t_lim) * 3600.0 * 0.98)
            except (TypeError, ValueError):
                max_time_reached = False

    if max_time_reached:
        stop_reason = "max_time_budget_reached"
    elif stopper_triggered:
        stop_reason = "early_stopping_patience"
    elif csv_rows >= req_ep or (trainer_ep is not None and trainer_ep >= req_ep):
        stop_reason = "completed_all_epochs"
    elif trainer_stopped:
        stop_reason = "trainer_stop_flag"
    elif 0 < csv_rows < req_ep:
        stop_reason = "early_return_before_requested_epochs"
    else:
        stop_reason = "completed"

    best_p = run_dir / "weights" / "best.pt"
    last_p = run_dir / "weights" / "last.pt"
    base_w = str(out.get("base_weights") or out.get("pretrained_weights") or "").strip()
    base_sha = None
    if base_w:
        bp = Path(base_w).expanduser()
        if bp.is_file() and not bp.is_symlink():
            try:
                base_sha = sha256_file(bp)
            except OSError:
                base_sha = None

    out["requested_epochs"] = req_ep
    out["completed_epochs_csv"] = csv_rows
    out["trainer_epoch_reached"] = trainer_ep
    out["epoch_csv_reconciled"] = (trainer_ep is None) or (csv_rows == trainer_ep)
    out["stop_reason"] = stop_reason
    out["selected_checkpoint_kind"] = selected_weights.stem
    out["selected_checkpoint_sha256"] = selected_sha256
    if best_p.is_file() and not best_p.is_symlink():
        out["best_checkpoint_sha256"] = selected_sha256 if selected_weights == best_p else sha256_file(best_p)
    if last_p.is_file() and not last_p.is_symlink():
        out["last_checkpoint_sha256"] = selected_sha256 if selected_weights == last_p else sha256_file(last_p)
    if base_sha:
        out["base_weights_sha256"] = base_sha
    return out


def _write_run_metadata(path: Path, metadata: dict[str, Any]) -> None:
    """Publish a complete JSON snapshot without exposing partially written metadata."""
    from .core.filesystem import atomic_write_json
    atomic_write_json(path, metadata, indent=2, ensure_ascii=True, trailing_newline=False, mode=0o644)


def _is_cuda_training_device(device: Any, cuda_available: bool) -> bool:
    """Return whether the resolved training device selects CUDA (shared with inference)."""
    from .yolo26_obb import resolve_is_cuda_device
    return resolve_is_cuda_device(device, cuda_available)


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
        logging.getLogger(__name__).debug("Could not read deterministic flag from %s", args_path, exc_info=True)
        return None


def _effective_ignore_warmup(requested: int | None, metadata: dict[str, Any]) -> int | None:
    value = requested if requested is not None else metadata.get("incomplete_label_warmup_epochs")
    if value is not None and (type(value) is not int or not 0 <= value <= 200):
        raise ValueError("Saved ignore-mask warmup must be an integer from 0 to 200 or null")
    return value

@_tjr_contextmanager
def prevent_windows_sleep_during_training():
    """Keep Windows awake (system-required; display may still turn off) while an overnight training job is active."""
    activated = False
    if os.name == "nt":
        try:
            import ctypes
            _ES_CONTINUOUS = 0x80000000
            _ES_SYSTEM_REQUIRED = 0x00000001
            ctypes.windll.kernel32.SetThreadExecutionState(_ES_CONTINUOUS | _ES_SYSTEM_REQUIRED)
            activated = True
        except Exception:
            logging.getLogger(__name__).debug("Could not assert Windows SetThreadExecutionState awake lock", exc_info=True)
    try:
        yield activated
    finally:
        if activated and os.name == "nt":
            try:
                import ctypes
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
            except Exception:
                logging.getLogger(__name__).debug("Could not release Windows SetThreadExecutionState lock", exc_info=True)


def _is_recoverable_cuda_oom(exc: BaseException) -> bool:
    """Detect CUDA out-of-memory or cuDNN engine allocation failures that can recover with a smaller batch."""
    msg = f"{type(exc).__name__}: {exc}".lower()
    return any(tok in msg for tok in (
        "outofmemoryerror",
        "cuda out of memory",
        "cublas_status_alloc_failed",
        "cudnn_status_alloc_failed",
        "cudnn_status_internal_error",
        "unable to find an engine to execute",
        "cuda error: out of memory",
    ))


def _is_recoverable_worker_crash(exc: BaseException) -> bool:
    """Detect Windows DataLoader spawn/pipe/pagefile crashes that recover cleanly with workers=0."""
    if isinstance(exc, (BrokenPipeError, EOFError, ConnectionResetError, MemoryError)):
        return True
    msg = f"{type(exc).__name__}: {exc}".lower()
    return any(tok in msg for tok in (
        "dataloader worker",
        "paging file is too small",
        "winerror 1455",
        "broken pipe",
        "ran out of input",
        "shared memory",
    ))


def _resolve_dataloader_teardown_timeout(timeout_seconds: float | None = None) -> float:
    if timeout_seconds is not None:
        return max(0.05, float(timeout_seconds))
    raw = os.environ.get("SOLARPV_DATALOADER_TEARDOWN_TIMEOUT_SECONDS", "1.5").strip()
    try:
        return max(0.05, min(15.0, float(raw)))
    except ValueError:
        return 1.5


def _cancel_queue_join_threads(iterator_obj: Any) -> None:
    """Prevent multiprocessing.Queue feeder threads from blocking process exit when workers hang."""
    for q_attr in ("_worker_result_queue", "_data_queue"):
        q_obj = getattr(iterator_obj, q_attr, None)
        cancel_fn = getattr(q_obj, "cancel_join_thread", None)
        if callable(cancel_fn):
            try:
                cancel_fn()
            except Exception:
                logging.getLogger(__name__).debug("Queue cancel_join_thread skipped on %s", q_attr, exc_info=True)
    for idx_q in list(getattr(iterator_obj, "_index_queues", None) or ()):
        cancel_fn = getattr(idx_q, "cancel_join_thread", None)
        if callable(cancel_fn):
            try:
                cancel_fn()
            except Exception:
                logging.getLogger(__name__).debug("Index queue cancel_join_thread skipped", exc_info=True)


def _teardown_dataloader_nonblocking(loader: Any, *, timeout_seconds: float | None = None) -> dict[str, Any]:
    """Shut down PyTorch/Ultralytics DataLoader workers within a strict timeout so teardown cannot hang."""
    if loader is None:
        return {"closed": False, "timed_out": False, "killed_workers": 0}
    import threading as _th

    bound_s = _resolve_dataloader_teardown_timeout(timeout_seconds)
    iterators: list[Any] = []
    for it_attr in ("_iterator", "iterator"):
        it_obj = getattr(loader, it_attr, None)
        if it_obj is not None and it_obj not in iterators:
            iterators.append(it_obj)

    workers: list[Any] = []
    for it_obj in iterators:
        _cancel_queue_join_threads(it_obj)
        for w in list(getattr(it_obj, "_workers", None) or ()):
            if w is not None and w not in workers:
                workers.append(w)

    close_fn = getattr(loader, "close", None)
    needs_thread = callable(close_fn) or any(
        callable(getattr(it_obj, "_shutdown_workers", None)) and not bool(getattr(it_obj, "_shutdown", False))
        for it_obj in iterators
    )

    timed_out = False
    if needs_thread:
        def _graceful_close() -> None:
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    logging.getLogger(__name__).debug("DataLoader.close() raised during teardown", exc_info=True)
            for it_obj in iterators:
                if not bool(getattr(it_obj, "_shutdown", False)):
                    shutdown_fn = getattr(it_obj, "_shutdown_workers", None)
                    if callable(shutdown_fn):
                        try:
                            shutdown_fn()
                        except Exception:
                            logging.getLogger(__name__).debug("Iterator._shutdown_workers() raised during teardown", exc_info=True)

        closer = _th.Thread(target=_graceful_close, name="solarpv-dl-teardown", daemon=True)
        closer.start()
        closer.join(timeout=bound_s)
        timed_out = closer.is_alive()

    # Mark iterators shut down BEFORE detaching so subsequent gc.collect() / __del__ cannot re-enter _shutdown_workers() on the main thread.
    for it_obj in iterators:
        try:
            it_obj._shutdown = True
        except Exception:
            logging.getLogger(__name__).debug("Could not mark DataLoader iterator _shutdown=True", exc_info=True)
        _cancel_queue_join_threads(it_obj)

    killed_workers = 0
    for w in workers:
        try:
            is_alive_fn = getattr(w, "is_alive", None)
            if callable(is_alive_fn) and is_alive_fn():
                term_fn = getattr(w, "terminate", None)
                if callable(term_fn):
                    term_fn()
                join_fn = getattr(w, "join", None)
                if callable(join_fn):
                    join_fn(timeout=0.1)
                if is_alive_fn():
                    kill_fn = getattr(w, "kill", None)
                    if callable(kill_fn):
                        kill_fn()
                    if callable(join_fn):
                        join_fn(timeout=0.05)
                killed_workers += 1
        except Exception:
            logging.getLogger(__name__).debug("Force-stopping lingering DataLoader worker skipped", exc_info=True)

    for it_attr in ("_iterator", "iterator"):
        if hasattr(loader, it_attr):
            try:
                setattr(loader, it_attr, None)
            except Exception:
                logging.getLogger(__name__).debug("Detaching loader.%s skipped", it_attr, exc_info=True)

    if timed_out or killed_workers:
        logging.getLogger(__name__).warning(
            "Non-blocking DataLoader teardown bounded safely (timed_out=%s, force_stopped_workers=%d).",
            timed_out,
            killed_workers,
        )
    return {"closed": True, "timed_out": timed_out, "killed_workers": killed_workers}


def _teardown_trainer_dataloaders_nonblocking(trainer: Any, *, timeout_seconds: float | None = None) -> dict[str, Any]:
    """Detach and non-blockingly shut down train_loader, test_loader, and validator.dataloader."""
    if trainer is None:
        return {"loaders_closed": 0, "timed_out": False, "killed_workers": 0}
    seen_ids: set[int] = set()
    loaders: list[Any] = []
    for attr in ("train_loader", "test_loader"):
        ldr = getattr(trainer, attr, None)
        if ldr is not None and id(ldr) not in seen_ids:
            seen_ids.add(id(ldr))
            loaders.append(ldr)
        try:
            setattr(trainer, attr, None)
        except Exception:
            logging.getLogger(__name__).debug("Clearing trainer.%s skipped", attr, exc_info=True)
    validator = getattr(trainer, "validator", None)
    if validator is not None:
        v_ldr = getattr(validator, "dataloader", None)
        if v_ldr is not None and id(v_ldr) not in seen_ids:
            seen_ids.add(id(v_ldr))
            loaders.append(v_ldr)
        if hasattr(validator, "dataloader"):
            try:
                setattr(validator, "dataloader", None)
            except Exception:
                logging.getLogger(__name__).debug("Clearing validator.dataloader skipped", exc_info=True)
    any_timeout = False
    killed = 0
    for ldr in loaders:
        res = _teardown_dataloader_nonblocking(ldr, timeout_seconds=timeout_seconds)
        any_timeout = any_timeout or bool(res.get("timed_out"))
        killed += int(res.get("killed_workers", 0))
    return {"loaders_closed": len(loaders), "timed_out": any_timeout, "killed_workers": killed}


def _release_trainer_memory(adapter: Any, *, timeout_seconds: float | None = None) -> None:
    """Non-blockingly tear down DataLoaders, drop trainer/model refs, and flush GC/CUDA cache."""
    import sys as _sys
    try:
        model_obj = getattr(adapter, "model", None)
        if model_obj is not None:
            tr = getattr(model_obj, "trainer", None)
            if tr is not None:
                _teardown_trainer_dataloaders_nonblocking(tr, timeout_seconds=timeout_seconds)
                for attr in ("train_loader", "test_loader", "optimizer", "scheduler", "scaler", "ema", "validator"):
                    try:
                        setattr(tr, attr, None)
                    except Exception:
                        logging.getLogger(__name__).debug("Skipped clearing trainer attr %s", attr, exc_info=True)
            adapter.model = None
    except Exception:
        logging.getLogger(__name__).debug("Non-fatal trainer cleanup error", exc_info=True)
    try:
        import gc
        gc.collect()  # Full GC so gen-2 PyTorch model/optimizer cycles release CUDA VRAM between stages.
    except Exception:
        logging.getLogger(__name__).debug("Non-fatal gc.collect error", exc_info=True)
    try:
        _torch_mod = _sys.modules.get("torch")
        if _torch_mod is not None and _torch_mod.cuda.is_available():
            _torch_mod.cuda.empty_cache()
    except Exception:
        logging.getLogger(__name__).debug("Non-fatal CUDA cache clear error", exc_info=True)


def _safe_copy2_retry(src: Path, dst: Path, *, retries: int = 5) -> None:
    import time as _t_cp
    for attempt in range(retries):
        try:
            shutil.copy2(src, dst)
            return
        except OSError:
            if attempt >= retries - 1:
                raise
            _t_cp.sleep(0.08 * (attempt + 1))


def _cleanup_virtual_dataset_cache_stage(
    *,
    auto_clear_dataset_cache: bool,
    app_home: Path,
    virtual_dataset_dir: Path | None,
    preview_dataset_dir: Path | None,
    store: Any,
    project_id: str,
    training_job_id: str,
) -> dict[str, Any]:
    """Remove only this request's preview and run-owned virtual datasets while preserving retryable sibling refs."""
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
        if hasattr(store, "list_retryable_job_dataset_refs"):
            other_jobs = store.list_retryable_job_dataset_refs(
                project_id, exclude_job_id=training_job_id
            )
        else:
            other_jobs = store.list_project_records(project_id, "jobs")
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
        request_data = dict_or_empty(other_job.get("request"))
        progress_data = dict_or_empty(other_job.get("progress"))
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
                logging.getLogger(__name__).debug("Skipped item after recoverable exception during dataset cache ref check", exc_info=True)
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


def _persist_training_dataset_lineage_stage(
    *,
    app_home: Path,
    store: Any,
    project_id: str,
    training_run_id: str,
    lineage_source_records: list[dict[str, Any]],
    dataset_class_map: Any,
    virtual_dataset_manifest: dict[str, Any] | None,
    connection: Any = None,
) -> dict[str, Any]:
    """Link verified source folders, reviewed corrections and negative samples to this training run."""
    linked_sources = 0
    linked_reviewed = 0
    linked_negatives = 0
    source_metadata: list[dict[str, Any]] = []
    review_root = (app_home / "reviewed_missed_issues" / project_id).resolve()
    tp_root = (app_home / "reviewed_confirmed_positives" / project_id).resolve()
    replay_cache_root = (app_home / "cache" / "datasets").resolve()
    for source_record in lineage_source_records:
        source_dir = Path(str(source_record.get("dataset") or "")).expanduser().resolve()
        source_yaml = Path(str(source_record.get("yaml") or "")).expanduser().resolve()
        if replay_cache_root in source_dir.parents and source_dir.name.startswith(("replay_", "mix_")):
            continue
        in_tp_root = source_dir == tp_root or tp_root in source_dir.parents
        in_review_root = source_dir == review_root or review_root in source_dir.parents
        if source_record.get("confirmed_positive_feedback") or in_tp_root:
            # Aggregate all confirmed-positive feedback samples under one project-level dataset record (BUG-01).
            existing_tp = next((item for item in store.list_project_records(project_id, "datasets", connection=connection)
                                if Path(str(item.get("path") or "")).resolve() == tp_root), None)
            tp_dataset_id = (str(existing_tp["id"]) if existing_tp else store.register_dataset(
                project_id, "Reviewed Confirmed Positives", tp_root,
                connection=connection,
                taxonomy_profile=dataset_class_map.profile,
                summary={"kind": "reviewed_confirmed_positives", "training_only": True},
            ))
            store.link_run_dataset(
                training_run_id, tp_dataset_id, role="reviewed_confirmed_positives",
                connection=connection,
                metadata={"training_only": True, "source_dataset": str(source_dir),
                          "source_yaml": str(source_yaml),
                          "image_count": int(source_record.get("images", 0) or 0),
                          "active_classes": list(source_record.get("active_classes") or [])},
            )
            linked_reviewed += 1
        elif source_record.get("reviewed_missed_issues") or in_review_root:
            # Reuse the existing project-level Reviewed Missed Issues record.
            existing = next((item for item in store.list_project_records(project_id, "datasets", connection=connection)
                             if Path(str(item.get("path") or "")).resolve() == review_root), None)
            review_dataset_id = (str(existing["id"]) if existing else store.register_dataset(
                project_id, "Reviewed Missed Issues", review_root,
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
                project_id, source_dir.name or "Training source dataset", source_dir,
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
                project_id, negative_dir.name or "Negative Samples", negative_dir,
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


def _finalize_early_cancellation_stage(
    *,
    store: Any,
    training_job_id: str,
    training_run_id: str,
    project_id: str,
    run_name: str | None,
    run_dir: Path | None,
    started_utc: str | None,
    update_training_snapshot: Callable[..., None],
    cleanup_cache_fn: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """Persist and finalize a training job cancelled before the model training loop starts."""
    ended_early = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cancelled_result: dict[str, Any] = {
        "status": "cancelled",
        "run_name": run_name or None,
        "run_dir": str(run_dir.resolve()) if run_dir is not None else None,
        "cancellation_requested": True,
    }
    try:
        store.update_job(
            training_job_id,
            status="cancelled",
            phase="cancelled",
            message="Training cancelled safely before training loop started.",
            result=cancelled_result,
        )
    except Exception:
        logging.exception("Could not persist early cancelled training job %s", training_job_id)
    update_training_snapshot(
        status="cancelled",
        message="Training cancelled safely before training loop started.",
        run_name=run_name or None,
        run_dir=str(run_dir.resolve()) if run_dir is not None else None,
        ended_utc=ended_early,
        error=None,
    )
    cache_cleanup = cleanup_cache_fn()
    cancelled_result["cache_cleanup"] = cache_cleanup
    return {
        **cancelled_result,
        "job_id": training_job_id,
        "run_id": training_run_id,
        "project_id": project_id,
        "started_utc": started_utc,
        "ended_utc": ended_early,
    }


def _publish_training_pause_state_stage(
    state: str,
    *,
    store: Any,
    training_job_id: str,
    update_training_snapshot: Callable[..., None],
) -> None:
    """Persist cooperative pause acknowledgement from the training worker process."""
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


def _handle_training_cancellation_stage(
    *,
    app_home: Path,
    store: Any,
    training_job_id: str,
    training_run_id: str,
    project_id: str,
    run_name: str,
    run_dir: Path,
    started_utc: str | None,
    initial_metadata: dict[str, Any],
    dataset_record_path: str,
    data_yaml: Path,
    dataset_class_map: Any,
    dataset_summary: dict[str, Any],
    split_strategy_used: str,
    adapter: Any,
    read_run_metrics_fn: Callable[[Path], Any],
    persist_lineage_fn: Callable[[Any], dict[str, Any]],
    cleanup_cache_fn: Callable[[], dict[str, Any]],
    update_training_snapshot: Callable[..., None],
) -> dict[str, Any]:
    """Finalize metadata, SQLite lineage, alerts, DataLoader teardown, and cache cleanup on training cancellation."""
    ended_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        partial_metrics = read_run_metrics_fn(run_dir)
    except Exception:
        partial_metrics = None
    cancelled_metadata = {**initial_metadata, "ended_utc": ended_utc, "status": "cancelled",
                          "cancellation_requested": True, "partial_metrics_available": bool(partial_metrics)}
    _write_run_metadata(run_dir / "run_metadata.json", cancelled_metadata)
    with store.transaction() as connection:
        dataset_id = store.register_dataset(
            project_id, Path(dataset_record_path).name or "Training dataset",
            dataset_record_path, connection=connection, taxonomy_profile=dataset_class_map.profile,
            summary={**dataset_summary, "class_count": len(dataset_class_map.model_by_index),
                     "class_map_hash": dataset_class_map.hash, "split_strategy": split_strategy_used},
        )
        store.link_run_dataset(training_run_id, dataset_id, role="training",
                               connection=connection,
                               metadata={"split_strategy": split_strategy_used,
                                         "cancelled": True, "data_yaml": str(data_yaml)})
        dataset_lineage = persist_lineage_fn(connection)
        cancelled_result = {"status": "cancelled", "run_name": run_name,
                            "run_dir": str(run_dir.resolve()), "dataset_id": dataset_id,
                            "partial_metrics": partial_metrics,
                            "dataset_lineage": dataset_lineage,
                            "cancellation_requested": True}
        store.update_job(training_job_id, status="cancelled", phase="cancelled",
                         message="Training stopped at a safe batch/epoch boundary.",
                         result=cancelled_result, connection=connection)
    # HR-96-SNAPSHOT-BEFORE-CLEANUP: Publish terminal cancelled snapshot & alert BEFORE DataLoader/cache teardown.
    update_training_snapshot(
        status="cancelled", message="Training stopped at a safe batch/epoch boundary.",
        run_name=run_name, run_dir=str(run_dir.resolve()),
        ended_utc=ended_utc, metrics=partial_metrics, error=None,
    )
    try:
        from . import email_delivery as _mail
        if _mail.enabled(app_home) and _mail.configured(app_home):
            _mail.enqueue_run_stopped(
                app_home, training_job_id, kind="training", status="cancelled",
                run_name=str(run_name or ""), message="Training stopped at a safe batch/epoch boundary.",
            )
    except Exception:
        logging.getLogger(__name__).debug("Run-stopped email alert skipped on cancel", exc_info=True)
    if adapter is not None and getattr(adapter, "model", None) is not None:
        _teardown_trainer_dataloaders_nonblocking(getattr(adapter.model, "trainer", None))
    cache_cleanup = cleanup_cache_fn()
    cancelled_result["cache_cleanup"] = cache_cleanup
    update_training_snapshot(
        status="cancelled", message="Training stopped at a safe batch/epoch boundary.",
        run_name=run_name, run_dir=str(run_dir.resolve()),
        ended_utc=ended_utc, metrics=partial_metrics,
        cache_cleanup=cache_cleanup, error=None,
    )
    return {**cancelled_result, "job_id": training_job_id, "run_id": training_run_id,
            "project_id": project_id, "started_utc": started_utc,
            "ended_utc": ended_utc}


def _run_training_stage_with_overnight_recovery(
    *,
    adapter: Any,
    runs_dir: Path,
    run_dir: Path,
    batch: int,
    effective_workers: int,
    effective_amp: bool,
    effective_val_period: int,
    strict_variant: bool,
    worker_context: dict[str, Any],
    abort_if_cancelled: Callable[[str], None],
    publish_training_pause_state: Callable[[str], None],
    stage_yaml: Path,
    stage_epochs: int,
    stage_name: str,
    stage_dir_path: Path,
    stage_weights: Path | None,
    stage_overrides: dict[str, Any],
    allow_legacy: bool,
    stage_info_dict: dict[str, Any] | None = None,
    rebuild_before_first: bool = True,
) -> None:
    """Execute one training stage with automatic overnight recovery from CUDA OOM and Windows DataLoader crashes."""
    cur_batch = max(1, int(batch))
    cur_workers = int(effective_workers)
    cur_over = dict(stage_overrides)
    cur_weights = stage_weights
    max_retries = 2

    for attempt in range(max_retries + 1):
        abort_if_cancelled(f"stage {stage_name}")
        resuming_stage = False
        if attempt > 0:
            last_ckpt = stage_dir_path / "weights" / "last.pt"
            if last_ckpt.is_file() and last_ckpt.stat().st_size > 0:
                cur_weights = last_ckpt
                cur_over["resume"] = True
                resuming_stage = True
            else:
                cur_over.pop("resume", None)
        if rebuild_before_first or attempt > 0:
            adapter.build_model(
                weights=cur_weights,
                allow_legacy_finetune=(allow_legacy and attempt == 0),
                strict_variant=strict_variant,
            )
        try:
            adapter.train(
                stage_yaml,
                epochs=stage_epochs,
                batch=cur_batch,
                project=str(runs_dir),
                name=stage_name,
                exist_ok=True,
                **cur_over,
                amp=effective_amp,
                workers=cur_workers,
                cancel_file=worker_context.get("cancel_file"),
                pause_file=worker_context.get("pause_file"),
                on_pause_state=publish_training_pause_state,
                mirror_metrics_dir=run_dir,
                val_period=effective_val_period,
                stage_info=stage_info_dict,
            )
            return
        except Exception as stage_exc:
            if attempt >= max_retries:
                raise
            if _is_recoverable_cuda_oom(stage_exc) and cur_batch > 1:
                next_batch = max(1, int(cur_batch * 2 // 3))
                if next_batch >= cur_batch:
                    next_batch = max(1, cur_batch - 1)
                logging.getLogger(__name__).warning(
                    "Overnight OOM recovery (%s): reducing batch %d -> %d and %s (attempt %d/%d).",
                    type(stage_exc).__name__,
                    cur_batch,
                    next_batch,
                    "resuming from last.pt" if (stage_dir_path / "weights" / "last.pt").is_file() else "restarting stage",
                    attempt + 1,
                    max_retries,
                )
                cur_batch = next_batch
                _release_trainer_memory(adapter)
                continue
            if _is_recoverable_worker_crash(stage_exc) and (cur_workers > 0 or str(cur_over.get("cache", "")).lower() == "ram"):
                logging.getLogger(__name__).warning(
                    "Overnight worker/RAM recovery (%s): setting workers=0, cache=False and retrying (attempt %d/%d).",
                    type(stage_exc).__name__,
                    attempt + 1,
                    max_retries,
                )
                cur_workers = 0
                if isinstance(stage_exc, MemoryError) or "paging file" in str(stage_exc).lower():
                    cur_over["cache"] = False
                _release_trainer_memory(adapter)
                continue
            if resuming_stage:
                cur_over.pop("resume", None)
                _release_trainer_memory(adapter)
                continue
            raise


def _load_batch_feedback_class_repeat_extra(app_home: Path, project_id: str) -> dict[int, int] | None:
    """Return optional per-class missed-issue repeat boosts from Batch Process feedback."""
    if os.environ.get("SOLARPV_BATCH_FEEDBACK_BOOST", "1").strip().casefold() in {"0", "false", "no", "off"}:
        return None
    try:
        from .batch_feedback import class_repeat_extra as _cre, load_training_feedback
        return _cre(load_training_feedback(app_home, project_id)) or None
    except Exception:
        logging.getLogger(__name__).debug("Batch feedback boost unavailable", exc_info=True)
        return None


def execute_training_job(
    request: Any,
    *,
    services: Any,
    http_exception_cls: Callable[..., Exception],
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

    # Evict any cached multi-GB orthomosaic RAM buffer before launching PyTorch/CUDA training.
    try:
        from .inference import clear_cached_in_memory_orthomosaic
        clear_cached_in_memory_orthomosaic()
    except Exception:
        logging.getLogger(__name__).debug("Pre-training orthomosaic RAM cache eviction skipped", exc_info=True)
    request = normalize_legacy_virtual_dataset_request(request)
    from .yolo26_obb import (
        YOLO26OBBAdapter,
        YOLO26OBBConfig,
        YOLO26OBBError,
        resolve_trained_classes_for_checkpoint,
    )
    from .training import (TrainingDataError, read_run_metrics, prepare_virtual_dataset, compute_negative_inventory_sha256,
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
        return _cleanup_virtual_dataset_cache_stage(
            auto_clear_dataset_cache=auto_clear_dataset_cache,
            app_home=app_home,
            virtual_dataset_dir=virtual_dataset_dir,
            preview_dataset_dir=preview_dataset_dir,
            store=store,
            project_id=training_project["id"],
            training_job_id=training_job_id,
        )

    def persist_training_dataset_lineage(connection=None) -> dict[str, Any]:
        return _persist_training_dataset_lineage_stage(
            app_home=app_home,
            store=store,
            project_id=training_project["id"],
            training_run_id=training_run_id,
            lineage_source_records=lineage_source_records,
            dataset_class_map=dataset_class_map,
            virtual_dataset_manifest=virtual_dataset_manifest,
            connection=connection,
        )

    from .training_control import TrainingCancelled, is_training_cancel_requested

    def _abort_if_cancelled(stage_label: str) -> None:
        cf = worker_context.get("cancel_file") if isinstance(worker_context, dict) else None
        if is_training_cancel_requested(cf):
            raise TrainingCancelled(f"Training cancelled during {stage_label}.")

    def _finalize_early_cancellation() -> dict[str, Any]:
        return _finalize_early_cancellation_stage(
            store=store,
            training_job_id=training_job_id,
            training_run_id=training_run_id,
            project_id=training_project["id"],
            run_name=run_name,
            run_dir=run_dir,
            started_utc=started_utc,
            update_training_snapshot=update_training_snapshot,
            cleanup_cache_fn=cleanup_virtual_dataset_cache,
        )

    is_seq_request = bool(getattr(request, "sequential_class_finetuning", False))
    update_training_snapshot(status="preparing", run_name=None, run_dir=None, metrics=None,
                             started_utc=None, ended_utc=None, error=None, cache_cleanup=None,
                             sequential_class_finetuning=is_seq_request)
    try:
        _abort_if_cancelled("startup")
        # New GUI clients submit the durable source parent, never a temporary
        # virtual_merge data.yaml. Older clients may still submit only the cached
        # YAML. If that cache has expired, reconstruct the parent from the source
        # records in the server-generated preparation summary and build a fresh merge.
        feedback_only = bool(getattr(request, "feedback_only_training", False))
        dataset_parent_value = None if feedback_only else (str(request.dataset_parent or "").strip() or None)
        data_yaml_value = str(request.data_yaml or "").strip() or None
        dataset_summary = request.prepared_dataset_summary or {}
        if dataset_parent_value and data_yaml_value:
            raise ValueError("Provide either the real dataset parent folder or a standalone data.yaml, not both")
        if not dataset_parent_value and not data_yaml_value and not feedback_only:
            raise ValueError("Select the real source dataset parent folder and click Scan & prepare before training")
        if not dataset_parent_value and data_yaml_value:
            candidate_yaml = Path(data_yaml_value).expanduser().resolve()
            if not candidate_yaml.is_file():
                raise TrainingDataError(
                    f"Dataset YAML does not exist: {candidate_yaml}. If this was a prepared virtual merge, "
                    "rescan the original Datasets parent folder; the app cannot safely infer an unrelated "
                    "standalone YAML path."
                )

        import copy as _copy
        all_saved_settings = _copy.deepcopy(settings.get())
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

            _tr_fields = FIELDS["TRAINING"]
            _tr_alias_map: dict[str, str] = {}
            for _fk, _fspec in _tr_fields.items():
                _tr_alias_map[_fk.casefold()] = _fk
                _arg_name = str(_fspec.get("arg") or "").strip()
                if _arg_name:
                    _tr_alias_map[_arg_name.casefold()] = _fk
            for key, value in request.params.items():
                canon_key = key if key in _tr_fields else _tr_alias_map.get(str(key).strip().casefold())
                if not canon_key or canon_key not in _tr_fields:
                    raise SettingsError(f"Unknown training setting: {key}")
                saved[canon_key] = coerce(_tr_fields[canon_key], value)

        if dataset_parent_value or feedback_only:
            if dataset_parent_value:
                selected_parent = Path(dataset_parent_value).expanduser().resolve()
                cache_parent = (app_home / "cache" / "datasets").resolve()
                is_cache_path = False
                try:
                    selected_parent.relative_to(cache_parent)
                    is_cache_path = True
                except ValueError:
                    logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 393")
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
                feedback_only
                or request.include_reviewed_missed_issues
                or dataset_summary.get("reviewed_missed_issues_included", False)
            )
            review_yamls = []
            if include_reviewed:
                from .annotation import deduplicate_reviewed_feedback_keep_latest, list_review_dataset_yamls
                review_root = app_home / "reviewed_missed_issues" / training_project["id"]
                tp_root = app_home / "reviewed_confirmed_positives" / training_project["id"]
                deduplicate_reviewed_feedback_keep_latest(review_root)
                deduplicate_reviewed_feedback_keep_latest(tp_root)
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
            raw_tech_filter = str(getattr(request, "technology_filter", "all") or "all").strip()
            if raw_tech_filter.casefold() in {"", "all", "any"}:
                tech_filter = "all"
            else:
                try:
                    from .module_types import normalize_module_type as _norm_mod_type
                    tech_filter = _norm_mod_type(raw_tech_filter, allow_mixed=True)
                except ValueError:
                    tech_filter = "all"
            replay_mix_frac = max(0.0, min(0.50, float(getattr(request, "replay_mix_fraction", 0.0) or 0.0)))
            needs_replay_scan = bool(
                (replay_mix_frac > 0.0 and str(getattr(request, "replay_source_dir", None) or "").strip())
            )
            replay_bank_dir = app_home / "replay_bank"
            has_replay_bank = replay_bank_dir.is_dir() and any(replay_bank_dir.glob("class_*/images/*"))
            candidate_imgs: list[Path] = []
            val_excluded_base_stems: set[str] = set()
            if has_replay_bank or needs_replay_scan:
                from .training import (
                    _discover_grayscale_mirror_yamls,
                    _grayscale_mirror_source_dir,
                    _normalize_replay_base_stem,
                    _read_split_image_paths as _scan_split_paths,
                )
                seen_cand_p: set[Path] = set()
                primary_cand_count = 0
                scan_roots: list[tuple[Path, bool]] = [(Path(dataset_parent_value), False)] if dataset_parent_value else []
                if request.validation_dataset_dir and str(request.validation_dataset_dir).strip():
                    val_r = Path(str(request.validation_dataset_dir)).expanduser()
                    if not val_r.is_dir():
                        raise TrainingDataError(f"Validation dataset folder is missing or unreadable for replay leak prevention: {val_r}")
                    scan_roots.append((val_r, True))
                for s_root, is_val_root in scan_roots:
                    try:
                        primary_y_list = discover_dataset_yamls(s_root)
                        mirror_y_list = _discover_grayscale_mirror_yamls(s_root)
                        if is_val_root and s_root.resolve().parent != s_root.resolve():
                            val_res = s_root.resolve()
                            for sib_gm in _discover_grayscale_mirror_yamls(val_res.parent):
                                gm_src = _grayscale_mirror_source_dir(sib_gm)
                                if gm_src is not None and (gm_src == val_res or val_res in gm_src.parents):
                                    mirror_y_list.append(sib_gm)
                        seen_y_cf: set[str] = set()
                        y_entries: list[tuple[Path, bool]] = []
                        for yp in primary_y_list:
                            yk = str(yp.resolve()).casefold()
                            if yk not in seen_y_cf:
                                seen_y_cf.add(yk)
                                y_entries.append((yp, False))
                        for yp in mirror_y_list:
                            yk = str(yp.resolve()).casefold()
                            if yk not in seen_y_cf:
                                seen_y_cf.add(yk)
                                y_entries.append((yp, True))
                    except Exception as scan_exc:
                        if is_val_root:
                            raise TrainingDataError(f"Cannot scan validation dataset for replay leak prevention: {scan_exc}") from scan_exc
                        logging.warning("Replay scan skipped unreadable dataset root %s: %s", s_root, scan_exc)
                        continue
                    for y_cand, is_mirror_yaml in y_entries:
                        for sp_k in ("train", "val"):
                            try:
                                sp_paths = _scan_split_paths(y_cand, sp_k)
                            except Exception as sp_exc:
                                if is_val_root and not is_mirror_yaml:
                                    raise TrainingDataError(f"Cannot read validation split {y_cand} for replay leak prevention: {sp_exc}") from sp_exc
                                logging.warning("Replay scan skipped unreadable split %s in %s: %s", sp_k, y_cand, sp_exc)
                                continue
                            for sp_im in sp_paths:
                                if sp_im.is_file() and sp_im.suffix.lower() in IMAGE_EXTENSIONS:
                                    if is_val_root or sp_k == "val":
                                        norm_st = _normalize_replay_base_stem(sp_im.stem)
                                        if norm_st:
                                            val_excluded_base_stems.add(norm_st)
                                    if sp_im not in seen_cand_p:
                                        seen_cand_p.add(sp_im)
                                        candidate_imgs.append(sp_im)
                                        if not is_val_root and not is_mirror_yaml:
                                            primary_cand_count += 1
                        img_folder = y_cand.parent / "images"
                        if img_folder.is_dir():
                            for img_p in img_folder.rglob("*"):
                                if img_p.is_file() and img_p.suffix.lower() in IMAGE_EXTENSIONS:
                                    if is_val_root:
                                        norm_st = _normalize_replay_base_stem(img_p.stem)
                                        if norm_st:
                                            val_excluded_base_stems.add(norm_st)
                                    if img_p not in seen_cand_p:
                                        seen_cand_p.add(img_p)
                                        candidate_imgs.append(img_p)
                                        if not is_val_root and not is_mirror_yaml:
                                            primary_cand_count += 1
                src_count_est = primary_cand_count or len(candidate_imgs)
                if candidate_imgs:
                    from concurrent.futures import ThreadPoolExecutor as _HashPool
                    val_root_resolved = (
                        Path(str(request.validation_dataset_dir)).expanduser().resolve()
                        if request.validation_dataset_dir and str(request.validation_dataset_dir).strip()
                        else None
                    )
                    def _short_sha(ip: Path) -> str | None:
                        try:
                            h_obj = __import__("hashlib").sha256()
                            with ip.open("rb") as fh:
                                for chk in iter(lambda: fh.read(1024 * 1024), b""):
                                    h_obj.update(chk)
                            return h_obj.hexdigest()[:16]
                        except OSError as hash_exc:
                            if val_root_resolved is not None and (ip.resolve() == val_root_resolved or val_root_resolved in ip.resolve().parents):
                                raise TrainingDataError(f"Cannot hash validation image for replay leak prevention ({ip}): {hash_exc}") from hash_exc
                            logging.warning("Replay leak-hash skipped unreadable image %s: %s", ip, hash_exc)
                            return None
                    with _HashPool(max_workers=min(8, max(1, os.cpu_count() or 4))) as _hp:
                        for digest_item in _hp.map(_short_sha, candidate_imgs):
                            if digest_item:
                                active_hashes.add(digest_item)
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
                    exclude_base_stems=val_excluded_base_stems,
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
                    primary_root = Path(dataset_parent_value).resolve() if dataset_parent_value else (app_home / "cache" / "datasets" / "_harvested_feedback_only").resolve()
                    if mix_src_root != primary_root:
                        excluded_paths: set[Path] = {p.resolve() for p in candidate_imgs}
                        for primary_y in (discover_dataset_yamls(primary_root) if primary_root.is_dir() else []):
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
                                    logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 575")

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
                                    logging.getLogger(__name__).debug("Skipped item after recoverable exception at thermoai/training_job_runner.py:963", exc_info=True)
                                    continue
                                if im_sha in active_hashes:
                                    continue
                                if val_excluded_base_stems and _normalize_replay_base_stem(resolved_im.stem) in val_excluded_base_stems:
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

                neg_images_now = negative_sample_store().collect_images()
                prepared = None
                # HR-87-FAST-SCAN-PREPARE-V2: Reuse a freshly scanned virtual_merge_* folder (<10 min old)
                # when every split/filter/source parameter matches exactly and no replay bank/mix was added.
                if (
                    request.prepared_dataset_dir
                    and not replay_yamls
                    and not mix_yamls
                    and not request.expected_dataset_yamls
                ):
                    try:
                        _reuse_root = (app_home / "cache" / "datasets").resolve()
                        _cand_dir = resolve_within_root(
                            _reuse_root, request.prepared_dataset_dir, label="Prepared dataset reuse", must_exist=True
                        )
                        _cand_yaml = _cand_dir / "data.yaml"
                        _cand_mf = _cand_dir / "dataset_manifest.json"
                        if (
                            _cand_dir.parent == _reuse_root
                            and _cand_dir.name.startswith("virtual_merge_")
                            and _cand_yaml.is_file()
                            and _cand_mf.is_file()
                            and (datetime.now(timezone.utc).timestamp() - _cand_mf.stat().st_mtime) <= 600.0
                        ):
                            _mf_doc = json.loads(_cand_mf.read_text(encoding="utf-8"))
                            _want_parent = (
                                str(Path(str(dataset_parent_value)).expanduser().resolve()).casefold()
                                if dataset_parent_value
                                else str((app_home / "cache" / "datasets" / "_harvested_feedback_only").resolve()).casefold()
                            )
                            _want_val_dir = (
                                str(Path(str(request.validation_dataset_dir)).expanduser().resolve()).casefold()
                                if (request.split_strategy == "testing_dataset" and request.validation_dataset_dir)
                                else ""
                            )
                            _got_val_dir = str(_mf_doc.get("validation_dataset_dir") or "").strip().casefold()
                            _mf_rev_included = any(
                                bool(s.get("reviewed_missed_issues") or s.get("confirmed_positive_feedback"))
                                for s in (_mf_doc.get("sources") or []) if isinstance(s, dict)
                            )
                            if (
                                str(_mf_doc.get("source_parent") or "").strip().casefold() == _want_parent
                                and str(_mf_doc.get("technology_filter") or "all").strip().casefold() == str(tech_filter).casefold()
                                and str(_mf_doc.get("split_strategy") or "image") == str(request.split_strategy)
                                and abs(float(_mf_doc.get("validation_fraction", -1)) - float(request.validation_fraction)) < 1e-6
                                and int(_mf_doc.get("seed", -1)) == int(request.split_seed)
                                and _got_val_dir == _want_val_dir
                                and bool(_mf_doc.get("include_grayscale_mirrors", False)) == bool(getattr(request, "include_grayscale_mirrors", False))
                                and _mf_rev_included == bool(review_yamls)
                                and bool(_mf_doc.get("feedback_only_training", False)) == feedback_only
                                # HR-91-TRAIN-FAST-START: Verify exact negative-sample inventory hash (paths, mtimes, sizes, scopes, weights)
                                # so fresh Scan & Prepare results are safely reused even with registered negatives.
                                and (
                                    (not neg_images_now and not _mf_doc.get("negative_images"))
                                    or (
                                        bool(_mf_doc.get("negative_inventory_sha256"))
                                        and str(_mf_doc.get("negative_inventory_sha256")) == compute_negative_inventory_sha256(neg_images_now)
                                    )
                                )
                            ):
                                prepared = {
                                    "source_parent": str(Path(str(dataset_parent_value)).expanduser().resolve()) if dataset_parent_value else str((app_home / "cache" / "datasets" / "_harvested_feedback_only").resolve()),
                                    "dataset_dir": str(_cand_dir),
                                    "data_yaml": str(_cand_yaml.resolve()),
                                    "train_list": str((_cand_dir / "train.txt").resolve()),
                                    "val_list": str((_cand_dir / "val.txt").resolve()),
                                    "total_images": int(_mf_doc.get("total_images", 0) or 0),
                                    "technology_filter": tech_filter,
                                    "class_counts": dict(_mf_doc.get("class_counts") or {}),
                                    "val_class_counts": dict(_mf_doc.get("val_class_counts") or {}),
                                    "train_class_counts_by_id": dict(_mf_doc.get("train_class_counts_by_id") or {}),
                                    "val_class_counts_by_id": dict(_mf_doc.get("val_class_counts_by_id") or {}),
                                    "split_strategy": str(_mf_doc.get("split_strategy") or request.split_strategy),
                                    "virtual_merge": True,
                                    "positive_source_images_copied": False,
                                    "reused_fresh_scan_cache": True,
                                }
                                logging.getLogger(__name__).info(
                                    "Reusing freshly scanned virtual dataset %s (<10 min old, exact parameter match).",
                                    _cand_dir.name,
                                )
                    except Exception:
                        logging.getLogger(__name__).debug("Fresh scan cache reuse skipped; preparing fresh virtual dataset", exc_info=True)
                        prepared = None

                _abort_if_cancelled("dataset preparation")
                if prepared is None:
                    _repeat_extra = _load_batch_feedback_class_repeat_extra(app_home, training_project["id"])
                    prepared = prepare_virtual_dataset(
                        dataset_parent_value,
                        app_home / "cache" / "datasets",
                        expected_dataset_yamls=request.expected_dataset_yamls,
                        validation_fraction=request.validation_fraction,
                        seed=request.split_seed,
                        split_strategy=request.split_strategy,
                        technology_filter=tech_filter,
                        validation_dataset_dir=request.validation_dataset_dir,
                        negative_samples=neg_images_now,
                        training_only_yamls=[*review_yamls, *replay_yamls, *mix_yamls],
                        include_grayscale_mirrors=bool(getattr(request, "include_grayscale_mirrors", False)),
                        feedback_only_training=feedback_only,
                        class_repeat_extra=_repeat_extra,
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
            virtual_dataset_dir = Path(prepared["dataset_dir"]).resolve()
            dataset_summary = prepared
            # Persist the durable source parent and the job-owned cache path so
            # diagnostics/recovery never mistake the temporary YAML for source data.
            current_job = store.get_job(training_job_id) or {}
            job_progress = dict(current_job.get("progress") or {})
            job_progress.update({
                "dataset_source_parent": str(dataset_parent_value or ""),
                "feedback_only_training": feedback_only,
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
            tp_root = (app_home / "reviewed_confirmed_positives" / training_project["id"]).resolve()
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
                if source_record.get("confirmed_positive_feedback"):
                    if not source_record.get("training_only"):
                        raise TrainingDataError("Reviewed Confirmed Positives must remain training-only and cannot enter validation.")
                    if not (source_dir == tp_root or tp_root in source_dir.parents):
                        raise TrainingDataError("Reviewed Confirmed Positives source path is outside this project's reviewed confirmed-positives folder.")
                elif source_record.get("reviewed_missed_issues"):
                    if not source_record.get("training_only"):
                        raise TrainingDataError("Reviewed Missed Issues must remain training-only and cannot enter validation.")
                    if not (
                        source_dir == review_root or review_root in source_dir.parents
                        or source_dir == tp_root or tp_root in source_dir.parents
                    ):
                        raise TrainingDataError("Reviewed Missed Issues source path is outside this project's reviewed dataset folder.")
            dataset_summary = {
                **dataset_summary,
                "sources": lineage_source_records,
                "reviewed_missed_issues_included": any(bool(item.get("reviewed_missed_issues")) for item in lineage_source_records),
                "confirmed_positive_feedback_included": any(bool(item.get("confirmed_positive_feedback")) for item in lineage_source_records),
                "reviewed_missed_issues_images": int(virtual_dataset_manifest.get("reviewed_missed_issues_images", 0) or 0),
                "confirmed_positive_feedback_images": int(virtual_dataset_manifest.get("confirmed_positive_feedback_images", 0) or 0),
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
        _cuda_available = False
        try:
            import torch as _probe_torch
            _cuda_available = bool(_probe_torch.cuda.is_available())
        except Exception:
            _cuda_available = False
        if isinstance(training_device, str) and training_device.strip().casefold() in {"", "auto"} and not _cuda_available:
            training_device = "cpu"
            over["device"] = "cpu"
        elif not _cuda_available and _is_cuda_training_device(training_device, True):
            raise YOLO26OBBError(
                f"CUDA training device {training_device!r} was requested, but CUDA is unavailable on this host. "
                "Switch Device to 'auto' or 'cpu', or install CUDA PyTorch via Install_Training_Components.bat."
            )
        # Fail before training begins if the selected CUDA backend lacks native NMS.
        if _is_cuda_training_device(training_device, _cuda_available):
            try:
                import torch
                import torchvision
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
        available_ram: int | None = None
        if saved.get("AutoWorkers", True) and effective_workers > 0:
            from .training_performance import available_host_memory_bytes
            available_ram = available_host_memory_bytes()
            if available_ram is not None:
                queue_budget = min(4 * 1024**3, max(0, available_ram // 8))
                batch_bytes = max(1, batch * request.imgsz_h * request.imgsz_w * 6)
                effective_workers = max(1, min(effective_workers, queue_budget // batch_bytes))
        if os.name == "nt" and max(int(request.imgsz_h or 640), int(request.imgsz_w or 640)) >= 960:
            win_cap = 4 if (available_ram is None or available_ram >= 12 * 1024**3) else 2
            effective_workers = min(int(effective_workers), win_cap)
        if str(over.get("cache", "")).strip().lower() == "disk" and max(int(request.imgsz_h or 640), int(request.imgsz_w or 640)) >= 960:
            logging.getLogger(__name__).warning(
                "Cache='disk' writes uncompressed .npy tiles (~3.15 MB/tile at 1024x1024, 20x larger than PNG/JPEG) "
                "and can bottleneck NTFS/USB disk throughput; set Cache='False' or 'ram' for faster GPU epochs."
            )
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

        if resume_dir is None:
            if bool(getattr(request, "thermal_aug", False)):
                over["hsv_h"] = 0.0
                over["hsv_s"] = 0.0
                over["degrees"] = 0.0
                over["flipud"] = 0.0
            # RAD-03: Never pass optimizer="auto" when fine-tuning warm domain weights (avoids Epoch-2 LR shock).
            _opt_low = str(over.get("optimizer", saved.get("Optimizer", "auto")) or "auto").strip().lower()
            if saved.get("FineTune") and weights and _opt_low == "auto":
                logging.getLogger(__name__).info(
                    "RAD-03: Translating optimizer='auto' to explicit 'AdamW' for warm fine-tune checkpoint %s.",
                    weights,
                )
                over["optimizer"] = "AdamW"
                _opt_low = "adamw"
            # Match Ultralytics build_optimizer() rule (`self.args.warmup_bias_lr = 0.0 # no higher than 0.01 for Adam`)
            if _opt_low in {"adam", "adamw", "nadam", "radam", "auto"}:
                _cur_wb = float(over.get("warmup_bias_lr", saved.get("Warmup_Bias_LR", 0.1)) or 0.0)
                if _cur_wb > 0.01:
                    logging.getLogger(__name__).info(
                        "Clamping warmup_bias_lr from %s to 0.0 for %s optimizer stability (Ultralytics AdamW rule).",
                        _cur_wb,
                        _opt_low,
                    )
                    over["warmup_bias_lr"] = 0.0
            # Keep close_mosaic strictly below total epochs so Mosaic is not disabled before Epoch 1
            _cur_cm = int(over.get("close_mosaic", saved.get("Close_Mosaic", 10)) or 0)
            if _cur_cm > 0 and _cur_cm >= int(epochs):
                over["close_mosaic"] = max(0, int(epochs) - 2)

        resumed_meta: dict[str, Any] = {}
        if resume_dir is not None and (resume_dir / "run_metadata.json").is_file():
            try:
                resumed_meta = json.loads((resume_dir / "run_metadata.json").read_text(encoding="utf-8"))
            except Exception:
                resumed_meta = {}
        eff_se = bool(getattr(request, "se_attention", False)) or bool(resumed_meta.get("se_attention", False))
        eff_nwd = bool(getattr(request, "nwd_loss", False)) or bool(resumed_meta.get("nwd_loss", False))
        mine_hotspot = bool(getattr(request, "hotspot_mining", False))
        eff_inc = bool(getattr(request, "incomplete_label_ignore", False)) or bool(
            resumed_meta.get("incomplete_label_ignore", False)
        )
        eff_warmup = _effective_ignore_warmup(getattr(request, "incomplete_label_warmup_epochs", None), resumed_meta)
        eff_freeze_bn = bool(getattr(request, "freeze_bn_stats", False)) or bool(
            resumed_meta.get("freeze_bn_stats", False)
        )
        raw_vp = getattr(request, "val_period", None)
        if raw_vp is None:
            raw_vp = saved.get("ValPeriod", 1)
        effective_val_period = max(1, min(50, int(raw_vp or 1)))
        eff_cuda_fast_kernels = bool(getattr(request, "cuda_fast_kernels", False)) and (not effective_deterministic)
        eff_one_cycle_lr = (
            bool(getattr(request, "one_cycle_lr", False))
            or bool(saved.get("OneCycleLR", False))
            or bool(resumed_meta.get("one_cycle_lr", False))
        )
        eff_one_cycle_pct = max(
            0.05,
            min(
                0.50,
                float(
                    getattr(request, "one_cycle_pct_start", None)
                    or resumed_meta.get("one_cycle_pct_start", 0.25)
                    or 0.25
                ),
            ),
        )
        if eff_one_cycle_lr and resume_dir is None:
            over["warmup_epochs"] = 0.0
        cfg = YOLO26OBBConfig(
            device=training_device,
            variant=variant,
            imgsz=(request.imgsz_h, request.imgsz_w),
            rect=bool(saved["Rect"]),
            seed=configured_seed,
            se_attention=eff_se,
            nwd_loss=eff_nwd,
            hotspot_mining=mine_hotspot,
            incomplete_label_ignore=eff_inc,
            incomplete_label_warmup_epochs=eff_warmup,
            incomplete_ignore_thresh=max(0.20, min(0.90, float(saved.get("IncompleteIgnoreThresh", 0.35) or 0.35))),
            cls_pos_weight=max(0.5, min(4.0, float(saved.get("Cls_PW", 1.45) or 1.45))),
            freeze_bn_stats=eff_freeze_bn,
            one_cycle_lr=eff_one_cycle_lr,
            one_cycle_pct_start=eff_one_cycle_pct,
            technology_filter=tech_filter if dataset_parent_value else str(getattr(request, "technology_filter", "all") or "all"),
            pretrained_backbone=True,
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
                from .config import load_legacy_v1_class_map, canonical_class_entries
                legacy_map = load_legacy_v1_class_map()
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
        effective_amp = bool(saved.get("AMP", True)) and _is_cuda_training_device(training_device, _cuda_available)

        root_logger = logging.getLogger()
        file_handler = logging.FileHandler(log_path, encoding="utf-8")
        file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root_logger.addHandler(file_handler)
        started_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
        # HR-87-OVERNIGHT-STABILITY: Guard against Windows host RAM exhaustion when cache='ram' on low-RAM hosts,
        # and ensure PyTorch CUDA allocator fragmentation guard is set.
        if str(over.get("cache", "")).strip().lower() == "ram":
            try:
                from .training_performance import available_host_memory_bytes
                avail_ram = available_host_memory_bytes()
                if avail_ram is not None and avail_ram < 4 * 1024**3:
                    over["cache"] = "disk"
                    logging.getLogger(__name__).warning(
                        "Available host RAM is low (%.2f GiB < 4 GiB); switched cache='ram' to cache='disk' for overnight stability.",
                        avail_ram / (1024**3),
                    )
            except Exception:
                logging.getLogger(__name__).debug("RAM check for cache='ram' skipped", exc_info=True)
        if not os.environ.get("PYTORCH_ALLOC_CONF") and not os.environ.get("PYTORCH_CUDA_ALLOC_CONF"):
            _alloc_conf = "max_split_size_mb:128" if os.name == "nt" else "expandable_segments:True"
            os.environ["PYTORCH_ALLOC_CONF"] = _alloc_conf
            os.environ["PYTORCH_CUDA_ALLOC_CONF"] = _alloc_conf

        hardware_metadata: dict[str, Any] = {}
        try:
            import torch
            if eff_cuda_fast_kernels and _is_cuda_training_device(training_device, bool(torch.cuda.is_available())):
                if getattr(getattr(torch.backends, "cuda", None), "matmul", None) is not None:
                    torch.backends.cuda.matmul.allow_tf32 = True
                _force_cudnn_bench = str(os.environ.get("SOLARPV_CUDNN_BENCHMARK", "")).strip().lower() in {"1", "true", "yes", "on"}
                if getattr(torch.backends, "cudnn", None) is not None:
                    torch.backends.cudnn.allow_tf32 = True
                    # HR-91-TRAIN-FAST-START: Keep cuDNN benchmark OFF by default so Epoch 1 never stalls
                    # 2-3 min on batch 0 and another 2-3 min on the final partial batch re-profiling shapes.
                    # TF32 TensorCores remain ON with zero startup penalty (opt in via SOLARPV_CUDNN_BENCHMARK=1).
                    torch.backends.cudnn.benchmark = bool(_force_cudnn_bench)
                logging.getLogger(__name__).info(
                    "Enabled Fast CUDA TF32 kernels (cuDNN benchmark=%s) for fast-start fixed-tile training.",
                    "ON" if _force_cudnn_bench else "OFF",
                )
            hardware_metadata["torch_version"] = str(torch.__version__)
            hardware_metadata["cuda_runtime_version"] = str(torch.version.cuda or "")
            hardware_metadata["cuda_available"] = bool(torch.cuda.is_available())
            hardware_metadata["cuda_matmul_allow_tf32"] = bool(getattr(getattr(torch.backends, "cuda", None), "matmul", None) and torch.backends.cuda.matmul.allow_tf32)
            hardware_metadata["cudnn_allow_tf32"] = bool(getattr(torch.backends, "cudnn", None) and torch.backends.cudnn.allow_tf32)
            hardware_metadata["cudnn_benchmark"] = bool(getattr(torch.backends, "cudnn", None) and torch.backends.cudnn.benchmark)
            hardware_metadata["cudnn_deterministic"] = bool(getattr(torch.backends, "cudnn", None) and torch.backends.cudnn.deterministic)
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
            "amp_enabled": effective_amp,
            "weights_init_mode": (
                "resume_checkpoint" if resume_dir is not None
                else "finetune_checkpoint" if weights is not None
                else "pretrained_backbone_transfer" if getattr(adapter, "_pretrained_backbone_path", None)
                else "scratch_yaml"
            ),
            "pretrained_backbone_path": getattr(adapter, "_pretrained_backbone_path", None),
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
            "hotspot_mining": mine_hotspot,
            "incomplete_label_ignore": eff_inc,
            "incomplete_label_warmup_epochs": eff_warmup,
            "freeze_bn_stats": eff_freeze_bn,
            "val_period": int(effective_val_period),
            "cuda_fast_kernels": bool(eff_cuda_fast_kernels),
            "one_cycle_lr": bool(eff_one_cycle_lr),
            "one_cycle_pct_start": float(eff_one_cycle_pct),
            "sequential_tech_order": str(getattr(request, "sequential_tech_order", "none") or "none"),
            "sequential_stage_epochs": getattr(request, "sequential_stage_epochs", None),
            "sequential_consolidation_epochs": getattr(request, "sequential_consolidation_epochs", None),
            "sequential_stage_lr0": getattr(request, "sequential_stage_lr0", None),
            "sequential_consolidation_lr0": getattr(request, "sequential_consolidation_lr0", None),
            "sequential_stage_freeze": getattr(request, "sequential_stage_freeze", None),
            "replay_mix_fraction": max(0.0, min(0.30, float(getattr(request, "replay_mix_fraction", 0.0) or 0.0))),
            "thermal_aug": bool(getattr(request, "thermal_aug", False)),
            "sequential_class_finetuning": bool(getattr(request, "sequential_class_finetuning", False)),
            "focus_classes": (list(dict.fromkeys(int(c) for c in request.focus_classes)) if getattr(request, "focus_classes", None) else None),
            "log_file": log_path.name,
            "image_size_hw": [request.imgsz_h, request.imgsz_w],
            "class_map_hash": dataset_class_map.hash,
            "class_map_schema_version": dataset_class_map.schema_version,
            "class_map_profile": dataset_class_map.profile,
            "num_classes": len(dataset_class_map.model_by_index),
            "run_dir": str(run_dir.resolve()),
            "install_folder": str(app_home),
            "app_version": str(__import__("thermoai").__version__),
            "trained_classes": (
                None
                if (weights is not None and resolve_trained_classes_for_checkpoint(weights) is None)
                else (
                    sorted({
                        int(c)
                        for src in (dataset_summary.get("sources") or [])
                        if isinstance(src, dict)
                        for key in ("classes_present_indices", "classes_present")
                        for c in (src.get(key) or [])
                        if not isinstance(c, bool) and isinstance(c, (int, float)) and int(c) >= 0
                    } | set(
                        (resolve_trained_classes_for_checkpoint(weights) or ())
                        if weights is not None else ()
                    )) or None
                )
            ),
            "status": "running",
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
        # HR-60-TRAIN-CFG: Write resolved_run_config.json after seed, thermal_aug, warmup_bias_lr,
        # close_mosaic, AMP, workers, and architecture variant are finalized.
        try:
            from . import __version__ as _app_version
            _write_run_metadata(
                run_dir / "resolved_run_config.json",
                {
                    "version": _app_version,
                    "app_version": _app_version,
                    "run_name": run_name,
                    "resumed": resume_dir is not None,
                    "variant": variant,
                    "device": str(training_device),
                    "epochs": int(epochs),
                    "batch": int(batch),
                    "imgsz": [int(request.imgsz_h), int(request.imgsz_w)],
                    "seed": int(configured_seed),
                    "deterministic": bool(effective_deterministic),
                    "deterministic_source": deterministic_source,
                    "amp_enabled": bool(effective_amp),
                    "workers_effective": int(effective_workers),
                    "se_attention": bool(eff_se),
                    "nwd_loss": bool(eff_nwd),
                    "hotspot_mining": mine_hotspot,
                    "incomplete_label_ignore": bool(eff_inc),
                    "incomplete_label_warmup_epochs": (None if eff_warmup is None else int(eff_warmup)),
                    "freeze_bn_stats": bool(eff_freeze_bn),
                    "val_period": int(effective_val_period),
                    "cuda_fast_kernels": bool(eff_cuda_fast_kernels),
                    "one_cycle_lr": bool(eff_one_cycle_lr),
                    "one_cycle_pct_start": float(eff_one_cycle_pct),
                    "sequential_tech_order": str(getattr(request, "sequential_tech_order", "none") or "none"),
                    "sequential_stage_epochs": getattr(request, "sequential_stage_epochs", None),
                    "sequential_consolidation_epochs": getattr(request, "sequential_consolidation_epochs", None),
                    "sequential_stage_lr0": getattr(request, "sequential_stage_lr0", None),
                    "sequential_consolidation_lr0": getattr(request, "sequential_consolidation_lr0", None),
                    "sequential_stage_freeze": getattr(request, "sequential_stage_freeze", None),
                    "overrides": dict(over),
                },
            )
        except Exception as _cfg_exc:
            logging.getLogger(__name__).warning("Could not write resolved_run_config.json: %s", _cfg_exc)
        _abort_if_cancelled("pre-training preflight")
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
            _publish_training_pause_state_stage(
                state,
                store=store,
                training_job_id=training_job_id,
                update_training_snapshot=update_training_snapshot,
            )

        def _handle_cancellation() -> dict[str, Any]:
            return _handle_training_cancellation_stage(
                app_home=app_home,
                store=store,
                training_job_id=training_job_id,
                training_run_id=training_run_id,
                project_id=training_project["id"],
                run_name=run_name,
                run_dir=run_dir,
                started_utc=started_utc,
                initial_metadata=initial_metadata,
                dataset_record_path=request.dataset_parent or str(data_yaml),
                data_yaml=data_yaml,
                dataset_class_map=dataset_class_map,
                dataset_summary=dataset_summary,
                split_strategy_used=split_strategy_used,
                adapter=adapter,
                read_run_metrics_fn=read_run_metrics,
                persist_lineage_fn=persist_training_dataset_lineage,
                cleanup_cache_fn=cleanup_virtual_dataset_cache,
                update_training_snapshot=update_training_snapshot,
            )

        def _run_stage_with_overnight_recovery(
            *,
            stage_yaml: Path,
            stage_epochs: int,
            stage_name: str,
            stage_dir_path: Path,
            stage_weights: Path | None,
            stage_overrides: dict[str, Any],
            allow_legacy: bool,
            stage_info_dict: dict[str, Any] | None = None,
            rebuild_before_first: bool = True,
        ) -> None:
            _run_training_stage_with_overnight_recovery(
                adapter=adapter,
                runs_dir=runs_dir,
                run_dir=run_dir,
                batch=batch,
                effective_workers=effective_workers,
                effective_amp=effective_amp,
                effective_val_period=effective_val_period,
                strict_variant=bool(request.variant),
                worker_context=worker_context,
                abort_if_cancelled=_abort_if_cancelled,
                publish_training_pause_state=publish_training_pause_state,
                stage_yaml=stage_yaml,
                stage_epochs=stage_epochs,
                stage_name=stage_name,
                stage_dir_path=stage_dir_path,
                stage_weights=stage_weights,
                stage_overrides=stage_overrides,
                allow_legacy=allow_legacy,
                stage_info_dict=stage_info_dict,
                rebuild_before_first=rebuild_before_first,
            )

        seq_class_enabled = bool(getattr(request, "sequential_class_finetuning", False))
        seq_tech_order = str(getattr(request, "sequential_tech_order", "none") or "none").strip().casefold()
        if seq_tech_order not in {"none", "poly_then_thinfilm", "thinfilm_then_poly"}:
            seq_tech_order = "none"
        use_sequential = (seq_class_enabled or seq_tech_order != "none") and resume_dir is None

        try:
            with prevent_windows_sleep_during_training(), log_path.open("a", encoding="utf-8") as log_handle, redirect_stdout(log_handle), redirect_stderr(log_handle):
                if use_sequential:
                    from .training import (
                        plan_sequential_focus_stages,
                        stage_class_virtual_dataset,
                        stage_technology_virtual_dataset,
                    )

                    replay_frac = max(0.0, min(0.5, float(getattr(request, "focus_replay_fraction", 0.15) if getattr(request, "focus_replay_fraction", None) is not None else 0.15)))
                    stage_epochs = max(1, int(getattr(request, "sequential_stage_epochs", None) or epochs))
                    raw_cons_ep = getattr(request, "sequential_consolidation_epochs", None)
                    # HR-85-STRICT-FOCUS-CLASS-SELECTION: When sequential focus-class training is enabled,
                    # default consolidation_epochs to 0 so unselected classes are NEVER auto-scheduled unless
                    # the user explicitly requests consolidation epochs > 0.
                    consolidation_epochs = (
                        max(0, int(raw_cons_ep))
                        if raw_cons_ep is not None
                        else (0 if seq_class_enabled else max(1, min(stage_epochs, max(1, stage_epochs // 3))))
                    )
                    stage_lr0_override = getattr(request, "sequential_stage_lr0", None)
                    cons_lr0_override = getattr(request, "sequential_consolidation_lr0", None)
                    stage_freeze_override = getattr(request, "sequential_stage_freeze", None)

                    tech_sequence: list[str | None] = (
                        ["crystalline_silicon", "thin_film"]
                        if seq_tech_order == "poly_then_thinfilm"
                        else (["thin_film", "crystalline_silicon"] if seq_tech_order == "thinfilm_then_poly" else [None])
                    )

                    stage_cache_root = app_home / "cache" / "datasets" / f"seq_{training_job_id}"
                    planned_stages: list[dict[str, Any]] = []
                    if seq_class_enabled:
                        stage_plan = plan_sequential_focus_stages(
                            data_yaml,
                            getattr(request, "focus_classes", None),
                            dataset_class_names,
                            tech_sequence=tech_sequence,
                        )
                        planned_stages = list(stage_plan["planned_stages"])
                        if stage_plan.get("missing_train_classes"):
                            miss_labels = [
                                f"{dataset_class_names[c]} (#{c})"
                                for c in stage_plan["missing_train_classes"]
                                if 0 <= int(c) < len(dataset_class_names)
                            ]
                            logging.getLogger(__name__).warning(
                                "HR-85-STRICT-FOCUS-CLASS-SELECTION: Skipping selected focus class(es) with 0 training instances: %s",
                                ", ".join(miss_labels),
                            )
                        skipped_zv_details = list(stage_plan.get("skipped_zero_val_details") or [])
                        zv_warning = stage_plan.get("zero_val_warning")
                        if skipped_zv_details and zv_warning:
                            logging.getLogger(__name__).warning(
                                "HR-86-SKIP-ZERO-VAL-FOCUS-CLASSES: %s", zv_warning
                            )
                            store.update_job(training_job_id, phase="training", message=f"Warning: {zv_warning}")
                            update_training_snapshot(
                                status="running", phase="training", message=f"Warning: {zv_warning}",
                                run_name=run_name, run_dir=str(run_dir.resolve()),
                            )
                        initial_metadata["strict_focus_class_selection"] = True
                        initial_metadata["scheduled_focus_classes"] = list(stage_plan["scheduled_focus_classes"])
                        initial_metadata["skipped_zero_val_focus_classes"] = skipped_zv_details
                        initial_metadata["zero_val_focus_warning"] = zv_warning
                        _write_run_metadata(run_dir / "run_metadata.json", initial_metadata)
                        logging.getLogger(__name__).info(
                            "HR-85-STRICT-FOCUS-CLASS-SELECTION: Scheduled %d strict sequential stage(s) exclusively for focus class(es): %s",
                            len(planned_stages),
                            [dataset_class_names[int(c)] for c in stage_plan["scheduled_focus_classes"]],
                        )
                    else:
                        for tech_step in tech_sequence:
                            if tech_step is not None:
                                planned_stages.append({"tech": tech_step, "cls_idx": None})

                    materialized_stages: list[dict[str, Any]] = []
                    for s_num, spec in enumerate(planned_stages, start=1):
                        if spec["tech"] is not None:
                            slug = f"stage_{s_num:02d}_{'poly' if spec['tech'] == 'crystalline_silicon' else 'thinfilm'}"
                            if spec["cls_idx"] is not None:
                                slug += f"_cls_{spec['cls_idx']}"
                            s_info = stage_technology_virtual_dataset(
                                data_yaml,
                                spec["tech"],
                                stage_cache_root / slug,
                                replay_fraction=replay_frac,
                                seed=configured_seed + s_num,
                                class_index=spec["cls_idx"],
                            )
                            if s_info.get("empty"):
                                logging.getLogger(__name__).info(
                                    "Skipping empty sequential stage %s (0 matching training images).", slug
                                )
                                continue
                            s_info["slug"] = slug
                            materialized_stages.append(s_info)
                        else:
                            slug = f"stage_{s_num:02d}_cls_{spec['cls_idx']}"
                            s_info = stage_class_virtual_dataset(
                                data_yaml,
                                int(spec["cls_idx"]),
                                stage_cache_root / slug,
                                replay_fraction=replay_frac,
                                seed=configured_seed + s_num,
                            )
                            s_info["slug"] = slug
                            materialized_stages.append(s_info)

                    if not materialized_stages:
                        raise TrainingDataError("Sequential fine-tuning found no non-empty stages in the dataset.")

                    # HR-88-UNTRAINED-LAYOUT-CLASSES-UI-AND-INFERENCE-GUARD:
                    # On strict sequential focus runs without all-class consolidation, record ONLY the classes
                    # actually trained in materialized stages (plus prior checkpoint trained classes) so
                    # unselected/untrained classes are never falsely marked trained in run_metadata.json.
                    if seq_class_enabled and consolidation_epochs == 0:
                        prior_tc = resolve_trained_classes_for_checkpoint(weights) if weights is not None else ()
                        if prior_tc is not None:
                            stage_trained_set: set[int] = set(int(c) for c in prior_tc)
                            for st_m in materialized_stages:
                                if st_m.get("target_class_index") is not None:
                                    stage_trained_set.add(int(st_m["target_class_index"]))
                                st_mp = Path(st_m["stage_dir"]) / "supervision_manifest.json"
                                if st_mp.is_file():
                                    try:
                                        from .folder_supervision import _extract_manifest_positive_classes
                                        st_doc = json.loads(st_mp.read_text(encoding="utf-8-sig"))
                                        stage_trained_set.update(_extract_manifest_positive_classes(st_doc, len(dataset_class_names)))
                                    except (OSError, ValueError, json.JSONDecodeError):
                                        logging.getLogger(__name__).debug("Stage manifest trained-class union skipped", exc_info=True)
                            if stage_trained_set:
                                initial_metadata["trained_classes"] = sorted(stage_trained_set)
                                _write_run_metadata(run_dir / "run_metadata.json", initial_metadata)

                    current_weights = weights
                    total_stages = len(materialized_stages) + (1 if consolidation_epochs > 0 else 0)
                    last_stage_dir: Path | None = None
                    try:
                        for stage_idx, stage_info in enumerate(materialized_stages, start=1):
                            cancel_file_value = worker_context.get("cancel_file")
                            if cancel_file_value and Path(cancel_file_value).is_file():
                                break
                            tech_prefix = f"{stage_info['target_technology_label']} · " if stage_info.get("target_technology_label") else ""
                            cls_suffix = f" (class {stage_info['target_class_index']})" if stage_info.get("target_class_index") is not None else ""
                            stage_label = f"{tech_prefix}{stage_info['target_class_name']}".strip()
                            stage_msg = (
                                f"Stage {stage_idx}/{total_stages}: {stage_label}{cls_suffix} "
                                f"({stage_info['focus_train_count']} focus + {stage_info['replay_train_count']} replay · {stage_epochs} ep)"
                            )
                            store.update_job(training_job_id, phase="training", message=stage_msg)
                            update_training_snapshot(
                                status="running", phase="training", message=stage_msg,
                                run_name=run_name, run_dir=str(run_dir.resolve()),
                            )
                            stage_name = f"{run_name}/{stage_info['slug']}"
                            stage_dir = runs_dir / stage_name
                            stage_dir.mkdir(parents=True, exist_ok=True)
                            stage_over = dict(over)
                            if stage_lr0_override is not None:
                                stage_over["lr0"] = float(stage_lr0_override)
                            if stage_freeze_override is not None:
                                stage_over["freeze"] = int(stage_freeze_override)

                            _run_stage_with_overnight_recovery(
                                stage_yaml=Path(stage_info["data_yaml"]),
                                stage_epochs=stage_epochs,
                                stage_name=stage_name,
                                stage_dir_path=stage_dir,
                                stage_weights=current_weights,
                                stage_overrides=stage_over,
                                allow_legacy=(bool(saved["FineTune"]) and stage_idx == 1),
                                stage_info_dict={
                                    "index": stage_idx,
                                    "total": total_stages,
                                    "class_index": int(stage_info["target_class_index"]) if stage_info.get("target_class_index") is not None else -1,
                                    "label": stage_label,
                                },
                                rebuild_before_first=True,
                            )
                            best_candidate = stage_dir / "weights" / "best.pt"
                            last_candidate = stage_dir / "weights" / "last.pt"
                            if best_candidate.is_file() and best_candidate.stat().st_size > 0:
                                current_weights = best_candidate
                            elif last_candidate.is_file() and last_candidate.stat().st_size > 0:
                                current_weights = last_candidate
                            last_stage_dir = stage_dir
                            if current_weights is not None and Path(current_weights).is_file():
                                (run_dir / "weights").mkdir(parents=True, exist_ok=True)
                                _safe_copy2_retry(Path(current_weights), run_dir / "weights" / "last.pt")
                            # Only release between stages; final-stage registration must precede GPU/GC cleanup.
                            if stage_idx < total_stages:
                                _release_trainer_memory(adapter)

                        cancel_file_value = worker_context.get("cancel_file")
                        if consolidation_epochs > 0 and not (cancel_file_value and Path(cancel_file_value).is_file()):
                            consolidation_msg = f"Stage {total_stages}/{total_stages}: All-class & all-tech consolidation pass ({consolidation_epochs} epoch(s))"
                            store.update_job(training_job_id, phase="training", message=consolidation_msg)
                            update_training_snapshot(
                                status="running", phase="training", message=consolidation_msg,
                                run_name=run_name, run_dir=str(run_dir.resolve()),
                            )
                            final_name = f"{run_name}/stage_final_consolidation"
                            final_dir = runs_dir / final_name
                            final_dir.mkdir(parents=True, exist_ok=True)
                            cons_over = dict(over)
                            cons_over["freeze"] = 0
                            if cons_lr0_override is not None:
                                cons_over["lr0"] = float(cons_lr0_override)
                            elif stage_lr0_override is not None:
                                cons_over["lr0"] = max(1e-5, float(stage_lr0_override) * 0.6)
                            from dataclasses import replace as _dc_replace
                            prev_cons_cfg = adapter.config
                            cons_updates: dict[str, Any] = {}
                            if bool(getattr(adapter.config, "freeze_bn_stats", False)):
                                cons_updates["freeze_bn_stats"] = False
                                logging.getLogger(__name__).info(
                                    "HR-88-CONSOLIDATION-BN: Disabling freeze_bn_stats on unfrozen stage_final_consolidation "
                                    "(freeze=0) so BatchNorm running stats adapt across all classes/technologies."
                                )
                            if bool(getattr(adapter.config, "incomplete_label_ignore", False)) and getattr(adapter.config, "incomplete_label_warmup_epochs", None) != 0:
                                cons_updates["incomplete_label_warmup_epochs"] = 0
                                logging.getLogger(__name__).info(
                                    "HR-88-CONSOLIDATION-WARMUP: Setting incomplete_label_warmup_epochs=0 on stage_final_consolidation."
                                )
                            if cons_updates:
                                adapter.config = _dc_replace(adapter.config, **cons_updates)
                            try:
                                _run_stage_with_overnight_recovery(
                                    stage_yaml=data_yaml,
                                    stage_epochs=consolidation_epochs,
                                    stage_name=final_name,
                                    stage_dir_path=final_dir,
                                    stage_weights=current_weights,
                                    stage_overrides=cons_over,
                                    allow_legacy=False,
                                    stage_info_dict={
                                        "index": total_stages,
                                        "total": total_stages,
                                        "class_index": -1,
                                        "label": "All-class consolidation",
                                    },
                                    rebuild_before_first=True,
                                )
                            finally:
                                adapter.config = prev_cons_cfg
                            last_stage_dir = final_dir

                        if last_stage_dir is not None and (last_stage_dir / "weights").is_dir():
                            (run_dir / "weights").mkdir(parents=True, exist_ok=True)
                            for wf in ("best.pt", "last.pt"):
                                src_w = last_stage_dir / "weights" / wf
                                if src_w.is_file():
                                    _safe_copy2_retry(src_w, run_dir / "weights" / wf)
                            for artifact_item in last_stage_dir.iterdir():
                                if (
                                    artifact_item.is_file()
                                    and not artifact_item.is_symlink()
                                    and artifact_item.name != "run_metadata.json"
                                    and artifact_item.suffix.lower() in {".csv", ".json", ".yaml", ".png", ".jpg"}
                                ):
                                    _safe_copy2_retry(artifact_item, run_dir / artifact_item.name)
                    finally:
                        shutil.rmtree(stage_cache_root, ignore_errors=True)
                else:
                    _run_stage_with_overnight_recovery(
                        stage_yaml=data_yaml,
                        stage_epochs=epochs,
                        stage_name=run_name,
                        stage_dir_path=run_dir,
                        stage_weights=weights,
                        stage_overrides=dict(over),
                        allow_legacy=bool(saved["FineTune"]),
                        stage_info_dict=None,
                        rebuild_before_first=False,
                    )
                _abort_if_cancelled("post-training replay bank")
                store.update_job(training_job_id, phase="finalizing", message="Training finished; refreshing replay bank.")
                update_training_snapshot(status="running", phase="finalizing", message="Training finished; refreshing replay bank.")
                if dataset_parent_value and data_yaml is not None and data_yaml.is_file():
                    try:
                        update_replay_bank(app_home / "replay_bank", data_yaml, seed=request.split_seed)
                    except Exception:
                        logging.exception("Could not update persistent replay bank after training for %s", training_job_id)
        finally:
            try:
                root_logger.removeHandler(file_handler)
                file_handler.close()
            except Exception:
                logging.getLogger(__name__).debug("Non-fatal fallback at line 1339", exc_info=True)
            try:
                if log_path is not None and log_path.is_file() and run_dir is not None and run_dir.is_dir():
                    shutil.copy2(log_path, run_dir / "training.log")
            except OSError:
                logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 1346")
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
        store.update_job(training_job_id, phase="finalizing", message="Registering the trained checkpoint.")
        update_training_snapshot(status="running", phase="finalizing", message="Registering the trained checkpoint.")
        models_dir = app_home / "models"
        models_dir.mkdir(parents=True, exist_ok=True)
        model_target = models_dir / f"{run_name}_{selected_weights.stem}.pt"
        # Stage on the destination filesystem; publish only a complete checkpoint.
        fd, staged_name = tempfile.mkstemp(prefix=".checkpoint-", suffix=".tmp", dir=models_dir)
        os.close(fd)
        staged_model = Path(staged_name)
        try:
            shutil.copy2(selected_weights, staged_model)
            from .core.filesystem import atomic_replace_with_retry
            atomic_replace_with_retry(staged_model, model_target)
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
        # The bundle is generated on demand by the existing training metrics download route.
        # Large checkpoint compression must not delay or prevent the atomic completion transaction.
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
            metadata = _reconcile_completed_training_metadata(
                metadata,
                run_dir=run_dir,
                trainer=trainer,
                metrics=metrics,
                requested_epochs=int(epochs),
                selected_weights=selected_weights,
                selected_sha256=precomputed_model_sha256,
            )
            _write_run_metadata(run_dir / "run_metadata.json", metadata)
            training_result = {"run_name": run_name, "run_dir": str(run_dir.resolve()),
                               "model_id": model_id, "dataset_id": dataset_id,
                               "model_path": model_copy, "metrics": metrics,
                               "variant": variant, "optimizer_requested": str(over.get("optimizer", saved.get("Optimizer", "auto"))),
                               "optimizer_resolved": actual_optimizer, "split_strategy": split_strategy_used,
                               "dataset_lineage": dataset_lineage}
            store.update_job(training_job_id, status="completed", phase="completed",
                             message="Training completed.", result=training_result, connection=connection)
        # HR-96-SNAPSHOT-BEFORE-CLEANUP: Publish terminal completed snapshot & alert immediately after DB commit,
        # strictly BEFORE DataLoader worker teardown, virtual dataset cache cleanup, GC, or CUDA cache flushing.
        generated_model_yaml_str = str(adapter.generated_yaml_path) if adapter.generated_yaml_path else None
        update_training_snapshot(
            status="completed", message="Training completed.",
            run_name=run_name, run_dir=str(run_dir.resolve()),
            ended_utc=ended_utc, metrics=metrics, error=None,
        )
        try:
            from . import email_delivery as _mail
            if _mail.enabled(app_home) and _mail.configured(app_home):
                _mail.enqueue_run_stopped(
                    app_home, training_job_id, kind="training", status="completed",
                    run_name=str(run_name or ""), message="Training run finished cleanly.",
                )
        except Exception:
            logging.getLogger(__name__).debug("Run-stopped email alert skipped on complete", exc_info=True)
        # HR-96-NONBLOCKING-DATALOADER-TEARDOWN & HR-96-FAST-CACHE-CLEANUP:
        # Detach and shut down DataLoader workers with a strict timeout before deleting virtual_merge_* caches or running GC.
        _teardown_trainer_dataloaders_nonblocking(trainer)
        cache_cleanup = cleanup_virtual_dataset_cache()
        update_training_snapshot(
            status="completed", message="Training completed.",
            run_name=run_name, run_dir=str(run_dir.resolve()),
            ended_utc=ended_utc, metrics=metrics, cache_cleanup=cache_cleanup, error=None,
        )
        try:
            from .connectors.registry import get_connector_registry_for_app_home
            get_connector_registry_for_app_home(app_home).dispatch_event(
                "training.completed",
                {
                    "job_id": str(training_job_id),
                    "run_id": str(training_run_id),
                    "project_id": str(training_project["id"]),
                    "run_name": str(run_name or ""),
                    "model_id": model_id,
                    "epochs": int(epochs),
                },
            )
        except Exception:
            logging.getLogger(__name__).debug("Connector training.completed dispatch skipped", exc_info=True)
        _release_trainer_memory(adapter)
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
            "model_config_yaml": generated_model_yaml_str,
            "log_path": str((run_dir / "training.log").resolve()) if (run_dir / "training.log").is_file() else str(log_path.resolve()),
            "metrics": metrics,
            "cache_cleanup": cache_cleanup,
            "started_utc": started_utc,
            "ended_utc": ended_utc,
        }
    except TrainingCancelled:
        if initial_metadata is not None and run_dir is not None and data_yaml is not None:
            try:
                if log_path is not None and log_path.is_file():
                    shutil.copy2(log_path, run_dir / "training.log")
            except OSError:
                logging.getLogger(__name__).debug("Could not copy training.log during cancellation", exc_info=True)
            return _handle_cancellation()
        return _finalize_early_cancellation()
    except Exception as exc:
        cancel_file_value = worker_context.get("cancel_file") if isinstance(worker_context, dict) else None
        if cancel_file_value and Path(cancel_file_value).is_file():
            if initial_metadata is not None and run_dir is not None and data_yaml is not None:
                try:
                    if log_path is not None and log_path.is_file():
                        shutil.copy2(log_path, run_dir / "training.log")
                    return _handle_cancellation()
                except Exception:
                    logging.exception("Could not finalize cancelled training job %s", training_job_id)
            else:
                return _finalize_early_cancellation()
        failed_ended_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
        err_dict = {"type": type(exc).__name__, "message": str(exc)}
        if initial_metadata is not None and run_dir is not None:
            try:
                failed_metadata = {
                    **initial_metadata,
                    "status": "failed",
                    "ended_utc": failed_ended_utc,
                    "error": f"{type(exc).__name__}: {exc}",
                }
                _write_run_metadata(run_dir / "run_metadata.json", failed_metadata)
            except OSError:
                logging.warning("Could not persist failed run metadata", exc_info=True)
        if log_path is not None:
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                with log_path.open("a", encoding="utf-8") as handle:
                    handle.write(f"\nTRAINING ERROR: {type(exc).__name__}: {exc}\n")
            except OSError:
                logging.warning("Could not append the training failure to log %s", log_path, exc_info=True)
        try:
            store.update_job(training_job_id, status="failed", phase="failed",
                             message="Training failed.", error=err_dict)
        except Exception:
            logging.exception("Could not persist failed training job %s", training_job_id)
        # Publish terminal failed snapshot & alert BEFORE DataLoader/cache teardown.
        update_training_snapshot(
            status="failed", message="Training failed.", run_name=run_name or None,
            run_dir=str(run_dir.resolve()) if run_dir is not None else None,
            ended_utc=failed_ended_utc,
            error=err_dict,
        )
        try:
            from . import email_delivery as _mail
            if _mail.enabled(app_home) and _mail.configured(app_home):
                _mail.enqueue_run_stopped(
                    app_home, training_job_id, kind="training", status="failed",
                    run_name=str(run_name or ""), message=f"{type(exc).__name__}: {exc}",
                )
        except Exception:
            logging.getLogger(__name__).debug("Run-stopped email alert skipped on failure", exc_info=True)
        if adapter is not None and getattr(adapter, "model", None) is not None:
            _teardown_trainer_dataloaders_nonblocking(getattr(adapter.model, "trainer", None))
        cache_cleanup = cleanup_virtual_dataset_cache()
        update_training_snapshot(
            status="failed", message="Training failed.", run_name=run_name or None,
            run_dir=str(run_dir.resolve()) if run_dir is not None else None,
            ended_utc=failed_ended_utc,
            error=err_dict, cache_cleanup=cache_cleanup,
        )
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        # Release any remaining persistent loader workers non-blockingly before dropping the adapter's model reference.
        # Cleanup failures must not overwrite the original training outcome.
        if adapter is not None:
            try:
                model_obj = getattr(adapter, "model", None)
                if model_obj is not None:
                    _teardown_trainer_dataloaders_nonblocking(getattr(model_obj, "trainer", None))
            except Exception:
                logging.warning("Could not tear down training DataLoaders", exc_info=True)
            try:
                adapter.close()
            except Exception:
                logging.warning("Could not close training adapter", exc_info=True)
        if services.active_training_job_id == training_job_id:
            services.active_training_job_id = None
        if services.training_run_lock.locked():
            services.training_run_lock.release()
