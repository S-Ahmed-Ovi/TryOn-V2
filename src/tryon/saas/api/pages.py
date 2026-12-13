"""HTML pages and static-ish endpoints: landing, dashboard, hosted widget, the JavaScript SDK, tenant logos, the original studio."""
from __future__ import annotations

import re
from html import escape
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from sqlalchemy import select

from tryon.config import WEB_DIR
from tryon.saas import security
from tryon.saas.deps import database
from tryon.saas.models import Tenant

router = APIRouter(include_in_schema=False)
NO_CACHE = {"Cache-Control": "no-cache"}


LEGAL_UPDATED = "6 December 2026"


def _html(name: str, request: Request, extra_headers: dict | None = None) -> HTMLResponse:
    s = request.app.state.settings
    html = (WEB_DIR / name).read_text(encoding="utf-8").replace("{{SITE_NAME}}", escape(s.site_name))
    if name in ("privacy.html", "terms.html"):
        html = (html.replace("{{OPERATOR}}", escape(s.operator_name or f"The operator of {s.site_name}"))
                .replace("{{ADDRESS}}", escape(f", {s.contact_address}") if s.contact_address else "")
                .replace("{{EMAIL}}", escape(s.contact_email or "the address on our website"))
                .replace("{{RETENTION}}", str(s.data_retention_days)).replace("{{UPDATED}}", LEGAL_UPDATED))
    return HTMLResponse(html, headers={**NO_CACHE, **(extra_headers or {})})


@router.get("/")
def landing(request: Request) -> HTMLResponse:
    return _html("landing.html", request)


@router.get("/privacy")
def privacy(request: Request) -> HTMLResponse:
    return _html("privacy.html", request)


@router.get("/terms")
def terms(request: Request) -> HTMLResponse:
    return _html("terms.html", request)


def not_found_page(request: Request) -> HTMLResponse:
    """The branded 404 for browsers (API clients keep getting JSON)."""
    html = (WEB_DIR / "404.html").read_text(encoding="utf-8").replace("{{SITE_NAME}}", request.app.state.settings.site_name)
    return HTMLResponse(html, status_code=404, headers=NO_CACHE)


@router.get("/app")
def dashboard(request: Request) -> HTMLResponse:
    return _html("app.html", request)


@router.get("/api/landing/tracking", include_in_schema=False)
def landing_tracking() -> dict:
    """Where the landing page's "Your camera" demo finds MediaPipe and the face model (all on our own origin). It runs
    entirely in the visitor's browser: the server's live tracking is never used by the landing page."""
    from tryon.config import ASSETS_DIR
    face = ASSETS_DIR / "models" / "face_landmarker.task"
    url = None
    if face.is_file():
        st = face.stat()
        url = f"/models/face_landmarker.task?v={st.st_size:x}{int(st.st_mtime):x}"
    return {"face_model_url": url, "vision_module": "/static/vendor/mediapipe-tasks-vision-1.3.0/vision_bundle.mjs",
            "wasm_base": "/static/vendor/mediapipe-tasks-vision-1.3.0/wasm"}


@router.get("/admin")
def admin_console(request: Request) -> HTMLResponse:
    """The platform admin console (3.1). The page itself only loads a small gate (static/saas/admin/boot.js) that sends
    anyone who is not a platform admin to /app; every console API call is checked on the server (admin_ctx)."""
    response = _html("admin.html", request)
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@router.get("/login")
def login() -> RedirectResponse:
    return RedirectResponse("/app#/login")


@router.get("/register")
def register() -> RedirectResponse:
    return RedirectResponse("/app#/register")


@router.get("/studio")
def studio() -> RedirectResponse:
    """The old standalone sunglasses studio was retired; its address now leads home."""
    return RedirectResponse("/", status_code=301)


@router.get("/widget")
def widget(request: Request) -> HTMLResponse:
    """The hosted widget. It may only be embedded by the website the session was opened for (CSP frame-ancestors)."""
    claims = security.read_token(request.query_params.get("s"), "widget", request.app.state.settings.secret_key)
    ancestors = claims["org"] if claims else "'none'"
    return _html("widget.html", request, {"Content-Security-Policy": f"frame-ancestors {ancestors}", "Referrer-Policy": "no-referrer"})


