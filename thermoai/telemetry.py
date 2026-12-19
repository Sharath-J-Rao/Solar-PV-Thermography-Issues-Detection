"""Small, monotonic stage-duration telemetry helpers for inference jobs."""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
import time
from typing import Any


class PhaseTelemetry:
    """Accumulate elapsed wall time by pipeline phase without affecting inference.

    ``observe`` is called whenever the inference pipeline emits progress. Repeated
    updates for the same phase do not create extra segments. When phases change,
    the elapsed segment is added to that phase's total. The injected clock keeps
    the class deterministic in unit tests.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._current_phase: str | None = None
        self._phase_started: float | None = None
        self._totals: OrderedDict[str, dict[str, float | int]] = OrderedDict()
        self._finished = False

    def observe(self, phase: str | None) -> dict[str, Any]:
        """Start a phase or close the previous phase when the phase changes."""
        if self._finished:
            return self.snapshot()
        clean_phase = str(phase or "processing").strip()[:80] or "processing"
        now = self._clock()
        if self._current_phase is None:
            self._start(clean_phase, now)
        elif clean_phase != self._current_phase:
            self._close(now)
            self._start(clean_phase, now)
        return self.snapshot(now=now)

    def _start(self, phase: str, now: float) -> None:
        self._current_phase = phase
        self._phase_started = now
        self._totals.setdefault(phase, {"seconds": 0.0, "segments": 0})

    def _close(self, now: float) -> None:
        if self._current_phase is None or self._phase_started is None:
            return
        elapsed = max(0.0, now - self._phase_started)
        bucket = self._totals[self._current_phase]
        bucket["seconds"] = float(bucket["seconds"]) + elapsed
        bucket["segments"] = int(bucket["segments"]) + 1
        self._current_phase = None
        self._phase_started = None

    def snapshot(self, *, now: float | None = None) -> dict[str, Any]:
        """Return JSON-safe cumulative phase timing, including the live phase."""
        timestamp = self._clock() if now is None else now
        phases: dict[str, dict[str, float | int]] = {}
        total_seconds = 0.0
        for name, bucket in self._totals.items():
            seconds = float(bucket["seconds"])
            if name == self._current_phase and self._phase_started is not None:
                seconds += max(0.0, timestamp - self._phase_started)
            seconds = round(seconds, 6)
            phases[name] = {"seconds": seconds, "segments": int(bucket["segments"])}
            total_seconds += seconds
        return {
            "schema_version": 1,
            "total_seconds": round(total_seconds, 6),
            "current_phase": self._current_phase,
            "phases": phases,
        }

    def finish(self) -> dict[str, Any]:
        """Close the active phase and return the final immutable snapshot."""
        if not self._finished:
            self._close(self._clock())
            self._finished = True
        result = self.snapshot()
        result["current_phase"] = None
        return result
