"""Shared pieces of the HTTP API: health checks, reading an uploaded photo, and the live-tracking loop (used by the widget's
authenticated WebSocket, tryon.saas.api.widget)."""
from __future__ import annotations

import asyncio
import time

import cv2
import numpy as np
from fastapi import APIRouter, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from tryon import __version__
from tryon.vision.live import process_frame
from tryon.vision.pose3d import FOV_Y_DEG

router = APIRouter(prefix="/api")
LIVE_IDLE_SECONDS = 90          # a live-camera connection that sends nothing for this long is closed


def _status(request: Request) -> dict:
    st = request.app.state
    return {"version": __version__, "face_model": st.detector is not None, "live_camera": st.tracker_factory is not None,
            "body_model": getattr(st, "pose_tracker_factory", None) is not None, "database": st.db is not None,
            "live_sessions": st.live_sessions, "max_live_sessions": st.settings.max_live_sessions,
            "live_waiting": len(st.live_slots.waiting) if getattr(st, "live_slots", None) else 0}


@router.get("/health")
def health(request: Request) -> dict:
    """Liveness and what this server can do (kept for existing monitors)."""
    return {"status": "ok", **_status(request)}


def readiness(request: Request) -> JSONResponse:
    """Ready to take traffic: the database answers and the face model is loaded. 503 otherwise (for the load balancer)."""
    st = request.app.state
    problems = []
    if st.db is None:
        problems.append("database not configured")
    else:
        try:
            st.db.ping()
        except Exception as exc:  # noqa: BLE001 - report, never raise
            problems.append(f"database: {type(exc).__name__}")
    if st.detector is None:
        problems.append("face model not loaded")
    return JSONResponse({"status": "ready" if not problems else "not_ready", "problems": problems, **_status(request)},
                        status_code=200 if not problems else 503, headers={"Cache-Control": "no-store"})


def read_photo(request: Request, photo: UploadFile, need_face_model: bool = True) -> tuple[object, object]:
    """Decode an uploaded photo -> (detector, BGR image). The photo is never stored."""
    detector = request.app.state.detector
    if detector is None and need_face_model:
        raise HTTPException(503, "The face model could not be loaded on the server.")
    limit = request.app.state.settings.max_upload_bytes
    data = photo.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"That photo is too large (limit {limit // (1024 * 1024)} MB).")
    bgr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if bgr is None:
        raise HTTPException(400, "That file is not a photo we can read. Use a JPG, PNG or WebP image.")
    if bgr.shape[0] * bgr.shape[1] > 40_000_000:
        raise HTTPException(413, "That photo has too many pixels. Use a smaller one.")
    return detector, bgr


async def run_tracking(ws: WebSocket, tracker: str = "face", ctx=None) -> None:
    """The live-tracking loop. The browser sends camera frames (4-byte number + JPEG); each one is answered with the head
    pose (tracker="face") or body landmarks (tracker="pose", needs the pose model). One tracker per connection, nothing stored.

    `ctx` (the widget session) identifies the store: its share of the slots is limited (api/live_slots.py) and the camera
    time is counted for its plan. While no slot is free the browser gets {"waiting": true, "position": n, "message": ...}."""
    state = ws.app.state
    await ws.accept()
    if tracker == "pose":
        from tryon.vision.body import process_body_frame
        factory, processor = getattr(state, "pose_tracker_factory", None), process_body_frame
        missing = "The body tracking model is not installed on the server (run scripts/fetch_models.py)."
    else:
        factory, processor = getattr(state, "tracker_factory", None), process_frame
        missing = "The face model could not be loaded on the server."
    if factory is None:
        await ws.send_json({"error": "unavailable", "message": missing})
        await ws.close(code=1011)
        return
    slots = _slots(state)
    tenant_id = ctx.tenant_id if ctx is not None else 0
    share = None
    if ctx is not None and getattr(state, "db", None) is not None:
        from tryon.saas.deps import store_limits
        share = (await run_in_threadpool(store_limits, ws.app, tenant_id)).get("live_share_pct")

    async def tell(position: int, seconds_left: int) -> None:
        ahead = position - 1
        await ws.send_json({"waiting": True, "position": position, "seconds_left": seconds_left,
                            "message": ("Lots of people are trying things on right now. You're next." if ahead == 0 else
                                        f"Lots of people are trying things on right now. {ahead} ahead of you.")})
    # Only widgets that understand "waiting" messages ask to wait (&wait=1, widget 3.1+); older ones get "busy" at once.
    wait = state.settings.live_wait_seconds if ws.query_params.get("wait") == "1" else 0
    try:
        got = await slots.acquire(tenant_id, share, wait, tell)
    except (WebSocketDisconnect, RuntimeError):         # the shopper left while waiting
        return
    if not got:
        await ws.send_json({"error": "busy", "message": "The live camera is busy right now. Try again in a minute, or use a photo."})
        await ws.close(code=1013)
        return
    state.live_sessions = slots.total
    live = None
    started = time.monotonic()
    try:
        if ctx is not None and getattr(state, "db", None) is not None:
            from tryon.saas.events_writer import Item
            started_event = Item("event", ctx.tenant_id, ctx.session_id, "live_started", ctx.sku, {"tracker": tracker, "tracking": "server"})
            if getattr(state, "event_writer", None) is not None:
                state.event_writer.put(started_event)
            else:
                from tryon.saas.events_writer import enqueue
                await run_in_threadpool(enqueue, ws.app, started_event)
        live = await run_in_threadpool(factory)
        await ws.send_json({"ready": True, "fov_y": FOV_Y_DEG, "tracker": tracker})
        while True:
            msg = await asyncio.wait_for(ws.receive(), LIVE_IDLE_SECONDS)
            if msg["type"] == "websocket.disconnect":
                break
            data = msg.get("bytes")
            if data:
                if len(data) > 2_000_000:                 # a camera frame is ~20-60 KB; refuse anything absurd
                    break
                await ws.send_json(await run_in_threadpool(processor, live, data))
    except (WebSocketDisconnect, asyncio.TimeoutError):
        pass
    except RuntimeError:                                  # the socket was closed under us
        pass
    finally:
        slots.release(tenant_id)
        state.live_sessions = slots.total
        if live is not None:
            await run_in_threadpool(live.close)
        if ctx is not None and getattr(state, "db", None) is not None:
            from tryon.saas.events_writer import Item
            usage = Item("live", ctx.tenant_id, ctx.session_id, seconds=int(time.monotonic() - started), tracking="server")
            writer = getattr(state, "event_writer", None)
            try:
                if writer is not None:
                    writer.put(usage)            # a non-blocking append: safe here, even while the socket task is being cancelled
                else:
                    from tryon.saas.events_writer import enqueue
                    await run_in_threadpool(enqueue, ws.app, usage)
            except Exception:  # noqa: BLE001 - usage counting must never break the socket close
                pass
        try:
            await ws.close()
        except RuntimeError:
            pass


def _slots(state):
    """This process's live-camera slots (created on first use with TRYON_MAX_LIVE and TRYON_LIVE_STORE_SHARE)."""
    from tryon.api.live_slots import LiveSlots
    slots = getattr(state, "live_slots", None)
    if slots is None or slots.capacity != state.settings.max_live_sessions:
        slots = state.live_slots = LiveSlots(state.settings.max_live_sessions, state.settings.live_store_share_pct)
    return slots
