"""Training run metrics and history endpoints."""
import csv
import io
import hashlib
import secrets
import threading
import time
from typing import Any, Callable
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse, Response

from ..settings import SettingsError, SettingsStore
from ..filesystem import resolve_within_root, is_link_or_reparse_point


def build_router(*, settings: SettingsStore,
                 get_training_snapshot: Callable[[], dict[str, Any]],
                 resolve_configured_runs_dir: Callable[[str | None], Any]) -> APIRouter:
    """Build read-only training metrics routes over existing application state."""
    router = APIRouter()
    shares: dict[str, tuple[Path, float]] = {}
    share_lock = threading.Lock()

    def resolve_run(run_name: str):
        try:
            root = Path(resolve_configured_runs_dir(settings.get()['TRAINING'].get('RunsDir'))).resolve(strict=True)
            if Path(run_name).name != run_name or is_link_or_reparse_point(root / run_name):
                raise ValueError('Unsafe run name')
            candidate = resolve_within_root(root, run_name, label='Training run path', must_exist=False)
        except (SettingsError, ValueError, OSError) as exc:
            raise HTTPException(status_code=422, detail='Invalid training run') from exc
        if candidate.parent != root or not candidate.is_dir():
            raise HTTPException(status_code=404, detail='Training run was not found')
        return candidate

    @router.post('/api/v1/train/metrics/share')
    def create_metrics_share(run_name: str = Query(..., min_length=1, max_length=160)):
        candidate = resolve_run(run_name)
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode()).hexdigest()
        now = time.time()
        with share_lock:
            for key, (_, expiry) in list(shares.items()):
                if expiry <= now:
                    shares.pop(key, None)
            if len(shares) >= 128:
                raise HTTPException(status_code=429, detail='Too many active metrics links')
            shares[digest] = (candidate, now + 3600)
        return {'path': '/shared-metrics/' + token, 'share_id': digest, 'expires_in': 3600}

    @router.delete('/api/v1/train/metrics/share/{share_id}')
    def revoke_metrics_share(share_id: str):
        with share_lock:
            shares.pop(share_id, None)
        return {'revoked': True}

    @router.get('/shared-metrics/{token}', include_in_schema=False)
    def shared_metrics(token: str, format: str = Query('json', pattern='^(json|csv)
        from ..training import TrainingDataError, read_run_metrics
        if len(token) != 43:
            raise HTTPException(status_code=404, detail='Metrics link unavailable')
        digest = hashlib.sha256(token.encode()).hexdigest()
        with share_lock:
            entry = shares.get(digest)
            if not entry or entry[1] <= time.time():
                shares.pop(digest, None)
                raise HTTPException(status_code=404, detail='Metrics link unavailable')
        try:
            candidate = resolve_run(entry[0].name)
            if candidate != entry[0]:
                raise HTTPException(status_code=404, detail='Metrics link unavailable')
            metrics = read_run_metrics(candidate)
        except (TrainingDataError, OSError, HTTPException) as exc:
            raise HTTPException(status_code=404, detail='Metrics unavailable') from exc
        snapshot = get_training_snapshot()
        status = snapshot.get('status') if snapshot.get('run_dir') and Path(snapshot['run_dir']).resolve() == entry[0] else None
        # Explicit allowlist: never export metadata, filesystem paths or job controls.
        payload = {key: metrics[key] for key in ('run_name', 'columns', 'rows', 'final', 'live_batch', 'metrics_available')}
        payload['status'] = status
        headers = {'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'X-Robots-Tag': 'noindex, nofollow'}
        if format == 'csv':
            buffer = io.StringIO(newline='')
            writer = csv.writer(buffer)
            columns = payload['columns']
            # Guard spreadsheet formula injection from externally edited CSV headers.
            writer.writerow(["'" + key if key.startswith(('=', '+', '-', '@', '\t', '\r')) else key for key in columns])
            writer.writerows([row.get(key) for key in columns] for row in payload['rows'])
            headers['Content-Disposition'] = 'attachment; filename="training_metrics.csv"'
            return Response(buffer.getvalue(), media_type='text/csv', headers=headers)
        return JSONResponse(payload, headers=headers)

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

        candidate = resolve_run(run_name)
        try:
            return read_run_metrics(candidate)
        except TrainingDataError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
)):
        from ..training import TrainingDataError, read_run_metrics
        if len(token) != 43:
            raise HTTPException(status_code=404, detail='Metrics link unavailable')
        digest = hashlib.sha256(token.encode()).hexdigest()
        with share_lock:
            entry = shares.get(digest)
            if not entry or entry[1] <= time.time():
                shares.pop(digest, None)
                raise HTTPException(status_code=404, detail='Metrics link unavailable')
        try:
            metrics = read_run_metrics(resolve_run(entry[0]))
        except (TrainingDataError, OSError, HTTPException) as exc:
            raise HTTPException(status_code=404, detail='Metrics unavailable') from exc
        snapshot = get_training_snapshot()
        status = snapshot.get('status') if snapshot.get('run_name') == entry[0] else None
        # Explicit allowlist: never export metadata, filesystem paths or job controls.
        payload = {key: metrics[key] for key in ('run_name', 'columns', 'rows', 'final', 'live_batch', 'metrics_available')}
        payload['status'] = status
        headers = {'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'X-Robots-Tag': 'noindex, nofollow'}
        if format == 'csv':
            buffer = io.StringIO(newline='')
            writer = csv.writer(buffer)
            columns = payload['columns']
            # Guard spreadsheet formula injection from externally edited CSV headers.
            writer.writerow(["'" + key if key.startswith(('=', '+', '-', '@', '\t', '\r')) else key for key in columns])
            writer.writerows([row.get(key) for key in columns] for row in payload['rows'])
            headers['Content-Disposition'] = 'attachment; filename="training_metrics.csv"'
            return Response(buffer.getvalue(), media_type='text/csv', headers=headers)
        return JSONResponse(payload, headers=headers)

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
