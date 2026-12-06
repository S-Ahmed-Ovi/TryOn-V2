"""API used by the hosted widget page (the iframe). Every call carries the widget session token; the tenant, product and
allowed origin all come from that token, never from the request."""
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

from tryon.api.routes import read_photo, run_tracking
from tryon.platform import categories
from tryon.platform import widget_config as wcfg
from tryon.recommend.faces import face_json
from tryon.saas import ai_service, catalog
from tryon.saas.deps import (
    WidgetCtx,
    capabilities,
    database,
    rate_limit,
    widget_ctx,
    widget_ctx_from_token,
)
from tryon.saas.models import Asset, Product, Tenant, WidgetSettings

router = APIRouter(prefix="/api/v1/widget", tags=["widget"])


def settings_of(w: WidgetSettings | None) -> dict:
    if w is None:
        return wcfg.merged({})
    return wcfg.merged({**(w.settings_json or {}), "primary_color": w.primary_color, "secondary_color": w.secondary_color,
                        "button_text": w.button_text, "logo_url": w.logo_url, "language": w.language})


def _guard(request: Request, ctx: WidgetCtx) -> None:
    rate_limit(request, "widget", ctx.session_id)


@router.get("/bootstrap")
def bootstrap(request: Request, ctx: WidgetCtx = Depends(widget_ctx)) -> dict:
    """Everything the widget needs: the merchant's look, the selected product, the products it can switch to (with their
    3D models per slot and tracking configuration) and what this server can track."""
    _guard(request, ctx)
    caps = capabilities(request.app)
    with database(request).tenant(ctx.tenant_id) as s:
        tenant = s.get(Tenant, ctx.tenant_id)
        w = s.scalar(select(WidgetSettings).where(WidgetSettings.tenant_id == ctx.tenant_id))
        products = catalog.widget_products(s, ctx.tenant_id, ctx.token, caps)
    selected = next((p for p in products if p["sku"] == ctx.sku), None)
    if selected is None:
        raise HTTPException(404, "This product is no longer available for try-on.")
    cfg = settings_of(w)
    cat = categories.get(selected["category"])
    if cfg["behavior"]["same_category_only"]:
        products = [p for p in products if p["category"] == selected["category"]]
    ai_on = bool(tenant.ai_enabled)
    return {"tenant": {"name": tenant.name, "public_id": tenant.public_id}, "settings": cfg, "selected": selected["sku"],
            "category": cat.public(), "products": products, "origin": ctx.origin, "session_id": ctx.session_id,
            "face_model": caps.face, "live_camera": caps.tracker_ok(selected["category"]),
            "capabilities": {"face": caps.face, "pose": caps.pose},
            "ai": {"enabled": ai_on and len(products) > 1}}


@router.get("/assets/{asset_id}/file")
def asset_file(asset_id: int, request: Request, ctx: WidgetCtx = Depends(widget_ctx)):
    """A 3D model. Only models of the session's own tenant, on a published product, can be read."""
    with database(request).tenant(ctx.tenant_id) as s:
        row = s.execute(select(Asset, Product).join(Product, Product.id == Asset.product_id).where(
            Asset.id == asset_id, Asset.tenant_id == ctx.tenant_id, Product.tenant_id == ctx.tenant_id, Product.published.is_(True),
            Asset.status == "ready")).first()
        path = request.app.state.storage.read_path(row[0].storage_path) if row else None
    if path is None:
        raise HTTPException(404, "Model not found.")
    return FileResponse(path, media_type="model/gltf-binary", headers={"Cache-Control": "private, max-age=600"})


def _category_of(request: Request, ctx: WidgetCtx, sku: str | None) -> tuple[str, str]:
    with database(request).tenant(ctx.tenant_id) as s:
        p = s.scalar(select(Product).where(Product.tenant_id == ctx.tenant_id, Product.sku == (sku or ctx.sku)))
        if p is None:
            raise HTTPException(404, "This product is no longer available for try-on.")
        return p.sku, p.category_key


@router.post("/analyze")
def analyze(request: Request, photo: UploadFile = File(...), sku: str | None = None, ctx: WidgetCtx = Depends(widget_ctx)) -> dict:
    """Track the shopper's photo (never stored) for the product's category.
    Face categories: head pose (sunglasses also get face shape + a ranking of this retailer's frames). Clothing: body landmarks."""
    _guard(request, ctx)
    db = database(request)
    sku, category = _category_of(request, ctx, sku)
    cat = categories.get(category)
    if cat.tracker == "pose":
        det = getattr(request.app.state, "pose_detector", None)
        if det is None:
            raise HTTPException(503, "Body tracking is not installed on this TryOn server.")
        _detector, bgr = read_photo(request, photo, need_face_model=False)
        body = det.detect(bgr)
        with db.tenant(ctx.tenant_id) as s:
            catalog.record(s, ctx.tenant_id, ctx.session_id, "photo_analyzed" if body and body["usable"] else "analysis_failed", sku,
                           {"category": category})
        if body is None:
            return {"status": "reject", "category": category, "issues": [{"level": "reject", "message": "We couldn't find a person in that photo."}]}
        if not body["usable"]:
            return {"status": "reject", "category": category, "body": body, "issues": [{"level": "reject", "message": body.get("reason", "")}]}
        return {"status": "ok", "category": category, "body": body}

    detector, bgr = read_photo(request, photo)
    a = detector.analyze(bgr)
    out = {"status": a.status, "category": category, "issues": [{"level": i.level, "message": i.message} for i in a.issues]}
    if a.status == "reject":
        with db.tenant(ctx.tenant_id) as s:
            catalog.record(s, ctx.tenant_id, ctx.session_id, "analysis_failed", sku, {"category": category})
        return out
    out["placement"] = a.placement.as_dict()
    out["pose3d"] = getattr(a, "pose3d", None)
    out["pose"] = out["pose3d"]
    meta = {"category": category, "pose3d": bool(out["pose3d"] and out["pose3d"].get("usable"))}
    if a.shape:
        out["face"] = face_json(a, request.app.state.rules)          # shape + the points the sunglasses stage uses
        meta["face_shape"] = a.shape
    with db.tenant(ctx.tenant_id) as s:
        catalog.record(s, ctx.tenant_id, ctx.session_id, "photo_analyzed", sku, meta)
    return out


