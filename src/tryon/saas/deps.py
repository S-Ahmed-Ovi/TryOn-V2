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


def rate_limit(request: Request, kind: str, key: str, cost: float = 1.0) -> None:
    """429 with Retry-After when this caller used up its budget (tryon.platform.ratelimit)."""
    limiter = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        return
    wait = limiter.hit(kind, key, cost)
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
    view_as: bool = False               # 3.1: a platform admin looking at a store read-only (admin console "view as store")
    platform: bool = False              # 3.2.1: a platform admin's own session: the admin console only, no store (tenant_id 0)


VIEW_AS_MINUTES = 30
READ_ONLY_METHODS = ("GET", "HEAD", "OPTIONS")


PLATFORM_ONLY = "This is a platform admin session. Store pages are not available here: open the admin console at /admin."


def _dash_ctx_from_token(request: Request, token: str | None, *, allow_platform: bool = False) -> DashCtx:
    settings = request.app.state.settings
    claims = security.read_token(token, "dash", settings.secret_key)
    if not claims:
        raise HTTPException(401, "Your session has ended. Sign in again.")
    db = database(request)
    with db.system() as s:
        user = s.get(User, claims["uid"])
        if user is not None and int(claims.get("v", 0)) != int(user.token_version or 0):
            user = None                                       # signed out everywhere / password changed since this login
        if claims.get("pa"):
            # 3.2.1: a platform admin's own session (no store): only the admin console and the account endpoints accept it
            if not (user and user.is_platform_admin):
                raise HTTPException(401, "Your session has ended. Sign in again.")
            if not allow_platform:
                raise HTTPException(403, {"code": "platform_session", "message": PLATFORM_ONLY})
            return DashCtx(user.id, user.email, user.name, True, 0, "", "", "platform", False, True)
        if claims.get("va") and user is not None:
            # read-only "view as store": issued only to platform admins (console.view_as), short-lived, never for changes
            tenant = s.get(Tenant, claims["tid"])
            if not (user.is_platform_admin and tenant):
                raise HTTPException(401, "Your session has ended. Sign in again.")
            if request.method not in READ_ONLY_METHODS:
                raise HTTPException(403, "You are viewing this store read-only. Changes are not possible here.")
            return DashCtx(user.id, user.email, user.name, True, tenant.id, tenant.public_id, tenant.name, "viewer", True)
        member = s.scalar(select(TenantMember).where(TenantMember.user_id == claims["uid"], TenantMember.tenant_id == claims["tid"])) if user else None
        tenant = s.get(Tenant, claims["tid"]) if member else None
        if not (user and member and tenant):
            raise HTTPException(401, "Your session has ended. Sign in again.")
        if tenant.status in ("suspended", "rejected") and not user.is_platform_admin:
            raise HTTPException(403, store_blocked_message(tenant))
        return DashCtx(user.id, user.email, user.name, user.is_platform_admin, tenant.id, tenant.public_id, tenant.name, member.role)


def store_blocked_message(tenant) -> str:
    why = f" Reason: {tenant.status_reason}" if getattr(tenant, "status_reason", "") else ""
    if tenant.status == "rejected":
        return f"This store was not approved.{why} Contact TryOn support."
    return f"This store is suspended.{why} Contact TryOn support."


def dash_ctx(request: Request) -> DashCtx:
    """Dashboard calls: Authorization: Bearer <dashboard token>."""
    return _dash_ctx_from_token(request, bearer(request))


def dash_ctx_query(request: Request) -> DashCtx:
    """For <img>/fetch URLs that cannot carry a header (3D model previews): ?t=<dashboard token>."""
    return _dash_ctx_from_token(request, request.query_params.get("t") or bearer(request))


def any_ctx(request: Request) -> DashCtx:
    """Account endpoints (/auth/me, change password, sign out everywhere): a store session or a platform admin session."""
    return _dash_ctx_from_token(request, bearer(request), allow_platform=True)


