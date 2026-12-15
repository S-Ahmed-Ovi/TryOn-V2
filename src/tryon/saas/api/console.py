"""Platform admin console API (TryOn 3.1, /admin). Every route needs a platform administrator (admin_ctx) and uses a
system session: the console sees every store. Every change is written to the security log (audit_log).

Pages: Overview, Stores (+ store detail), Users, Plans and usage, Billing (billing endpoints in admin.py), System
(admin.py /system), Security log, global search, read-only "view as store".
"""
from __future__ import annotations

import json
import time
import urllib.request
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import and_, exists, func, or_, select, text

from tryon.billing import pricing
from tryon.saas import rollups, security, services
from tryon.saas.deps import VIEW_AS_MINUTES, DashCtx, admin_ctx, audit, database
from tryon.saas.models import (
    AiUsage,
    AllowedDomain,
    ApiKey,
    Asset,
    AuditLog,
    ConnectedStore,
    DailyRollup,
    LiveUsage,
    Product,
    StoreLimits,
    Tenant,
    TenantMember,
    User,
)

router = APIRouter(prefix="/api/v1/admin", tags=["admin console"])
NEAR_LIMIT = 0.8
_tracking_cache: dict = {}


# ═══ helpers ══════════════════════════════════════════════════════════════
def _tz(request: Request) -> str:
    return request.app.state.settings.report_timezone


def _live(request: Request) -> dict:
    """Live cameras now: this process plus the tracking process (cached 5 s). {store_id: n}, in_use, capacity."""
    st = request.app.state
    by: dict[int, int] = {}
    cap = 0
    slots = getattr(st, "live_slots", None)
    if slots is not None:
        snap = slots.snapshot()
        cap += snap["capacity"]
        for k, v in snap["by_store"].items():
            by[int(k)] = by.get(int(k), 0) + v
    waiting = len(slots.waiting) if slots is not None else 0
    url = st.settings.tracking_url
    if url:
        hit = _tracking_cache.get(url)
        if not hit or time.monotonic() - hit[0] > 5:
            try:
                with urllib.request.urlopen(f"{url}/internal/status", timeout=1.5) as r:
                    hit = (time.monotonic(), json.loads(r.read()))
            except Exception:  # noqa: BLE001 - the tracking process may be down; show what we know
                hit = (time.monotonic(), None)
            _tracking_cache[url] = hit
        if hit[1]:
            live = hit[1]["live"]
            cap += live["capacity"]
            waiting += live["waiting"]
            for k, v in live["by_store"].items():
                by[int(k)] = by.get(int(k), 0) + v
    return {"by_store": by, "in_use": sum(by.values()), "capacity": cap, "waiting": waiting}


def _month_sessions(s, tz: str) -> dict[int, int]:
    """Shopper sessions this calendar month per store: stored rollups + today."""
    t = rollups.today(tz)
    first = t.replace(day=1)
    out = dict(s.execute(select(DailyRollup.tenant_id, func.sum(DailyRollup.sessions)).where(
        DailyRollup.dim == "total", DailyRollup.day >= first, DailyRollup.day < t).group_by(DailyRollup.tenant_id)).all())
    for tid, n in _today_counts(s, tz).items():
        out[tid] = int(out.get(tid, 0) or 0) + n[0]
    return {k: int(v or 0) for k, v in out.items()}


def _today_counts(s, tz: str) -> dict[int, tuple[int, int]]:
    """{store: (sessions today, try-ons today)} using the (tenant_id, started_at) index for every store."""
    t = rollups.today(tz)
    a, _ = rollups.day_bounds(t, t, tz)
    ids = list(s.scalars(select(Tenant.id)))
    if not ids:
        return {}
    rows = s.execute(text("SELECT tenant_id, count(*), count(*) FILTER (WHERE modes <> '') FROM tryon_sessions "
                          "WHERE tenant_id = ANY(:ids) AND started_at >= :a GROUP BY tenant_id"), {"ids": ids, "a": a}).all()
    return {r[0]: (int(r[1]), int(r[2])) for r in rows}


