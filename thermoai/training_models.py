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
    sequential_class_finetuning: bool = False
    se_attention: bool = False
    nwd_loss: bool = False
    thermal_aug: bool = False
    incomplete_label_ignore: bool = False
    incomplete_label_warmup_epochs: int | None = Field(default=None, ge=0, le=200)
    include_reviewed_missed_issues: bool = False
    variant: str | None = None
    epochs: int | None = Field(default=None, ge=1, le=2000)
    batch: int | None = Field(default=None, ge=1, le=512)
    imgsz_h: int | None = Field(default=None, ge=64)
    imgsz_w: int | None = Field(default=None, ge=64)
    params: dict[str, Any] | None = None
