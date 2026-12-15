"""The live-camera tracking process (TryOn 3.1).

Server-side live tracking is CPU-heavy (MediaPipe on every frame). Running it in its own Uvicorn process keeps the API
(SDK, widget, dashboards) responsive however many cameras are busy. nginx sends only the WebSocket
/api/v1/widget/track here (see docs/DEPLOYMENT.md); everything else goes to the main process.

    uvicorn tryon.tracking_main:app --app-dir src --host 127.0.0.1 --port 8001

It serves:
  WS  /api/v1/widget/track     the same endpoint as the main process (widget session token, per-store fair share)
  GET /healthz                 liveness
  GET /internal/status         slots in use per store, waiting shoppers, event queue, CPU and memory (127.0.0.1 only)
"""
from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, WebSocket

from tryon import __version__
from tryon.config import Settings, check_production, load_settings
from tryon.logs import configure_logging

log = logging.getLogger("tryon.tracking")


def create_tracking_app(settings: Settings | None = None, *, tracker_factory=None, pose_tracker_factory=None, db=None) -> FastAPI:
    settings = settings or load_settings()
    check_production(settings)
    configure_logging(settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        import anyio.to_thread

        from tryon.api.live_slots import LiveSlots
        st = app.state
        st.settings = settings
        st.started_at = time.time()
        st.live_sessions = 0
        st.live_slots = LiveSlots(settings.max_live_sessions, settings.live_store_share_pct)
        anyio.to_thread.current_default_thread_limiter().total_tokens = max(8, settings.max_live_sessions * 2 + 4)
        st.detector = None
        st.tracker_factory = tracker_factory
        st.pose_tracker_factory = pose_tracker_factory
        st.event_writer = None
        st.db = db
        if db is None and settings.database_url:
            from tryon.saas.db import Database
            st.db = Database(settings.database_url, pool_size=2, max_overflow=2, statement_timeout_ms=settings.db_statement_timeout_ms,
                             application_name="tryon-tracking")
            st.db.check()
        if st.db is not None:
            from tryon.saas import caches
            from tryon.saas.events_writer import EventWriter
            caches.install_invalidation_hooks()
            st.event_writer = EventWriter(st.db, maxsize=settings.event_queue_max, tz=settings.report_timezone).start()
        if st.tracker_factory is None:
            from tryon.config import FACE_MODEL_PATH
            if FACE_MODEL_PATH.is_file():
                from tryon.vision.landmarks import FaceTracker
                st.tracker_factory = FaceTracker
            else:
                log.warning("Face model missing: live face tracking is unavailable in this process.")
        if st.pose_tracker_factory is None:
            from pathlib import Path

            from tryon.vision.body import PoseTracker, find_model
            model = Path(settings.pose_model) if settings.pose_model else find_model()
            if model is not None and model.is_file():
                st.pose_tracker_factory = lambda: PoseTracker(model)
        log.info("TryOn %s tracking process ready: up to %d live cameras, at most %d%% per store.", __version__,
                 settings.max_live_sessions, settings.live_store_share_pct)
        yield
        if st.event_writer is not None:
            st.event_writer.stop()
        if st.db is not None and db is None:
            st.db.close()

    app = FastAPI(title="TryOn tracking", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok", "role": "tracking"}

    @app.get("/internal/status")
    def status(request: Request) -> dict:
        host = request.client.host if request.client else ""
        if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
            raise HTTPException(404, "Not found.")
        from tryon.api.system_info import process_stats
        st = request.app.state
        return {"role": "tracking", "version": __version__, "uptime_seconds": round(time.time() - st.started_at),
                "live": st.live_slots.snapshot(), "face_model": st.tracker_factory is not None,
                "pose_model": st.pose_tracker_factory is not None,
                "event_writer": st.event_writer.stats() if st.event_writer else None, "process": process_stats()}

    @app.websocket("/api/v1/widget/track")
    async def track(ws: WebSocket) -> None:
        from tryon.saas.api.widget import track as widget_track
        await widget_track(ws)

    return app
