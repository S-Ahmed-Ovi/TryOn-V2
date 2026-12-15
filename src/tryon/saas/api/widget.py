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
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from tryon.api.routes import read_photo, run_tracking
from tryon.platform import categories
from tryon.platform import widget_config as wcfg
from tryon.recommend.faces import face_json
from tryon.saas import ai_service, catalog
from tryon.saas.events_writer import Item, enqueue, enqueue_event
from tryon.saas.deps import (
    WidgetCtx,
    capabilities,
    database,
    rate_limit,
    store_budget,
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
    store_budget(request, ctx.tenant_id)


@router.get("/bootstrap")
def bootstrap(request: Request, ctx: WidgetCtx = Depends(widget_ctx)) -> dict:
    """Everything the widget needs: the merchant's look, the selected product, the products it can switch to (with their
    3D models per slot and tracking configuration) and what this server can track."""
    _guard(request, ctx)
    caps = capabilities(request.app)
    with database(request).tenant(ctx.tenant_id) as s:
        tenant = s.get(Tenant, ctx.tenant_id)
        w = s.scalar(select(WidgetSettings).where(WidgetSettings.tenant_id == ctx.tenant_id))
        products = catalog.widget_products(s, ctx.tenant_id, ctx.token, caps, secret=request.app.state.settings.secret_key,
                                           storage=request.app.state.storage)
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
            "ai": {"enabled": ai_on and len(products) > 1},
            "tracking": _tracking_info(request, ctx)}


def _tracking_info(request: Request, ctx: WidgetCtx) -> dict:
    """How the live camera is tracked (3.1): in the shopper's browser when this store allows it and the model files are
    installed (the widget falls back to the server when the device cannot), otherwise on the server."""
    from tryon.config import ASSETS_DIR
    from tryon.saas.deps import browser_tracking_on
    from tryon.vision.body import find_model

    def url(path):
        if path is None or not path.is_file():
            return None
        st = path.stat()
        return f"/models/{path.name}?v={st.st_size:x}{int(st.st_mtime):x}"
    on = browser_tracking_on(request.app, ctx.tenant_id)
    return {"browser": on, "server": True, "wait": True,
            "face_model_url": url(ASSETS_DIR / "models" / "face_landmarker.task") if on else None,
            "pose_model_url": url(find_model()) if on else None,
            "vision_module": "/static/vendor/mediapipe-tasks-vision-1.3.0/vision_bundle.mjs" if on else None,
            "wasm_base": "/static/vendor/mediapipe-tasks-vision-1.3.0/wasm" if on else None}


