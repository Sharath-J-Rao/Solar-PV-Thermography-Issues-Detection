"""Validated request and response payload schemas for the SolarPV API."""
from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class CreateProjectRequest(BaseModel):
    """Validated request/response schema for create project request."""
    name: str = Field(min_length=1, max_length=160)
    settings: dict[str, Any] = Field(default_factory=dict)


class CreateRunRequest(BaseModel):
    """Validated request/response schema for create run request."""
    mode: str
    config: dict[str, Any] = Field(default_factory=dict)
    model_id: str | None = None


class DetectionEditRequest(BaseModel):
    """Reviewer class and four-corner OBB edit in original source-image pixels."""
    asset_path: str = Field(min_length=1, max_length=4096)
    class_index: int = Field(ge=0, le=40)
    polygon: list[list[float]] = Field(min_length=4, max_length=4)


class ReviewDecisionRequest(BaseModel):
    """Validated request/response schema for review decision request."""
    status: str = Field(pattern="^(confirmed|rejected|needs_review|unclassified)$")
    notes: str = Field(default="", max_length=1000)


class AITrainingRecommendationRequest(BaseModel):
    """Request bounded AI training guidance for one selected project dataset."""
    project_id: str | None = Field(default=None, max_length=128)
    data_yaml: str | None = Field(default=None, max_length=4096)
    dataset_parent: str | None = Field(default=None, max_length=4096)
    current_config: dict[str, Any] = Field(default_factory=dict)


class AITrainingExperimentPlanRequest(BaseModel):
    """Request a bounded set of independently approved training experiments."""
    project_id: str | None = Field(default=None, max_length=128)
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
    include_grayscale_mirrors: bool = False
    previous_comparison: dict[str, Any] | None = None


class AITrainingExperimentCompareRequest(BaseModel):
    """Compare validation evidence from a bounded set of completed training jobs."""
    job_ids: list[str] = Field(min_length=2, max_length=12)


class AITrainingStartRequest(BaseModel):
    """Explicit human approval to start exactly one saved recommendation."""
    recommendation_id: str = Field(min_length=1, max_length=80)
    confirmed: bool = False


class AIChatMessage(BaseModel):
    """Validated request/response schema for aichat message."""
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
    """Validated request/response schema for aicopilot action request."""
    action_token: str = Field(min_length=32, max_length=32, pattern="^[0-9a-f]{32}$")
    conversation_id: str = Field(min_length=36, max_length=36)
    confirmed: bool = False


class AICopilotDeclineRequest(BaseModel):
    """Validated request/response schema for aicopilot decline request."""
    action_token: str = Field(min_length=32, max_length=32, pattern="^[0-9a-f]{32}$")
    conversation_id: str = Field(min_length=36, max_length=36)


class PrepareDatasetRequest(BaseModel):
    """Validated request/response schema for prepare dataset request."""
    parent_dir: str | None = Field(default=None, max_length=4096)
    validation_fraction: float = Field(default=0.2, ge=0.05, le=0.5)
    seed: int = Field(default=42, ge=0, le=2147483647)
    split_strategy: str = Field(default="image", pattern="^(image|source_folder|testing_dataset)$")
    technology_filter: str = Field(default="all", pattern="^(all|crystalline_silicon|thin_film)$")
    validation_dataset_dir: str | None = Field(default=None, max_length=4096)
    focus_classes: list[int] | None = None
    focus_replay_fraction: float = Field(default=0.0, ge=0.0, le=0.5)
    include_reviewed_missed_issues: bool = False
    feedback_only_training: bool = False
    include_grayscale_mirrors: bool = False


class ReviewedMissedIssueRequest(BaseModel):
    """Validated request/response schema for reviewed missed issue request."""
    asset_path: str = Field(min_length=1, max_length=4096)
    annotation_id: str = Field(min_length=1, max_length=80)
    class_index: int = Field(ge=0, le=40)
    polygon: list[list[float]] = Field(min_length=4, max_length=4)
    notes: str = Field(default="", max_length=1000)
    review_status: str = Field(default="confirmed", pattern="^(confirmed|rejected|needs_review|unclassified)$")


