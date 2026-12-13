"""Training run metrics and history endpoints."""
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Query

from ..settings import SettingsError, SettingsStore
from ..filesystem import resolve_within_root


def build_router(*, settings: SettingsStore,
                 get_training_snapshot: Callable[[], dict[str, Any]],
                 resolve_configured_runs_dir: Callable[[str | None], Any]) -> APIRouter:
    """Build read-only training metrics routes over existing application state."""
    router = APIRouter()

    @router.get("/api/v1/train/live-metrics")
    def live_training_metrics() -> dict[str, Any]:
        """Return the current run state and latest results.csv rows while Ultralytics is training."""
        from ..training import TrainingDataError, read_run_metrics

        snapshot = get_training_snapshot()
        run_dir = snapshot.get("run_dir")
        if not run_dir:
            return snapshot
        try:
            metrics = read_run_metrics(run_dir)
        except (TrainingDataError, OSError):
            metrics = {"run_name": snapshot.get("run_name"), "run_dir": run_dir,
                       "columns": [], "rows": [], "final": {}, "metadata": {}, "metrics_available": False}
        return {**snapshot, "metrics": metrics}

    @router.get("/api/v1/train/runs")
    def training_runs() -> list[dict[str, Any]]:
        from ..training import list_training_runs

        saved = settings.get()["TRAINING"]
        try:
            runs_dir = resolve_configured_runs_dir(saved.get("RunsDir"))
        except SettingsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return list_training_runs(runs_dir)

    @router.get("/api/v1/train/metrics")
    def training_metrics(run_name: str = Query(..., min_length=1, max_length=160)) -> dict[str, Any]:
        from ..training import TrainingDataError, read_run_metrics

        saved = settings.get()["TRAINING"]
        try:
            runs_dir = resolve_configured_runs_dir(saved.get("RunsDir"))
        except SettingsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        candidate = resolve_within_root(runs_dir, run_name, label="Training run path", must_exist=False)
        if candidate.parent != runs_dir or not candidate.is_dir():
            raise HTTPException(status_code=404, detail="Training run was not found")
        try:
            return read_run_metrics(candidate)
        except TrainingDataError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
