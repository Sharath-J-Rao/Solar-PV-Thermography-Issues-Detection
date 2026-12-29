"""Request schemas shared by training API routes and worker processes."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class TrainRequest(BaseModel):
    """Training run. Select either one data.yaml or a parent folder of datasets."""

    data_yaml: str | None = None
    dataset_parent: str | None = None
    expected_dataset_yamls: list[str] | None = None
    prepared_dataset_dir: str | None = None
    prepared_dataset_summary: dict[str, Any] | None = None
    validation_fraction: float = Field(default=0.2, ge=0.05, le=0.5)
    split_seed: int = Field(default=42, ge=0, le=2147483647)
    split_strategy: str = Field(default="image", pattern="^(image|source_folder|testing_dataset)$")
    technology_filter: str = Field(default="all", pattern="^(all|crystalline_silicon|thin_film)$")
    validation_dataset_dir: str | None = Field(default=None, max_length=4096)
    focus_classes: list[int] | None = None
    focus_replay_fraction: float = Field(default=0.15, ge=0.0, le=0.5)
    replay_mix_fraction: float = Field(default=0.0, ge=0.0, le=0.30)
    replay_source_dir: str | None = Field(default=None, max_length=4096)
    freeze_bn_stats: bool = False
    val_period: int | None = Field(default=None, ge=1, le=50)
    cuda_fast_kernels: bool = False
    one_cycle_lr: bool = False
    one_cycle_pct_start: float = Field(default=0.25, ge=0.05, le=0.50)
    sequential_class_finetuning: bool = False
    sequential_tech_order: str = Field(default="none", pattern="^(none|poly_then_thinfilm|thinfilm_then_poly)$")
    sequential_stage_epochs: int | None = Field(default=None, ge=1, le=500)
    sequential_consolidation_epochs: int | None = Field(default=None, ge=0, le=500)
    sequential_stage_lr0: float | None = Field(default=None, gt=0.0, le=1.0)
    sequential_consolidation_lr0: float | None = Field(default=None, gt=0.0, le=1.0)
    sequential_stage_freeze: int | None = Field(default=None, ge=0, le=500)
    se_attention: bool = False
    nwd_loss: bool = False
    thermal_aug: bool = False
    hotspot_mining: bool = False
    incomplete_label_ignore: bool = False
    incomplete_label_warmup_epochs: int | None = Field(default=None, ge=0, le=200)
    include_reviewed_missed_issues: bool = False
    feedback_only_training: bool = False
    include_grayscale_mirrors: bool = False
    variant: str | None = None
    epochs: int | None = Field(default=None, ge=1, le=2000)
    batch: int | None = Field(default=None, ge=1, le=512)
    imgsz_h: int | None = Field(default=None, ge=64)
    imgsz_w: int | None = Field(default=None, ge=64)
    params: dict[str, Any] | None = None
