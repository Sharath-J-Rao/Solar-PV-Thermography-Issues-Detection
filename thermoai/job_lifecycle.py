"""Framework-independent persisted job lifecycle operations.

The API layer translates JobLifecycleError into HTTP responses; this service owns
job state transitions and the on-disk pause/cancellation protocol.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any

from .filesystem import (
    PathBoundaryError,
    is_link_or_reparse_point,
    is_regular_nonsymlink_file,
    reject_linked_path_components,
)

_JOB_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class JobLifecycleError(RuntimeError):
    """A rejected job lifecycle operation with an API-neutral status code."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = int(status_code)
        self.detail = detail


class JobLifecycleService:
    """Own pause, resume, cancel and persisted-job retrieval without FastAPI."""

    def __init__(self, *, store: Any, app_home: str | Path) -> None:
        self.store = store
        self.app_home = Path(app_home).expanduser().absolute()

    @staticmethod
    def _validate_job_id(job_id: str) -> str:
        value = str(job_id)
        if not _JOB_ID.fullmatch(value):
            raise JobLifecycleError(422, "Job id contains unsupported characters.")
        return value

    def get_job(self, job_id: str) -> dict[str, Any]:
        """Execute get job on ``JobLifecycleService``."""
        safe_id = self._validate_job_id(job_id)
        item = self.store.get_job(safe_id)
        if item is None:
            raise JobLifecycleError(404, "Job not found.")
        return item

    def _training_control_paths(self, job_id: str, item: dict[str, Any]) -> tuple[Path, Path]:
        safe_id = self._validate_job_id(job_id)
        if item.get("kind") != "training":
            raise JobLifecycleError(409, "Only active training jobs support pause/resume.")
        worker_root = self.app_home / "cache" / "training_workers"
        try:
            if is_link_or_reparse_point(self.app_home / "cache") or is_link_or_reparse_point(worker_root):
                raise PathBoundaryError("Training worker control directory is a link or reparse point.")
            worker_root.mkdir(parents=True, exist_ok=True)
            reject_linked_path_components(self.app_home, worker_root, label="Training worker control directory")
        except (OSError, PathBoundaryError) as exc:
            raise JobLifecycleError(409, f"Training worker control directory is unsafe: {exc}") from exc
        expected_pause = worker_root / f"{safe_id}.pause"
        expected_cancel = worker_root / f"{safe_id}.cancel"
        progress = item.get("progress") or {}
        for field, expected in (("pause_file", expected_pause), ("cancel_file", expected_cancel)):
            saved = progress.get(field)
            if saved and os.path.normcase(str(Path(str(saved)).expanduser().absolute())) != os.path.normcase(str(expected.absolute())):
                raise JobLifecycleError(422, f"The saved {field} path is outside the training worker directory.")
        if is_link_or_reparse_point(expected_pause) or is_link_or_reparse_point(expected_cancel):
            raise JobLifecycleError(409, "Training worker control signals cannot be links or reparse points.")
        return expected_pause, expected_cancel

    def _write_training_control_state(
        self, job_id: str, item: dict[str, Any], *, state: str, phase: str, message: str,
    ) -> dict[str, Any]:
        progress = dict(item.get("progress") or {})
        pause_path, _ = self._training_control_paths(job_id, item)
        progress.update({
            "pause_file": str(pause_path),
            "pause_state": state,
            "pause_requested": state in {"pause_requested", "paused"},
            "pause_updated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
        self.store.update_job(job_id, phase=phase, message=message, progress=progress)
        return {"job_id": job_id, "status": state, "message": message}

    def pause(self, job_id: str) -> dict[str, Any]:
        """Execute pause on ``JobLifecycleService``."""
        safe_id = self._validate_job_id(job_id)
        item = self.store.get_job_status(safe_id)
        if item is None:
            raise JobLifecycleError(404, "Job not found.")
        if item.get("status") != "running" or item.get("phase") == "cancelling":
            raise JobLifecycleError(409, f"Training job cannot be paused while {item.get('status')}.")
        pause_path, cancel_path = self._training_control_paths(safe_id, item)
        if cancel_path.exists():
            raise JobLifecycleError(409, "A cancellation is already in progress; resume is not available.")
        try:
            if not pause_path.exists():
                flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                         | getattr(os, "O_NOFOLLOW", 0))
                descriptor = os.open(str(pause_path), flags, 0o600)
                try:
                    stream = os.fdopen(descriptor, "w", encoding="utf-8")
                except Exception:
                    try:
                        os.close(descriptor)
                    except OSError:
                        logging.getLogger(__name__).debug("Failed closing pause marker fd %s", descriptor, exc_info=True)
                    raise
                with stream:
                    stream.write(datetime.now(timezone.utc).isoformat(timespec="seconds"))
                    stream.flush()
                    os.fsync(stream.fileno())
            elif not is_regular_nonsymlink_file(pause_path):
                raise OSError("Existing pause signal is not a regular file.")
        except OSError as exc:
            raise JobLifecycleError(409, f"Could not safely request training pause: {exc}") from exc
        return self._write_training_control_state(
            safe_id, item, state="pause_requested", phase="pause_requested",
            message="Pause requested; training will stop at the next safe batch boundary.",
        )

    def resume(self, job_id: str) -> dict[str, Any]:
        """Execute resume on ``JobLifecycleService``."""
        safe_id = self._validate_job_id(job_id)
        item = self.store.get_job_status(safe_id)
        if item is None:
            raise JobLifecycleError(404, "Job not found.")
        if item.get("status") != "running" or item.get("phase") == "cancelling":
            raise JobLifecycleError(409, f"Training job cannot be resumed while {item.get('status')}.")
        pause_path, cancel_path = self._training_control_paths(safe_id, item)
        if cancel_path.exists():
            raise JobLifecycleError(409, "A cancellation is in progress; this training job cannot be resumed.")
        progress = dict(item.get("progress") or {})
        if progress.get("pause_state") not in {"pause_requested", "paused"} and not pause_path.exists():
            raise JobLifecycleError(409, "Training job is not paused or awaiting pause.")
        try:
            if pause_path.exists():
                if not is_regular_nonsymlink_file(pause_path):
                    raise OSError("Pause signal is not a regular file.")
                pause_path.unlink()
        except OSError as exc:
            raise JobLifecycleError(409, f"Could not safely resume training: {exc}") from exc
        return self._write_training_control_state(
            safe_id, item, state="running", phase="training",
            message="Resume requested; training will continue at the next safe batch boundary.",
        )

    def cancel(self, job_id: str) -> dict[str, Any]:
        """Execute cancel on ``JobLifecycleService``."""
        safe_id = self._validate_job_id(job_id)
        item = self.store.get_job_status(safe_id)
        if item is None:
            raise JobLifecycleError(404, "Job not found.")
        kind = str(item.get("kind"))
        if kind not in {"training", "inference", "dataset"}:
            raise JobLifecycleError(409, "This job kind does not support cancellation.")
        if item.get("status") not in {"queued", "running"}:
            raise JobLifecycleError(409, f"This job is already {item.get('status')}.")
        if item.get("status") == "queued":
            cancel_any = getattr(self.store, "cancel_queued_job", None)
            cancel_inf = getattr(self.store, "cancel_queued_inference_job", None)
            did_cancel = (
                bool(cancel_any(safe_id))
                if callable(cancel_any)
                else (bool(cancel_inf(safe_id)) if (kind == "inference" and callable(cancel_inf)) else False)
            )
            if did_cancel:
                label_k = "Training" if kind == "training" else ("Dataset build" if kind == "dataset" else "Inference")
                return {"job_id": safe_id, "status": "cancelled",
                        "message": f"{label_k} cancelled before worker dispatch."}
            # The job may have transitioned to running during the cancellation request.
            item = self.store.get_job_status(safe_id)
            if item is None or item.get("status") not in {"queued", "running"}:
                raise JobLifecycleError(409, "Job is no longer cancellable.")
        progress = dict(item.get("progress") or {})
        worker_folder = {
            "training": "training_workers",
            "inference": "inference_workers",
            "dataset": "dataset_workers",
        }[kind]
        cache_root = self.app_home / "cache"
        worker_root = cache_root / worker_folder
        try:
            if is_link_or_reparse_point(cache_root) or is_link_or_reparse_point(worker_root):
                raise PathBoundaryError("Worker cancellation directory is a link or reparse point.")
            cache_root.mkdir(parents=True, exist_ok=True)
            worker_root.mkdir(parents=True, exist_ok=True)
            reject_linked_path_components(self.app_home, worker_root, label="Worker cancellation directory")
        except (OSError, PathBoundaryError) as exc:
            raise JobLifecycleError(409, f"Worker cancellation directory is unsafe: {exc}") from exc
        expected_cancel = worker_root / f"{safe_id}.cancel"
        saved_cancel_value = progress.get("cancel_file")
        if saved_cancel_value:
            saved_cancel = Path(str(saved_cancel_value)).expanduser().absolute()
            if os.path.normcase(str(saved_cancel)) != os.path.normcase(str(expected_cancel.absolute())):
                raise JobLifecycleError(422, "The saved cancellation path is outside the worker directory.")
        cancel_path = expected_cancel
        if is_link_or_reparse_point(cancel_path):
            raise JobLifecycleError(409, "The worker cancellation file is a link or reparse point.")
        try:
            if cancel_path.exists():
                if not is_regular_nonsymlink_file(cancel_path):
                    raise OSError("Existing cancellation signal is not a regular, non-linked file.")
            else:
                flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                         | getattr(os, "O_NOFOLLOW", 0))
                descriptor = os.open(str(cancel_path), flags, 0o600)
                try:
                    opened = os.fstat(descriptor)
                    current = cancel_path.lstat()
                    if not os.path.samestat(current, opened) or is_link_or_reparse_point(cancel_path):
                        raise OSError("Cancellation file identity changed while opening.")
                    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                        descriptor = -1
                        stream.write(datetime.now(timezone.utc).isoformat(timespec="seconds"))
                finally:
                    if descriptor >= 0:
                        os.close(descriptor)
        except OSError as exc:
            raise JobLifecycleError(409, f"Could not safely create the cancellation signal: {exc}") from exc
        # If cancelling a paused training job, clear the pause marker so nothing waits on resume.
        if kind == "training":
            pause_marker = worker_root / f"{safe_id}.pause"
            try:
                if pause_marker.exists() and is_regular_nonsymlink_file(pause_marker):
                    pause_marker.unlink(missing_ok=True)
            except OSError:
                logging.getLogger(__name__).debug("Pause marker cleanup skipped during cancel", exc_info=True)
            # HR-90-TRAINING-CANCEL-UNSTUCK: If the attached training worker PID is already dead/gone
            # (orphaned job after crash/restart), finalize cancelled immediately instead of sticking in 'cancelling'.
            raw_wpid = progress.get("worker_pid")
            raw_wid = progress.get("worker_identity")
            already_cancelling = (
                str(item.get("phase") or "").strip().casefold() == "cancelling"
                or bool(progress.get("cancel_requested"))
            )

            def _finalize_cancelled_now(final_msg: str, *, force_stopped: bool = False) -> dict[str, Any]:
                progress.update({
                    "cancel_file": str(cancel_path),
                    "cancel_requested": True,
                    "cancel_requested_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    **({"force_stopped": True} if force_stopped else {}),
                })
                self.store.update_job(
                    safe_id,
                    status="cancelled",
                    phase="cancelled",
                    message=final_msg,
                    progress=progress,
                    error=None,
                )
                try:
                    if cancel_path.exists() and is_regular_nonsymlink_file(cancel_path):
                        cancel_path.unlink(missing_ok=True)
                except OSError:
                    logging.getLogger(__name__).debug("Cancel marker cleanup skipped", exc_info=True)
                return {"job_id": safe_id, "status": "cancelled", "message": final_msg}

            if isinstance(raw_wpid, int) and raw_wpid > 0:
                from .store import process_identity_for_pid
                live_id = process_identity_for_pid(raw_wpid)
                worker_dead = (
                    (isinstance(raw_wid, str) and bool(raw_wid) and live_id != raw_wid)
                    or live_id is None
                )
                if worker_dead:
                    return _finalize_cancelled_now("Training worker was no longer running; job marked cancelled.")
                if already_cancelling:
                    # HR-111: Repeat cancel click ("Force Stop") immediately terminates the worker tree (using taskkill /F /T on Windows)!
                    eff_wid = raw_wid if (isinstance(raw_wid, str) and raw_wid) else live_id
                    try:
                        from .process_tree import terminate_process_tree
                        terminate_process_tree(
                            raw_wpid, expected_identity=eff_wid, grace_seconds=0.25, kill_grace_seconds=1.0,
                        )
                    except Exception as _force_exc:
                        logging.getLogger(__name__).warning("Force-stop process tree error for job %s: %s", safe_id, _force_exc)
                    return _finalize_cancelled_now("Training worker was force-stopped cleanly.", force_stopped=True)
                # First cancel click: arm a bounded 5s background fallback killer in case the worker is hung
                # or retained across an API restart without its original supervisor thread.
                import threading as _cancel_th
                _eff_wid_bg = raw_wid if (isinstance(raw_wid, str) and raw_wid) else live_id

                def _delayed_force_stop(
                    _store=self.store, _jid=safe_id, _pid=raw_wpid, _wid=_eff_wid_bg, _cpath=cancel_path,
                ) -> None:
                    try:
                        from .training_control import resolve_training_cancel_grace_seconds
                        grace_wait = resolve_training_cancel_grace_seconds()
                    except Exception:
                        grace_wait = 5.0
                    import time as _t_wait
                    _t_wait.sleep(max(1.0, min(15.0, float(grace_wait))))
                    try:
                        cur = _store.get_job_status(_jid)
                        if cur is None or cur.get("status") not in {"queued", "running"}:
                            return
                        if str(cur.get("phase") or "").strip().casefold() != "cancelling":
                            return
                        from .process_tree import terminate_process_tree
                        terminate_process_tree(_pid, expected_identity=_wid, grace_seconds=0.5, kill_grace_seconds=1.0)
                        cur_after = _store.get_job_status(_jid)
                        if cur_after is not None and cur_after.get("status") in {"queued", "running"}:
                            p_doc = dict(cur_after.get("progress") or {})
                            p_doc["force_stopped"] = True
                            _store.update_job(
                                _jid, status="cancelled", phase="cancelled",
                                message="Training worker did not exit within grace window and was force-stopped.",
                                progress=p_doc, error=None,
                            )
                            if _cpath.exists() and is_regular_nonsymlink_file(_cpath):
                                _cpath.unlink(missing_ok=True)
                    except Exception:
                        logging.getLogger(__name__).debug("Delayed cancel watchdog skipped for %s", _jid, exc_info=True)

                _cancel_th.Thread(target=_delayed_force_stop, name=f"cancel-watchdog-{safe_id[:8]}", daemon=True).start()
            elif already_cancelling:
                # No worker_pid attached but user clicked Force Stop while stuck in cancelling -> unstick immediately!
                return _finalize_cancelled_now("Stuck training job had no active worker PID and was cleared to cancelled.", force_stopped=True)

        progress.update({
            "cancel_file": str(cancel_path),
            "cancel_requested": True,
            "cancel_requested_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
        message = (
            "Cancellation requested; stopping training at the current batch boundary."
            if kind == "training" else
            "Cancellation requested; waiting for a safe Make Data tile boundary."
            if kind == "dataset" else
            "Cancellation requested; waiting for a safe inference tile/image boundary."
        )
        self.store.update_job(safe_id, phase="cancelling", message=message, progress=progress)
        return {"job_id": safe_id, "status": "cancelling", "message": message}
