"""AI recommendation settings, usage and billing for the signed-in merchant, plus the payment gateways' return address."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from tryon.billing import payments
from tryon.saas import ai_service, billing_service, services
from tryon.saas.deps import DashCtx, audit, dash_ctx, database, owner_ctx
from tryon.saas.models import Invoice, Tenant

router = APIRouter(tags=["billing"])


class AiSettingsBody(BaseModel):
    enabled: bool
    explanations: bool = True
    monthly_cap: int | None = Field(None, ge=0, le=10_000_000)
    accept_pricing: bool = False


class PayBody(BaseModel):
    provider: str = Field(max_length=20)


@router.get("/api/v1/dashboard/ai")
def ai_settings(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with database(request).system() as s:
        return ai_service.summary(s, s.get(Tenant, ctx.tenant_id), request.app.state.settings)


@router.put("/api/v1/dashboard/ai")
def set_ai_settings(body: AiSettingsBody, request: Request, ctx: DashCtx = Depends(owner_ctx)) -> dict:
    """Switch AI recommendations on or off. Switching on means accepting the price shown, which is recorded."""
    settings = request.app.state.settings
    with database(request).system() as s:
        t = s.get(Tenant, ctx.tenant_id)
        if body.enabled and not t.ai_enabled and not body.accept_pricing:
            raise HTTPException(422, "Please confirm that you accept the price of AI recommendations.")
        if body.enabled != t.ai_enabled:
            t.ai_enabled = body.enabled
            if body.enabled:
                t.ai_enabled_at, t.ai_enabled_by = services.utcnow(), ctx.user_id
            audit(s, request, "ai.enabled" if body.enabled else "ai.disabled", tenant_id=t.id, user_id=ctx.user_id,
                  detail={"price_per_1000": settings.ai_price_per_1000, "currency": settings.billing_currency,
                          "free_per_month": settings.ai_free_per_month} if body.enabled else None)
        if body.explanations != t.ai_explanations or body.monthly_cap != t.ai_monthly_cap:
            audit(s, request, "ai.settings_changed", tenant_id=t.id, user_id=ctx.user_id,
                  detail={"explanations": body.explanations, "monthly_cap": body.monthly_cap})
        t.ai_explanations, t.ai_monthly_cap = body.explanations, body.monthly_cap
        s.flush()
        return ai_service.summary(s, t, settings)


@router.get("/api/v1/dashboard/billing")
def billing(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    settings = request.app.state.settings
    with database(request).system() as s:
        t = s.get(Tenant, ctx.tenant_id)
        return {"ai": ai_service.summary(s, t, settings), "invoices": billing_service.invoices(s, t.id),
                "methods": payments.online_methods(settings), "currency": settings.billing_currency,
                "billing_email": t.billing_email, "contact_email": settings.contact_email,
                "manual_note": "To pay by bank transfer or another method, contact us with the invoice number."
                               + (f" ({settings.contact_email})" if settings.contact_email else "")}


class BillingEmailBody(BaseModel):
    billing_email: str = Field(max_length=255)


@router.put("/api/v1/dashboard/billing")
def set_billing(body: BillingEmailBody, request: Request, ctx: DashCtx = Depends(owner_ctx)) -> dict:
    email = body.billing_email.strip().lower()
    if email and ("@" not in email or "." not in email.split("@")[-1]):
        raise HTTPException(422, "Enter a valid email address.")
    with database(request).system() as s:
        s.get(Tenant, ctx.tenant_id).billing_email = email
        audit(s, request, "billing.email_changed", tenant_id=ctx.tenant_id, user_id=ctx.user_id)
    return {"ok": True, "billing_email": email}


@router.post("/api/v1/dashboard/billing/invoices/{number}/pay")
def pay(number: str, body: PayBody, request: Request, ctx: DashCtx = Depends(owner_ctx)) -> dict:
    settings = request.app.state.settings
    with database(request).system() as s:
        inv = s.scalar(select(Invoice).where(Invoice.tenant_id == ctx.tenant_id, Invoice.number == number))
        if inv is None:
            raise HTTPException(404, "Invoice not found.")
        t = s.get(Tenant, ctx.tenant_id)
        try:
            url = billing_service.start(s, settings, t, inv, body.provider, t.billing_email or ctx.email)
        except billing_service.BillingError as exc:
            s.commit()                                   # keep the failed attempt on record
            raise HTTPException(exc.status, exc.message) from exc
        audit(s, request, "billing.payment_started", tenant_id=t.id, user_id=ctx.user_id, detail={"invoice": number, "provider": body.provider})
        return {"redirect_url": url}


async def _gateway_return(provider: str, request: Request, pid: str, sig: str) -> RedirectResponse:
    params = dict(request.query_params)
    if request.method == "POST":                        # SSLCommerz posts its result as a form
        form = await request.form()
        params.update({k: str(v) for k, v in form.items() if isinstance(v, str)})
    params.update(p=pid, sig=sig)
    if provider not in ("bkash", "sslcommerz", "stripe"):
        raise HTTPException(404, "Unknown payment provider.")
    from starlette.concurrency import run_in_threadpool

    def work() -> tuple[bool, str]:
        with database(request).system() as s:
            return billing_service.finish(s, request.app.state.settings, provider, params)

    ok, message = await run_in_threadpool(work)
    return RedirectResponse(f"/app#/billing?{'paid' if ok else 'failed'}=1&message={quote(message)}", status_code=303)


@router.get("/api/v1/billing/return/{provider}/{pid}/{sig}", include_in_schema=False)
async def gateway_return_get(provider: str, pid: str, sig: str, request: Request):
    return await _gateway_return(provider, request, pid, sig)


@router.post("/api/v1/billing/return/{provider}/{pid}/{sig}", include_in_schema=False)
async def gateway_return_post(provider: str, pid: str, sig: str, request: Request):
    return await _gateway_return(provider, request, pid, sig)
