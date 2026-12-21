"""Lightweight job status and server-sent event routes."""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool


def build_router(store: Any) -> APIRouter:
    """Build status/event routes using the persistent SQLite store."""
    router = APIRouter()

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
            if current.get("status") in terminal:
                return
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