def _ensure_rollups(s, tz: str, days: int) -> None:
    """Make sure every store has rollups for the last `days` finished days (cheap when they exist)."""
    t = rollups.today(tz)
    for tid in s.scalars(select(Tenant.id)):
        rollups.ensure(s, tid, t - timedelta(days=days), t - timedelta(days=1), tz, limit=days)


def _month_live_minutes(s, tz: str) -> dict[int, dict]:
    first = rollups.today(tz).replace(day=1)
    out: dict[int, dict] = {}
    for tid, tracking, secs in s.execute(select(LiveUsage.tenant_id, LiveUsage.tracking, func.sum(LiveUsage.seconds))
                                         .where(LiveUsage.day >= first).group_by(LiveUsage.tenant_id, LiveUsage.tracking)).all():
        d = out.setdefault(tid, {"server": 0.0, "browser": 0.0})
        d[tracking if tracking in d else "server"] += round(int(secs or 0) / 60, 1)
    return out


def _limits_row(r: StoreLimits | None) -> dict:
    keys = ("plan_name", "monthly_sessions", "monthly_live_minutes", "live_share_pct", "requests_per_second", "browser_tracking", "note")
    if r is None:
        return {"plan_name": "", "monthly_sessions": None, "monthly_live_minutes": None, "live_share_pct": None,
                "requests_per_second": None, "browser_tracking": "inherit", "note": "", "updated_at": None}
    return {**{k: getattr(r, k) for k in keys}, "updated_at": services.iso(r.updated_at)}


def _pct(used: float, limit: int | None) -> float | None:
    return round(100 * used / limit, 1) if limit else None


def _owner_emails(s) -> dict[int, str]:
    rows = s.execute(select(TenantMember.tenant_id, User.email).join(User, User.id == TenantMember.user_id)
                     .where(TenantMember.role == "owner").order_by(TenantMember.id)).all()
    out: dict[int, str] = {}
    for tid, email in rows:
        out.setdefault(tid, email)
    return out


def _models_missing(s) -> dict[int, int]:
    """Active products without a ready 3D model, per store."""
    has = exists().where(and_(Asset.product_id == Product.id, Asset.status == "ready"))
    return dict(s.execute(select(Product.tenant_id, func.count()).where(Product.status == "active", ~has)
                          .group_by(Product.tenant_id)).all())


