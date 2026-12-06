"""Calls made by the JavaScript SDK from a retailer's web page. They carry the PUBLIC key (X-TryOn-Key) and are allowed
only from the tenant's allowed domains (Origin header). They can do exactly three things: say which products can be tried
on, return the widget's presentation settings, and open a short-lived widget session. Nothing administrative is reachable.

v1 (SDK loader 1.x):  POST /availability {skus}            POST /widget/session {sku}
v2 (SDK 2.x):         POST /products/resolve {product_ids}  GET /config   POST /sessions {product_id, sdk_version}
"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from tryon.platform import categories
from tryon.platform import widget_config as wcfg
from tryon.saas import catalog, security, services
from tryon.saas.deps import (
    KeyCtx,
    capabilities,
    client_ip,
    database,
    public_key_ctx,
    rate_limit,
)
from tryon.saas.domains import origin_allowed
from tryon.saas.models import (
    AllowedDomain,
    ApiKey,
    ConnectedStore,
    Product,
    WidgetSettings,
)

router = APIRouter(prefix="/api/v1/public", tags=["sdk"])
_seen: dict[int, float] = {}          # tenant -> last time we stamped the "script detected" flag (throttle)
API_VERSION = "2"


def _check_origin(request: Request, ctx: KeyCtx) -> str:
    origin = request.headers.get("origin", "")
    with database(request).tenant(ctx.tenant_id) as s:
        domains = [d.domain for d in s.scalars(select(AllowedDomain).where(AllowedDomain.tenant_id == ctx.tenant_id, AllowedDomain.status == "active"))]
    if not origin_allowed(origin, domains):
        shown = origin or "an unknown website"
        raise HTTPException(403, f"{shown} is not an allowed domain for this TryOn account. Add it under Website integration in the TryOn dashboard.")
    return origin


def _stamp_script_seen(request: Request, ctx: KeyCtx) -> None:
    if time.time() - _seen.get(ctx.tenant_id, 0) < 20:
        return
    _seen[ctx.tenant_id] = time.time()
    with database(request).tenant(ctx.tenant_id) as s:
        st = s.scalar(select(ConnectedStore).where(ConnectedStore.tenant_id == ctx.tenant_id))
        if st is not None:
            st.sdk_last_seen_at = services.utcnow()
        key = s.get(ApiKey, ctx.key_id)
        if key is not None:
            key.last_used_at = services.utcnow()


def _guard(request: Request, ctx: KeyCtx, kind: str = "public") -> str:
    rate_limit(request, kind, f"{ctx.key_id}:{client_ip(request)}")
    origin = _check_origin(request, ctx)
    _stamp_script_seen(request, ctx)
    return origin


# ── v1 (kept unchanged for the loader 1.x) ─────────────────────────────────
class AvailabilityBody(BaseModel):
    skus: list[str] = Field(max_length=200)


@router.post("/availability")
def availability(body: AvailabilityBody, request: Request, ctx: KeyCtx = Depends(public_key_ctx)) -> dict:
    """Which of these SKUs can be tried on? The SDK disables the buttons of the others."""
    _guard(request, ctx)
    with database(request).tenant(ctx.tenant_id) as s:
        res = catalog.resolve(s, ctx.tenant_id, body.skus, capabilities(request.app))
    return {"products": {sku: {"available": r["available"]} for sku, r in res.items()}}


class SessionBody(BaseModel):
    sku: str | None = Field(None, min_length=1, max_length=80)
    product_id: str | None = Field(None, min_length=1, max_length=80, description="v2 name of the same identifier")
    sdk_version: str = Field("", max_length=20)


def _open_session(request: Request, ctx: KeyCtx, product_id: str, sdk_version: str) -> dict:
    origin = _guard(request, ctx, "session")
    settings = request.app.state.settings
    caps = capabilities(request.app)
    with database(request).tenant(ctx.tenant_id) as s:
        p = s.scalar(select(Product).where(Product.tenant_id == ctx.tenant_id, Product.sku == product_id.strip()))
        a_list = catalog.product_assets(s, ctx.tenant_id, [p.id]).get(p.id, []) if p else []
        ok, reason, message = catalog.readiness(p, a_list, caps)
        if not ok:
            status = {"not_found": 404, "inactive": 404, "unpublished": 404, "no_model": 409, "tracker_unavailable": 503}[reason]
            raise HTTPException(status, {"code": reason, "message": message} if sdk_version.startswith("2") else message)
        sid = catalog.start_session(s, ctx.tenant_id, p, origin, request.headers.get("user-agent", ""), sdk_version)
        sku, name, category = p.sku, p.name, p.category_key
    token = security.sign_token("widget", {"tid": ctx.tenant_id, "tp": ctx.tenant_public_id, "sku": sku, "org": origin, "sid": sid},
                                settings.secret_key, settings.widget_session_minutes * 60)
    return {"token": token, "session_id": sid, "widget_url": f"{settings.public_url}/widget?s={token}",
            "expires_in": settings.widget_session_minutes * 60,
            "product": {"sku": sku, "product_id": sku, "name": name, "category": category},
            "tenant": {"name": ctx.tenant_name}, "api_version": API_VERSION}


@router.post("/widget/session")
def widget_session(body: SessionBody, request: Request, ctx: KeyCtx = Depends(public_key_ctx)) -> dict:
    """Open a try-on for one product (v1 name). Same as POST /sessions."""
    pid = body.product_id or body.sku
    if not pid:
        raise HTTPException(422, "Send the product's sku.")
    return _open_session(request, ctx, pid, body.sdk_version or "1")


# ── v2 ─────────────────────────────────────────────────────────────────────
class ResolveBody(BaseModel):
    product_ids: list[str] = Field(min_length=1, max_length=200)


@router.post("/products/resolve")
def resolve(body: ResolveBody, request: Request, ctx: KeyCtx = Depends(public_key_ctx)) -> dict:
    """For each product id: can it be tried on, its category, and - when not - a reason code and a message."""
    _guard(request, ctx)
    with database(request).tenant(ctx.tenant_id) as s:
        return {"products": catalog.resolve(s, ctx.tenant_id, body.product_ids, capabilities(request.app)), "api_version": API_VERSION}


@router.get("/config")
def config(request: Request, ctx: KeyCtx = Depends(public_key_ctx)) -> dict:
    """The merchant's widget presentation (button text, colours, modal options) and the categories this server supports."""
    _guard(request, ctx)
    caps = capabilities(request.app)
    with database(request).tenant(ctx.tenant_id) as s:
        w = s.scalar(select(WidgetSettings).where(WidgetSettings.tenant_id == ctx.tenant_id))
        cfg = wcfg.merged({**(w.settings_json or {}), "primary_color": w.primary_color, "secondary_color": w.secondary_color,
                           "button_text": w.button_text, "logo_url": w.logo_url, "language": w.language}) if w else wcfg.merged({})
    return {"widget": wcfg.public(cfg), "tenant": {"name": ctx.tenant_name, "public_id": ctx.tenant_public_id},
            "categories": [{"key": c.key, "label": c.label, "available": caps.tracker_ok(c.key), "quality": c.quality}
                           for c in categories.CATEGORIES.values()],
            "api_version": API_VERSION}