def admin_ctx(request: Request) -> DashCtx:
    ctx = _dash_ctx_from_token(request, bearer(request), allow_platform=True)
    if not ctx.is_admin or ctx.view_as:
        raise HTTPException(403, "Platform administrators only.")
    return ctx


def issue_dash_token(request: Request, user_id: int, tenant_id: int, version: int = 0) -> str:
    s = request.app.state.settings
    return security.sign_token("dash", {"uid": user_id, "tid": tenant_id, "v": int(version or 0)}, s.secret_key,
                               s.dashboard_session_hours * 3600)


def issue_platform_token(request: Request, user_id: int, version: int = 0) -> str:
    """3.2.1: a platform admin's own session - the admin console only, not tied to any store."""
    s = request.app.state.settings
    return security.sign_token("dash", {"uid": user_id, "tid": 0, "pa": 1, "v": int(version or 0)}, s.secret_key,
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
    """Browser SDK calls carry the PUBLIC key (X-TryOn-Key). It can only open widget sessions - nothing administrative.
    The key -> store lookup is cached for 30 s (disabling a key or suspending a store clears the cache at once)."""
    from tryon.saas import caches
    key = (request.headers.get("x-tryon-key") or "").strip()
    if not key.startswith("pk_") or len(key) > 120:
        raise HTTPException(401, "Missing or invalid TryOn public key.")

    def load():
        with database(request).system() as s:
            row = s.execute(select(ApiKey, Tenant).join(Tenant, Tenant.id == ApiKey.tenant_id).where(ApiKey.public_key == key)).first()
            return None if not row else (row[0].id, row[0].status, row[1].id, row[1].public_id, row[1].name, row[1].status)
    row = caches.PUBLIC_KEYS.get(key, load)
    if not row or row[1] != "active":
        raise HTTPException(401, "Unknown or disabled TryOn public key.")
    if row[5] == "pending":
        raise HTTPException(403, "This store is waiting for TryOn's approval. The try-on starts working once it is approved.")
    if row[5] != "active":
        raise HTTPException(403, "This retailer's TryOn account is suspended.")
    return KeyCtx(row[2], row[3], row[4], row[0])


def store_budget(request: Request, tenant_id: int) -> None:
    """Per-store request budget (SDK + widget together), so one very busy store cannot starve the others. The rate is
    TRYON_STORE_RPS (or the store's own value in store_limits); bursts up to 5 seconds' worth."""
    limiter = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        return
    rps = store_limits(request.app, tenant_id).get("requests_per_second") or request.app.state.settings.store_rps
    wait = limiter.hit_rate("store", str(tenant_id), float(rps), int(rps * 5))
    if wait > 0:
        raise HTTPException(429, "This store's try-on is very busy right now. Wait a moment and try again.",
                            headers={"Retry-After": str(max(1, int(wait + 0.999)))})


def store_limits(app, tenant_id: int) -> dict:
    """The store's row in store_limits as a dict ({} = platform defaults). Cached 30 s."""
    from tryon.saas import caches
    from tryon.saas.models import StoreLimits
    db = getattr(app.state, "db", None)
    if db is None:
        return {}

    def load() -> dict:
        try:
            with db.system() as s:
                r = s.get(StoreLimits, tenant_id)
                return {} if r is None else {c: getattr(r, c) for c in ("plan_name", "monthly_sessions", "monthly_live_minutes",
                                                                         "live_share_pct", "requests_per_second", "browser_tracking")}
        except Exception:  # noqa: BLE001 - before migration 0004 the table does not exist: defaults
            return {}
    return caches.LIMITS.get(tenant_id, load)


def browser_tracking_on(app, tenant_id: int) -> bool:
    """Live camera tracked in the shopper's browser? The store's own switch, else the platform default."""
    own = store_limits(app, tenant_id).get("browser_tracking") or "inherit"
    return own == "on" or (own == "inherit" and app.state.settings.browser_tracking == "on")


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
                if tenant.status in ("suspended", "rejected"):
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
