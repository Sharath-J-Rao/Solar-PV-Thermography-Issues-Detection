"""Plug-and-play modular connector contracts and lazy feature-switch registry."""
from .contracts import (
    ConnectorExecutionResult,
    DetectorConnector,
    ExportSinkConnector,
    IngestConnector,
    ModuleDescriptor,
    SpatialEnricherConnector,
    TrainingAdvisorConnector,
    VerifierConnector,
)
from .registry import ConnectorRegistry, build_default_connector_registry

__all__ = [
    "ConnectorExecutionResult",
    "ConnectorRegistry",
    "DetectorConnector",
    "ExportSinkConnector",
    "IngestConnector",
    "ModuleDescriptor",
    "SpatialEnricherConnector",
    "TrainingAdvisorConnector",
    "VerifierConnector",
    "build_default_connector_registry",
]