class DetectionSaveAllItem(BaseModel):
    """Validated request/response schema for detection save all item."""
    id: str = Field(min_length=1, max_length=128)
    asset_path: str = Field(min_length=1, max_length=4096)
    manual: bool = False
    deleted: bool = False
    excluded: bool | None = None
    class_index: int | None = Field(default=None, ge=0, le=40)
    polygon: list[list[float]] | None = None
    review_status: str | None = Field(default=None, pattern="^(confirmed|rejected|needs_review|unclassified)$")
    notes: str | None = Field(default=None, max_length=2000)
    edit_geometry_or_class: bool = False
    edit_review: bool = False


class DetectionSaveAllRequest(BaseModel):
    """Validated request/response schema for detection save all request."""
    items: list[DetectionSaveAllItem] = Field(default_factory=list, max_length=5000)


class ImportMissedGeoJSONRequest(BaseModel):
    """Validated request/response schema for import missed geo jsonrequest."""
    asset_path: str | None = Field(default=None, max_length=4096)
    reflectance_map_path: str | None = Field(default=None, max_length=4096)
    geojson_path: str | None = Field(default=None, max_length=4096)
    geojson_data: dict[str, Any] | None = None
    geojson_crs: str | None = Field(default=None, max_length=128)
    default_class_index: int | None = Field(default=None, ge=0, le=40)
    use_default_class_for_unclassified: bool = False
    match_same_class_only: bool = False
    include_layout_features: bool = True
    replace_existing: bool = False
    review_geojson_only: bool = False
    reward_matched_positives: bool = True
    penalize_unmatched_false_positives: bool = False
    exclude_hotspots_from_2x_weight: bool = True
    overlap_iou_threshold: float = Field(default=0.20, ge=0.05, le=0.95)
    containment_threshold: float = Field(default=0.45, ge=0.10, le=0.95)
    min_area_px: float = Field(default=4.0, gt=0.0, le=100000.0)


class CheckIssueInRawImagesRequest(BaseModel):
    """Validated request/response schema for check issue in raw images request."""
    detection_id: str | None = Field(default=None, max_length=120)
    asset_path: str | None = Field(default=None, max_length=1024)
    class_index: int = Field(default=1, ge=0, le=40)
    polygon: list[list[float]] = Field(min_length=3, max_length=16)
    raw_folder_path: str | None = Field(default=None, max_length=1024)
    calibration_path: str | None = Field(default=None, max_length=1024)
    calibration_crs: str | None = Field(default=None, max_length=128)
    probe_model: bool = True


class BatchDetectDiscoverRequest(BaseModel):
    """Validated request/response schema for batch detect discover request."""
    source_root: str = Field(min_length=1, max_length=4096)
    module_type: str | None = Field(default=None, max_length=64)
    master_geojson_path: str | None = Field(default=None, max_length=4096)
    selected_tif_paths: list[str] | None = Field(default=None, max_length=2000)


class OpenFolderRequest(BaseModel):
    """Validated request/response schema for open folder request."""
    path: str = Field(min_length=1, max_length=1024)


class StandaloneVLMChatRequest(BaseModel):
    """Validated request/response schema for standalone vlmchat request."""
    conversation_id: str | None = Field(default=None, max_length=64)
    message: str = Field(default="", max_length=4000)
    job_id: str | None = Field(default=None, max_length=128)
    focused_detection_id: str | None = Field(default=None, max_length=128)
    mode: str = Field(default="chat", max_length=32)
    review_cursor: str | None = Field(default=None, max_length=1024)
    image_data_urls: list[str] = Field(default_factory=list, max_length=6)
    attachment_ids: list[str] = Field(default_factory=list, max_length=6)


class VLMMacroScanRequest(BaseModel):
    """Validated request schema for HR-98/HR-130 VLM Macro Scanner (`/api/v1/vlm/scan-macro`)."""
    conversation_id: str | None = Field(default=None, max_length=64)
    job_id: str = Field(min_length=1, max_length=128)
    asset_path: str | None = Field(default=None, max_length=4096)
    classes: list[str] | None = Field(default=None, max_length=10)
    mode: str = Field(default="fast", pattern="^(fast|deep)$")
    budget_seconds: float | None = Field(default=None, ge=1.0, le=180.0)
    top_k_windows: int = Field(default=4, ge=1, le=16)
    grid_rows: int = Field(default=1, ge=1, le=4)
    grid_cols: int = Field(default=1, ge=1, le=4)
    min_confidence: float = Field(default=0.55, ge=0.10, le=0.99)
    max_proposals: int = Field(default=40, ge=1, le=100)
    instruction: str = Field(default="", max_length=2000)


