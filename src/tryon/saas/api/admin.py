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
    Event,
    Invoice,
    Product,
    Tenant,
    User,
)

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


@router.get("/overview")
def overview(request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:                 # system session: sees every tenant
        products = dict(s.execute(select(Product.tenant_id, func.count()).group_by(Product.tenant_id)).all())
        models = dict(s.execute(select(Asset.tenant_id, func.count()).where(Asset.product_id.is_not(None)).group_by(Asset.tenant_id)).all())
        sessions = dict(s.execute(select(Event.tenant_id, func.count(func.distinct(Event.session_id))).where(Event.event_type == "widget_opened").group_by(Event.tenant_id)).all())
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

