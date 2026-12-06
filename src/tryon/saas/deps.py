"""Request helpers: who is calling, and which tenant do they belong to. The tenant is ALWAYS derived from a verified token
or API key - never from a tenant_id the browser sends."""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException, Request
from sqlalchemy import select

from tryon.saas import security
from tryon.saas.db import Database
from tryon.saas.models import ApiKey, Tenant, TenantMember, User


def client_ip(request: Request) -> str:
    """The caller's address. X-Forwarded-For is only trusted when TRYON_TRUST_PROXY is on (behind your own proxy)."""
    if getattr(request.app.state.settings, "trust_proxy", False):
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "")[:64]


def rate_limit(request: Request, kind: str, key: str) -> None:
    """429 with Retry-After when this caller used up its budget (tryon.platform.ratelimit)."""
    limiter = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        return
    wait = limiter.hit(kind, key)
    if wait > 0:
        raise HTTPException(429, "Too many requests. Wait a moment and try again.", headers={"Retry-After": str(max(1, int(wait + 0.999)))})


def database(request: Request) -> Database:
    db = getattr(request.app.state, "db", None)
    if db is None:
        raise HTTPException(503, "The TryOn database is not configured. Set TRYON_DATABASE_URL in .env and run: alembic upgrade head")
    return db


def bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    return header[7:].strip() if header.lower().startswith("bearer ") else None


@dataclass(frozen=True)
class DashCtx:
    user_id: int
    email: str
    name: str
    is_admin: bool
    tenant_id: int
    tenant_public_id: str
    tenant_name: str
    role: str


def _dash_ctx_from_token(request: Request, token: str | None) -> DashCtx:
    settings = request.app.state.settings
    claims = security.read_token(token, "dash", settings.secret_key)
    if not claims:
        raise HTTPException(401, "Your session has ended. Sign in again.")
    db = database(request)
    with db.system() as s:
        user = s.get(User, claims["uid"])
        if user is not None and int(claims.get("v", 0)) != int(user.token_version or 0):
            user = None                                       # signed out everywhere / password changed since this login
        member = s.scalar(select(TenantMember).where(TenantMember.user_id == claims["uid"], TenantMember.tenant_id == claims["tid"])) if user else None
        tenant = s.get(Tenant, claims["tid"]) if member else None
        if not (user and member and tenant):
            raise HTTPException(401, "Your session has ended. Sign in again.")
        if tenant.status != "active" and not user.is_platform_admin:
            raise HTTPException(403, "This account is suspended. Contact TryOn support.")
        return DashCtx(user.id, user.email, user.name, user.is_platform_admin, tenant.id, tenant.public_id, tenant.name, member.role)


def dash_ctx(request: Request) -> DashCtx:
    """Dashboard calls: Authorization: Bearer <dashboard token>."""
    return _dash_ctx_from_token(request, bearer(request))


def dash_ctx_query(request: Request) -> DashCtx:
    """For <img>/fetch URLs that cannot carry a header (3D model previews): ?t=<dashboard token>."""
    return _dash_ctx_from_token(request, request.query_params.get("t") or bearer(request))


def admin_ctx(request: Request) -> DashCtx:
    ctx = dash_ctx(request)
    if not ctx.is_admin:
        raise HTTPException(403, "Platform administrators only.")
    return ctx


def issue_dash_token(request: Request, user_id: int, tenant_id: int, version: int = 0) -> str:
    s = request.app.state.settings
    return security.sign_token("dash", {"uid": user_id, "tid": tenant_id, "v": int(version or 0)}, s.secret_key,
                               s.dashboard_session_hours * 3600)


def owner_ctx(request: Request) -> DashCtx:
    """Billing and AI settings: the tenant's owner (or a platform admin)."""
    ctx = dash_ctx(request)
    if ctx.role != "owner" and not ctx.is_admin:
        raise HTTPException(403, "Only the account owner can change this.")
    return ctx


def audit(s, request: Request | None, action: str, *, tenant_id: int | None = None, user_id: int | None = None,
          detail: dict | None = None) -> None:
    """Record a sensitive action (sign-in, password change, keys, AI and billing changes) in audit_log."""
    from tryon.saas.models import AuditLog
    s.add(AuditLog(tenant_id=tenant_id, user_id=user_id, action=action[:60], ip=client_ip(request) if request is not None else "",
                   detail=detail))


@dataclass(frozen=True)
class KeyCtx:
    tenant_id: int
    tenant_public_id: str
    tenant_name: str
    key_id: int


def public_key_ctx(request: Request) -> KeyCtx:
    """Browser SDK calls carry the PUBLIC key (X-TryOn-Key). It can only open widget sessions - nothing administrative."""
    key = (request.headers.get("x-tryon-key") or "").strip()
    if not key.startswith("pk_"):
        raise HTTPException(401, "Missing or invalid TryOn public key.")
    with database(request).system() as s:
        row = s.execute(select(ApiKey, Tenant).join(Tenant, Tenant.id == ApiKey.tenant_id).where(ApiKey.public_key == key)).first()
        if not row or row[0].status != "active":
            raise HTTPException(401, "Unknown or disabled TryOn public key.")
        if row[1].status != "active":
            raise HTTPException(403, "This retailer's TryOn account is suspended.")
        return KeyCtx(row[1].id, row[1].public_id, row[1].name, row[0].id)


def secret_key_ctx(request: Request) -> KeyCtx:
    """Server-to-server integration calls: Authorization: Bearer sk_..."""
    secret = bearer(request) or ""
    if not secret.startswith("sk_"):
        raise HTTPException(401, "Send your secret key as: Authorization: Bearer sk_...")
    prefix = secret[:12]
    with database(request).system() as s:
        for key, tenant in s.execute(select(ApiKey, Tenant).join(Tenant, Tenant.id == ApiKey.tenant_id)
                                     .where(ApiKey.secret_prefix == prefix, ApiKey.status == "active")).all():
            if security.secret_matches(secret, key.secret_hash):
                if tenant.status != "active":
                    raise HTTPException(403, "This retailer's TryOn account is suspended.")
                return KeyCtx(tenant.id, tenant.public_id, tenant.name, key.id)
    raise HTTPException(401, "Invalid secret key.")


@dataclass(frozen=True)
class WidgetCtx:
    tenant_id: int
    tenant_public_id: str
    sku: str
    origin: str
    session_id: str
    token: str


def widget_ctx(request: Request) -> WidgetCtx:
    """Widget calls carry the short-lived session token issued by /public/widget/session."""
    token = bearer(request) or request.query_params.get("s") or ""
    return widget_ctx_from_token(request.app, token)


def widget_ctx_from_token(app, token: str) -> WidgetCtx:
    claims = security.read_token(token, "widget", app.state.settings.secret_key)
    if not claims:
        raise HTTPException(401, "This try-on session has expired. Close the window and open it again.")
    return WidgetCtx(claims["tid"], claims["tp"], claims["sku"], claims["org"], claims["sid"], token)


def capabilities(app):
    """Which trackers this server can run now. Face: the bundled MediaPipe face model loaded. Pose: a pose model installed."""
    from tryon.saas.catalog import Capabilities
    st = app.state
    return Capabilities(face=getattr(st, "detector", None) is not None and getattr(st, "tracker_factory", None) is not None,
                        pose=getattr(st, "pose_tracker_factory", None) is not None)