class ClearAllDetectionsRequest(BaseModel):
    """Validated request/response schema for clear all detections request."""
    asset_path: str | None = Field(default=None, max_length=4096)


class OpenManualWorkspaceRequest(BaseModel):
    """Validated request/response schema for open manual workspace request."""
    asset_path: str = Field(min_length=1, max_length=4096)
    reflectance_map_path: str | None = Field(default=None, max_length=4096)
    module_type: str = Field(default="other", max_length=40)


class AttachReflectanceMapRequest(BaseModel):
    """Validated request/response schema for attach reflectance map request."""
    reflectance_map_path: str = Field(min_length=1, max_length=4096)
    overwrite_raw_image_temperatures: bool = False


class ExportExcludedHardNegativesRequest(BaseModel):
    """Validated request/response schema for export excluded hard negatives request."""
    run_id: str = Field(min_length=1, max_length=128)
    detection_ids: list[str] = Field(min_length=1, max_length=250)
    module_type: str = Field(min_length=1, max_length=40)


class NegativeSampleAddRequest(BaseModel):
    """Validated request/response schema for negative sample add request."""
    path: str = Field(min_length=1, max_length=2048)
    category: str = Field(default="other", min_length=1, max_length=64)


class NegativeSamplePreviewRequest(BaseModel):
    """Validated request/response schema for negative sample preview request."""
    path: str = Field(min_length=1, max_length=2048)




class NegativeSampleGeoJSONImportRequest(BaseModel):
    """Validated request/response schema for negative sample geo jsonimport request."""
    source_path: str = Field(min_length=1, max_length=4096)
    geojson_path: str = Field(min_length=1, max_length=4096)
    geojson_crs: str | None = Field(default=None, max_length=128)
    category: str = Field(default="normal_pv", min_length=1, max_length=64)
    as_hard_negative_2x: bool = False
    module_type: str = Field(default="crystalline_silicon", max_length=64)
    tile_clean_modules_1024: bool = True
    padding_fraction: float = Field(default=0.25, ge=0.0, le=1.0)


class NegativeSampleClipRequest(BaseModel):
    """Validated request/response schema for negative sample clip request."""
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
    """Validated request/response schema for make dataset request."""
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
    map_selected_classes_to_hotspot: bool = True
    thermal_contrast_normalization: bool = False
    thermal_contrast_method: str = Field(default="none", pattern="^(none|auto|clahe|wallis|both)$")
    thermal_contrast_tables_only: bool = False
    module_type: str = Field(default="crystalline_silicon", pattern="^(auto|crystalline_silicon|thin_film|other)$")


class MakeDatasetFolderRequest(BaseModel):
    """Validated request/response schema for make dataset folder request."""
    create_grayscale_mirror: bool = False
    source_root: str = Field(min_length=1, max_length=4096)
    out_dir: str = Field(min_length=1, max_length=4096)
    tile_width: int = Field(default=1024, ge=64, le=8192)
    tile_height: int = Field(default=1024, ge=64, le=8192)
    overlap: float = Field(default=0.2, ge=0.0, le=0.8)
    min_area_px: float = Field(default=4.0, gt=0.0)
    geojson_crs: str | None = Field(default=None, max_length=128)
    map_selected_classes_to_hotspot: bool = True
    thermal_contrast_normalization: bool = False
    thermal_contrast_method: str = Field(default="none", pattern="^(none|auto|clahe|wallis|both)$")
    thermal_contrast_tables_only: bool = False
    # Optional fallback for incoming folders that do not encode technology in
    # their path. Explicit poly/thin_film path markers are detected automatically.
    module_type: str | None = Field(default=None, max_length=40)
    master_geojson_path: str | None = Field(default=None, max_length=4096)
    allow_folder_master_geojson: bool = True
    selected_tif_paths: list[str] | None = Field(default=None, max_length=2000)


class ModuleFootprintsInspectRequest(BaseModel):
    """Validated request/response schema for module footprints inspect request."""
    path: str = Field(min_length=1, max_length=4096)


class SettingsPatch(BaseModel):
    """Validated request/response schema for settings patch."""
    values: dict[str, dict[str, Any]]


class SettingsReset(BaseModel):
    """Validated request/response schema for settings reset."""
    sections: list[str] | None = None


class UIStatePatch(BaseModel):
    """Validated request/response schema for uistate patch."""
    values: dict[str, Any] = Field(default_factory=dict)


