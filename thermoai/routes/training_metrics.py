"""Training run metrics and history endpoints."""
import csv
import io
import hashlib
import secrets
import re
import threading
import time
from typing import Any, Callable
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import JSONResponse, Response

from ..settings import SettingsError, SettingsStore
from ..filesystem import resolve_within_root, is_link_or_reparse_point


def build_router(*, settings: SettingsStore,
                 get_training_snapshot: Callable[[], dict[str, Any]],
                 resolve_configured_runs_dir: Callable[[str | None], Any],
                 app_home: Path | None = None) -> APIRouter:
    """Build read-only training metrics routes over existing application state."""
    router = APIRouter()
    shares: dict[str, tuple[Path, float, tuple[int, int]]] = {}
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
        identity = candidate.stat()
        now = time.monotonic()
        with share_lock:
            for key, (_, expiry, _) in list(shares.items()):
                if expiry <= now:
                    shares.pop(key, None)
            if len(shares) >= 128:
                raise HTTPException(status_code=429, detail='Too many active metrics links')
            shares[digest] = (candidate, now + 3600, (identity.st_dev, identity.st_ino))
        return {'path': '/shared-metrics/' + token, 'share_id': digest, 'expires_in': 3600}

    @router.delete('/api/v1/train/metrics/share/{share_id}')
    def revoke_metrics_share(share_id: str):
        with share_lock:
            shares.pop(share_id, None)
        return {'revoked': True}

    @router.get('/shared-metrics/{token}', include_in_schema=False)
    def shared_metrics(token: str, format: str = Query('json', pattern='^(json|csv)$')):
        from ..training import TrainingDataError, read_run_metrics
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
            raise HTTPException(status_code=404, detail='Metrics link unavailable')
        digest = hashlib.sha256(token.encode()).hexdigest()
        with share_lock:
            entry = shares.get(digest)
            if not entry or entry[1] <= time.monotonic():
                shares.pop(digest, None)
                raise HTTPException(status_code=404, detail='Metrics link unavailable')
        try:
            candidate = resolve_run(entry[0].name)
            identity = candidate.stat()
            if candidate != entry[0] or (identity.st_dev, identity.st_ino) != entry[2]:
                raise HTTPException(status_code=404, detail='Metrics link unavailable')
            metrics = read_run_metrics(candidate)
        except (TrainingDataError, OSError, HTTPException) as exc:
            raise HTTPException(status_code=404, detail='Metrics unavailable') from exc
        # Recheck revocation and expiry after potentially slow disk reads.
        with share_lock:
            if shares.get(digest) != entry or entry[1] <= time.monotonic():
                raise HTTPException(status_code=404, detail='Metrics link unavailable')
        snapshot = get_training_snapshot()
        status = snapshot.get('status') if snapshot.get('run_dir') and Path(snapshot['run_dir']).resolve() == entry[0] else None
        # Explicit allowlist: never export metadata, filesystem paths or job controls.
        payload = {key: metrics[key] for key in ('run_name', 'is_sequential', 'stage_count', 'stages', 'columns', 'rows', 'final', 'live_batch', 'classwise', 'metrics_available')}
        payload['status'] = status
        headers = {'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'X-Robots-Tag': 'noindex, nofollow'}
        if format == 'csv':
            buffer = io.StringIO(newline='')
            writer = csv.writer(buffer)
            columns = payload['columns']
            # Guard spreadsheet formula injection from externally edited CSV headers.
            writer.writerow(["'" + key if (key.lstrip().startswith(('=', '+', '-', '@')) or key.startswith(('\t', '\r', '\n'))) else key for key in columns])
            writer.writerows([row.get(key) for key in columns] for row in payload['rows'])
            headers['Content-Disposition'] = 'attachment; filename="training_metrics.csv"'
            return Response(buffer.getvalue(), media_type='text/csv', headers=headers)
        return JSONResponse(payload, headers=headers)

    def _parse_class_filter(raw_classes: str | None) -> list[str] | None:
        if raw_classes is None:
            return None
        parsed = [item.strip() for item in raw_classes.split(",") if item.strip()]
        return parsed

    @router.get("/api/v1/train/live-metrics")
    def live_training_metrics(classes: str | None = Query(None, max_length=2000)) -> dict[str, Any]:
        """Return the current run state and latest results.csv rows while Ultralytics is training."""
        from ..training import TrainingDataError, read_run_metrics

        snapshot = get_training_snapshot()
        run_dir = snapshot.get("run_dir")
        if not run_dir:
            return snapshot
        try:
            metrics = read_run_metrics(run_dir, classes=_parse_class_filter(classes))
        except (TrainingDataError, OSError):
            metrics = {"run_name": snapshot.get("run_name"), "run_dir": run_dir,
                       "columns": [], "rows": [], "final": {}, "metadata": {}, "metrics_available": False, "classwise": None}
        return {**snapshot, "metrics": metrics}

    def _active_training_identity() -> tuple[str | None, str | None, str | None]:
        snapshot = get_training_snapshot() or {}
        raw_status = str(snapshot.get("status") or "").strip().lower()
        if raw_status in {"queued", "preparing", "running", "paused", "cancelling"}:
            run_name = str(snapshot.get("run_name") or "").strip() or None
            run_dir = str(snapshot.get("run_dir") or "").strip() or None
            if not run_name and run_dir:
                run_name = Path(run_dir).name
            return run_name, run_dir, raw_status
        return None, None, None

    @router.get("/api/v1/train/runs")
    def training_runs(
        max_age_hours: float | None = Query(default=None, ge=0.0, le=87600.0),
        limit: int = Query(default=60, ge=1, le=200),
    ) -> list[dict[str, Any]]:
        from ..training import list_training_runs

        saved = settings.get()["TRAINING"]
        try:
            runs_dir = resolve_configured_runs_dir(saved.get("RunsDir"))
        except SettingsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        active_name, _active_dir, active_status = _active_training_identity()
        return list_training_runs(
            runs_dir,
            limit=limit,
            max_age_hours=max_age_hours,
            active_run_name=active_name,
            active_status=active_status,
        )

    @router.post("/api/v1/train/runs/prune")
    def prune_training_run_history(payload: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
        from ..training import TrainingDataError, prune_training_runs

        body = payload or {}
        clear_all = bool(body.get("clear_all", False))
        raw_older = body.get("older_than_hours", None if clear_all else 12.0)
        older_than_hours: float | None = None
        if raw_older is not None:
            try:
                older_than_hours = float(raw_older)
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=422, detail="older_than_hours must be numeric.") from exc
            if older_than_hours < 0 or older_than_hours > 87600:
                raise HTTPException(status_code=422, detail="older_than_hours must be between 0 and 87600.")
        raw_names = body.get("run_names")
        run_names: list[str] | None = None
        if raw_names is not None:
            if not isinstance(raw_names, list) or any(not isinstance(x, str) or Path(x).name != x for x in raw_names):
                raise HTTPException(status_code=422, detail="run_names must be a list of valid run folder names.")
            run_names = [x.strip() for x in raw_names if x.strip()]

        saved = settings.get()["TRAINING"]
        try:
            runs_dir = resolve_configured_runs_dir(saved.get("RunsDir"))
            active_name, active_dir, _active_status = _active_training_identity()
            logs_dir = (app_home / "logs") if app_home is not None else None
            result = prune_training_runs(
                runs_dir,
                older_than_hours=older_than_hours,
                clear_all=clear_all,
                run_names=run_names,
                active_run_name=active_name,
                active_run_dir=active_dir,
                logs_dir=logs_dir,
            )
        except (SettingsError, TrainingDataError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        removed_set = set(result.get("removed_runs") or [])
        if removed_set:
            with share_lock:
                for key, (shared_path, _, _) in list(shares.items()):
                    if shared_path.name in removed_set:
                        shares.pop(key, None)
        return result

    @router.delete("/api/v1/train/runs/{run_name}")
    def delete_single_training_run(run_name: str) -> dict[str, Any]:
        from ..training import TrainingDataError, prune_training_runs

        candidate = resolve_run(run_name)
        active_name, active_dir, _active_status = _active_training_identity()
        if (active_name and candidate.name == active_name) or (
            active_dir and Path(active_dir).expanduser().resolve(strict=False) == candidate
        ):
            raise HTTPException(status_code=409, detail="Cannot delete the currently active live training run.")
        saved = settings.get()["TRAINING"]
        try:
            runs_dir = resolve_configured_runs_dir(saved.get("RunsDir"))
            logs_dir = (app_home / "logs") if app_home is not None else None
            result = prune_training_runs(
                runs_dir,
                older_than_hours=None,
                clear_all=False,
                run_names=[candidate.name],
                active_run_name=active_name,
                active_run_dir=active_dir,
                logs_dir=logs_dir,
            )
        except (SettingsError, TrainingDataError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        with share_lock:
            for key, (shared_path, _, _) in list(shares.items()):
                if shared_path.name == candidate.name:
                    shares.pop(key, None)
        return result

    @router.get("/api/v1/train/metrics")
    def training_metrics(
        run_name: str = Query(..., min_length=1, max_length=160),
        classes: str | None = Query(None, max_length=2000),
    ) -> dict[str, Any]:
        from ..training import TrainingDataError, read_run_metrics

        candidate = resolve_run(run_name)
        try:
            return read_run_metrics(candidate, classes=_parse_class_filter(classes))
        except TrainingDataError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/api/v1/train/log")
    def download_training_log(
        run_name: str | None = Query(default=None, max_length=160),
        job_id: str | None = Query(default=None, max_length=128),
    ) -> Response:
        import json as _json
        from ..filesystem import is_regular_nonsymlink_file, open_regular_file_verified

        log_candidate: Path | None = None
        label_slug = "training"
        snap = get_training_snapshot() or {}
        eff_run_name = (run_name or "").strip() or str(snap.get("run_name") or "").strip()
        eff_job_id = (job_id or "").strip() or str(snap.get("job_id") or "").strip()

        if eff_run_name:
            label_slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", eff_run_name).strip("_") or "training"
            try:
                candidate = resolve_run(eff_run_name)
                direct_log = candidate / "training.log"
                if is_regular_nonsymlink_file(direct_log):
                    log_candidate = direct_log
                elif app_home is not None:
                    logs_root = app_home / "logs"
                    if logs_root.is_dir() and not is_link_or_reparse_point(logs_root):
                        meta_file = candidate / "run_metadata.json"
                        if is_regular_nonsymlink_file(meta_file):
                            try:
                                with open_regular_file_verified(meta_file) as mstream:
                                    meta = _json.loads(mstream.read(2 * 1024 * 1024 + 1).decode("utf-8"))
                                raw_log_name = str((meta or {}).get("log_file") or "").strip()
                                if raw_log_name and Path(raw_log_name).name == raw_log_name:
                                    named_log = resolve_within_root(logs_root.resolve(strict=True), raw_log_name, label="Training log", must_exist=False)
                                    if is_regular_nonsymlink_file(named_log):
                                        log_candidate = named_log
                                if log_candidate is None and (meta or {}).get("job_id"):
                                    eff_job_id = eff_job_id or str(meta["job_id"])
                            except (OSError, ValueError):
                                pass
                        if log_candidate is None:
                            matches = [
                                p for p in logs_root.iterdir()
                                if is_regular_nonsymlink_file(p)
                                and p.name.startswith(f"training_{candidate.name}_")
                                and p.suffix.lower() == ".log"
                            ]
                            if matches:
                                log_candidate = max(matches, key=lambda p: p.stat().st_mtime_ns)
            except HTTPException:
                pass

        if log_candidate is None and app_home is not None:
            logs_root = app_home / "logs"
            if logs_root.is_dir() and not is_link_or_reparse_point(logs_root):
                if eff_job_id and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", eff_job_id):
                    w_log = logs_root / f"training_worker_{eff_job_id}.log"
                    if is_regular_nonsymlink_file(w_log):
                        log_candidate = w_log
                        label_slug = f"worker_{eff_job_id[:12]}"
                if log_candidate is None:
                    w_matches = [p for p in logs_root.iterdir() if is_regular_nonsymlink_file(p) and p.name.startswith("training_") and p.suffix.lower() == ".log"]
                    if w_matches:
                        log_candidate = max(w_matches, key=lambda p: p.stat().st_mtime_ns)
                if log_candidate is None and is_regular_nonsymlink_file(logs_root / "solarpv.log"):
                    log_candidate = logs_root / "solarpv.log"

        if log_candidate is None:
            fallback_txt = f"SolarPV Training Log Snapshot\nstatus={snap.get('status')}\nrun_name={eff_run_name}\njob_id={eff_job_id}\nmessage={snap.get('message')}\n"
            return Response(
                content=fallback_txt.encode("utf-8"),
                media_type="text/plain; charset=utf-8",
                headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="{label_slug}_training.log"'},
            )
        with open_regular_file_verified(log_candidate) as stream:
            content = stream.read(64 * 1024 * 1024)
        return Response(
            content=content,
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="{label_slug}_training.log"'},
        )

    @router.get("/api/v1/train/export-zip", response_model=None)
    def download_training_run_bundle_zip(
        run_name: str = Query(..., min_length=1, max_length=160),
        include_weights: bool = Query(True),
    ):
        from fastapi.responses import FileResponse
        from ..filesystem import is_regular_nonsymlink_file
        from ..training_preflight import create_training_run_bundle_zip

        candidate = resolve_run(run_name)
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", candidate.name).strip("._-") or "training_run"
        bundle_file = candidate / (f"{safe_name}_bundle.zip" if include_weights else f"{safe_name}_metrics_only.zip")
        if not is_regular_nonsymlink_file(bundle_file):
            try:
                create_training_run_bundle_zip(candidate, output_path=bundle_file, include_weights=include_weights)
            except Exception as exc:
                raise HTTPException(status_code=422, detail=f"Could not package training run ZIP: {exc}") from exc
        return FileResponse(
            bundle_file,
            media_type="application/zip",
            filename=bundle_file.name,
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    return router
