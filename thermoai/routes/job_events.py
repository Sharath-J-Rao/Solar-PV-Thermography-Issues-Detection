"""Lightweight job status and server-sent event routes."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool


def build_router(store: Any, *, state_provider: Any | None = None) -> APIRouter:
    """Build status/event routes and the unified multiplexed SSE stream using the persistent SQLite store."""
    router = APIRouter()

    def _collect_multiplex_snapshot(
        *,
        project_id: str | None = None,
        allowed_project_ids: list[str] | None = None,
        redact_paths: bool = False,
    ) -> dict[str, Any]:
        active_jobs: list[dict[str, Any]] = []
        active_count = 0
        recent_terminal_sig = ""
        try:
            if hasattr(store, "get_multiplex_job_digest"):
                digest = store.get_multiplex_job_digest(
                    limit_active=50,
                    project_id=project_id,
                    allowed_project_ids=allowed_project_ids,
                    redact_paths=redact_paths,
                )
                active_jobs = list(digest.get("active_jobs") or [])
                active_count = int(digest.get("active_count", len(active_jobs)))
                recent_terminal_sig = str(digest.get("recent_terminal_sig") or "")
            else:
                recent_terminal: list[tuple[str, str, str]] = []
                for proj in store.list_projects()[:12]:
                    for j in store.list_project_records(str(proj["id"]), "jobs"):
                        st = str(j.get("status") or "").lower()
                        if st in {"queued", "running", "pausing", "paused"}:
                            active_jobs.append({
                                "id": j.get("id"),
                                "kind": j.get("kind"),
                                "status": j.get("status"),
                                "phase": j.get("phase"),
                                "message": j.get("message"),
                                "progress": j.get("progress") or {},
                                "updated_at": j.get("updated_at"),
                            })
                        elif st in {"completed", "failed", "cancelled", "interrupted"}:
                            recent_terminal.append((
                                str(j.get("updated_at") or j.get("created_at") or ""),
                                str(j.get("id") or ""),
                                st,
                            ))
                active_jobs.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
                active_count = len(active_jobs)
                recent_terminal.sort(reverse=True)
                recent_terminal_sig = (
                    f"{recent_terminal[0][1]}:{recent_terminal[0][2]}:{recent_terminal[0][0]}"
                    if recent_terminal
                    else ""
                )
        except Exception:
            logging.getLogger(__name__).debug("Unified SSE job snapshot query failed", exc_info=True)
            active_jobs = []
            active_count = 0
            recent_terminal_sig = ""
        active_training = [
            f"{j.get('id')}:{j.get('status')}:{j.get('phase')}:{j.get('updated_at')}"
            for j in active_jobs
            if "train" in str(j.get("kind") or "").lower()
        ]
        scheduler_doc: dict[str, Any] | None = None
        copilot_doc: dict[str, Any] | None = None
        if callable(state_provider):
            try:
                extra = state_provider() or {}
                if isinstance(extra, dict):
                    scheduler_doc = extra.get("scheduler")
                    copilot_doc = extra.get("copilot")
            except Exception:
                logging.getLogger(__name__).debug("Unified SSE state_provider failed", exc_info=True)
                scheduler_doc = None
                copilot_doc = None
        return {
            "active_jobs": active_jobs[:50],
            "active_count": active_count,
            "active_training_sig": "|".join(active_training[:5]),
            "recent_terminal_sig": recent_terminal_sig,
            "scheduler": scheduler_doc,
            "copilot": copilot_doc,
        }

    @router.get("/api/v1/events/stream")
    async def stream_unified_events(
        request: Request,
        interval_seconds: float = Query(default=1.0, ge=0.25, le=10.0),
        project_id: str | None = Query(default=None, max_length=128),
    ) -> StreamingResponse:
        """Unified multiplexed SSE endpoint pushing active jobs, scheduler & Copilot updates (CBF-06 project-scoped)."""
        import os as _os_sse
        _is_hosted = str(_os_sse.environ.get("SOLARPV_DEPLOY_MODE", "desktop")).strip().lower() == "hosted"
        _clean_pid = str(project_id or "").strip() or None
        principal = getattr(getattr(request, "state", None), "principal", None)
        p_tenant = str(getattr(principal, "tenant_id", None) or "").strip() or None
        _allowed_pids: list[str] | None = None
        from ..auth import tenant_allows_project
        if _is_hosted and _clean_pid is not None and hasattr(store, "get_project"):
            proj_row = store.get_project(_clean_pid)
            if proj_row is None:
                raise HTTPException(status_code=404, detail="Project not found.")
            if not tenant_allows_project(principal, proj_row):
                raise HTTPException(status_code=403, detail="Project belongs to a different tenant.")
        elif _is_hosted and p_tenant and hasattr(store, "list_projects"):
            _allowed_pids = [
                str(pr["id"]) for pr in store.list_projects()
                if tenant_allows_project(principal, pr)
            ]

        async def _mux_stream():
            last_sig = ""
            last_hb = time.monotonic()
            while not await request.is_disconnected():
                try:
                    snap = await run_in_threadpool(
                        lambda: _collect_multiplex_snapshot(
                            project_id=_clean_pid,
                            allowed_project_ids=_allowed_pids,
                            redact_paths=_is_hosted,
                        )
                    )
                    encoded = json.dumps(snap, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)
                    if encoded != last_sig:
                        yield f"event: state\ndata: {encoded}\n\n"
                        last_sig = encoded
                        last_hb = time.monotonic()
                except Exception:
                    await asyncio.sleep(1.0)
                    continue
                now = time.monotonic()
                if now - last_hb >= 10.0:
                    yield "event: heartbeat\ndata: {}\n\n"
                    last_hb = now
                await asyncio.sleep(float(interval_seconds))

        return StreamingResponse(
            _mux_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @router.get("/api/v1/jobs/{job_id}/status")
    def get_persisted_job_status(job_id: str) -> dict[str, Any]:
        last_exc: Exception | None = None
        for attempt in range(4):
            try:
                item = store.get_job_status(job_id)
                break
            except Exception as exc:
                last_exc = exc
                time.sleep(0.2 * (attempt + 1))
        else:
            raise HTTPException(status_code=503, detail=f"Job status temporarily busy: {last_exc}")
        if item is None:
            raise HTTPException(status_code=404, detail="Job not found.")
        return item

    @router.get("/api/v1/jobs/{job_id}/events")
    def get_persisted_job_events(
        job_id: str, limit: int = Query(default=1000, ge=1, le=5000),
    ) -> list[dict[str, Any]]:
        try:
            return store.get_job_events(job_id, limit=limit)
        except Exception as exc:
            raise HTTPException(status_code=404, detail="Job not found.") from exc

    @router.get("/api/v1/jobs/{job_id}/events/stream")
    async def stream_persisted_job_events(
        job_id: str, request: Request,
        after_id: str | None = Query(default=None, max_length=128),
    ) -> StreamingResponse:
        cursor = request.headers.get("last-event-id") or after_id
        fresh_connection = not cursor
        if not cursor:
            try:
                cursor = await run_in_threadpool(store.get_latest_job_event_id, job_id)
            except Exception as exc:
                raise HTTPException(status_code=404, detail="Job not found.") from exc

        initial = await run_in_threadpool(store.get_job_status, job_id)
        if initial is None:
            raise HTTPException(status_code=404, detail="Job not found.")

        async def event_stream():
            nonlocal cursor
            current = initial
            snapshot = {
                "job_id": job_id, "status": current.get("status"),
                "phase": current.get("phase"), "message": current.get("message"),
                "progress": current.get("progress") or {}, "error": current.get("error"),
                "kind": current.get("kind"),
            }
            yield "event: snapshot\ndata: " + json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")) + "\n\n"
            terminal = {"completed", "failed", "cancelled", "interrupted"}
            # On a fresh terminal connection also emit the durable terminal event and its cursor.
            # This covers jobs which finish before the client completes its handshake.
            if fresh_connection and current.get("status") in terminal:
                recent = await run_in_threadpool(store.get_job_events, job_id, limit=1)
                if recent and recent[-1].get("status") in terminal:
                    event = recent[-1]
                    payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
                    yield f"id: {event['id']}\nevent: job\ndata: {payload}\n\n"
                    return
            # Drain events even if completion happened between cursor and snapshot reads.
            last_heartbeat = time.monotonic()
            while not await request.is_disconnected():
                try:
                    events = await run_in_threadpool(store.get_job_events_after, job_id, cursor, limit=250)
                    for event in events:
                        cursor = str(event["id"])
                        payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
                        yield f"id: {cursor}\nevent: job\ndata: {payload}\n\n"
                        if event.get("status") in terminal:
                            return
                    current = await run_in_threadpool(store.get_job_status, job_id)
                    if current is None:
                        return
                    if current.get("status") in terminal:
                        # Completion can arrive between the event query and status read.
                        latest = await run_in_threadpool(store.get_latest_job_event_id, job_id)
                        if latest and latest != cursor:
                            continue
                        return
                except Exception:
                    await asyncio.sleep(1.0)
                    continue
                now = time.monotonic()
                if now - last_heartbeat >= 10.0:
                    yield "event: heartbeat\ndata: {}\n\n"
                    last_heartbeat = now
                await asyncio.sleep(0.5)

        return StreamingResponse(
            event_stream(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform", "Connection": "keep-alive",
                     "X-Accel-Buffering": "no"},
        )

    return router
