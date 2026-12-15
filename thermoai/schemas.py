"""Validated request and response payload schemas for the SolarPV API."""
from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class CreateProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    settings: dict[str, Any] = Field(default_factory=dict)


class CreateRunRequest(BaseModel):
    mode: str
    config: dict[str, Any] = Field(default_factory=dict)
    model_id: str | None = None


class DetectionEditRequest(BaseModel):
    """Reviewer class and four-corner OBB edit in original source-image pixels."""
    asset_path: str = Field(min_length=1, max_length=4096)
    class_index: int = Field(ge=0, le=40)
    polygon: list[list[float]] = Field(min_length=4, max_length=4)


class ReviewDecisionRequest(BaseModel):
    status: str = Field(pattern="^(confirmed|rejected|needs_review|unclassified)$")
    notes: str = Field(default="", max_length=1000)


class AITrainingRecommendationRequest(BaseModel):
    """Request bounded AI training guidance for one selected project dataset."""
    project_id: str = Field(min_length=1, max_length=128)
    data_yaml: str = Field(min_length=1, max_length=4096)
    current_config: dict[str, Any] = Field(default_factory=dict)


class AITrainingExperimentPlanRequest(BaseModel):
    """Request a bounded set of independently approved training experiments."""
    project_id: str = Field(min_length=1, max_length=128)
    data_yaml: str | None = Field(default=None, max_length=4096)
    dataset_parent: str | None = Field(default=None, max_length=4096)
    current_config: dict[str, Any] = Field(default_factory=dict)
    validation_fraction: float = Field(default=0.2, ge=0.05, le=0.5)
    split_seed: int = Field(default=42, ge=0, le=2147483647)
    split_strategy: str = Field(default="image", pattern="^(image|source_folder|testing_dataset)$")
    technology_filter: str = Field(default="all", pattern="^(all|crystalline_silicon|thin_film)$")
    validation_dataset_dir: str | None = Field(default=None, max_length=4096)
    focus_classes: list[int] | None = None
    focus_replay_fraction: float = Field(default=0.0, ge=0.0, le=0.5)
    include_reviewed_missed_issues: bool = False
    previous_comparison: dict[str, Any] | None = None


class AITrainingExperimentCompareRequest(BaseModel):
    """Compare validation evidence from a bounded set of completed training jobs."""
    job_ids: list[str] = Field(min_length=2, max_length=12)


class AITrainingStartRequest(BaseModel):
    """Explicit human approval to start exactly one saved recommendation."""
    recommendation_id: str = Field(min_length=1, max_length=80)
    confirmed: bool = False


class AIChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class AITrainingChatRequest(BaseModel):
    """Persisted Co-Pilot chat; read tools may run and mutations require explicit approval."""
    conversation_id: str | None = Field(default=None, max_length=36)
    messages: list[AIChatMessage] = Field(min_length=1, max_length=50)
    attachment_ids: list[str] = Field(default_factory=list, max_length=50)
    ui_context: dict[str, str] = Field(default_factory=dict, max_length=16)

    @field_validator("ui_context")
    @classmethod
    def _bounded_ui_context(cls, value: dict[str, str]) -> dict[str, str]:
        # Keys are allowlisted later by ai_copilot.sanitize_ui_context; here we only bound size.
        if any(len(str(key)) > 64 or len(str(item)) > 2048 for key, item in value.items()):
            raise ValueError("ui_context entries are too long")
        return value


class AICopilotActionRequest(BaseModel):
    action_token: str = Field(min_length=32, max_length=32, pattern="^[0-9a-f]{32}$")
    conversation_id: str = Field(min_length=36, max_length=36)
    confirmed: bool = False


class AICopilotDeclineRequest(BaseModel):
    action_token: str = Field(min_length=32, max_length=32, pattern="^[0-9a-f]{32}$")
    conversation_id: str = Field(min_length=36, max_length=36)


