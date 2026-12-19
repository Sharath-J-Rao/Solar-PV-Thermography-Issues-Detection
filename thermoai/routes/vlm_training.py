"""Routes for the in-app VLM Fine-Tuning & Local Ollama Domain-Model Studio."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from ..schemas import VLMOllamaBuildRequest, VLMTrainConfigRequest
from ..vlm_trainer import VLMTrainerError, VLMTrainingManager


def build_vlm_training_router(manager: VLMTrainingManager) -> APIRouter:
    router = APIRouter(tags=["vlm_training"])

    @router.get("/api/v1/train/vlm/status")
    def get_vlm_training_status(
        project_id: str | None = Query(default=None, max_length=128),
        scope_job_id: str | None = Query(default=None, max_length=128),
    ) -> dict[str, Any]:
        try:
            return manager.get_status(project_id=project_id, scope_job_id=scope_job_id)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/vlm/prepare")
    def prepare_vlm_training_workspace(request: VLMTrainConfigRequest) -> dict[str, Any]:
        try:
            return manager.prepare_workspace(request.model_dump())
        except VLMTrainerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/vlm/start")
    def start_vlm_lora_training(request: VLMTrainConfigRequest) -> dict[str, Any]:
        try:
            return manager.start_lora_training(request.model_dump())
        except VLMTrainerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/vlm/build-ollama")
    def build_vlm_ollama_domain_model(request: VLMOllamaBuildRequest) -> dict[str, Any]:
        try:
            return manager.build_ollama_domain_model(request.model_dump())
        except VLMTrainerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/api/v1/train/vlm/cancel")
    def cancel_vlm_lora_training() -> dict[str, Any]:
        return manager.cancel()

    @router.post("/api/v1/train/vlm/install-deps")
    def install_vlm_lora_deps() -> dict[str, Any]:
        try:
            return manager.install_lora_dependencies()
        except VLMTrainerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/api/v1/train/vlm/learning-insights")
    def get_vlm_learning_insights(
        project_id: str | None = Query(default=None, max_length=128),
        scope_job_id: str | None = Query(default=None, max_length=128),
    ) -> dict[str, Any]:
        try:
            return manager.get_learning_insights(project_id=project_id, scope_job_id=scope_job_id)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