@router.get("/sdk/loader.js")
def sdk_loader() -> FileResponse:
    """SDK 1.x (data-key + data-tryon-sku). Kept for stores that already use it."""
    return FileResponse(WEB_DIR / "sdk" / "loader.js", media_type="application/javascript", headers=NO_CACHE)


SDK_V2 = WEB_DIR / "sdk" / "v2" / "tryon.js"
_VERSION_RE = re.compile(r'var VERSION = "(\d+\.\d+\.\d+)"')


def sdk_v2_version() -> str:
    m = _VERSION_RE.search(SDK_V2.read_text(encoding="utf-8"))
    return m.group(1) if m else "2.0.0"


def _js(path: Path, cache: str) -> FileResponse:
    return FileResponse(path, media_type="application/javascript; charset=utf-8",
                        headers={"Cache-Control": cache, "X-Content-Type-Options": "nosniff"})


@router.get("/sdk/v2/tryon.js")
def sdk_v2() -> FileResponse:
    """SDK 2.x, latest compatible release (the public API of 2.x only grows; see docs/integration/VERSIONING.md)."""
    return _js(SDK_V2, "public, max-age=300")


@router.get("/widget.js")
def sdk_v2_alias() -> FileResponse:
    """Short address for the current major SDK (same file as /sdk/v2/tryon.js)."""
    return _js(SDK_V2, "public, max-age=300")


@router.get("/sdk/{version}/tryon.js")
def sdk_exact(version: str) -> FileResponse:
    """An exact release (pinning). Only the release this server ships is available; it never changes, so it is cached long."""
    if version != sdk_v2_version():
        raise HTTPException(404, f"SDK {version} is not served here. Available: {sdk_v2_version()} (see /sdk/versions.json).")
    return _js(SDK_V2, "public, max-age=31536000, immutable")


@router.get("/sdk/versions.json")
def sdk_versions(request: Request) -> dict:
    base = request.app.state.settings.public_url
    v2 = sdk_v2_version()
    return {"latest": v2, "majors": {"2": {"version": v2, "url": f"{base}/sdk/v2/tryon.js", "pinned_url": f"{base}/sdk/{v2}/tryon.js"},
                                     "1": {"version": "1.0.0", "url": f"{base}/sdk/loader.js", "status": "maintained"}},
            "api_version": "2", "widget_protocol": 2}


_DOC_TYPES = {".md": "text/markdown; charset=utf-8", ".json": "application/json", ".html": "text/html; charset=utf-8",
              ".yaml": "text/yaml; charset=utf-8"}
DOCS_DIR = Path(__file__).resolve().parents[4] / "docs" / "integration"


@router.get("/docs/integration/{path:path}")
def integration_docs(path: str) -> Response:
    """The integration contract, served by the platform itself so a developer can read it next to the API."""
    target = (DOCS_DIR / (path or "README.md")).resolve()
    if DOCS_DIR.resolve() not in target.parents or not target.is_file() or target.suffix not in _DOC_TYPES:
        raise HTTPException(404, "Not found")
    headers = {"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"}
    if target.suffix == ".html":
        headers["Content-Security-Policy"] = "default-src 'self' 'unsafe-inline' http: https:; frame-ancestors 'none'"
    return FileResponse(target, media_type=_DOC_TYPES[target.suffix], headers=headers)


_LOGO_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".svg": "image/svg+xml"}


@router.get("/brand/{public_id}/{filename}")
def tenant_logo(public_id: str, filename: str, request: Request) -> Response:
    """A tenant's uploaded logo (public, like any brand asset). Served locked down so an SVG cannot run scripts."""
    stem, dot, ext = filename.rpartition(".")
    ext = f".{ext.lower()}"
    if stem != "logo" or ext not in _LOGO_TYPES:
        raise HTTPException(404, "Not found")
    with database(request).system() as s:
        tid = s.scalar(select(Tenant.id).where(Tenant.public_id == public_id))
    storage = request.app.state.storage
    path = storage.read_path(storage.logo_path(tid, ext)) if tid else None
    if path is None:
        raise HTTPException(404, "Not found")
    return FileResponse(path, media_type=_LOGO_TYPES[ext], headers={
        "Cache-Control": "public, max-age=300", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"})
