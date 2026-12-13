"""Merchant workspace (TryOn 3.1): the Home page, the Shoppers inbox and the Team page.

Shoppers are anonymous: a session has a random id, the product, the category, a coarse device class, OS and browser
family, the modes used, the events and whether it led to an add-to-cart or a purchase. No name, email, IP address or image
exists to show, and none is added here.
"""
from __future__ import annotations

import secrets
from datetime import date, datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select

from tryon.saas import rollups, security, services
from tryon.saas.api.dashboard._common import _tenant_scope, router
from tryon.saas.deps import DashCtx, audit, dash_ctx, database, store_limits
from tryon.saas.events_writer import drain
from tryon.saas.models import Event, Product, TenantMember, TryOnSession, User

NEAR_LIMIT = 0.8


def _live_now(request: Request, tenant_id: int) -> int:
    try:
        from tryon.saas.api.console import _live
        return int(_live(request)["by_store"].get(tenant_id, 0))
    except Exception:  # noqa: BLE001 - a missing tracking process must not break the home page
        return 0


# ═══ home ═════════════════════════════════════════════════════════════════
@router.get("/home")
def home(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Today at a glance, the last 7 days, and this month's plan usage."""
    drain(request.app)
    tz = request.app.state.settings.report_timezone
    t = rollups.today(tz)
    with _tenant_scope(request, ctx) as s:
        first, _last, rows = rollups.window(s, ctx.tenant_id, 7, tz)
        a, _ = rollups.day_bounds(t, t, tz)
        tryons = s.scalar(select(func.count()).select_from(TryOnSession).where(
            TryOnSession.tenant_id == ctx.tenant_id, TryOnSession.started_at >= a, TryOnSession.modes != "")) or 0
        month = rollups.month_usage(s, ctx.tenant_id, tz)
    total = {d: m for (d, dim, _k), m in rows.items() if dim == "total"}
    today = total.get(t, dict.fromkeys(rollups.METRICS, 0))
    yesterday = total.get(t - timedelta(days=1), dict.fromkeys(rollups.METRICS, 0))
    limits = store_limits(request.app, ctx.tenant_id)
    lim = limits.get("monthly_sessions")
    pct = round(100 * month["sessions"] / lim, 1) if lim else None
    state = "none" if not lim else "reached" if month["sessions"] >= lim else "near" if month["sessions"] >= NEAR_LIMIT * lim else "ok"
    message = {"reached": f"You have used all {lim:,} shopper sessions of your plan this month. Try-ons keep working for your "
                          "shoppers; please contact us to move to a bigger plan.",
               "near": f"You have used {pct:.0f}% of your plan's {lim:,} shopper sessions this month."}.get(state, "") if lim else ""
    return {
        "today": {"shoppers": int(today["sessions"]), "tryons": int(tryons), "add_to_cart": int(today["add_to_cart_tried"]),
                  "orders": int(today["purchases_tried"]), "live_now": _live_now(request, ctx.tenant_id)},
        "yesterday": {"shoppers": int(yesterday["sessions"]), "add_to_cart": int(yesterday["add_to_cart_tried"]),
                      "orders": int(yesterday["purchases_tried"])},
        "week": [{"date": (first + timedelta(days=i)).isoformat(), "shoppers": int(total.get(first + timedelta(days=i), {}).get("sessions", 0))}
                 for i in range(7)],
        "plan": {"name": limits.get("plan_name") or "", "period": month["period"], "sessions": month["sessions"], "sessions_limit": lim,
                 "sessions_pct": pct, "state": state, "message": message, "live_minutes": month["live_minutes"],
                 "live_minutes_limit": limits.get("monthly_live_minutes")},
        "timezone": tz,
    }


# ═══ shoppers (the inbox) ═════════════════════════════════════════════════
def _short(sid: str) -> str:
    return f"Shopper {sid[:6].upper()}" if sid else "Shopper"


def _session_json(r: TryOnSession, names: dict[str, str]) -> dict:
    duration = None
    if r.last_event_at and r.started_at and r.events_count > 1:
        duration = max(0, round((r.last_event_at - r.started_at).total_seconds()))
    modes = [m for m in (r.modes or "").split(",") if m]
    return {"id": r.session_id, "label": _short(r.session_id), "started_at": services.iso(r.started_at),
            "last_event_at": services.iso(r.last_event_at), "duration_seconds": duration, "sku": r.sku, "product": names.get(r.sku, r.sku),
            "category": r.category_key, "device": r.device, "os": r.os, "browser": r.browser, "modes": modes,
            "live_tracking": getattr(r, "live_tracking", "") or "", "events": r.events_count,
            "added_to_cart": bool(getattr(r, "added_to_cart", False)), "purchased": bool(getattr(r, "purchased", False))}


EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _cursor_encode(ts: datetime, rid: int) -> str:
    """URL-safe keyset cursor: microseconds since 1970 (exact, integer) and the row id."""
    d = ts - EPOCH
    return f"{(d.days * 86400 + d.seconds) * 1_000_000 + d.microseconds}_{rid}"


def _cursor_decode(cursor: str) -> tuple[datetime, int] | None:
    try:
        us, rid = cursor.split("_", 1)
        return EPOCH + timedelta(microseconds=int(us)), int(rid)
    except (ValueError, AttributeError, OverflowError):
        return None


@router.get("/shoppers")
def shoppers(request: Request, since: str = "", until: str = "", category: str = "", device: str = "", mode: str = "",
             outcome: str = "", sku: str = "", cursor: str = "", limit: int = 40, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Newest first, keyset-paged (`next_cursor`), served by the indexes from migration 0004."""
    drain(request.app)
    tz = request.app.state.settings.report_timezone
    limit = max(10, min(limit, 100))
    q = select(TryOnSession).where(TryOnSession.tenant_id == ctx.tenant_id)
    for value, is_until in ((since, False), (until, True)):
        if value:
            try:
                d = date.fromisoformat(value)
            except ValueError as exc:
                raise HTTPException(422, "Dates look like 2026-12-31.") from exc
            a, b = rollups.day_bounds(d, d, tz)
            q = q.where(TryOnSession.started_at < b) if is_until else q.where(TryOnSession.started_at >= a)
    if category:
        q = q.where(TryOnSession.category_key == category)
    if device:
        q = q.where(TryOnSession.device == device)
    if mode in ("photo", "live"):
        q = q.where(TryOnSession.modes.like(f"%{mode}%"))
    elif mode == "none":
        q = q.where(TryOnSession.modes == "")
    if outcome == "cart":
        q = q.where(TryOnSession.added_to_cart.is_(True))
    elif outcome == "purchase":
        q = q.where(TryOnSession.purchased.is_(True))
    elif outcome == "none":
        q = q.where(TryOnSession.added_to_cart.is_(False), TryOnSession.purchased.is_(False))
    if sku.strip():
        q = q.where(TryOnSession.sku == sku.strip())
    if cursor:
        c = _cursor_decode(cursor)
        if c is None:
            raise HTTPException(422, "Invalid cursor.")
        q = q.where(or_(TryOnSession.started_at < c[0], and_(TryOnSession.started_at == c[0], TryOnSession.id < c[1])))
    with _tenant_scope(request, ctx) as s:
        rows = s.scalars(q.order_by(TryOnSession.started_at.desc(), TryOnSession.id.desc()).limit(limit + 1)).all()
        names = dict(s.execute(select(Product.sku, Product.name).where(Product.tenant_id == ctx.tenant_id,
                                                                       Product.sku.in_({r.sku for r in rows if r.sku}))).all())
        facets = {"categories": sorted(c for c in s.scalars(select(Product.category_key).where(Product.tenant_id == ctx.tenant_id).distinct()) if c)}
    more = len(rows) > limit
    rows = rows[:limit]
    nxt = _cursor_encode(rows[-1].started_at, rows[-1].id) if more and rows else None
    return {"items": [_session_json(r, names) for r in rows], "next_cursor": nxt, "facets": facets}


@router.get("/shoppers/{session_id}")
def shopper(session_id: str, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    drain(request.app)
    with _tenant_scope(request, ctx) as s:
        r = s.scalar(select(TryOnSession).where(TryOnSession.tenant_id == ctx.tenant_id, TryOnSession.session_id == session_id[:64]))
        if r is None:
            raise HTTPException(404, "This shopper session no longer exists (sessions are kept for a limited time).")
        events = s.scalars(select(Event).where(Event.tenant_id == ctx.tenant_id, Event.session_id == r.session_id)
                           .order_by(Event.created_at, Event.id).limit(500)).all()
        skus = {r.sku} | {e.sku for e in events if e.sku}
        names = dict(s.execute(select(Product.sku, Product.name).where(Product.tenant_id == ctx.tenant_id, Product.sku.in_(skus))).all())
    tried: list[str] = [r.sku] if r.sku else []
    for e in events:
        if e.sku and e.sku not in tried and e.event_type in ("product_switched", "widget_opened", "photo_analyzed", "live_started",
                                                              "snapshot_saved", "recommendation_clicked"):
            tried.append(e.sku)
    safe_meta = ("category", "tracker", "tracking", "count", "ai_written", "detail", "order_id", "value", "currency")
    return {"session": _session_json(r, names),
            "products_tried": [{"sku": k, "name": names.get(k, k)} for k in tried],
            "events": [{"type": e.event_type, "sku": e.sku, "product": names.get(e.sku, e.sku) if e.sku else "", "at": services.iso(e.created_at),
                        "meta": {k: v for k, v in (e.meta or {}).items() if k in safe_meta} or None} for e in events]}


# ═══ team ═════════════════════════════════════════════════════════════════
ROLES = ("owner", "member")


def _owner(ctx: DashCtx) -> None:
    if ctx.role != "owner" and not ctx.is_admin:
        raise HTTPException(403, "Only the store's owner can change the team.")


def _team(s, tenant_id: int, me: int) -> list[dict]:
    return [{"user_id": u.id, "email": u.email, "name": u.name, "role": m.role, "you": u.id == me,
             "email_verified": u.email_verified_at is not None, "last_login_at": services.iso(u.last_login_at),
             "invited": u.last_login_at is None}
            for m, u in s.execute(select(TenantMember, User).join(User, User.id == TenantMember.user_id)
                                  .where(TenantMember.tenant_id == tenant_id).order_by(TenantMember.id)).all()]


@router.get("/team")
def team(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with database(request).system() as s:
        return {"members": _team(s, ctx.tenant_id, ctx.user_id), "can_edit": ctx.role == "owner" and not ctx.view_as,
                "roles": [{"key": "owner", "label": "Owner", "help": "Everything, including billing, AI and the team"},
                          {"key": "member", "label": "Member", "help": "Products, 3D models, widget, analytics and shoppers"}]}


class InviteBody(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    name: str = Field("", max_length=160)
    role: str = Field("member", pattern="^(owner|member)$")


@router.post("/team")
def invite(body: InviteBody, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Add a colleague: creates their account and a one-time link to choose a password (emailed when email is set up,
    and shown here so the owner can send it)."""
    from tryon.saas.api.auth import RESET_HOURS, _email, reset_link
    _owner(ctx)
    email = _email(body.email)
    with database(request).system() as s:
        if s.scalar(select(User).where(User.email == email)) is not None:
            raise HTTPException(409, "An account with this email already exists. Each person can belong to one store.")
        u = User(email=email, name=body.name.strip(), password_hash=security.hash_password(secrets.token_urlsafe(32)))
        s.add(u)
        s.flush()
        s.add(TenantMember(tenant_id=ctx.tenant_id, user_id=u.id, role=body.role))
        link = reset_link(request, u)
        site = request.app.state.settings.site_name
        request.app.state.mailer.send(u.email, f"You have been added to {ctx.tenant_name} on {site}",
                                      f"{ctx.email} added you to the {site} dashboard of {ctx.tenant_name}.\n\n"
                                      f"Choose your password here:\n{link}\n\nThe link is valid for {RESET_HOURS} hour and works once.\n")
        audit(s, request, "team.member_added", tenant_id=ctx.tenant_id, user_id=ctx.user_id, detail={"email": email, "role": body.role})
        return {"member": {"user_id": u.id, "email": u.email, "role": body.role}, "link": link, "valid_hours": RESET_HOURS,
                "emailed": request.app.state.mailer.enabled}


def _member(s, tenant_id: int, user_id: int) -> TenantMember:
    m = s.scalar(select(TenantMember).where(TenantMember.tenant_id == tenant_id, TenantMember.user_id == user_id))
    if m is None:
        raise HTTPException(404, "This person is not in your team.")
    return m


def _owners(s, tenant_id: int) -> int:
    return s.scalar(select(func.count()).select_from(TenantMember).where(TenantMember.tenant_id == tenant_id, TenantMember.role == "owner")) or 0


class RoleBody(BaseModel):
    role: str = Field(pattern="^(owner|member)$")


@router.patch("/team/{user_id}")
def change_role(user_id: int, body: RoleBody, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    _owner(ctx)
    with database(request).system() as s:
        m = _member(s, ctx.tenant_id, user_id)
        if m.role == "owner" and body.role != "owner" and _owners(s, ctx.tenant_id) <= 1:
            raise HTTPException(409, "A store needs at least one owner. Make someone else owner first.")
        before, m.role = m.role, body.role
        u = s.get(User, user_id)
        u.token_version = (u.token_version or 0) + 1                # their open sessions carry the old role: end them
        audit(s, request, "team.role_changed", tenant_id=ctx.tenant_id, user_id=ctx.user_id,
              detail={"for": u.email, "before": before, "after": body.role})
        return {"user_id": user_id, "role": m.role}


@router.delete("/team/{user_id}")
def remove(user_id: int, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    _owner(ctx)
    if user_id == ctx.user_id:
        raise HTTPException(409, "You cannot remove yourself. Ask another owner.")
    with database(request).system() as s:
        m = _member(s, ctx.tenant_id, user_id)
        if m.role == "owner" and _owners(s, ctx.tenant_id) <= 1:
            raise HTTPException(409, "A store needs at least one owner.")
        u = s.get(User, user_id)
        email = u.email
        s.delete(m)
        u.token_version = (u.token_version or 0) + 1
        s.flush()
        if not s.scalar(select(TenantMember.id).where(TenantMember.user_id == user_id).limit(1)) and not u.is_platform_admin:
            s.delete(u)                                          # nobody else needs this account
        audit(s, request, "team.member_removed", tenant_id=ctx.tenant_id, user_id=ctx.user_id, detail={"email": email})
        return {"ok": True}


@router.post("/team/{user_id}/link")
def new_link(user_id: int, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """A fresh set-password link for a team member who lost theirs."""
    from tryon.saas.api.auth import RESET_HOURS, reset_link
    _owner(ctx)
    with database(request).system() as s:
        _member(s, ctx.tenant_id, user_id)
        u = s.get(User, user_id)
        audit(s, request, "team.link_created", tenant_id=ctx.tenant_id, user_id=ctx.user_id, detail={"for": u.email})
        return {"link": reset_link(request, u), "valid_hours": RESET_HOURS}
