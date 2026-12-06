"""Online payment of invoices: bKash (tokenized checkout), SSLCommerz and Stripe Checkout, plus "manual" (bank transfer /
cash, marked paid by the platform admin). Every gateway stays OFF until its credentials are in .env, so this file can ship
before any merchant account exists. Standard library only.

Flow (all three gateways):   start(invoice) -> redirect the merchant to the gateway -> the gateway sends them back to
/api/v1/billing/return/<provider>/<payment>/<signature>?... -> confirm(params) asks the gateway itself whether the payment really succeeded
(the return URL alone is never trusted) -> the invoice is marked paid.
"""
from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from decimal import Decimal

log = logging.getLogger("tryon.billing")

LABELS = {"manual": "Bank transfer / manual", "bkash": "bKash", "sslcommerz": "SSLCommerz (cards, mobile banking)", "stripe": "Stripe (cards)"}


class PaymentError(RuntimeError):
    pass


@dataclass(frozen=True)
class Checkout:
    redirect_url: str
    provider_ref: str


@dataclass(frozen=True)
class Confirmation:
    paid: bool
    provider_ref: str
    amount: Decimal | None
    raw: dict


def configured(settings, name: str) -> bool:
    if name == "bkash":
        return all((settings.bkash_app_key, settings.bkash_app_secret, settings.bkash_username, settings.bkash_password))
    if name == "sslcommerz":
        return bool(settings.sslcommerz_store_id and settings.sslcommerz_store_password)
    if name == "stripe":
        return bool(settings.stripe_secret_key)
    return name == "manual"


def online_methods(settings) -> list[dict]:
    """Gateways a merchant can pay with now (configured ones only)."""
    return [{"key": k, "label": LABELS[k]} for k in ("bkash", "sslcommerz", "stripe") if configured(settings, k)]


def status(settings) -> list[dict]:
    """For the platform admin: every gateway and whether it is set up."""
    return [{"key": k, "label": LABELS[k], "configured": configured(settings, k)} for k in ("manual", "bkash", "sslcommerz", "stripe")]


# ── HTTP helpers ────────────────────────────────────────────────────────────
def _request(url: str, *, data: bytes | None = None, headers: dict | None = None, method: str = "POST", timeout: float = 20) -> dict:
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:      # noqa: S310 - fixed gateway endpoints
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise PaymentError(f"HTTP {exc.code}: {exc.read()[:300].decode('utf-8', 'replace')}") from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise PaymentError(str(exc)) from exc


def _json(url: str, body: dict, headers: dict | None = None) -> dict:
    return _request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "Accept": "application/json", **(headers or {})})


def _form(url: str, body: dict, headers: dict | None = None) -> dict:
    return _request(url, data=urllib.parse.urlencode(body).encode(), headers={"Content-Type": "application/x-www-form-urlencoded", **(headers or {})})


# ── bKash tokenized checkout ────────────────────────────────────────────────
def _bkash_token(s) -> str:
    d = _json(f"{s.bkash_base_url}/tokenized/checkout/token/grant", {"app_key": s.bkash_app_key, "app_secret": s.bkash_app_secret},
              {"username": s.bkash_username, "password": s.bkash_password})
    if not d.get("id_token"):
        raise PaymentError(f"bKash refused the credentials: {d.get('statusMessage') or d.get('errorMessage') or d}")
    return d["id_token"]


def _bkash_headers(s) -> dict:
    return {"Authorization": _bkash_token(s), "X-APP-Key": s.bkash_app_key}


