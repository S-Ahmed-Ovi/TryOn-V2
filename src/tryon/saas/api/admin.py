"""Simple platform administrator view: all tenants at a glance."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select

from tryon.ai import providers
from tryon.billing import payments, pricing
from tryon.saas import billing_service, services
from tryon.saas.deps import DashCtx, admin_ctx, audit, database
from tryon.saas.models import (
    AiUsage,
    Asset,
    AuditLog,
    ConnectedStore,
    Invoice,
    Product,
    Tenant,
    TryOnSession,
    User,
)

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


@router.get("/overview")
def overview(request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:                 # system session: sees every tenant
        products = dict(s.execute(select(Product.tenant_id, func.count()).group_by(Product.tenant_id)).all())
        models = dict(s.execute(select(Asset.tenant_id, func.count()).where(Asset.product_id.is_not(None)).group_by(Asset.tenant_id)).all())
        # 3.1: one row per try-on in tryon_sessions (3.0 counted DISTINCT session ids over every raw event)
        sessions = dict(s.execute(select(TryOnSession.tenant_id, func.count()).group_by(TryOnSession.tenant_id)).all())
        stores = {st.tenant_id: st for st in s.scalars(select(ConnectedStore))}
        rows = []
        for t in s.scalars(select(Tenant).order_by(Tenant.id)):
            st = stores.get(t.id)
            rows.append({"id": t.id, "public_id": t.public_id, "name": t.name, "slug": t.slug, "status": t.status, "created_at": services.iso(t.created_at),
                         "store_url": st.store_url if st else None, "last_synced_at": services.iso(st.last_synced_at) if st else None,
                         "products": products.get(t.id, 0), "models": models.get(t.id, 0), "sessions": sessions.get(t.id, 0),
                         "ai_enabled": bool(t.ai_enabled)})
        return {"totals": {"tenants": len(rows), "users": s.scalar(select(func.count()).select_from(User)),
                           "products": sum(products.values()), "models": sum(models.values()), "sessions": sum(sessions.values())},
                "tenants": rows}


class StatusBody(BaseModel):
    status: str


@router.patch("/tenants/{tenant_id}")
def set_status(tenant_id: int, body: StatusBody, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    if body.status not in ("active", "suspended"):
        raise HTTPException(422, "status must be active or suspended.")
    with database(request).system() as s:
        t = s.get(Tenant, tenant_id)
        if t is None:
            raise HTTPException(404, "Tenant not found.")
        t.status = body.status
        audit(s, request, f"admin.tenant_{body.status}", tenant_id=t.id, user_id=ctx.user_id)
        return {"id": t.id, "status": t.status}


# ── billing, AI provider, audit (platform admin) ──────────────────────────


@router.get("/billing")
def billing_overview(request: Request, period: str = "", ctx: DashCtx = Depends(admin_ctx)) -> dict:
    settings = request.app.state.settings
    period = period or pricing.period_of()
    with database(request).system() as s:
        names = dict(s.execute(select(Tenant.id, Tenant.name)).all())
        ai_on = dict(s.execute(select(Tenant.id, Tenant.ai_enabled)).all())
        usage = [{"tenant_id": u.tenant_id, "tenant": names.get(u.tenant_id, ""), "ai_enabled": bool(ai_on.get(u.tenant_id)),
                  "requests": u.requests, "ai_calls": u.ai_calls, "tokens_in": int(u.tokens_in), "tokens_out": int(u.tokens_out)}
                 for u in s.scalars(select(AiUsage).where(AiUsage.period == period).order_by(AiUsage.requests.desc()))]
        invs = [{**billing_service.invoice_json(i), "tenant": names.get(i.tenant_id, "")}
                for i in s.scalars(select(Invoice).order_by(Invoice.created_at.desc()).limit(200))]
    return {"period": period, "previous_period": pricing.previous_period(pricing.period_of()), "usage": usage, "invoices": invs,
            "gateways": payments.status(settings), "ai": {"provider": settings.ai_provider, "label": providers.LABELS.get(settings.ai_provider),
                                                         "model": providers.model_for(settings), "configured": providers.available(settings)},
            "pricing": {"currency": settings.billing_currency, "price_per_1000": settings.ai_price_per_1000,
                        "free_per_month": settings.ai_free_per_month, "default_monthly_cap": settings.ai_default_monthly_cap},
            "email": {"configured": request.app.state.mailer.enabled}}


class PeriodBody(BaseModel):
    period: str


@router.post("/billing/generate")
def generate_invoices(body: PeriodBody, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    import re
    if not re.fullmatch(r"\d{4}-\d{2}", body.period):
        raise HTTPException(422, "period must look like 2026-11.")
    with database(request).system() as s:
        try:
            out = billing_service.generate_all(s, body.period, request.app.state.settings)
        except billing_service.BillingError as exc:
            raise HTTPException(exc.status, exc.message) from exc
        audit(s, request, "billing.invoices_generated", user_id=ctx.user_id, detail=out)
        return out


class InvoiceAction(BaseModel):
    action: str                    # paid | void
    note: str = ""


@router.post("/invoices/{invoice_id}")
def invoice_action(invoice_id: int, body: InvoiceAction, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:
        inv = s.get(Invoice, invoice_id)
        if inv is None:
            raise HTTPException(404, "Invoice not found.")
        if body.action == "paid":
            try:
                billing_service.mark_paid(s, inv, provider="manual", note=body.note)
            except billing_service.BillingError as exc:
                raise HTTPException(exc.status, exc.message) from exc
        elif body.action == "void":
            if inv.status == "paid":
                raise HTTPException(409, "A paid invoice cannot be cancelled.")
            inv.status, inv.note = "void", body.note[:1000]
        else:
            raise HTTPException(422, "action must be paid or void.")
        audit(s, request, f"billing.invoice_{body.action}", tenant_id=inv.tenant_id, user_id=ctx.user_id, detail={"invoice": inv.number})
        return billing_service.invoice_json(inv)


@router.post("/ai/test")
def ai_test(request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    return providers.test_connection(request.app.state.settings)


class EmailBody(BaseModel):
    email: str


@router.post("/users/reset-link")
def user_reset_link(body: EmailBody, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    """A one-hour password-reset link for a merchant (to send them yourself when email is not configured)."""
    from tryon.saas.api.auth import RESET_HOURS, reset_link
    with database(request).system() as s:
        user = s.scalar(select(User).where(User.email == body.email.strip().lower()))
        if user is None:
            raise HTTPException(404, "No account with that email.")
        audit(s, request, "admin.reset_link_created", user_id=ctx.user_id, detail={"for": user.email})
        return {"link": reset_link(request, user), "valid_hours": RESET_HOURS}


@router.get("/audit")
def audit_log(request: Request, limit: int = 200, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:
        names = dict(s.execute(select(Tenant.id, Tenant.name)).all())
        emails = dict(s.execute(select(User.id, User.email)).all())
        rows = s.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(max(1, min(limit, 1000))))
        return {"items": [{"at": services.iso(a.created_at), "action": a.action, "tenant": names.get(a.tenant_id, ""),
                           "user": emails.get(a.user_id, ""), "ip": a.ip, "detail": a.detail} for a in rows]}



# ═══ 3.1: system health (the admin console's System page reads this every 10 s while it is visible) ═══
_db_size_cache: dict = {}


@router.get("/system")
def system(request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    """Live cameras, models, database and pool, API latency and errors (last hour, in-process), CPU and memory, storage,
    version, uptime, event-writer queue, and the tracking process (when TRYON_TRACKING_URL is set)."""
    import json
    import time
    import urllib.request

    from tryon import __version__
    from tryon.api.system_info import disk, folder_size, process_stats
    from tryon.saas import caches
    app = request.app
    st = app.state
    settings = st.settings
    db = database(request)
    db_info: dict = {"pool": db.pool_status()}
    hit = _db_size_cache.get("v")
    if hit and time.monotonic() - hit[0] < 60:
        db_info.update(hit[1])
    else:
        try:
            with db.system() as s:                           # short: two catalogue queries, then the connection is returned
                from sqlalchemy import text
                size = s.execute(text("SELECT pg_database_size(current_database())")).scalar()
                conns = s.execute(text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()")).scalar()
            extra = {"size_bytes": int(size), "connections": int(conns)}
            _db_size_cache["v"] = (time.monotonic(), extra)
            db_info.update(extra)
        except Exception as exc:  # noqa: BLE001 - show the problem on the page instead of failing it
            db_info["error"] = type(exc).__name__
    tracking = None
    if settings.tracking_url:                                # no database connection is held during this call
        try:
            with urllib.request.urlopen(f"{settings.tracking_url}/internal/status", timeout=2) as r:
                tracking = json.loads(r.read())
        except Exception as exc:  # noqa: BLE001
            tracking = {"error": f"The tracking process does not answer ({type(exc).__name__})."}
    slots = st.live_slots.snapshot() if getattr(st, "live_slots", None) else None
    return {
        "version": __version__, "env": settings.env, "uptime_seconds": round(time.time() - getattr(st, "started_at", time.time())),
        "live": {"this_process": slots, "tracking_process": tracking, "max_live_per_process": settings.max_live_sessions,
                 "store_share_pct": settings.live_store_share_pct, "browser_tracking_default": settings.browser_tracking},
        "models": {"face": st.detector is not None, "live_face": st.tracker_factory is not None,
                   "pose": getattr(st, "pose_detector", None) is not None},
        "database": db_info,
        "api": st.latency.summary(60) if getattr(st, "latency", None) else {},
        "process": process_stats(),
        "storage": {"folder_bytes": folder_size(settings.storage_dir), "disk": disk(settings.storage_dir)},
        "event_writer": st.event_writer.stats() if getattr(st, "event_writer", None) else None,
        "caches": caches.all_stats(),
        "threads": settings.threads,
    }
