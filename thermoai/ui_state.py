"""Persistent browser/UI preferences stored alongside the selected application data folder."""
from __future__ import annotations

import json
import os
import logging
import threading
import uuid
from pathlib import Path
from .core.filesystem import atomic_replace_with_retry
from typing import Any


class UIStateError(ValueError):
    """Raised when a UI-state update is invalid or exceeds safe storage limits."""


class UIStateStore:
    """Small JSON-backed key/value store for UI preferences and annotation autosaves.

    Keys and values are strings because the browser's existing state helper stores strings.
    Writes are atomic so a process interruption cannot leave a half-written JSON document.
    """

    MAX_KEY_BYTES = 4096
    MAX_VALUE_BYTES = 2 * 1024 * 1024
    MAX_TOTAL_BYTES = 32 * 1024 * 1024

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = threading.RLock()

    @staticmethod
    def _valid_key(key: Any) -> bool:
        if not isinstance(key, str) or not key.strip():
            return False
        if any(ord(char) < 32 or ord(char) == 127 for char in key):
            return False
        return len(key.encode("utf-8")) <= UIStateStore.MAX_KEY_BYTES

    def _read(self) -> dict[str, str]:
        from .filesystem import is_link_or_reparse_point
        if is_link_or_reparse_point(self.path):
            raise UIStateError("Saved UI state cannot be a symbolic link or Windows reparse point")
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except OSError as exc:
            raise UIStateError(f"Could not read saved UI state: {exc}") from exc

        try:
            saved = json.loads(raw)
        except json.JSONDecodeError:
            # Preserve a damaged file for diagnosis instead of silently destroying it.
            backup = self.path.with_name(f"{self.path.name}.corrupt-{uuid.uuid4().hex[:8]}")
            try:
                atomic_replace_with_retry(self.path, backup)
            except OSError:
                logging.warning("Could not preserve corrupt UI-state file %s", self.path, exc_info=True)
            return {}

        if not isinstance(saved, dict):
            # Preserve valid JSON with an invalid root type (for example, a list) for recovery.
            backup = self.path.with_name(f"{self.path.name}.invalid-{uuid.uuid4().hex[:8]}")
            try:
                atomic_replace_with_retry(self.path, backup)
            except OSError:
                logging.warning("Could not preserve structurally invalid UI-state file %s", self.path, exc_info=True)
            return {}
        clean: dict[str, str] = {}
        for key, value in saved.items():
            if self._valid_key(key) and isinstance(value, str):
                if len(value.encode("utf-8")) <= self.MAX_VALUE_BYTES:
                    clean[key] = value
        return clean

    def get(self) -> dict[str, str]:
        """Execute get on ``UIStateStore``."""
        with self._lock:
            return self._read()

    def update(self, values: dict[str, Any]) -> dict[str, str]:
        """Execute update on ``UIStateStore``."""
        if not isinstance(values, dict):
            raise UIStateError("UI state values must be an object")

        clean: dict[str, str] = {}
        for key, value in values.items():
            if not self._valid_key(key):
                raise UIStateError("UI state contains an invalid or excessively long key")
            if not isinstance(value, str):
                raise UIStateError(f"UI state value for {key!r} must be a string")
            if len(value.encode("utf-8")) > self.MAX_VALUE_BYTES:
                raise UIStateError(f"UI state value for {key!r} exceeds 2 MiB")
            clean[key] = value

        with self._lock:
            data = self._read()
            data.update(clean)
            encoded = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
            if len(encoded) > self.MAX_TOTAL_BYTES:
                raise UIStateError("Saved UI state would exceed the 32 MiB storage limit")
            from .filesystem import is_link_or_reparse_point
            if is_link_or_reparse_point(self.path) or is_link_or_reparse_point(self.path.parent):
                raise UIStateError("UI state destination cannot be a symbolic link or Windows reparse point")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_name(f".{self.path.name}.{uuid.uuid4().hex}.tmp")
            try:
                with temporary.open("xb") as handle:
                    handle.write(encoded)
                    handle.flush()
                    os.fsync(handle.fileno())
                if is_link_or_reparse_point(self.path):
                    raise UIStateError("UI state destination changed to a symbolic link before save")
                atomic_replace_with_retry(temporary, self.path)
            except OSError as exc:
                raise UIStateError(f"Could not save UI state: {exc}") from exc
            finally:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    # A cleanup failure must not turn a successful atomic save into a false error.
                    logging.warning("Could not remove temporary UI-state file %s", temporary, exc_info=True)
            return data