@router.get("/assets/{asset_id}/file")
def asset_file(asset_id: int, request: Request, s: str = "", t: int = 0, v: str = "", p: int = 0, k: str = ""):
    """A 3D model. Only models of the store the address was made for, on a published product, can be read.

    Two kinds of address: ?s=<widget session token> (3.0) or ?t=&v=&p=&k= (3.1: signed for this store and model, valid
    for about two weeks, cacheable). With TRYON_X_ACCEL=true nginx sends the file (X-Accel-Redirect), not Python."""
    from tryon.saas import caches, security
    settings = request.app.state.settings
    if k:
        if not security.asset_signature_ok(settings.secret_key, t, asset_id, v, p, k):
            raise HTTPException(403, "This model address has expired. Close the try-on and open it again.")
        tenant_id, cache = t, "private, max-age=604800, immutable"
    else:
        tenant_id, cache = widget_ctx(request).tenant_id, "private, max-age=600"

    def load():
        with database(request).tenant(tenant_id) as sess:
            row = sess.execute(select(Asset.storage_path).join(Product, Product.id == Asset.product_id).where(
                Asset.id == asset_id, Asset.tenant_id == tenant_id, Product.tenant_id == tenant_id, Product.published.is_(True),
                Asset.status == "ready")).first()
            return row[0] if row else None
    rel = caches.ASSETS.get((tenant_id, asset_id), load)
    path = request.app.state.storage.read_path(rel) if rel else None
    if path is None:
        raise HTTPException(404, "Model not found.")
    headers = {"Cache-Control": cache}
    if settings.x_accel:
        from urllib.parse import quote
        rel_url = quote(path.relative_to(request.app.state.storage.root).as_posix())
        return Response(status_code=200, media_type="model/gltf-binary",
                        headers={**headers, "X-Accel-Redirect": f"/_tryon_storage/{rel_url}"})
    return FileResponse(path, media_type="model/gltf-binary", headers=headers)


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
    sku, category = _category_of(request, ctx, sku)
    cat = categories.get(category)
    if cat.tracker == "pose":
        det = getattr(request.app.state, "pose_detector", None)
        if det is None:
            raise HTTPException(503, "Body tracking is not installed on this TryOn server.")
        _detector, bgr = read_photo(request, photo, need_face_model=False)
        body = det.detect(bgr)
        enqueue_event(request.app, ctx.tenant_id, ctx.session_id, "photo_analyzed" if body and body["usable"] else "analysis_failed", sku,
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
        enqueue_event(request.app, ctx.tenant_id, ctx.session_id, "analysis_failed", sku, {"category": category})
        return out
    out["placement"] = a.placement.as_dict()
    out["pose3d"] = getattr(a, "pose3d", None)
    out["pose"] = out["pose3d"]
    meta = {"category": category, "pose3d": bool(out["pose3d"] and out["pose3d"].get("usable"))}
    if a.shape:
        out["face"] = face_json(a, request.app.state.rules)          # shape + the points the sunglasses stage uses
        meta["face_shape"] = a.shape
    enqueue_event(request.app, ctx.tenant_id, ctx.session_id, "photo_analyzed", sku, meta)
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
    db = database(request)
    with db.system() as s:                              # 1) rank (database)
        tenant = s.get(Tenant, ctx.tenant_id)
        with db.tenant(ctx.tenant_id) as ts:
            skus = [p["sku"] for p in catalog.widget_products(ts, ctx.tenant_id, ctx.token, capabilities(request.app))]
        language = settings_of(s.scalar(select(WidgetSettings).where(WidgetSettings.tenant_id == ctx.tenant_id)))["language"]
        try:
            face = body.face.model_dump() if body.face else None
            ranked = ai_service.rank(s, tenant, settings, request.app.state.rules, current_sku=sku, product_skus=skus, face=face,
                                     body=_small_body(body.body), category=body.category, limit=body.limit)
        except ai_service.AiUnavailable as exc:
            return {"available": False, "code": exc.code, "message": exc.message, "picks": []}
    ai = ai_service.explain(settings, ranked, language)    # 2) AI provider: no database connection is held while it answers
    with db.system() as s:                              # 3) metering (database)
        out = ai_service.finish(s, ctx.tenant_id, ranked, ai)
    enqueue_event(request.app, ctx.tenant_id, ctx.session_id, "recommendation_shown", sku,
                  {"count": len(out["picks"]), "ai_written": out["ai_written"]})
    return {"available": True, **out}


class EventBody(BaseModel):
    type: str = Field(max_length=40)
    sku: str = Field("", max_length=80)
    detail: str = Field("", max_length=200)


def _event_item(ctx: WidgetCtx, e: EventBody) -> Item | None:
    if e.type not in catalog.EVENT_TYPES or e.type == "widget_opened":
        return None
    meta = {"detail": e.detail} if e.detail else None
    if e.type == "live_started":
        meta = {**(meta or {}), "tracking": "browser" if e.detail.startswith("browser") else "server"}
    return Item("event", ctx.tenant_id, ctx.session_id, e.type, e.sku or ctx.sku, meta)


def _live_seconds(ctx: WidgetCtx, e: EventBody) -> Item | None:
    """'live_stopped' with detail 'browser:<seconds>': live-camera time tracked in the shopper's browser (plans and usage).
    Server-tracked time is measured by the tracking process itself, so it is not taken from the browser."""
    if e.type != "live_stopped" or not e.detail.startswith("browser:"):
        return None
    try:
        secs = int(float(e.detail.split(":", 1)[1]))
    except ValueError:
        return None
    return Item("live", ctx.tenant_id, ctx.session_id, seconds=max(0, secs), tracking="browser")


@router.post("/event")
def event(body: EventBody, request: Request, ctx: WidgetCtx = Depends(widget_ctx)) -> dict:
    """One event (widget 3.0). Queued for the background writer; answers at once."""
    _guard(request, ctx)
    item = _event_item(ctx, body)
    if item is None:
        raise HTTPException(422, "Unknown event type.")
    enqueue(request.app, item)
    live = _live_seconds(ctx, body)
    if live is not None:
        enqueue(request.app, live)
    return {"ok": True}


class EventBatch(BaseModel):
    events: list[EventBody] = Field(min_length=1, max_length=50)
    s: str = Field("", max_length=4096)              # the session token, for navigator.sendBeacon (it cannot send headers)


@router.post("/events")
def events(body: EventBatch, request: Request) -> dict:
    """Several events at once (widget 3.1 sends them every few seconds and with sendBeacon when the window closes).
    Unknown types are skipped, not refused, so an older widget never loses the whole batch."""
    from tryon.saas.deps import bearer
    ctx = widget_ctx_from_token(request.app, bearer(request) or body.s or request.query_params.get("s") or "")
    rate_limit(request, "widget", ctx.session_id, cost=1 + len(body.events) / 10)
    accepted = 0
    for e in body.events:
        item = _event_item(ctx, e)
        if item is not None:
            enqueue(request.app, item)
            accepted += 1
        live = _live_seconds(ctx, e)
        if live is not None:
            enqueue(request.app, live)
    return {"ok": True, "accepted": accepted}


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

    await run_tracking(ws, tracker, ctx=ctx)
