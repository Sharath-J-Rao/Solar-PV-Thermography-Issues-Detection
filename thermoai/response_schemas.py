"""Shared response schemas for job lifecycle operations."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class JobLifecycleResponse(BaseModel):
    """Validated request/response schema for job lifecycle response."""
    model_config = ConfigDict(extra="forbid")

    job_id: str = Field(min_length=1, max_length=128)
    status: str = Field(min_length=1, max_length=32)
    message: str = Field(min_length=1, max_length=500)
