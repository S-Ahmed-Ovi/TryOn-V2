"""FastAPI application: JSON API + the web page, from one process."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from tryon import __version__
from tryon.api.routes import router
from tryon.catalog.store import Catalog, ensure_catalog
from tryon.config import WEB_DIR, Settings, load_settings
from tryon.recommend.rules import Rules, load_rules

log = logging.getLogger("tryon")


class CachedStatic(StaticFiles):
    """Static files that browsers may keep for a day (URLs carry ?v=<catalog version> to refresh them)."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=86400"
        return response


def create_app(settings: Settings | None = None, *, catalog: Catalog | None = None,
               detector=None, rules: Rules | None = None, tracker_factory=None, db=None) -> FastAPI:
    """Build the app. Tests pass their own catalog / detector / tracker_factory / db; normally everything is loaded at start-up."""
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        app.state.rules = rules or load_rules()
        app.state.catalog = catalog or ensure_catalog(settings, log=print)
        app.state.detector = detector
        app.state.tracker_factory = tracker_factory
        app.state.live_sessions = 0
        app.state.db = db
        if db is None and settings.database_url:
            from tryon.saas.db import Database, DatabaseError
            candidate = Database(settings.database_url)
            try:
                info = candidate.check()
            except DatabaseError as exc:
                raise RuntimeError(f"\n\n{exc}\n") from exc
            app.state.db = candidate
            print(f"Database ready: {info['database']} ({info['server']}); row-level security {'on' if info['row_level_security'] else 'off (application-level isolation only)'}.")
        elif db is None:
            print("Note: TRYON_DATABASE_URL is not set, so the SaaS platform (dashboard, widget, SDK) is off. Copy .env.example to .env.")
        if app.state.db is not None:
            from tryon.saas.library import DemoLibrary
            from tryon.saas.storage import LocalStorage
            app.state.storage = LocalStorage(settings.storage_dir)
            app.state.library = DemoLibrary(settings)
        if detector is None:
            try:
                from tryon.vision.face_shape import FaceShapeDetector
                app.state.detector = FaceShapeDetector()
            except Exception as exc:  # noqa: BLE001 - the page still works for browsing
                print(f"Warning: face model not available ({exc}). Photo analysis and the live 3D camera are disabled.")
            else:
                from tryon.vision.landmarks import FaceTracker
                app.state.tracker_factory = tracker_factory or FaceTracker
        print(f"{settings.site_name} is ready: {len(app.state.catalog.products)} frames.")
        yield
        if app.state.detector is not None and detector is None:
            app.state.detector.close()
        if app.state.db is not None and db is None:
            app.state.db.close()

    app = FastAPI(title=f"{settings.site_name} API", version=__version__, lifespan=lifespan,
                  docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
    app.include_router(router)
    from tryon.saas.api import admin, auth, dashboard, integrations, pages, public, widget
    for module in (auth, dashboard, integrations, public, widget, admin, pages):
        app.include_router(module.router)

    @app.middleware("http")
    async def sdk_cors(request: Request, call_next):
        """The SDK runs on retailers' websites, so its two public endpoints answer cross-origin requests. Access is still
        decided per request: the public key must be valid AND the page's origin must be on the tenant's allowed domains."""
        path = request.url.path
        if not (path.startswith("/api/v1/public/") or path.startswith("/sdk/")):
            return await call_next(request)
        headers = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "Content-Type, X-TryOn-Key",
                   "Access-Control-Allow-Methods": "GET, POST, OPTIONS", "Access-Control-Max-Age": "600"}
        if request.method == "OPTIONS":
            return Response(status_code=204, headers=headers)
        response = await call_next(request)
        response.headers.update(headers)
        return response

    @app.exception_handler(Exception)
    async def unexpected(_, exc: Exception):
        log.exception("Unhandled error", exc_info=exc)
        return JSONResponse({"detail": "Something went wrong on our side. Please try again."}, status_code=500)

    app.mount("/static", CachedStatic(directory=WEB_DIR / "static"), name="static")
    Path(settings.catalog_dir).mkdir(parents=True, exist_ok=True)
    app.mount("/media", CachedStatic(directory=settings.catalog_dir), name="media")
    Path(settings.models_dir).mkdir(parents=True, exist_ok=True)
    app.mount("/models3d", CachedStatic(directory=settings.models_dir), name="models3d")
    return app
