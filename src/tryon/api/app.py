"""FastAPI application: JSON API + the web pages, from one process."""
from __future__ import annotations

import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from tryon import __version__
from tryon.api.routes import readiness, router
from tryon.config import WEB_DIR, Settings, check_production, load_settings
from tryon.logs import configure_logging, request_id_var
from tryon.recommend.rules import Rules, load_rules

log = logging.getLogger("tryon")
access = logging.getLogger("tryon.access")

# The one inline script of the landing page (adds class "js" before first paint); allowed by its hash.
_LANDING_SCRIPT = "'sha256-qOhFsq0QMV2REqNwk5hGH5bZE9SkX6gt6yeyKdYPv+U='"
_REQ_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
JSON_LIMIT = 10 * 1024 * 1024          # JSON bodies (a product feed can be large); uploads have their own limit


# How long browsers may keep our files. Code (.js, .css, .html, .json) is revalidated on every load with its ETag (a 304
# costs a few hundred bytes), so a `git pull` reaches every shopper and merchant at once. Fonts and versioned folders
# (/static/vendor/<library>-<version>/) never change and are cached for a year. Pictures and demo models change rarely
# and keep their names, so they are cached for a week and then revalidated.
CACHE_CODE = "no-cache"
CACHE_FOREVER = "public, max-age=31536000, immutable"
CACHE_WEEK = "public, max-age=604800, stale-while-revalidate=86400"
_FOREVER_EXT = (".woff", ".woff2")
_WEEK_EXT = (".webp", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".ico", ".glb", ".avif")


def cache_policy(path: str) -> str:
    p = path.lower()
    if p.startswith("vendor/") or "/vendor/" in p or p.endswith(_FOREVER_EXT):
        return CACHE_FOREVER
    if p.endswith(_WEEK_EXT):
        return CACHE_WEEK
    return CACHE_CODE


