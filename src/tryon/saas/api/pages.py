"""HTML pages and static-ish endpoints: landing, dashboard, hosted widget, the JavaScript SDK, tenant logos, the original studio."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from sqlalchemy import select

from tryon.config import WEB_DIR
from tryon.saas import security
from tryon.saas.deps import database
from tryon.saas.models import Tenant

router = APIRouter(include_in_schema=False)
NO_CACHE = {"Cache-Control": "no-cache"}


def _html(name: str, request: Request, extra_headers: dict | None = None) -> HTMLResponse:
    html = (WEB_DIR / name).read_text(encoding="utf-8").replace("{{SITE_NAME}}", request.app.state.settings.site_name)
    return HTMLResponse(html, headers={**NO_CACHE, **(extra_headers or {})})


@router.get("/")
def landing(request: Request) -> HTMLResponse:
    return _html("landing.html", request)


@router.get("/app")
def dashboard(request: Request) -> HTMLResponse:
    return _html("app.html", request)


@router.get("/login")
def login() -> RedirectResponse:
    return RedirectResponse("/app#/login")


@router.get("/studio")
def studio(request: Request) -> HTMLResponse:
    """The original standalone TryOn experience (face shape, recommendations, 2D and 3D try-on over the bundled catalogue)."""
    return _html("index.html", request)


@router.get("/widget")
def widget(request: Request) -> HTMLResponse:
    """The hosted widget. It may only be embedded by the website the session was opened for (CSP frame-ancestors)."""
    claims = security.read_token(request.query_params.get("s"), "widget", request.app.state.settings.secret_key)
    ancestors = claims["org"] if claims else "'none'"
    return _html("widget.html", request, {"Content-Security-Policy": f"frame-ancestors {ancestors}", "Referrer-Policy": "no-referrer"})


@router.get("/sdk/loader.js")
def sdk_loader() -> FileResponse:
    return FileResponse(WEB_DIR / "sdk" / "loader.js", media_type="application/javascript", headers=NO_CACHE)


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
