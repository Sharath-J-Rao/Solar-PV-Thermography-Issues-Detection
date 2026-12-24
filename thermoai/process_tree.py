"""Best-effort termination for isolated worker process trees."""
from __future__ import annotations
import logging

import os
import signal
import subprocess
import time
from typing import Any


def _process_identity_matches(pid: int, expected_identity: str | None) -> bool:
    # A PID is recyclable. Never treat an unavailable creation identity as a
    # successful verification for PID-based tree signaling.
    if not isinstance(expected_identity, str) or not expected_identity:
        return False
    from .store import process_identity_for_pid
    return process_identity_for_pid(pid) == expected_identity


def terminate_process_tree(
    process_or_pid: Any,
    *,
    expected_identity: str | None = None,
    grace_seconds: float = 5.0,
    kill_grace_seconds: float = 3.0,
) -> dict[str, Any]:
    """Stop an isolated worker and its descendants without risking a reused PID.

    POSIX workers must have been launched with ``start_new_session=True`` so the
    process group id equals the worker PID. Windows workers must be launched with
    ``CREATE_NEW_PROCESS_GROUP``; ``taskkill /T`` is used to include descendants.
    """
    raw_pid = getattr(process_or_pid, "pid", process_or_pid)
    try:
        pid = int(raw_pid)
    except (TypeError, ValueError, OverflowError):
        return {"pid": None, "verified": False, "terminated": False, "reason": "invalid_pid"}
    if pid <= 0 or pid == os.getpid():
        return {"pid": pid, "verified": False, "terminated": False, "reason": "unsafe_pid"}

    grace = max(0.0, float(grace_seconds))
    kill_grace = max(0.0, float(kill_grace_seconds))
    process = process_or_pid if hasattr(process_or_pid, "wait") else None
    if not _process_identity_matches(pid, expected_identity):
        # When the OS creation identity is unavailable (rather than mismatched),
        # a Popen handle can still safely stop its own root process. It cannot
        # authorize taskkill/killpg by a recyclable PID, so descendants are left
        # untouched and the caller must not treat the whole tree as terminated.
        root_stopped = False
        identity_unavailable = not isinstance(expected_identity, str) or not expected_identity
        if identity_unavailable and process is not None and process.poll() is None:
            try:
                process.terminate()
                _wait_process_and_grace(process, grace)
                if process.poll() is None:
                    process.kill()
                    _wait_process_and_grace(process, kill_grace)
                root_stopped = process.poll() is not None
            except Exception:
                root_stopped = process.poll() is not None
        return {
            "pid": pid, "verified": False, "terminated": False,
            "root_process_stopped": root_stopped,
            "reason": ("identity_unavailable_tree_not_signalled" if identity_unavailable
                       else "identity_mismatch"),
        }
    graceful_sent = False
    force_sent = False
    identity_changed_during_termination = False

    if os.name == "nt":
        # taskkill without /F asks Windows to stop the process tree first. If it
        # does not finish within the grace window, repeat with /F.
        graceful_sent = _windows_taskkill(pid, force=False, timeout=max(5.0, grace + 2.0))
        _wait_process_and_grace(process, grace)
        if _windows_root_running(pid, process):
            # The graceful request may have exited the original process while a
            # stale PID was recycled. Revalidate its creation identity before
            # the forceful taskkill call.
            if _process_identity_matches(pid, expected_identity):
                force_sent = _windows_taskkill(pid, force=True, timeout=max(5.0, kill_grace + 2.0))
                _wait_process_and_grace(process, kill_grace)
            else:
                identity_changed_during_termination = True
    else:
        # The training/inference Popen paths set start_new_session=True, making
        # the worker PID the process-group id; signal the complete group.
        try:
            os.killpg(pid, signal.SIGTERM)
            graceful_sent = True
        except ProcessLookupError:
            graceful_sent = False
        except OSError:
            # Fall back to the direct child only when group signaling is unavailable.
            if process is not None and process.poll() is None:
                try:
                    process.terminate()
                    graceful_sent = True
                except OSError:
                    logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 100")
        _wait_process_and_grace(process, grace)
        if _posix_group_exists(pid):
            # Do not escalate against a process group after its original leader
            # identity has disappeared; the numeric PGID can eventually be reused.
            if _process_identity_matches(pid, expected_identity):
                try:
                    os.killpg(pid, signal.SIGKILL)
                    force_sent = True
                except ProcessLookupError:
                    force_sent = False
                except OSError:
                    if process is not None and process.poll() is None:
                        try:
                            process.kill()
                            force_sent = True
                        except OSError:
                            logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 117")
                _wait_process_and_grace(process, kill_grace)
            else:
                identity_changed_during_termination = True

    leader_exited = process.poll() is not None if process is not None else not _pid_exists(pid)
    return {
        "pid": pid,
        "verified": True,
        "graceful_signal_sent": graceful_sent,
        "force_signal_sent": force_sent,
        # A signal request alone is not proof of termination. Require the
        # recorded worker leader to have exited before the caller marks its
        # durable job cancelled and releases the accelerator reservation.
        # If identity changed between phases, the root may have exited while
        # descendants remain. Never report whole-tree termination in that case.
        "terminated": bool(leader_exited and not identity_changed_during_termination),
        "identity_changed_during_termination": identity_changed_during_termination,
        **({"reason": "identity_changed_before_force_escalation"}
           if identity_changed_during_termination else {}),
    }


def _wait_process_and_grace(process: Any | None, seconds: float) -> None:
    deadline = time.monotonic() + max(0.0, seconds)
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            # Continue the grace interval for descendants in the process group.
            time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
        else:
            if process is not None:
                try:
                    process.wait(timeout=min(0.05, max(0.001, deadline - time.monotonic())))
                except subprocess.TimeoutExpired:
                    logging.getLogger(__name__).debug("Handled expected non-fatal exception at line 152")
            else:
                time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))


def _posix_group_exists(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _pid_exists(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            kernel32.GetExitCodeProcess.restype = wintypes.BOOL
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle.restype = wintypes.BOOL
            handle = kernel32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                err = ctypes.get_last_error()
                return err == 5  # ERROR_ACCESS_DENIED means process exists
            try:
                exit_code = wintypes.DWORD(0)
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return False
                return int(exit_code.value) == 259  # STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        except (AttributeError, OSError, ValueError):
            return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _windows_root_running(pid: int, process: Any | None) -> bool:
    if process is not None:
        return process.poll() is None
    return _pid_exists(pid)


def _windows_taskkill(pid: int, *, force: bool, timeout: float) -> bool:
    command = ["taskkill", "/PID", str(pid), "/T"]
    if force:
        command.append("/F")
    try:
        completed = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return completed.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
