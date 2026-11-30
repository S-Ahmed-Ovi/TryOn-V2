"""API used by the hosted widget page (the iframe). Every call carries the widget session token; the tenant, product and
allowed origin all come from that token."""
from __future__ import annotations

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Request,
    UploadFile,
    WebSocket,
)
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from tryon.api import serialize as ser
from tryon.api.routes import read_photo, run_tracking
from tryon.recommend.engine import make_profile, recommend
from tryon.saas import services
from tryon.saas.deps import WidgetCtx, database, widget_ctx, widget_ctx_from_token
from tryon.saas.models import Asset, Product, Tenant, WidgetSettings

router = APIRouter(prefix="/api/v1/widget", tags=["widget"])


def _settings_json(w: WidgetSettings) -> dict:
    extra = w.settings_json or {}
    return {"primary_color": w.primary_color, "secondary_color": w.secondary_color, "logo_url": w.logo_url, "button_text": w.button_text,
            "language": w.language, "theme": extra.get("theme", "light"), "radius": extra.get("radius", "soft")}


def _tryon_products(s, tenant_id: int, token: str) -> list[dict]:
    """The products this tenant offers in the widget: published, active and with a ready 3D model."""
    rows = s.execute(select(Product, Asset).join(Asset, Asset.product_id == Product.id).where(
        Product.tenant_id == tenant_id, Product.published.is_(True), Product.status == "active", Asset.status == "ready").order_by(Product.name)).all()
    return [{"sku": p.sku, "name": p.name, "price": float(p.price) if p.price is not None else None, "currency": p.currency,
             "image_url": p.image_url, "category": p.category, "frame_shape": p.frame_shape or (a.meta or {}).get("frame_shape", ""),
             "model_url": f"/api/v1/widget/assets/{a.id}/file?s={token}"} for p, a in rows]


@router.get("/bootstrap")
def bootstrap(request: Request, ctx: WidgetCtx = Depends(widget_ctx)) -> dict:
    with database(request).tenant(ctx.tenant_id) as s:
        tenant = s.get(Tenant, ctx.tenant_id)
        w = s.scalar(select(WidgetSettings).where(WidgetSettings.tenant_id == ctx.tenant_id))
        products = _tryon_products(s, ctx.tenant_id, ctx.token)
    selected = next((p for p in products if p["sku"] == ctx.sku), None)
    if selected is None:
        raise HTTPException(404, "This product is no longer available for try-on.")
    cam = request.app.state.tracker_factory is not None
    return {"tenant": {"name": tenant.name, "public_id": tenant.public_id}, "settings": _settings_json(w), "selected": selected["sku"],
            "products": products, "origin": ctx.origin, "face_model": request.app.state.detector is not None, "live_camera": cam}


@router.get("/assets/{asset_id}/file")
def asset_file(asset_id: int, request: Request, ctx: WidgetCtx = Depends(widget_ctx)):
    """A 3D model. Only models of the session's own tenant that are offered in the widget can be read."""
    with database(request).tenant(ctx.tenant_id) as s:
        row = s.execute(select(Asset, Product).join(Product, Product.id == Asset.product_id).where(
            Asset.id == asset_id, Asset.tenant_id == ctx.tenant_id, Product.published.is_(True), Asset.status == "ready")).first()
        path = request.app.state.storage.read_path(row[0].storage_path) if row else None
    if path is None:
        raise HTTPException(404, "Model not found.")
    return FileResponse(path, media_type="model/gltf-binary", headers={"Cache-Control": "private, max-age=600"})


@router.post("/analyze")
def analyze(request: Request, photo: UploadFile = File(...), ctx: WidgetCtx = Depends(widget_ctx)) -> dict:
    """Face shape + head pose for the customer's photo (never stored), plus a ranking of THIS retailer's products."""
    detector, bgr = read_photo(request, photo)
    a = detector.analyze(bgr)
    db = database(request)
    out = {"status": a.status, "issues": [{"level": i.level, "message": i.message} for i in a.issues]}
    if a.status == "reject":
        services.record_event(db, ctx.tenant_id, "analysis_failed", session_id=ctx.session_id, sku=ctx.sku, origin=ctx.origin)
        return out
    rules, catalog = request.app.state.rules, request.app.state.catalog
    profile = make_profile(a.shape, a.probabilities, a.measurements)
    out["face"] = ser.face_json(a, rules)
    out["placement"] = a.placement.as_dict()
    out["pose3d"] = getattr(a, "pose3d", None)
    with db.tenant(ctx.tenant_id) as s:
        skus = [p["sku"] for p in _tryon_products(s, ctx.tenant_id, ctx.token)]
    known = [p for p in (catalog.by_sku(k) for k in skus) if p is not None]       # frame shapes are known for the bundled models
    ranked = recommend(rules, known, profile) if known else []
    out["ranking"] = [{"sku": m.product.sku, "percent": m.percent, "label": m.label, "top_pick": m.top_pick,
                       "reason": m.reasons[0] if m.reasons else ""} for m in ranked]
    services.record_event(db, ctx.tenant_id, "photo_analyzed", session_id=ctx.session_id, sku=ctx.sku, origin=ctx.origin,
                          meta={"face_shape": a.shape, "pose3d": bool(out["pose3d"] and out["pose3d"].get("usable"))})
    return out


class EventBody(BaseModel):
    type: str = Field(max_length=40)
    sku: str = Field("", max_length=80)


@router.post("/event")
def event(body: EventBody, request: Request, ctx: WidgetCtx = Depends(widget_ctx)) -> dict:
    if body.type not in services.EVENT_TYPES or body.type == "widget_opened":
        raise HTTPException(422, "Unknown event type.")
    services.record_event(database(request), ctx.tenant_id, body.type, session_id=ctx.session_id, sku=body.sku or ctx.sku, origin=ctx.origin)
    return {"ok": True}


@router.websocket("/track")
async def track(ws: WebSocket) -> None:
    """Live camera for the widget. Same tracker as /api/track, but only for a valid widget session."""
    try:
        ctx = widget_ctx_from_token(ws.app, ws.query_params.get("s", ""))
    except HTTPException as exc:
        await ws.accept()
        await ws.send_json({"error": "unauthorized", "message": exc.detail})
        await ws.close(code=1008)
        return
    await run_in_threadpool(services.record_event, ws.app.state.db, ctx.tenant_id, "live_started",
                            session_id=ctx.session_id, sku=ctx.sku, origin=ctx.origin)
    await run_tracking(ws)
