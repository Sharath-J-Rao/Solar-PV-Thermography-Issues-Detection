"""Six standard typed connector protocols for HelioRise plug-and-play extensibility.

Zero ASGI/FastAPI imports: safe for headless workers, standalone runners, and external plugins.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol, runtime_checkable


@runtime_checkable
class IngestConnector(Protocol):
    """Discover thermal/orthomosaic assets and stream raster windows."""

    def discover_assets(self, uri: str) -> list[dict[str, Any]]: ...
    def fetch_raster_window(self, asset: dict[str, Any], window: dict[str, Any]) -> Any: ...


@runtime_checkable
class DetectorConnector(Protocol):
    """Run primary or secondary detection over RGB/thermal tile batches."""

    def predict_tiles(self, batch_rgb: list[Any], meta: dict[str, Any]) -> list[dict[str, Any]]: ...


@runtime_checkable
class VerifierConnector(Protocol):
    """Verify, reclassify, or reject candidate detections (e.g., VLM or IEC rules)."""

    def verify_detections(self, candidates: list[dict[str, Any]], context: dict[str, Any]) -> list[dict[str, Any]]: ...


@runtime_checkable
class SpatialEnricherConnector(Protocol):
    """Attach spatial context (raw-frame alignment, module grids, SCADA joins)."""

    def enrich_detections(self, job_id: str, detections: list[dict[str, Any]]) -> dict[str, Any]: ...


@runtime_checkable
class TrainingAdvisorConnector(Protocol):
    """Plan sequential runs and evaluate live epoch telemetry."""

    def plan_run(self, state: dict[str, Any]) -> dict[str, Any]: ...
    def evaluate_epoch(self, metrics: dict[str, Any]) -> dict[str, Any]: ...


@runtime_checkable
class ExportSinkConnector(Protocol):
    """Serialize or push reviewed detections to files, GIS packages, or CMMS sinks."""

    def export_run(self, run_id: str, detections: list[dict[str, Any]], options: dict[str, Any]) -> dict[str, Any]: ...


@dataclass
class ModuleDescriptor:
    """Lightweight lazy descriptor registered without importing optional heavy dependencies."""

    module_id: str
    display_name: str
    category: str
    connector_slot: str
    enabled_by_default: bool = True
    description: str = ""
    lazy_load: Callable[[], Any] | None = None
    healthcheck: Callable[[], dict[str, Any]] | None = None
    config_schema: dict[str, Any] = field(default_factory=dict)
    source: str = "builtin"


@dataclass
class ConnectorExecutionResult:
    """Fault-isolated outcome of a sandboxed connector invocation."""

    module_id: str
    ok: bool
    skipped: bool = False
    value: Any = None
    error: str | None = None
    circuit_open: bool = False
    latency_ms: float = 0.0