class CachedStatic(StaticFiles):
    """Static files with the cache policy above (StaticFiles already answers If-None-Match / If-Modified-Since with 304)."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = cache_policy(path)
        return response


def _csp(path: str, settings: Settings) -> str | None:
    """Content-Security-Policy for our own HTML pages. The widget page sets frame-ancestors itself (tryon.saas.api.pages)."""
    ws = settings.public_url.replace("https://", "wss://").replace("http://", "ws://")
    script = "'self'" + (f" {_LANDING_SCRIPT}" if path == "/" else "")
    if path in ("/widget", "/"):
        # Browser-side live tracking (MediaPipe compiled to WebAssembly, served from /static/vendor/): the widget, and the
        # landing page's "Your camera" demo. 'wasm-unsafe-eval' allows compiling WebAssembly only; it does NOT allow eval()
        # or inline scripts. No other page gets it.
        script += " 'wasm-unsafe-eval'"
    parts = [
        "default-src 'self'", f"script-src {script}", "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob: https:" + ("" if settings.production else " http:"),      # merchants' product pictures
        "font-src 'self'", f"connect-src 'self' {ws}", "media-src 'self' blob:", "worker-src 'self' blob:", "object-src 'none'",
        "base-uri 'self'", "form-action 'self'",
    ]
    if path != "/widget":
        parts.append("frame-ancestors 'none'")
    return "; ".join(parts)


def create_app(settings: Settings | None = None, *, detector=None, rules: Rules | None = None, tracker_factory=None, db=None,
               pose_detector=None, pose_tracker_factory=None, rate_limiter=None, mailer=None) -> FastAPI:   # mailer: ignored (3.2.1 sends no email)
    """Build the app. Tests pass their own detector / tracker_factory / db; normally everything is loaded at start-up."""
    settings = settings or load_settings()
    check_production(settings)                      # refuses to start in production with unsafe settings
    configure_logging(settings.log_format)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        app.state.rules = rules or load_rules()
        app.state.detector = detector
        app.state.tracker_factory = tracker_factory
        app.state.live_sessions = 0
        from tryon.api.live_slots import LiveSlots
        app.state.live_slots = LiveSlots(settings.max_live_sessions, settings.live_store_share_pct)
        app.state.started_at = time.time()
        import anyio.to_thread
        anyio.to_thread.current_default_thread_limiter().total_tokens = settings.threads
        app.state.db = db
        if db is None and settings.database_url:
            from tryon.saas.db import Database, DatabaseError
            candidate = Database(settings.database_url, pool_size=settings.db_pool_size, max_overflow=settings.db_max_overflow,
                                 statement_timeout_ms=settings.db_statement_timeout_ms, application_name="tryon-api")
            try:
                info = candidate.check()
            except DatabaseError as exc:
                raise RuntimeError(f"\n\n{exc}\n") from exc
            app.state.db = candidate
            log.info("Database ready: %s (%s); row-level security %s.", info["database"], info["server"],
                     "on" if info["row_level_security"] else "off (application-level isolation only)")
        elif db is None:
            log.warning("TRYON_DATABASE_URL is not set, so the SaaS platform (dashboard, widget, SDK) is off. Copy .env.example to .env.")
        app.state.event_writer = None
        if app.state.db is not None:
            from tryon.saas import caches
            from tryon.saas.events_writer import EventWriter
            caches.install_invalidation_hooks()
            app.state.event_writer = EventWriter(app.state.db, maxsize=settings.event_queue_max, tz=settings.report_timezone).start()
            from tryon.saas.library import DemoLibrary
            from tryon.saas.storage import LocalStorage
            app.state.storage = LocalStorage(settings.storage_dir)
            app.state.library = DemoLibrary(settings)
        from tryon.platform.ratelimit import RateLimiter
        app.state.rate_limiter = rate_limiter if rate_limiter is not None else RateLimiter()
        app.state.pose_detector = pose_detector
        app.state.pose_tracker_factory = pose_tracker_factory
        if pose_detector is None and pose_tracker_factory is None:
            from tryon.vision.body import PoseDetector, PoseTracker, find_model
            model = Path(settings.pose_model) if settings.pose_model else find_model()
            if model is not None and model.is_file():
                try:
                    app.state.pose_detector = PoseDetector(model)
                    app.state.pose_tracker_factory = lambda: PoseTracker(model)
                    log.info("Body tracking ready (%s): clothing try-on is available.", model.name)
                except Exception as exc:  # noqa: BLE001 - clothing is reported unavailable, the rest works
                    log.warning("The pose model could not be loaded (%s). Clothing try-on is unavailable.", exc)
            else:
                log.warning("No pose model (run scripts/fetch_models.py). Clothing try-on is reported as unavailable.")
        if detector is None:
            try:
                from tryon.vision.face_shape import FaceShapeDetector
                app.state.detector = FaceShapeDetector()
            except Exception as exc:  # noqa: BLE001 - the dashboard still works
                log.warning("Face model not available (%s). Photo analysis and the live camera are disabled.", exc)
            else:
                from tryon.vision.landmarks import FaceTracker
                app.state.tracker_factory = tracker_factory or FaceTracker
        from tryon.ai import providers
        log.info("%s %s is ready (%s mode). AI provider: %s. Payments: %s.", settings.site_name, __version__, settings.env,
                 providers.LABELS.get(settings.ai_provider, settings.ai_provider), settings.payment_provider)
        yield
        if app.state.event_writer is not None:
            app.state.event_writer.stop()                 # writes what is still queued
        if app.state.detector is not None and detector is None:
            app.state.detector.close()
        if app.state.pose_detector is not None and pose_detector is None:
            app.state.pose_detector.close()
        if app.state.db is not None and db is None:
            app.state.db.close()

    docs = not settings.production
    app = FastAPI(title=f"{settings.site_name} API", version=__version__, lifespan=lifespan,
                  docs_url="/api/docs" if docs else None, redoc_url=None, openapi_url="/api/openapi.json" if docs else None)
    app.include_router(router)
    app.add_api_route("/healthz", lambda: {"status": "ok"}, include_in_schema=False)
    app.add_api_route("/readyz", readiness, include_in_schema=False)
    from tryon.saas.api import admin, auth, billing, console, console_extra, dashboard, integrations, pages, public, widget
    for module in (auth, dashboard, billing, integrations, public, widget, admin, console, console_extra, pages):
        app.include_router(module.router)
    app.include_router(console_extra.public)          # 3.2: landing page plans and "Contact us"

    from tryon.api import metrics
    latency = app.state.latency = metrics.RollingLatency()
    if settings.gzip:
        from starlette.middleware.gzip import GZipMiddleware
        app.add_middleware(GZipMiddleware, minimum_size=1024)      # JSON and text; behind nginx set TRYON_GZIP=false

    upload_limit = (max(settings.max_asset_upload_mb, settings.max_glb_mb) + 2) * 1024 * 1024
    upload_limit = max(upload_limit, settings.max_upload_bytes + 1024 * 1024)

    @app.middleware("http")
    async def harden(request: Request, call_next):
        """Request ID, body-size limits, CORS for the public SDK, security headers, access log. Outermost middleware."""
        rid = request.headers.get("x-request-id", "")
        rid = rid if _REQ_ID.match(rid) else uuid.uuid4().hex
        token = request_id_var.set(rid)
        started = time.perf_counter()
        path = request.url.path
        try:
            length = int(request.headers.get("content-length") or 0)
        except ValueError:
            length = 0
        ctype = request.headers.get("content-type", "")
        limit = JSON_LIMIT if ctype.startswith("application/json") else upload_limit
        public = path.startswith("/api/v1/public/") or path.startswith("/sdk/") or path == "/widget.js"
        cors = {}
        if public:
            # The SDK runs on merchants' websites. Access is decided per request by the endpoints: the public key must be
            # valid AND the page's Origin must be one of the tenant's allowed domains. No cookies are used (no credentials).
            origin = request.headers.get("origin", "")
            cors = {"Access-Control-Allow-Origin": origin or "*", "Access-Control-Allow-Headers": "Content-Type, X-TryOn-Key",
                    "Access-Control-Allow-Methods": "GET, POST, OPTIONS", "Access-Control-Max-Age": "600", "Vary": "Origin"}
        try:
            if length > limit:
                response = JSONResponse({"detail": f"The request is too large (limit {limit // (1024 * 1024)} MB).", "request_id": rid},
                                        status_code=413)
            elif public and request.method == "OPTIONS":
                response = Response(status_code=204)
            else:
                response = await call_next(request)
        finally:
            request_id_var.reset(token)
        h = response.headers
        h.update(cors)
        h["X-Request-ID"] = rid
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        h.setdefault("Cross-Origin-Opener-Policy", "same-origin" if path != "/widget" else "unsafe-none")
        h.setdefault("Permissions-Policy", "camera=(self), microphone=(), geolocation=(), payment=()" if path == "/widget"
                     else "camera=(self), microphone=(), geolocation=()")
        if settings.public_url.startswith("https://"):
            h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if h.get("content-type", "").startswith("text/html"):
            csp = _csp(path, settings)
            if path == "/widget" and "content-security-policy" in h:   # keep the widget's frame-ancestors, add the rest
                h["Content-Security-Policy"] = f"{csp}; {h['content-security-policy']}"
            elif "content-security-policy" not in h:                    # pages that set their own policy keep it
                h["Content-Security-Policy"] = csp
            if path != "/widget":
                h.setdefault("X-Frame-Options", "DENY")
        if path.startswith("/api/") and "cache-control" not in h:
            h["Cache-Control"] = "no-store"
        group = metrics.group_of(path)
        if group is not None:
            latency.record(group, (time.perf_counter() - started) * 1000, response.status_code)
        if not path.startswith(("/static/", "/demo-models/", "/models/", "/healthz")):
            access.info("%s %s %s %.0fms", request.method, path, response.status_code, (time.perf_counter() - started) * 1000,
                        extra={"request_id": rid, "status": response.status_code})
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        wants_html = "text/html" in request.headers.get("accept", "")
        api = request.url.path.startswith(("/api/", "/sdk/", "/ws"))
        if exc.status_code == 404 and wants_html and not api:
            return pages.not_found_page(request)
        return JSONResponse({"detail": exc.detail, "request_id": request_id_var.get()}, status_code=exc.status_code,
                            headers=getattr(exc, "headers", None))

    @app.exception_handler(Exception)
    async def unexpected(_, exc: Exception):
        log.exception("Unhandled error", exc_info=exc)
        return JSONResponse({"detail": "Something went wrong on our side. Please try again.", "request_id": request_id_var.get()},
                            status_code=500)

    @app.get("/models/{name}", include_in_schema=False)
    def tracking_model(name: str):
        """The MediaPipe model files for tracking in the shopper's browser (same files the server uses)."""
        from fastapi.responses import FileResponse

        from tryon.config import ASSETS_DIR
        if name not in ("face_landmarker.task", "pose_landmarker_lite.task", "pose_landmarker_full.task", "pose_landmarker_heavy.task"):
            raise StarletteHTTPException(404, "Not found.")
        path = ASSETS_DIR / "models" / name
        if not path.is_file():
            raise StarletteHTTPException(404, "This tracking model is not installed on the server.")
        return FileResponse(path, media_type="application/octet-stream", headers={"Cache-Control": CACHE_FOREVER})

    app.mount("/static", CachedStatic(directory=WEB_DIR / "static"), name="static")
    demo_dir = Path(settings.demo_dir)                         # the platform's demo models (landing page, login page, library)
    demo_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/demo-models", CachedStatic(directory=demo_dir), name="demo-models")
    return app