class PrepareDatasetRequest(BaseModel):
    parent_dir: str = Field(min_length=1)
    validation_fraction: float = Field(default=0.2, ge=0.05, le=0.5)
    seed: int = Field(default=42, ge=0, le=2147483647)
    split_strategy: str = Field(default="image", pattern="^(image|source_folder|testing_dataset)$")
    technology_filter: str = Field(default="all", pattern="^(all|crystalline_silicon|thin_film)$")
    validation_dataset_dir: str | None = Field(default=None, max_length=4096)
    focus_classes: list[int] | None = None
    focus_replay_fraction: float = Field(default=0.0, ge=0.0, le=0.5)
    include_reviewed_missed_issues: bool = False


class ReviewedMissedIssueRequest(BaseModel):
    asset_path: str = Field(min_length=1, max_length=4096)
    annotation_id: str = Field(min_length=1, max_length=80)
    class_index: int = Field(ge=0, le=40)
    polygon: list[list[float]] = Field(min_length=4, max_length=4)
    notes: str = Field(default="", max_length=1000)


class ExportExcludedHardNegativesRequest(BaseModel):
    run_id: str = Field(min_length=1, max_length=128)
    detection_ids: list[str] = Field(min_length=1, max_length=250)
    module_type: str = Field(min_length=1, max_length=40)


class NegativeSampleAddRequest(BaseModel):
    path: str = Field(min_length=1, max_length=2048)
    category: str = Field(default="other", min_length=1, max_length=64)


class NegativeSamplePreviewRequest(BaseModel):
    path: str = Field(min_length=1, max_length=2048)


class NegativeSampleClipRequest(BaseModel):
    source_path: str = Field(min_length=1, max_length=2048)
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(ge=16, le=250000)
    height: int = Field(ge=16, le=250000)
    category: str = Field(default="other", min_length=1, max_length=64)
    tile_orthomosaic: bool = False
    tile_width: int = Field(default=1024, ge=64, le=8192)
    tile_height: int = Field(default=1024, ge=64, le=8192)
    overlap: float = Field(default=0.10, ge=0.0, lt=0.5)


class MakeDatasetRequest(BaseModel):
    create_grayscale_mirror: bool = False
    tif_path: str = Field(min_length=1)
    geojson_path: str = Field(min_length=1)
    out_dir: str = Field(min_length=1)
    tile_width: int = Field(default=1024, ge=64, le=8192)
    tile_height: int = Field(default=1024, ge=64, le=8192)
    overlap: float = Field(default=0.2, ge=0.0, le=0.8)
    min_area_px: float = Field(default=4.0, gt=0.0)
    geojson_crs: str | None = Field(default=None, max_length=128)
    include_background_tiles: bool = False
    map_selected_classes_to_hotspot: bool = False
    thermal_contrast_normalization: bool = False
    thermal_contrast_method: str = Field(default="none", pattern="^(none|auto|clahe|wallis|both)$")
    thermal_contrast_tables_only: bool = False
    module_type: str = Field(default="other", pattern="^(crystalline_silicon|thin_film|other)$")


class MakeDatasetFolderRequest(BaseModel):
    create_grayscale_mirror: bool = False
    source_root: str = Field(min_length=1, max_length=4096)
    out_dir: str = Field(min_length=1, max_length=4096)
    tile_width: int = Field(default=1024, ge=64, le=8192)
    tile_height: int = Field(default=1024, ge=64, le=8192)
    overlap: float = Field(default=0.2, ge=0.0, le=0.8)
    min_area_px: float = Field(default=4.0, gt=0.0)
    geojson_crs: str | None = Field(default=None, max_length=128)
    map_selected_classes_to_hotspot: bool = False
    thermal_contrast_normalization: bool = False
    thermal_contrast_method: str = Field(default="none", pattern="^(none|auto|clahe|wallis|both)$")
    thermal_contrast_tables_only: bool = False
    # Optional fallback for incoming folders that do not encode technology in
    # their path. Explicit poly/thin_film path markers are detected automatically.
    module_type: str | None = Field(default=None, max_length=40)


class ModuleFootprintsInspectRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


class SettingsPatch(BaseModel):
    values: dict[str, dict[str, Any]]


class SettingsReset(BaseModel):
    sections: list[str] | None = None


class UIStatePatch(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)


