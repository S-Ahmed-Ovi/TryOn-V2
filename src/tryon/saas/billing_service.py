"""Invoices and payments (database side). Pricing rules: tryon.billing.pricing. Gateways: tryon.billing.payments."""
from __future__ import annotations

import hashlib
import hmac
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from tryon.billing import payments, pricing
from tryon.saas import ai_service
from tryon.saas.models import Invoice, Payment, Tenant
from tryon.saas.services import iso, utcnow

DUE_DAYS = 14


class BillingError(Exception):
    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.message, self.status = message, status


def invoice_json(inv: Invoice) -> dict:
    return {"id": inv.id, "number": inv.number, "period": inv.period, "currency": inv.currency, "lines": inv.lines or [],
            "amount": str(inv.amount), "status": inv.status, "provider": inv.provider, "note": inv.note,
            "created_at": iso(inv.created_at), "due_at": iso(inv.due_at), "paid_at": iso(inv.paid_at)}


def invoices(s: Session, tenant_id: int) -> list[dict]:
    return [invoice_json(i) for i in s.scalars(select(Invoice).where(Invoice.tenant_id == tenant_id).order_by(Invoice.period.desc()))]


def generate(s: Session, tenant: Tenant, period: str, settings) -> Invoice | None:
    """The invoice for one closed month (idempotent: an existing invoice is returned unchanged). None when nothing is owed."""
    if period >= pricing.period_of():
        raise BillingError("Only a month that has ended can be invoiced.")
    existing = s.scalar(select(Invoice).where(Invoice.tenant_id == tenant.id, Invoice.period == period))
    if existing is not None:
        return existing
    used = ai_service.usage(s, tenant.id, period)
    lines, amount = pricing.invoice_lines(period, used, free=settings.ai_free_per_month, price_per_1000=settings.ai_price_per_1000)
    if amount <= 0:
        return None
    inv = Invoice(tenant_id=tenant.id, number=pricing.invoice_number(tenant.public_id, period), period=period,
                  currency=settings.billing_currency, lines=lines, amount=amount, status="open", due_at=utcnow() + timedelta(days=DUE_DAYS))
    s.add(inv)
    s.flush()
    return inv


def generate_all(s: Session, period: str, settings) -> dict:
    made, skipped = [], 0
    for t in s.scalars(select(Tenant).order_by(Tenant.id)):
        inv = generate(s, t, period, settings)
        if inv is None:
            skipped += 1
        else:
            made.append(inv.number)
    return {"period": period, "invoices": made, "nothing_owed": skipped}


def mark_paid(s: Session, inv: Invoice, *, provider: str, ref: str = "", note: str = "") -> Invoice:
    if inv.status == "void":
        raise BillingError("This invoice was cancelled.", 409)
    if inv.status != "paid":
        inv.status, inv.paid_at, inv.provider, inv.provider_ref = "paid", utcnow(), provider, ref[:160]
        if note:
            inv.note = note[:1000]
    return inv


# ── online payment ──────────────────────────────────────────────────────────
def _sig(secret: str, payment_id: int) -> str:
    return hmac.new(secret.encode(), f"pay:{payment_id}".encode(), hashlib.sha256).hexdigest()[:24]


def return_url(settings, provider: str, payment_id: int) -> str:
    # The payment id and its signature are in the PATH: gateways append their own query string (bKash adds ?paymentID=&status=).
    return f"{settings.public_url}/api/v1/billing/return/{provider}/{payment_id}/{_sig(settings.secret_key, payment_id)}"


def start(s: Session, settings, tenant: Tenant, inv: Invoice, provider: str, email: str) -> str:
    """Create a payment attempt and return the gateway address to send the merchant to."""
    if inv.status != "open":
        raise BillingError("This invoice is not open for payment.", 409)
    if not payments.configured(settings, provider) or provider == "manual":
        raise BillingError(f"{payments.LABELS.get(provider, provider)} is not available on this server.")
    pay = Payment(tenant_id=tenant.id, invoice_id=inv.id, provider=provider, amount=inv.amount, currency=inv.currency, status="started")
    s.add(pay)
    s.flush()
    ref = f"{inv.number}-P{pay.id}"
    try:
        checkout = payments.start(settings, provider, {"number": ref, "amount": inv.amount, "currency": inv.currency,
                                                       "tenant_name": tenant.name, "email": email}, return_url(settings, provider, pay.id))
    except payments.PaymentError as exc:
        pay.status, pay.raw = "failed", {"error": str(exc)[:500]}
        raise BillingError(f"The payment could not be started: {exc}", 502) from exc
    pay.provider_ref = ref if provider == "sslcommerz" else checkout.provider_ref
    return checkout.redirect_url


def finish(s: Session, settings, provider: str, params: dict) -> tuple[bool, str]:
    """A merchant came back from the gateway. Returns (paid, message). The gateway is asked directly; nothing in the URL is trusted."""
    try:
        pid = int(params.get("p", "0"))
    except ValueError:
        return False, "Unknown payment."
    if not hmac.compare_digest(params.get("sig", ""), _sig(settings.secret_key, pid)):
        return False, "Unknown payment."
    pay = s.get(Payment, pid)
    if pay is None or pay.provider != provider:
        return False, "Unknown payment."
    inv = s.get(Invoice, pay.invoice_id)
    if pay.status == "paid":
        return True, f"Invoice {inv.number} is paid. Thank you."
    expected = {"bkash": params.get("paymentID", ""), "stripe": params.get("session_id", ""),
                "sslcommerz": params.get("tran_id", "")}.get(provider, "")
    if not expected or expected != pay.provider_ref:
        pay.status = "failed"
        return False, "The payment was cancelled or did not go through."
    try:
        conf = payments.confirm(settings, provider, params)
    except payments.PaymentError as exc:
        pay.raw = {"error": str(exc)[:500]}
        return False, "We could not confirm the payment with the payment provider. If money was taken, contact us with the invoice number."
    pay.raw = {k: v for k, v in conf.raw.items() if isinstance(v, (str, int, float, bool))} if isinstance(conf.raw, dict) else None
    if not conf.paid or (conf.amount is not None and conf.amount + Decimal("0.01") < Decimal(pay.amount)):
        pay.status = "failed"
        return False, "The payment was cancelled or did not go through."
    pay.status, pay.updated_at = "paid", utcnow()
    mark_paid(s, inv, provider=provider, ref=conf.provider_ref)
    return True, f"Invoice {inv.number} is paid. Thank you."
