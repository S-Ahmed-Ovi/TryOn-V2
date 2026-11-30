"""Request helpers: who is calling, and which tenant do they belong to. The tenant is ALWAYS derived from a verified token
or API key - never from a tenant_id the browser sends."""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException, Request
from sqlalchemy import select

from tryon.saas import security
from tryon.saas.db import Database
from tryon.saas.models import ApiKey, Tenant, TenantMember, User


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


def issue_dash_token(request: Request, user_id: int, tenant_id: int) -> str:
    s = request.app.state.settings
    return security.sign_token("dash", {"uid": user_id, "tid": tenant_id}, s.secret_key, s.dashboard_session_hours * 3600)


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
