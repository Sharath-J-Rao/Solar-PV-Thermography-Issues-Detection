"""Bounded redacted transfer telemetry for HTTPS imports and verified chunked uploads."""
from collections import deque
import threading
from typing import Any

transfer_events: deque[dict[str, Any]] = deque(maxlen=64)
transfer_lock = threading.Lock()

def record_transfer(event: dict[str, Any]) -> None:
    """Record only caller-supplied non-secret transfer metrics."""
    with transfer_lock:
        transfer_events.append(dict(event))