@router.post("/sessions")
def open_session(body: SessionBody, request: Request, ctx: KeyCtx = Depends(public_key_ctx)) -> dict:
    """Open a try-on for one product. The token is short-lived and bound to this tenant, product, session and page origin.
    Errors carry {"detail": {"code": ..., "message": ...}} for SDK 2.x."""
    pid = body.product_id or body.sku
    if not pid:
        raise HTTPException(422, {"code": "invalid_request", "message": "Send product_id."})
    return _open_session(request, ctx, pid, body.sdk_version or "2")


# ── v2.1: conversion events from the merchant's own pages ──────────────────
class ShopEventBody(BaseModel):
    type: str = Field(max_length=20)
    product_ids: list[str] = Field(min_length=1, max_length=50)
    sessions: list[str] = Field(default_factory=list, max_length=50)     # try-on session per product ("" = not tried on)
    order_id: str = Field("", max_length=80)
    value: float | None = Field(None, ge=0, le=100_000_000)
    currency: str = Field("", max_length=8)


@router.post("/events")
def shop_event(body: ShopEventBody, request: Request, ctx: KeyCtx = Depends(public_key_ctx)) -> dict:
    """add_to_cart / purchase, sent by TryOn.track() on the merchant's page. A product counts as "tried on" only when the
    session id belongs to this tenant and that product. Used for the try-on -> cart -> purchase funnel in Analytics."""
    if body.type not in catalog.SHOP_EVENT_TYPES:
        raise HTTPException(422, {"code": "invalid_event", "message": "type must be add_to_cart or purchase."})
    origin = _guard(request, ctx)
    from tryon.saas.models import Event, TryOnSession
    recorded = 0
    with database(request).tenant(ctx.tenant_id) as s:
        for n, pid in enumerate(dict.fromkeys(x.strip() for x in body.product_ids if x.strip())):
            sid = body.sessions[n].strip()[:64] if n < len(body.sessions) else ""
            p = s.scalar(select(Product).where(Product.tenant_id == ctx.tenant_id, Product.sku == pid[:80]))
            if sid:
                sess = s.scalar(select(TryOnSession).where(TryOnSession.tenant_id == ctx.tenant_id, TryOnSession.session_id == sid))
                if sess is None or (p is not None and sess.sku != p.sku and sess.product_id != p.id):
                    sid = ""
            meta = {"order_id": body.order_id} if body.order_id else {}
            if body.value is not None and n == 0:
                meta.update(value=round(float(body.value), 2), currency=body.currency.upper())
            s.add(Event(tenant_id=ctx.tenant_id, session_id=sid, product_id=p.id if p else None, sku=pid[:80], event_type=body.type,
                        origin=origin[:255], category_key=p.category_key if p else "", meta=meta or None))
            recorded += 1
    return {"ok": True, "recorded": recorded}