# ═══ overview ═════════════════════════════════════════════════════════════
@router.get("/console/overview")
def console_overview(request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    tz = _tz(request)
    t = rollups.today(tz)
    with database(request).system() as s:
        _ensure_rollups(s, tz, 13)
        tenants = s.execute(select(Tenant.id, Tenant.name, Tenant.status, Tenant.status_reason)).all()
        today = _today_counts(s, tz)
        series = {d: (int(a or 0), int(b or 0), int(c or 0)) for d, a, b, c in s.execute(
            select(DailyRollup.day, func.sum(DailyRollup.sessions), func.sum(DailyRollup.add_to_cart_tried),
                   func.sum(DailyRollup.purchases_tried)).where(DailyRollup.dim == "total", DailyRollup.day >= t - timedelta(days=13),
                                                                DailyRollup.day < t).group_by(DailyRollup.day)).all()}
        series[t] = (sum(v[0] for v in today.values()), 0, 0)
        users = s.scalar(select(func.count()).select_from(User)) or 0
        products = s.scalar(select(func.count()).select_from(Product)) or 0
        models = s.scalar(select(func.count()).select_from(Asset).where(Asset.product_id.is_not(None), Asset.status == "ready")) or 0
        stores = {st.tenant_id: st for st in s.scalars(select(ConnectedStore))}
        product_counts = dict(s.execute(select(Product.tenant_id, func.count()).group_by(Product.tenant_id)).all())
        missing = _models_missing(s)
        month = _month_sessions(s, tz)
        limits = {r.tenant_id: r for r in s.scalars(select(StoreLimits))}
    week = [t - timedelta(days=i) for i in range(6, -1, -1)]
    attention = []
    for tid, name, status, reason in tenants:
        if status == "pending":
            attention.append({"store_id": tid, "store": name, "kind": "pending", "severity": "warn", "text": "Waiting for your approval"})
        elif status != "active":
            attention.append({"store_id": tid, "store": name, "kind": status, "severity": "bad",
                              "text": f"{'Not approved' if status == 'rejected' else 'Suspended'}{': ' + reason if reason else ''}"})
        st = stores.get(tid)
        if st is not None and st.last_synced_at is None:
            attention.append({"store_id": tid, "store": name, "kind": "never_synced", "severity": "warn",
                              "text": "Website connected but products never synchronised"})
        if not product_counts.get(tid):
            attention.append({"store_id": tid, "store": name, "kind": "no_products", "severity": "warn", "text": "No products yet"})
        elif missing.get(tid):
            attention.append({"store_id": tid, "store": name, "kind": "no_models", "severity": "warn",
                              "text": f"{missing[tid]} active product{'s' if missing[tid] != 1 else ''} without a 3D model"})
        lim = limits.get(tid)
        if lim is not None and lim.monthly_sessions:
            used = month.get(tid, 0)
            if used >= lim.monthly_sessions:
                attention.append({"store_id": tid, "store": name, "kind": "limit_reached", "severity": "bad",
                                  "text": f"Plan limit reached: {used:,} of {lim.monthly_sessions:,} sessions this month"})
            elif used >= NEAR_LIMIT * lim.monthly_sessions:
                attention.append({"store_id": tid, "store": name, "kind": "near_limit", "severity": "warn",
                                  "text": f"Near the plan limit: {used:,} of {lim.monthly_sessions:,} sessions this month"})
    order = {"bad": 0, "warn": 1}
    attention.sort(key=lambda a: (order.get(a["severity"], 2), a["store"].lower()))
    api = request.app.state.latency.summary(60) if getattr(request.app.state, "latency", None) else {}
    return {
        "stores": {"total": len(tenants), "active": sum(1 for x in tenants if x[2] == "active"),
                   "pending": sum(1 for x in tenants if x[2] == "pending"),
                   "suspended": sum(1 for x in tenants if x[2] in ("suspended", "rejected"))},
        "users": users, "products": products, "models": models,
        "shoppers": {"today": sum(v[0] for v in today.values()), "tryons_today": sum(v[1] for v in today.values()),
                     "last_7_days": sum(series.get(d, (0,))[0] for d in week)},
        "series": [{"date": (t - timedelta(days=i)).isoformat(), "sessions": series.get(t - timedelta(days=i), (0, 0, 0))[0],
                    "add_to_cart": series.get(t - timedelta(days=i), (0, 0, 0))[1],
                    "purchases": series.get(t - timedelta(days=i), (0, 0, 0))[2]} for i in range(13, -1, -1)],
        "live": _live(request),
        "errors_last_hour": sum(g.get("errors_5xx", 0) for g in api.values()),
        "api": api,
        "attention": attention[:50],
        "timezone": tz,
        "new_contact_requests": _new_leads(request),
    }


def _new_leads(request: Request) -> int:
    """3.2: unanswered "Contact us" requests from the landing page."""
    from tryon.saas.models import ContactRequest
    with database(request).system() as s:
        return s.scalar(select(func.count()).select_from(ContactRequest).where(ContactRequest.status == "new")) or 0


# ═══ stores ═══════════════════════════════════════════════════════════════
SORTS = {"name", "created", "status", "products", "models", "sessions_30d", "last_sync"}


@router.get("/console/stores")
def stores(request: Request, q: str = "", status: str = "", sort: str = "name", dir: str = "asc", page: int = 1,
           per: int = 25, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    tz = _tz(request)
    t = rollups.today(tz)
    per = max(5, min(per, 100))
    with database(request).system() as s:
        query = select(Tenant)
        if q.strip():
            like = f"%{q.strip().lower()}%"
            member_hit = exists().where(and_(TenantMember.tenant_id == Tenant.id, TenantMember.user_id == User.id,
                                             func.lower(User.email).like(like)))
            domain_hit = exists().where(and_(AllowedDomain.tenant_id == Tenant.id, func.lower(AllowedDomain.domain).like(like)))
            query = query.where(or_(func.lower(Tenant.name).like(like), func.lower(Tenant.slug).like(like),
                                    func.lower(Tenant.public_id).like(like), member_hit, domain_hit))
        if status in ("active", "pending", "rejected"):
            query = query.where(Tenant.status == status)
        elif status == "suspended":
            query = query.where(Tenant.status.in_(("suspended", "rejected")))
        tenants = s.scalars(query).all()
        ids = [x.id for x in tenants]
        _ensure_rollups(s, tz, 29)
        products = dict(s.execute(select(Product.tenant_id, func.count()).where(Product.tenant_id.in_(ids)).group_by(Product.tenant_id)).all())
        models = dict(s.execute(select(Asset.tenant_id, func.count()).where(Asset.tenant_id.in_(ids), Asset.product_id.is_not(None),
                                                                            Asset.status == "ready").group_by(Asset.tenant_id)).all())
        s30 = dict(s.execute(select(DailyRollup.tenant_id, func.sum(DailyRollup.sessions)).where(
            DailyRollup.tenant_id.in_(ids), DailyRollup.dim == "total", DailyRollup.day >= t - timedelta(days=29)).group_by(DailyRollup.tenant_id)).all())
        for tid, n in _today_counts(s, tz).items():
            s30[tid] = int(s30.get(tid, 0) or 0) + n[0]
        stores_ = {st.tenant_id: st for st in s.scalars(select(ConnectedStore).where(ConnectedStore.tenant_id.in_(ids)))}
        owners = _owner_emails(s)
        limits = {r.tenant_id: r for r in s.scalars(select(StoreLimits).where(StoreLimits.tenant_id.in_(ids)))}
    live = _live(request)["by_store"]
    rows = []
    for x in tenants:
        st = stores_.get(x.id)
        rows.append({"id": x.id, "public_id": x.public_id, "name": x.name, "slug": x.slug, "status": x.status,
                     "status_reason": x.status_reason, "created_at": services.iso(x.created_at), "owner": owners.get(x.id, ""),
                     "website": st.store_url if st else None, "last_synced_at": services.iso(st.last_synced_at) if st else None,
                     "products": int(products.get(x.id, 0)), "models": int(models.get(x.id, 0)), "sessions_30d": int(s30.get(x.id, 0) or 0),
                     "ai_enabled": bool(x.ai_enabled), "plan": limits[x.id].plan_name if x.id in limits else "",
                     "live_now": live.get(x.id, 0)})
    sort = sort if sort in SORTS else "name"
    key = {"name": lambda r: r["name"].lower(), "created": lambda r: r["created_at"] or "", "status": lambda r: r["status"],
           "products": lambda r: r["products"], "models": lambda r: r["models"], "sessions_30d": lambda r: r["sessions_30d"],
           "last_sync": lambda r: r["last_synced_at"] or ""}[sort]
    rows.sort(key=key, reverse=(dir == "desc"))
    total = len(rows)
    page = max(1, page)
    return {"items": rows[(page - 1) * per: page * per], "total": total, "page": page, "per": per, "sort": sort, "dir": dir}


def _tenant_or_404(s, store_id: int) -> Tenant:
    t = s.get(Tenant, store_id)
    if t is None:
        raise HTTPException(404, "Store not found.")
    return t


@router.get("/console/stores/{store_id}")
def store_detail(store_id: int, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    tz = _tz(request)
    t = rollups.today(tz)
    with database(request).system() as s:
        x = _tenant_or_404(s, store_id)
        members = [{"user_id": u.id, "email": u.email, "name": u.name, "role": m.role, "is_platform_admin": u.is_platform_admin,
                    "last_login_at": services.iso(u.last_login_at),
                    "locked": bool(u.locked_until and u.locked_until > services.utcnow())}
                   for m, u in s.execute(select(TenantMember, User).join(User, User.id == TenantMember.user_id)
                                         .where(TenantMember.tenant_id == x.id).order_by(TenantMember.id)).all()]
        domains = [{"domain": d.domain, "status": d.status} for d in s.scalars(select(AllowedDomain).where(AllowedDomain.tenant_id == x.id))]
        st = s.scalar(select(ConnectedStore).where(ConnectedStore.tenant_id == x.id))
        keys = [{"public_key": k.public_key, "secret_prefix": k.secret_prefix, "status": k.status, "last_used_at": services.iso(k.last_used_at)}
                for k in s.scalars(select(ApiKey).where(ApiKey.tenant_id == x.id))]
        has_model = exists().where(and_(Asset.product_id == Product.id, Asset.status == "ready"))
        cats = [{"category": c or "unknown", "products": int(n), "with_model": int(m or 0), "published": int(p or 0)}
                for c, n, m, p in s.execute(select(Product.category_key, func.count(), func.count().filter(has_model),
                                                   func.count().filter(Product.published.is_(True)))
                                            .where(Product.tenant_id == x.id).group_by(Product.category_key)).all()]
        rollups.ensure(s, x.id, t - timedelta(days=29), t - timedelta(days=1), tz)
        _first, _last, rows = rollups.window(s, x.id, 30, tz)
        series = sorted(((d, m) for (d, dim, _k), m in rows.items() if dim == "total"), key=lambda r: r[0])
        month = rollups.month_usage(s, x.id, tz)
        ai = [{"period": u.period, "requests": u.requests, "ai_calls": u.ai_calls, "tokens_in": int(u.tokens_in), "tokens_out": int(u.tokens_out)}
              for u in s.scalars(select(AiUsage).where(AiUsage.tenant_id == x.id).order_by(AiUsage.period.desc()).limit(6))]
        emails = dict(s.execute(select(User.id, User.email)).all())
        log = [{"at": services.iso(a.created_at), "action": a.action, "user": emails.get(a.user_id, ""), "ip": a.ip, "detail": a.detail}
               for a in s.scalars(select(AuditLog).where(AuditLog.tenant_id == x.id).order_by(AuditLog.id.desc()).limit(25))]
        limits = _limits_row(s.get(StoreLimits, x.id))
    lim_sessions = limits["monthly_sessions"]
    return {
        "store": {"id": x.id, "public_id": x.public_id, "name": x.name, "slug": x.slug, "status": x.status, "status_reason": x.status_reason,
                  "status_changed_at": services.iso(x.status_changed_at), "created_at": services.iso(x.created_at),
                  "sells": [c for c in (x.sells or "").split(",") if c], "billing_email": x.billing_email,
                  "ai": {"enabled": bool(x.ai_enabled), "monthly_cap": x.ai_monthly_cap, "explanations": bool(x.ai_explanations)}},
        "team": members, "domains": domains, "keys": keys,
        "website": None if st is None else {"name": st.store_name, "url": st.store_url, "status": st.status, "last_error": st.last_error,
                                             "last_synced_at": services.iso(st.last_synced_at), "sdk_last_seen_at": services.iso(st.sdk_last_seen_at)},
        "catalogue": cats,
        "limits": limits,
        "defaults": {"live_share_pct": request.app.state.settings.live_store_share_pct, "requests_per_second": request.app.state.settings.store_rps,
                     "browser_tracking": request.app.state.settings.browser_tracking},
        "usage": {**month, "sessions_limit": lim_sessions, "sessions_pct": _pct(month["sessions"], lim_sessions),
                  "live_minutes_limit": limits["monthly_live_minutes"], "live_minutes_pct": _pct(month["live_minutes"], limits["monthly_live_minutes"]),
                  "live_now": _live(request)["by_store"].get(x.id, 0)},
        "activity": [{"date": d.isoformat(), "sessions": int(m["sessions"]), "tryons": int(m["photo_sessions"]) + int(m["live_sessions"]),
                      "add_to_cart": int(m["add_to_cart_tried"]), "purchases": int(m["purchases_tried"])} for d, m in series],
        "ai_usage": ai, "audit": log,
    }


class StatusBody(BaseModel):
    status: str = Field(pattern="^(active|suspended|rejected)$")       # 3.2.1: approve = active; rejected = not approved
    reason: str = Field("", max_length=255)


@router.post("/console/stores/{store_id}/status")
def set_status(store_id: int, body: StatusBody, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    if body.status in ("suspended", "rejected") and not body.reason.strip():
        raise HTTPException(422, "Give a reason (the store's owner sees it when they sign in).")
    with database(request).system() as s:
        x = _tenant_or_404(s, store_id)
        before = x.status
        x.status, x.status_reason, x.status_changed_at = body.status, body.reason.strip(), services.utcnow()
        action = "approved" if before == "pending" and body.status == "active" else body.status
        audit(s, request, f"admin.store_{action}", tenant_id=x.id, user_id=ctx.user_id,
              detail={"reason": body.reason.strip(), "before": before})
        return {"id": x.id, "status": x.status, "status_reason": x.status_reason}


class LimitsBody(BaseModel):
    plan_name: str = Field("", max_length=40)
    monthly_sessions: int | None = Field(None, ge=0)
    monthly_live_minutes: int | None = Field(None, ge=0)
    live_share_pct: int | None = Field(None, ge=1, le=100)
    requests_per_second: int | None = Field(None, ge=1, le=10000)
    browser_tracking: str = Field("inherit", pattern="^(inherit|on|off)$")
    note: str = Field("", max_length=500)
    ai_monthly_cap: int | None = Field(None, ge=0)
    change_ai_cap: bool = False


@router.put("/console/stores/{store_id}/limits")
def set_limits(store_id: int, body: LimitsBody, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:
        x = _tenant_or_404(s, store_id)
        r = s.get(StoreLimits, x.id)
        if r is None:
            r = StoreLimits(tenant_id=x.id)
            s.add(r)
        before = _limits_row(r if r.updated_at is not None else None)
        for k in ("plan_name", "monthly_sessions", "monthly_live_minutes", "live_share_pct", "requests_per_second", "browser_tracking", "note"):
            setattr(r, k, getattr(body, k))
        r.updated_at, r.updated_by = services.utcnow(), ctx.user_id
        detail = {"limits": body.model_dump(exclude={"change_ai_cap", "ai_monthly_cap"}), "before": {k: v for k, v in before.items() if k != "updated_at"}}
        if body.change_ai_cap:
            detail["ai_monthly_cap"] = {"before": x.ai_monthly_cap, "after": body.ai_monthly_cap}
            x.ai_monthly_cap = body.ai_monthly_cap
        audit(s, request, "admin.store_limits", tenant_id=x.id, user_id=ctx.user_id, detail=detail)
        s.flush()
        return {"limits": _limits_row(r), "ai_monthly_cap": x.ai_monthly_cap}


@router.post("/console/stores/{store_id}/sign-out")
def store_sign_out(store_id: int, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    """End every dashboard session of every member of this store."""
    with database(request).system() as s:
        x = _tenant_or_404(s, store_id)
        users = s.scalars(select(User).join(TenantMember, TenantMember.user_id == User.id).where(TenantMember.tenant_id == x.id)).all()
        for u in users:
            u.token_version = (u.token_version or 0) + 1
        audit(s, request, "admin.store_signed_out", tenant_id=x.id, user_id=ctx.user_id, detail={"users": len(users)})
        return {"signed_out": len(users)}


@router.post("/console/stores/{store_id}/view-as")
def view_as(store_id: int, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    """A short-lived, READ-ONLY dashboard session of this store for support. Any change is refused (deps.dash_ctx)."""
    settings = request.app.state.settings
    with database(request).system() as s:
        x = _tenant_or_404(s, store_id)
        u = s.get(User, ctx.user_id)
        token = security.sign_token("dash", {"uid": u.id, "tid": x.id, "v": int(u.token_version or 0), "va": 1}, settings.secret_key,
                                    VIEW_AS_MINUTES * 60)
        audit(s, request, "admin.view_as_store", tenant_id=x.id, user_id=ctx.user_id, detail={"minutes": VIEW_AS_MINUTES})
        return {"token": token, "minutes": VIEW_AS_MINUTES, "store": x.name}


# ═══ users ════════════════════════════════════════════════════════════════
@router.get("/console/users")
def users(request: Request, q: str = "", page: int = 1, per: int = 50, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    per = max(5, min(per, 200))
    with database(request).system() as s:
        query = select(User, TenantMember, Tenant).outerjoin(TenantMember, TenantMember.user_id == User.id).outerjoin(
            Tenant, Tenant.id == TenantMember.tenant_id)
        if q.strip():
            like = f"%{q.strip().lower()}%"
            query = query.where(or_(func.lower(User.email).like(like), func.lower(User.name).like(like), func.lower(Tenant.name).like(like)))
        total = s.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = s.execute(query.order_by(User.email, Tenant.name).offset((max(1, page) - 1) * per).limit(per)).all()
        now = services.utcnow()
        items = [{"user_id": u.id, "email": u.email, "name": u.name, "store_id": t.id if t else None, "store": t.name if t else "",
                  "role": m.role if m else "", "is_platform_admin": u.is_platform_admin,
                  "last_login_at": services.iso(u.last_login_at), "created_at": services.iso(u.created_at),
                  "locked": bool(u.locked_until and u.locked_until > now)} for u, m, t in rows]
    return {"items": items, "total": total, "page": max(1, page), "per": per}


def _user_or_404(s, user_id: int) -> User:
    u = s.get(User, user_id)
    if u is None:
        raise HTTPException(404, "User not found.")
    return u


@router.post("/console/users/{user_id}/reset-link")
def user_reset(user_id: int, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    from tryon.saas.api.auth import RESET_HOURS, reset_link
    with database(request).system() as s:
        u = _user_or_404(s, user_id)
        audit(s, request, "admin.reset_link_created", user_id=ctx.user_id, detail={"for": u.email})
        return {"link": reset_link(request, u), "valid_hours": RESET_HOURS, "email": u.email}


@router.post("/console/users/{user_id}/sign-out")
def user_sign_out(user_id: int, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:
        u = _user_or_404(s, user_id)
        u.token_version = (u.token_version or 0) + 1
        audit(s, request, "admin.user_signed_out", user_id=ctx.user_id, detail={"for": u.email})
        return {"ok": True}


# ═══ plans and usage ══════════════════════════════════════════════════════
@router.get("/console/plans")
def plans(request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    tz = _tz(request)
    period = pricing.period_of()
    with database(request).system() as s:
        _ensure_rollups(s, tz, rollups.today(tz).day - 1 or 1)
        tenants = s.execute(select(Tenant.id, Tenant.name, Tenant.status, Tenant.ai_enabled, Tenant.ai_monthly_cap)).all()
        limits = {r.tenant_id: r for r in s.scalars(select(StoreLimits))}
        sessions = _month_sessions(s, tz)
        live = _month_live_minutes(s, tz)
        ai = {u.tenant_id: u for u in s.scalars(select(AiUsage).where(AiUsage.period == period))}
    st = request.app.state.settings
    items = []
    for tid, name, status, ai_on, ai_cap in tenants:
        lim = _limits_row(limits.get(tid))
        lv = live.get(tid, {"server": 0.0, "browser": 0.0})
        lv_total = round(lv["server"] + lv["browser"], 1)
        u = ai.get(tid)
        cap = ai_cap if ai_cap is not None else st.ai_default_monthly_cap
        items.append({"store_id": tid, "store": name, "status": status, "limits": lim,
                      "sessions": sessions.get(tid, 0), "sessions_pct": _pct(sessions.get(tid, 0), lim["monthly_sessions"]),
                      "live_minutes": lv_total, "live_minutes_server": lv["server"], "live_minutes_browser": lv["browser"],
                      "live_minutes_pct": _pct(lv_total, lim["monthly_live_minutes"]),
                      "ai": {"enabled": bool(ai_on), "requests": u.requests if u else 0, "ai_calls": u.ai_calls if u else 0, "cap": cap,
                             "cap_pct": _pct(u.requests if u else 0, cap) if ai_on else None}})
    items.sort(key=lambda r: -(r["sessions"]))
    return {"period": period, "items": items, "defaults": {"live_share_pct": st.live_store_share_pct, "requests_per_second": st.store_rps,
                                                          "browser_tracking": st.browser_tracking, "ai_monthly_cap": st.ai_default_monthly_cap}}


# ═══ security log ═════════════════════════════════════════════════════════
@router.get("/console/audit")
def audit_page(request: Request, store: int | None = None, user: str = "", action: str = "", since: str = "", until: str = "",
               page: int = 1, per: int = 50, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    per = max(10, min(per, 200))
    with database(request).system() as s:
        query = select(AuditLog)
        if store:
            query = query.where(AuditLog.tenant_id == store)
        if user.strip():
            ids = list(s.scalars(select(User.id).where(func.lower(User.email).like(f"%{user.strip().lower()}%"))))
            query = query.where(AuditLog.user_id.in_(ids or [-1]))
        if action.strip():
            query = query.where(AuditLog.action.like(f"{action.strip()}%"))
        for value, op in ((since, ">="), (until, "<")):
            if value:
                try:
                    d = date.fromisoformat(value)
                except ValueError as exc:
                    raise HTTPException(422, "Dates look like 2026-12-31.") from exc
                if op == "<":
                    d = d + timedelta(days=1)
                bound = datetime(d.year, d.month, d.day)
                query = query.where(AuditLog.created_at >= bound if op == ">=" else AuditLog.created_at < bound)
        total = s.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = s.scalars(query.order_by(AuditLog.id.desc()).offset((max(1, page) - 1) * per).limit(per)).all()
        names = dict(s.execute(select(Tenant.id, Tenant.name)).all())
        emails = dict(s.execute(select(User.id, User.email)).all())
        actions = list(s.scalars(select(AuditLog.action).distinct().order_by(AuditLog.action)))
    return {"items": [{"id": a.id, "at": services.iso(a.created_at), "action": a.action, "store_id": a.tenant_id,
                       "store": names.get(a.tenant_id, ""), "user": emails.get(a.user_id, ""), "ip": a.ip, "detail": a.detail} for a in rows],
            "total": total, "page": max(1, page), "per": per, "actions": actions}


# ═══ global search ════════════════════════════════════════════════════════
@router.get("/console/search")
def search(request: Request, q: str = "", ctx: DashCtx = Depends(admin_ctx)) -> dict:
    q = q.strip()
    if len(q) < 2:
        return {"stores": [], "users": [], "products": []}
    like = f"%{q.lower()}%"
    with database(request).system() as s:
        stores_ = [{"id": t.id, "name": t.name, "public_id": t.public_id, "status": t.status} for t in s.scalars(
            select(Tenant).where(or_(func.lower(Tenant.name).like(like), func.lower(Tenant.slug).like(like), func.lower(Tenant.public_id).like(like),
                                     exists().where(and_(AllowedDomain.tenant_id == Tenant.id, func.lower(AllowedDomain.domain).like(like)))))
            .order_by(Tenant.name).limit(8))]
        users_ = [{"user_id": u.id, "email": u.email, "name": u.name} for u in s.scalars(
            select(User).where(or_(func.lower(User.email).like(like), func.lower(User.name).like(like))).order_by(User.email).limit(8))]
        names = dict(s.execute(select(Tenant.id, Tenant.name)).all())
        products = [{"store_id": p.tenant_id, "store": names.get(p.tenant_id, ""), "sku": p.sku, "name": p.name, "category": p.category_key}
                    for p in s.scalars(select(Product).where(or_(func.lower(Product.sku).like(like), func.lower(Product.name).like(like)))
                                       .order_by(Product.sku).limit(8))]
    return {"stores": stores_, "users": users_, "products": products}