# ── public API ──────────────────────────────────────────────────────────────
def start(settings, provider: str, invoice: dict, return_url: str) -> Checkout:
    """invoice: {"number", "amount" (Decimal), "currency", "tenant_name", "email"}. return_url: our /billing/return/<provider>."""
    if not configured(settings, provider) or provider == "manual":
        raise PaymentError(f"{LABELS.get(provider, provider)} is not set up on this server.")
    amount = Decimal(invoice["amount"])
    if amount <= 0:
        raise PaymentError("Nothing to pay on this invoice.")
    if provider == "bkash":
        if invoice["currency"] != "BDT":
            raise PaymentError("bKash only accepts BDT.")
        d = _json(f"{settings.bkash_base_url}/tokenized/checkout/create",
                  {"mode": "0011", "payerReference": invoice["number"][:50], "callbackURL": return_url, "amount": f"{amount:.2f}",
                   "currency": "BDT", "intent": "sale", "merchantInvoiceNumber": invoice["number"][:50]}, _bkash_headers(settings))
        if not d.get("bkashURL"):
            raise PaymentError(f"bKash could not start the payment: {d.get('statusMessage') or d}")
        return Checkout(d["bkashURL"], d["paymentID"])
    if provider == "sslcommerz":
        host = "https://sandbox.sslcommerz.com" if settings.sslcommerz_sandbox else "https://securepay.sslcommerz.com"
        d = _form(f"{host}/gwprocess/v4/api.php", {
            "store_id": settings.sslcommerz_store_id, "store_passwd": settings.sslcommerz_store_password,
            "total_amount": f"{amount:.2f}", "currency": invoice["currency"], "tran_id": invoice["number"],
            "success_url": return_url, "fail_url": return_url, "cancel_url": return_url,
            "cus_name": invoice.get("tenant_name", "")[:50] or "Merchant", "cus_email": invoice.get("email", "") or "billing@example.com",
            "cus_add1": "N/A", "cus_city": "N/A", "cus_country": "Bangladesh", "cus_phone": "N/A", "shipping_method": "NO",
            "product_name": f"TryOn invoice {invoice['number']}", "product_category": "Software", "product_profile": "non-physical-goods"})
        if d.get("status") != "SUCCESS" or not d.get("GatewayPageURL"):
            raise PaymentError(f"SSLCommerz could not start the payment: {d.get('failedreason') or d}")
        return Checkout(d["GatewayPageURL"], d.get("sessionkey", invoice["number"]))
    if provider == "stripe":
        unit = int((amount * 100).to_integral_value())
        sep = "&" if "?" in return_url else "?"
        d = _form("https://api.stripe.com/v1/checkout/sessions", {
            "mode": "payment", "success_url": f"{return_url}{sep}session_id={{CHECKOUT_SESSION_ID}}", "cancel_url": return_url,
            "client_reference_id": invoice["number"], "metadata[invoice]": invoice["number"],
            "line_items[0][quantity]": "1", "line_items[0][price_data][currency]": invoice["currency"].lower(),
            "line_items[0][price_data][unit_amount]": str(unit),
            "line_items[0][price_data][product_data][name]": f"TryOn invoice {invoice['number']}"},
            {"Authorization": f"Bearer {settings.stripe_secret_key}"})
        if not d.get("url"):
            raise PaymentError(f"Stripe could not start the payment: {d}")
        return Checkout(d["url"], d["id"])
    raise PaymentError(f"Unknown payment method {provider!r}.")


def confirm(settings, provider: str, params: dict) -> Confirmation:
    """Ask the gateway whether the payment the merchant came back from really went through."""
    if provider == "bkash":
        pid = params.get("paymentID", "")
        if params.get("status") != "success" or not pid:
            return Confirmation(False, pid, None, dict(params))
        d = _json(f"{settings.bkash_base_url}/tokenized/checkout/execute", {"paymentID": pid}, _bkash_headers(settings))
        ok = d.get("transactionStatus") == "Completed"
        return Confirmation(ok, d.get("trxID") or pid, Decimal(d["amount"]) if d.get("amount") else None, d)
    if provider == "sslcommerz":
        val_id = params.get("val_id", "")
        if not val_id:
            return Confirmation(False, params.get("tran_id", ""), None, dict(params))
        host = "https://sandbox.sslcommerz.com" if settings.sslcommerz_sandbox else "https://securepay.sslcommerz.com"
        q = urllib.parse.urlencode({"val_id": val_id, "store_id": settings.sslcommerz_store_id,
                                    "store_passwd": settings.sslcommerz_store_password, "format": "json"})
        d = _request(f"{host}/validator/api/validationserverAPI.php?{q}", method="GET")
        ok = d.get("status") in ("VALID", "VALIDATED")
        return Confirmation(ok, d.get("bank_tran_id") or val_id, Decimal(d["amount"]) if d.get("amount") else None, d)
    if provider == "stripe":
        sid = params.get("session_id", "")
        if not sid.startswith("cs_"):
            return Confirmation(False, sid, None, dict(params))
        d = _request(f"https://api.stripe.com/v1/checkout/sessions/{urllib.parse.quote(sid)}", method="GET",
                     headers={"Authorization": f"Bearer {settings.stripe_secret_key}"})
        ok = d.get("payment_status") == "paid"
        return Confirmation(ok, d.get("payment_intent") or sid, Decimal(d["amount_total"]) / 100 if d.get("amount_total") else None, d)
    raise PaymentError(f"Unknown payment method {provider!r}.")


def invoice_ref(provider: str, params: dict) -> str:
    """Which of our invoices a gateway return belongs to (it is also checked against the stored provider reference)."""
    return {"bkash": params.get("invoice", ""), "sslcommerz": params.get("tran_id", "") or params.get("invoice", ""),
            "stripe": params.get("invoice", "")}.get(provider, "")
