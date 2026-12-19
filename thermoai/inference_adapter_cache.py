"""Thread-safe, persistent cache for loaded inference model adapters."""
from __future__ import annotations

import logging
import threading
from typing import Any, Callable


class InferenceAdapterCache:
    """Own one active adapter and release it when its model key changes.

    Loading is serialized because the application intentionally runs one model
    inference job at a time. A replacement releases the previous adapter before
    loading the new one so two accelerator models are not held concurrently.
    If construction fails, the cache remains empty rather than pointing at a
    stale adapter that no longer matches the requested configuration.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._key: Any = None
        self._adapter: Any = None
        self._backend: str | None = None

    @staticmethod
    def _release(adapter: Any) -> None:
        if adapter is None:
            return
        for method_name in ("close", "unload", "shutdown"):
            method = getattr(adapter, method_name, None)
            if callable(method):
                try:
                    method()
                except Exception:
                    logging.warning("Inference adapter %s failed during release", method_name, exc_info=True)
                return

    def get_or_create(
        self,
        key: Any,
        factory: Callable[[], tuple[Any, str]],
    ) -> tuple[Any, str]:
        """Return the adapter for ``key`` or release and replace the old one."""
        with self._lock:
            if self._adapter is not None and self._key == key:
                return self._adapter, str(self._backend or "Inference adapter")

            previous = self._adapter
            self._key = None
            self._adapter = None
            self._backend = None
            self._release(previous)

            adapter, backend = factory()
            if adapter is None:
                raise RuntimeError("Inference adapter factory returned no adapter.")
            backend_label = str(backend).strip()
            if not backend_label:
                self._release(adapter)
                raise RuntimeError("Inference adapter factory returned an empty backend label.")
            self._key = key
            self._adapter = adapter
            self._backend = backend_label
            return adapter, backend_label

    def close(self) -> None:
        """Release the currently cached model and clear its identity."""
        with self._lock:
            adapter = self._adapter
            self._key = None
            self._adapter = None
            self._backend = None
            self._release(adapter)

    def clear(self) -> None:
        """Compatibility alias for lifecycle owners that call dict-like clear."""
        self.close()

    def snapshot(self) -> dict[str, Any]:
        """Expose safe cache diagnostics without leaking model internals."""
        with self._lock:
            return {"loaded": self._adapter is not None, "backend": self._backend}
