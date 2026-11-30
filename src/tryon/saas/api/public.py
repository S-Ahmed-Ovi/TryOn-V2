"""Calls made by the JavaScript SDK from a retailer's web page. They carry the PUBLIC key and can do exactly two things:
ask which products have a 3D try-on, and open a short-lived widget session. Nothing administrative is reachable with it."""
from __future__ import annotations

import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from tryon.saas import security, services
from tryon.saas.deps import KeyCtx, database, public_key_ctx
from tryon.saas.domains import origin_allowed
from tryon.saas.models import AllowedDomain, Asset, ConnectedStore, Product

router = APIRouter(prefix="/api/v1/public", tags=["sdk"])
_seen: dict[int, float] = {}          # tenant -> last time we stamped the "script detected" flag (throttle)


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


class AvailabilityBody(BaseModel):
    skus: list[str] = Field(max_length=200)


@router.post("/availability")
def availability(body: AvailabilityBody, request: Request, ctx: KeyCtx = Depends(public_key_ctx)) -> dict:
    """Which of these SKUs can be tried on in 3D? The SDK disables the buttons of the others."""
    _check_origin(request, ctx)
    _stamp_script_seen(request, ctx)
    wanted = {s.strip() for s in body.skus if s.strip()}
    with database(request).tenant(ctx.tenant_id) as s:
        ok = set(s.scalars(select(Product.sku).join(Asset, Asset.product_id == Product.id).where(
            Product.tenant_id == ctx.tenant_id, Product.sku.in_(wanted), Product.published.is_(True), Product.status == "active", Asset.status == "ready")))
    return {"products": {sku: {"available": sku in ok} for sku in wanted}}


class SessionBody(BaseModel):
    sku: str = Field(min_length=1, max_length=80)


@router.post("/widget/session")
def widget_session(body: SessionBody, request: Request, ctx: KeyCtx = Depends(public_key_ctx)) -> dict:
    """Open a try-on for one product. The returned token is short-lived, bound to this tenant, product and website origin."""
    origin = _check_origin(request, ctx)
    settings = request.app.state.settings
    with database(request).tenant(ctx.tenant_id) as s:
        product = s.scalar(select(Product).where(Product.tenant_id == ctx.tenant_id, Product.sku == body.sku.strip()))
        if product is None or product.status != "active" or not product.published:
            raise HTTPException(404, "This product is not available in TryOn.")
        asset = s.scalar(select(Asset).where(Asset.tenant_id == ctx.tenant_id, Asset.product_id == product.id, Asset.status == "ready"))
        if asset is None:
            raise HTTPException(409, "3D try-on is not available for this product yet.")
        sku, name = product.sku, product.name
    sid = uuid.uuid4().hex
    token = security.sign_token("widget", {"tid": ctx.tenant_id, "tp": ctx.tenant_public_id, "sku": sku, "org": origin, "sid": sid},
                                settings.secret_key, settings.widget_session_minutes * 60)
    services.record_event(database(request), ctx.tenant_id, "widget_opened", session_id=sid, sku=sku, origin=origin)
    _stamp_script_seen(request, ctx)
    return {"token": token, "widget_url": f"{settings.public_url}/widget?s={token}", "expires_in": settings.widget_session_minutes * 60,
            "product": {"sku": sku, "name": name}, "tenant": {"name": ctx.tenant_name}}