# Keep API schema imports backward compatible while sharing the same request
# type with the standalone worker service.
from .training_models import TrainRequest  # noqa: E402


class ModuleDimensionSet(BaseModel):
    """Physical module width and height in metres; legacy millimetre keys are accepted."""
    name: str = Field(min_length=1, max_length=80)
    width_m: float | None = Field(default=None, ge=0.05, le=10.0)
    height_m: float | None = Field(default=None, ge=0.05, le=10.0)
    length_mm: float | None = Field(default=None, ge=50, le=10000)
    height_mm: float | None = Field(default=None, ge=50, le=10000)

    def normalized_dimensions(self) -> dict[str, Any]:
        """Return canonical metre values, upgrading existing millimetre clients."""
        width = self.width_m if self.width_m is not None else (
            self.length_mm / 1000.0 if self.length_mm is not None else None
        )
        height = self.height_m if self.height_m is not None else (
            self.height_mm / 1000.0 if self.height_mm is not None else None
        )
        if (width is None or height is None or not math.isfinite(width) or not math.isfinite(height)
                or not 0.05 <= width <= 10.0 or not 0.05 <= height <= 10.0):
            raise ValueError("Module width and height must be finite values between 0.05 m and 10 m")
        return {"name": self.name.strip(), "width_m": float(width), "height_m": float(height)}


class DetectRequest(BaseModel):
    mode: str = Field(default="orthomosaic_only")
    asset_path: str | None = Field(default=None, max_length=2048)
    raw_folder_path: str | None = Field(default=None, max_length=2048)
    calibration_path: str | None = Field(default=None, max_length=2048)
    calibration_crs: str | None = Field(default=None, max_length=128)
    weights_path: str | None = Field(default=None, max_length=2048)
    use_module_dimensions: bool = False
    multiple_module_dimensions: bool = False
    module_dimensions: list[ModuleDimensionSet] = Field(default_factory=list, max_length=20)
    module_footprints_path: str | None = Field(default=None, max_length=2048)
    module_type: str | None = Field(default=None, max_length=40)
    conf: float = Field(default=0.25, ge=0.01, le=1.0)
    iou: float = Field(default=0.45, ge=0.05, le=1.0)
    class_agnostic_nms: bool = False
    thermal_contrast_normalization: bool = False
    thermal_contrast_method: str = Field(default="none", pattern="^(none|auto|clahe|wallis|both)$")
    thermal_contrast_tables_only: bool = False
    tile_profile: str | None = Field(default=None, pattern=r"^\d+x\d+$")
    overlap_pct: float | None = Field(default=None, ge=0.0, le=60.0)
    tile_raw_images: bool = True


class GeoJSONDetectionInput(BaseModel):
    id: str = Field(min_length=1, max_length=128)
    class_index: int = Field(ge=0, le=40)
    confidence: float = Field(ge=0.0, le=1.0)
    polygon: list[list[float]] = Field(min_length=3, max_length=16)
    review_status: str = Field(default="needs_review", pattern="^(confirmed|rejected|needs_review|unclassified)$")
    detection_source: str | None = Field(default=None, max_length=64)
    source_image: str | None = Field(default=None, max_length=512)


class GeoJSONAssetInput(BaseModel):
    asset_id: str = Field(min_length=1, max_length=128)
    detections: list[GeoJSONDetectionInput] = Field(default_factory=list, max_length=50000)


class GeoJSONExportRequest(BaseModel):
    assets: list[GeoJSONAssetInput] = Field(min_length=1, max_length=100)


class ExportONNXRequest(BaseModel):
    weights_path: str = Field(min_length=1, max_length=2048)
    output_dir: str = Field(min_length=1, max_length=2048)
    opset: int = Field(default=17, ge=12, le=20)
    dynamic: bool = False


class BrowseRequest(BaseModel):
    kind: str = Field(default="file", pattern="^(file|dir)$")
    title: str = Field(default="Select path")
    initial_dir: str = Field(default="", max_length=1024)

class ChangeFolderRequest(BaseModel):
    path: str = Field(min_length=1, max_length=2048)


