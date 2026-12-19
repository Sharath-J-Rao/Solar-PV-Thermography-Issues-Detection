"""Lifecycle controller for a persistent, newline-command inference worker."""
from __future__ import annotations

import logging
import re
import subprocess
import threading
from typing import Any, Callable

_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


class WorkerDispatchError(OSError):
    """The warm worker could not be started or accept a persisted job command."""


class PersistentWorkerChannel:
    """Serialize worker start/reuse/dispatch and provide safe pipe shutdown."""

    def __init__(self, start_process: Callable[[], Any], *, lock: threading.RLock | None = None) -> None:
        self._start_process = start_process
        self.lock = lock or threading.RLock()
        self.process: Any | None = None
        # A job id is dispatched at most once to a given child. API retries must
        # not enqueue duplicate work on the persistent newline command channel.
        self._dispatched_job_ids: set[str] = set()

    def dispatch(self, job_id: str, dispatch_owner: str | None = None, *, before_send: Callable[[Any], None] | None = None) -> Any:
        """Send one validated job id, restarting the process if it already exited."""
        if not _JOB_ID_RE.fullmatch(str(job_id)):
            raise WorkerDispatchError("Inference job id contains unsupported characters.")
        if dispatch_owner is not None and (not dispatch_owner or any(ch.isspace() for ch in dispatch_owner)):
            raise WorkerDispatchError("Inference dispatch owner contains unsupported characters.")
        with self.lock:
            process = self.process
            if process is not None and process.poll() is not None:
                # A dead child can leave its parent's stdin handle open. Close it
                # before replacing the process to avoid leaking one pipe per crash.
                self._close_stdin(process)
                self.process = None
                self._dispatched_job_ids.clear()
                process = None
            if process is not None and job_id in self._dispatched_job_ids:
                raise WorkerDispatchError("Inference job id has already been dispatched to this worker.")
            if process is None:
                try:
                    process = self._start_process()
                except Exception as exc:
                    self.process = None
                    raise WorkerDispatchError(f"Could not start persistent inference worker: {exc}") from exc
                self.process = process
                self._dispatched_job_ids.clear()
            try:
                if process.stdin is None or process.poll() is not None:
                    raise BrokenPipeError("Persistent inference worker is not accepting commands.")
                # Persist the child identity before its command can start execution;
                # after this callback returns, API restart recovery can safely inspect it.
                if before_send is not None:
                    before_send(process)
                command = f"{job_id} {dispatch_owner}" if dispatch_owner else job_id
                process.stdin.write(f"{command}\n")
                process.stdin.flush()
                self._dispatched_job_ids.add(job_id)
            except (OSError, ValueError, AttributeError) as exc:
                # Clear the cache before stopping the unusable child so the next
                # dispatch cannot accidentally reuse a broken command pipe.
                if self.process is process:
                    self.process = None
                    self._dispatched_job_ids.clear()
                self._discard_locked(process)
                raise WorkerDispatchError(f"Could not dispatch inference job to warm worker: {exc}") from exc
            except Exception as exc:
                # A pre-send persistence callback failure means no job command was
                # accepted; discard this process and surface one dispatch error.
                if self.process is process:
                    self.process = None
                    self._dispatched_job_ids.clear()
                self._discard_locked(process)
                raise WorkerDispatchError(f"Could not persist inference worker identity before dispatch: {exc}") from exc
            return process

    def clear_if_exited(self, process: Any) -> bool:
        """Forget a dead process only when it is still the channel's current process."""
        with self.lock:
            if self.process is process and process.poll() is not None:
                self.process = None
                self._dispatched_job_ids.clear()
                self._close_stdin(process)
                return True
            return False

    def discard(self, process: Any) -> None:
        """Forget and stop a worker whose command pipe/identity cannot be trusted."""
        with self.lock:
            if self.process is process:
                self.process = None
                self._dispatched_job_ids.clear()
            self._discard_locked(process)

    @staticmethod
    def _close_stdin(process: Any) -> None:
        """Close a child command pipe without allowing cleanup errors to mask failures."""
        try:
            if process.stdin is not None and not process.stdin.closed:
                process.stdin.close()
        except Exception:
            logging.debug("Could not close inference worker stdin", exc_info=True)

    @classmethod
    def _discard_locked(cls, process: Any) -> None:
        """Hard-stop only a worker already known to be unusable for command dispatch."""
        cls._close_stdin(process)
        if process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=5)
            except Exception:
                try:
                    process.kill()
                    process.wait(timeout=5)
                except Exception:
                    logging.exception("Could not stop unusable persistent inference worker")

    def stop_with_status(self, *, grace_seconds: float = 2.0) -> dict[str, Any]:
        """Send EOF and wait briefly; never kill an active inference during app shutdown."""
        with self.lock:
            process = self.process
            self.process = None
            self._dispatched_job_ids.clear()
        if process is None:
            return {"stopped": True, "already_stopped": True, "pid": None}
        pid = getattr(process, "pid", None)
        if process.poll() is not None:
            self._close_stdin(process)
            return {"stopped": True, "already_stopped": True, "pid": pid, "returncode": process.returncode}
        try:
            if process.stdin is not None and not process.stdin.closed:
                process.stdin.close()
            rc = process.wait(timeout=max(0.0, float(grace_seconds)))
            return {"stopped": True, "already_stopped": False, "pid": pid, "returncode": rc}
        except subprocess.TimeoutExpired:
            logging.info("Persistent inference worker %s is finishing an active job; it was not killed.", pid)
            return {"stopped": False, "already_stopped": False, "pid": pid, "reason": "grace_timeout"}
        except (OSError, ValueError) as exc:
            logging.warning("Could not close persistent inference worker cleanly: %s", exc, exc_info=True)
            return {"stopped": False, "already_stopped": False, "pid": pid, "reason": type(exc).__name__}

    def stop(self, *, grace_seconds: float = 2.0) -> bool:
        """Send EOF and wait briefly; never kill an active inference during app shutdown."""
        return bool(self.stop_with_status(grace_seconds=grace_seconds).get("stopped"))