# Keep API schema imports backward compatible while sharing the same request
# type with the standalone worker service.
from .training_models import TrainRequest as TrainRequest  # noqa: E402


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
    """Validated request/response schema for detect request."""
    mode: str = Field(default="orthomosaic_only")
    asset_path: str | None = Field(default=None, max_length=4096)
    reflectance_map_path: str | None = Field(default=None, max_length=2048)
    raw_folder_path: str | None = Field(default=None, max_length=4096)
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
    class_agnostic_nms: bool = True
    consolidate_technology_classes: bool = True
    filter_untrained_classes: bool = True
    model_classes: list[int] | None = Field(default=None, min_length=1, max_length=41)

    @field_validator("model_classes", mode="before")
    @classmethod
    def _check_model_classes(cls, value):
        if value is not None and (not isinstance(value, list) or any(
            type(i) is not int or not 0 <= i < 41 for i in value
        )):
            raise ValueError("Choose model class indices from 0 through 40")
        return value

    thermal_contrast_normalization: bool = False
    thermal_contrast_method: str = Field(default="none", pattern="^(none|auto|clahe|wallis|both)$")
    thermal_contrast_tables_only: bool = False
    tile_profile: str | None = Field(default=None, pattern=r"^\d+x\d+$")
    overlap_pct: float | None = Field(default=None, ge=0.0, le=60.0)
    tile_raw_images: bool = True
    multi_view_verification: bool = True
    multi_view_min_frames: int = Field(default=3, ge=2, le=6)
    force_grayscale: bool = False
    grayscale_fallback: bool = True
    hybrid_missed_defect_pipeline: bool = True
    pass2_conf_floor: float = Field(default=0.12, ge=0.03, le=0.50)
    pass2_min_delta_t_c: float = Field(default=2.5, ge=0.5, le=30.0)
    hybrid_in_memory_loader: bool | None = None
    hybrid_max_ram_mb: int | None = Field(default=None, ge=128, le=16384)
    fast_batch_export: bool | None = None
    create_export_zip: bool | None = None
    auto_vlm_review: bool = True
    auto_vlm_gate_mode: str = Field(default="smart", pattern="^(smart|doubtful_only|all)$")
    auto_vlm_min_apply_conf: float = Field(default=0.80, ge=0.50, le=1.0)
    enable_yoloe_pass2: bool = False
    enable_legacy_heuristic_pass2: bool = False
    yoloe_weights_path: str | None = Field(default=None, max_length=2048)
    reconcile_previous_scan: bool = False
    previous_scan_reconciliation_mode: Literal["conservative_retain", "annotate_only", "verified_only_retain"] = "conservative_retain"
    previous_scan_job_id: str | None = Field(default=None, max_length=128)
    previous_scan_geojson_path: str | None = Field(default=None, max_length=2048)
    enable_vlm_macro_scan: bool = False
    vlm_macro_scan_mode: Literal["fast", "deep"] = "fast"
    vlm_macro_scan_budget_seconds: float | None = Field(default=None, ge=1.0, le=180.0)


class GeoJSONDetectionInput(BaseModel):
    """Validated request/response schema for geo jsondetection input."""
    id: str = Field(min_length=1, max_length=128)
    class_index: int = Field(ge=0, le=40)
    confidence: float = Field(ge=0.0, le=1.0)
    polygon: list[list[float]] = Field(min_length=3, max_length=16)
    review_status: str = Field(default="needs_review", pattern="^(confirmed|rejected|needs_review|unclassified)$")
    detection_source: str | None = Field(default=None, max_length=64)
    source_image: str | None = Field(default=None, max_length=512)


class GeoJSONAssetInput(BaseModel):
    """Validated request/response schema for geo jsonasset input."""
    asset_id: str = Field(min_length=1, max_length=128)
    detections: list[GeoJSONDetectionInput] = Field(default_factory=list, max_length=50000)


class GeoJSONExportRequest(BaseModel):
    """Validated request/response schema for geo jsonexport request."""
    assets: list[GeoJSONAssetInput] = Field(min_length=1, max_length=100)