class FaceIn(BaseModel):
    shape: str | None = Field(None, max_length=20)
    probabilities: dict[str, float] | None = None
    measurements: dict[str, float] | None = None
    overridden: bool = False


class RecommendBody(BaseModel):
    sku: str = Field("", max_length=80)
    face: FaceIn | None = None
    body: dict | None = None
    category: str | None = Field(None, max_length=20)
    limit: int = Field(6, ge=1, le=12)


def _small_body(body: dict | None) -> dict | None:
    """Only the pose fields the recommender reads, bounded in size (it comes from the browser)."""
    if not isinstance(body, dict):
        return None
    def pts(v, n):
        return [[float(x) for x in p[:n]] for p in v[:33] if isinstance(p, (list, tuple)) and len(p) >= 3] if isinstance(v, list) else []
    try:
        return {"usable": bool(body.get("usable")), "world": pts(body.get("world"), 3), "landmarks": pts(body.get("landmarks"), 4)}
    except (TypeError, ValueError):
        return None


@router.post("/recommendations")
def recommendations(body: RecommendBody, request: Request, ctx: WidgetCtx = Depends(widget_ctx)) -> dict:
    """AI recommendations for this shopper among the merchant's try-on-ready products. Only when the merchant switched AI
    recommendations on (each call is counted for billing). Input is the analysis result, never a photo."""
    _guard(request, ctx)
    rate_limit(request, "recommend", ctx.session_id)
    settings = request.app.state.settings
    sku = body.sku or ctx.sku
    with database(request).system() as s:
        tenant = s.get(Tenant, ctx.tenant_id)
        with database(request).tenant(ctx.tenant_id) as ts:
            skus = [p["sku"] for p in catalog.widget_products(ts, ctx.tenant_id, ctx.token, capabilities(request.app))]
        try:
            face = body.face.model_dump() if body.face else None
            out = ai_service.recommend(s, tenant, settings, request.app.state.rules, current_sku=sku, product_skus=skus, face=face,
                                       body=_small_body(body.body), category=body.category, limit=body.limit,
                                       language=settings_of(s.scalar(select(WidgetSettings).where(WidgetSettings.tenant_id == ctx.tenant_id)))["language"])
        except ai_service.AiUnavailable as exc:
            return {"available": False, "code": exc.code, "message": exc.message, "picks": []}
    with database(request).tenant(ctx.tenant_id) as s:
        catalog.record(s, ctx.tenant_id, ctx.session_id, "recommendation_shown", sku,
                       {"count": len(out["picks"]), "ai_written": out["ai_written"]})
    return {"available": True, **out}


class EventBody(BaseModel):
    type: str = Field(max_length=40)
    sku: str = Field("", max_length=80)
    detail: str = Field("", max_length=200)


@router.post("/event")
def event(body: EventBody, request: Request, ctx: WidgetCtx = Depends(widget_ctx)) -> dict:
    _guard(request, ctx)
    if body.type not in catalog.EVENT_TYPES or body.type == "widget_opened":
        raise HTTPException(422, "Unknown event type.")
    with database(request).tenant(ctx.tenant_id) as s:
        catalog.record(s, ctx.tenant_id, ctx.session_id, body.type, body.sku or ctx.sku, {"detail": body.detail} if body.detail else None)
    return {"ok": True}


@router.websocket("/track")
async def track(ws: WebSocket) -> None:
    """Live camera for the widget. ?tracker=face (head pose) or ?tracker=pose (body landmarks); only for a valid session."""
    try:
        ctx = widget_ctx_from_token(ws.app, ws.query_params.get("s", ""))
    except HTTPException as exc:
        await ws.accept()
        await ws.send_json({"error": "unauthorized", "message": exc.detail})
        await ws.close(code=1008)
        return
    tracker = ws.query_params.get("tracker", "face")
    if tracker not in ("face", "pose"):
        await ws.accept()
        await ws.send_json({"error": "bad_request", "message": "tracker must be face or pose."})
        await ws.close(code=1008)
        return

    def _log():
        with ws.app.state.db.tenant(ctx.tenant_id) as s:
            catalog.record(s, ctx.tenant_id, ctx.session_id, "live_started", ctx.sku, {"tracker": tracker})

    await run_in_threadpool(_log)
    await run_tracking(ws, tracker)