class ExportONNXRequest(BaseModel):
    """Validated request/response schema for export onnxrequest."""
    weights_path: str = Field(min_length=1, max_length=2048)
    output_dir: str = Field(min_length=1, max_length=2048)
    opset: int = Field(default=17, ge=12, le=20)
    dynamic: bool = False
    qgis_deepness: bool = False
    deepness_resolution_cm: float | None = Field(default=None, gt=0.0, le=1000.0)
    deepness_tile_size: int | None = Field(default=None, ge=64, le=4096)
    deepness_tile_overlap: int | None = Field(default=None, ge=0, le=90)
    deepness_det_conf: float | None = Field(default=None, gt=0.0, lt=1.0)
    deepness_det_iou_thresh: float | None = Field(default=None, gt=0.0, lt=1.0)


class BrowseRequest(BaseModel):
    """Validated request/response schema for browse request."""
    kind: str = Field(default="file", pattern="^(file|files|dir|zip)$")
    title: str = Field(default="Select path")
    initial_dir: str = Field(default="", max_length=1024)

class ChangeFolderRequest(BaseModel):
    """Validated request/response schema for change folder request."""
    path: str = Field(min_length=1, max_length=2048)




class VLMTrainConfigRequest(BaseModel):
    """Full UI hyperparameter & dataset configuration for VLM LoRA fine-tuning."""

    project_id: str | None = Field(default=None, max_length=128)
    scope_job_id: str | None = Field(default=None, max_length=128)
    include_needs_review: bool = False
    positive_only: bool = True
    local_yolo_dataset_path: str | None = Field(default=None, max_length=4096)
    merge_reviewed_corpus: bool = True
    base_model: str = Field(default="Qwen/Qwen3-VL-8B-Instruct", min_length=2, max_length=512)
    template: str = Field(default="qwen3_vl", min_length=2, max_length=64)
    lora_backend: Literal["auto", "llamafactory", "unsloth"] = "auto"
    finetuning_type: Literal["lora", "full"] = "lora"
    quantization_bit: Literal["none", "4", "8"] = "4"
    precision: Literal["bf16", "fp16", "fp32"] = "bf16"
    lora_rank: int = Field(default=16, ge=2, le=256)
    lora_alpha: int = Field(default=32, ge=2, le=512)
    lora_dropout: float = Field(default=0.05, ge=0.0, le=0.5)
    lora_target: str = Field(default="all", min_length=1, max_length=256)
    freeze_vision_tower: bool = True
    freeze_multi_modal_projector: bool = False
    learning_rate: float = Field(default=1.0e-4, gt=0.0, le=1.0e-2)
    num_train_epochs: float = Field(default=3.0, ge=0.5, le=50.0)
    per_device_train_batch_size: int = Field(default=1, ge=1, le=32)
    gradient_accumulation_steps: int = Field(default=8, ge=1, le=128)
    cutoff_len: int = Field(default=2048, ge=512, le=16384)
    image_max_pixels: int = Field(default=1048576, ge=65536, le=4194304)
    lr_scheduler_type: Literal["cosine", "linear", "constant"] = "cosine"
    warmup_ratio: float = Field(default=0.10, ge=0.0, le=0.50)
    val_size: float = Field(default=0.10, ge=0.0, le=0.40)
    auto_merge_lora: bool = True
    output_dir: str | None = Field(default=None, max_length=1024)
    resume_from_checkpoint: str | None = Field(default=None, max_length=1024)
    quick_train: bool = False


class VLMOllamaBuildRequest(BaseModel):
    """Configuration for 1-click local Ollama SolarPV domain-auditor model creation."""

    project_id: str | None = Field(default=None, max_length=128)
    scope_job_id: str | None = Field(default=None, max_length=128)
    ollama_base_model: str = Field(default="qwen3-vl:8b-instruct", min_length=2, max_length=160)
    ollama_model_name: str = Field(default="solarpv-vlm", min_length=2, max_length=80)
    ollama_temperature: float = Field(default=0.10, ge=0.0, le=1.0)
    ollama_num_ctx: int = Field(default=8192, ge=2048, le=32768)
    auto_activate_in_settings: bool = True


class VLMCompareModelsRequest(BaseModel):
    """Side-by-side VLM benchmark request (e.g. Qwen3-VL-8B-Instruct vs Qwen3-VL-32B-Instruct)."""

    model_a: str | None = Field(default=None, max_length=160)
    model_b: str | None = Field(default=None, max_length=160)
    job_id: str | None = Field(default=None, max_length=128)
    focused_detection_id: str | None = Field(default=None, max_length=128)
    sample_limit: int = Field(default=4, ge=1, le=8)
    instruction: str = Field(default="", max_length=1000)
