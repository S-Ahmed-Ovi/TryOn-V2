"""Retailer dashboard API: Products and their tracking configuration. The tenant always comes from the signed-in user's token (dash_ctx)."""
from __future__ import annotations

from typing import NoReturn

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from tryon.platform import categories, tracking
from tryon.saas import catalog, security, services
from tryon.saas.api.dashboard._common import (  # noqa: F401
    _store,
    _store_json,
    _tenant_scope,
    now,
    router,
)
from tryon.saas.catalog import CatalogError
from tryon.saas.deps import (
    DashCtx,
    capabilities,
    dash_ctx,
)
from tryon.saas.models import (
    Asset,
    Product,
    ProductImage,
    ProductVariant,
    TrackingConfig,
)


# ═══ products ═════════════════════════════════════════════════════════════
def _caps(request: Request):
    return capabilities(request.app)


def _product_or_404(s, tid: int, product_id: int) -> Product:
    p = s.scalar(select(Product).where(Product.id == product_id, Product.tenant_id == tid))
    if p is None:
        raise HTTPException(404, "Product not found.")
    return p


def _fail(exc: CatalogError) -> NoReturn:
    detail = str(exc)
    report = getattr(exc, "report", None)
    raise HTTPException(exc.status, {"message": detail, "report": report} if report else detail) from exc


def _product_rows(s, tid: int, caps, q: str = "", category: str = "", status: str = "", ready: str = "") -> list[dict]:
    stmt = select(Product).where(Product.tenant_id == tid).order_by(Product.name)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(func.lower(Product.name).like(like) | func.lower(Product.sku).like(like))
    if category:
        stmt = stmt.where(Product.category_key == category)
    if status in ("active", "inactive"):
        stmt = stmt.where(Product.status == status)
    products = list(s.scalars(stmt))
    ids = [p.id for p in products]
    by_pid = catalog.product_assets(s, tid, ids) if ids else {}
    variants: dict[int, list] = {}
    for v in s.scalars(select(ProductVariant).where(ProductVariant.tenant_id == tid)):
        variants.setdefault(v.product_id, []).append({"color": v.color, "sku": v.sku})
    stored = set(s.scalars(select(TrackingConfig.product_id).where(TrackingConfig.tenant_id == tid))) if ids else set()
    images: dict[int, list] = {}
    for im in s.scalars(select(ProductImage).where(ProductImage.tenant_id == tid).order_by(ProductImage.position)):
        images.setdefault(im.product_id, []).append(im)
    out = []
    for p in products:
        a_list = by_pid.get(p.id, [])
        row = catalog.product_json(p, a_list, caps, p.id in stored, images.get(p.id))
        models_only = [a for a in a_list if not catalog.is_image(a)]
        main = next((a for a in models_only if a.slot in ("main", "pair")), models_only[0] if models_only else None)
        row["variants"] = variants.get(p.id, [])
        row["model"] = None if main is None else {"asset_id": main.id, "status": main.status, "source": main.source,
                                                    "size_bytes": main.size_bytes, "name": main.name}      # v1 field, kept
        if ready == "yes" and not row["tryon"]["available"] or ready == "no" and row["tryon"]["available"]:
            continue
        if ready in ("model", "image") and row["tryon_kind"] != ready:
            continue
        out.append(row)
    return out


@router.get("/categories")
def list_categories(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    caps = _caps(request)
    return {"items": [{**c.public(), "available_on_server": caps.tracker_ok(c.key),
                       "default_config": tracking.default_config(c.key)} for c in categories.CATEGORIES.values()]}


@router.get("/products")
def list_products(request: Request, q: str = "", category: str = "", status: str = "", ready: str = "",
                  ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        return {"items": _product_rows(s, ctx.tenant_id, _caps(request), q.strip(), category, status, ready)}


class ProductCreate(BaseModel):
    sku: str = Field(min_length=1, max_length=80, description="Your product ID; the SDK opens the try-on with it")
    name: str = Field(min_length=1, max_length=255)
    category: str = Field(description="sunglasses | headwear | earrings | clothing")
    description: str = Field("", max_length=5000)
    price: float | None = None
    currency: str = Field("USD", max_length=8)
    image_url: str = Field("", max_length=1000)
    product_url: str = Field("", max_length=1000)
    images: list[str] | None = None
    status: str = "active"
    published: bool = True
    attributes: dict | None = None


@router.post("/products", status_code=201)
def create_product(body: ProductCreate, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Create a product by hand (stores without a product feed). Its ID is what the website passes to the SDK."""
    with _tenant_scope(request, ctx) as s:
        try:
            p = catalog.create_product(s, ctx.tenant_id, {**body.model_dump(), "category_key": body.category})
        except CatalogError as exc:
            _fail(exc)
        return catalog.product_json(p, [], _caps(request), False, [])


@router.get("/products/{product_id}")
def get_product(product_id: int, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        p = _product_or_404(s, ctx.tenant_id, product_id)
        a_list = catalog.product_assets(s, ctx.tenant_id, [p.id]).get(p.id, [])
        cfg, stored = catalog.tracking_config(s, ctx.tenant_id, p, a_list)
        imgs = list(s.scalars(select(ProductImage).where(ProductImage.tenant_id == ctx.tenant_id, ProductImage.product_id == p.id)
                              .order_by(ProductImage.position)))
        row = catalog.product_json(p, a_list, _caps(request), stored, imgs)
        row["tracking"] = cfg
        row["assets"] = [services.asset_json(a, p) for a in a_list if not catalog.is_image(a)]
        return row


class ProductUpdate(BaseModel):
    model_config = {"extra": "forbid"}
    sku: str | None = Field(None, max_length=80)
    name: str | None = Field(None, max_length=255)
    category_key: str | None = None
    description: str | None = Field(None, max_length=5000)
    price: float | None = None
    currency: str | None = Field(None, max_length=8)
    image_url: str | None = Field(None, max_length=1000)
    product_url: str | None = Field(None, max_length=1000)
    images: list[str] | None = None
    status: str | None = None
    published: bool | None = None
    attributes: dict | None = None
    tryon_mode: str | None = None


@router.patch("/products/{product_id}")
def patch_product(product_id: int, body: ProductUpdate, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Edit a product. Products from a store feed: only TryOn's own fields (category, published, attributes) change here."""
    data = body.model_dump(exclude_unset=True)
    with _tenant_scope(request, ctx) as s:
        p = _product_or_404(s, ctx.tenant_id, product_id)
        try:
            catalog.update_product(s, ctx.tenant_id, p, data)
        except CatalogError as exc:
            _fail(exc)
        a_list = catalog.product_assets(s, ctx.tenant_id, [p.id]).get(p.id, [])
        return {**catalog.product_json(p, a_list, _caps(request)), "published": p.published}


@router.put("/products/{product_id}")
def put_product(product_id: int, body: ProductUpdate, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    return patch_product(product_id, body, request, ctx)


@router.delete("/products/{product_id}")
def delete_product(product_id: int, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        p = _product_or_404(s, ctx.tenant_id, product_id)
        return catalog.delete_product(s, ctx.tenant_id, p, request.app.state.storage)


# ── tracking configuration ──
@router.get("/products/{product_id}/tracking")
def get_tracking(product_id: int, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        p = _product_or_404(s, ctx.tenant_id, product_id)
        a_list = catalog.product_assets(s, ctx.tenant_id, [p.id]).get(p.id, [])
        cfg, stored = catalog.tracking_config(s, ctx.tenant_id, p, a_list)
        return {"product_id": p.id, "sku": p.sku, "category": p.category_key, "config": cfg, "stored": stored,
                "default": tracking.default_config(p.category_key), "category_info": categories.get(p.category_key).public(),
                "models": {a.slot: withtoken_url(a) for a in a_list if a.status == "ready"},
                "validation": {a.slot: a.validation for a in a_list}}


def withtoken_url(a: Asset) -> str:
    return f"/api/v1/dashboard/assets/{a.id}/file"


@router.put("/products/{product_id}/tracking")
def put_tracking(product_id: int, body: dict, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Save the placement (schema tryon.tracking/1). Invalid configurations are refused with the field that is wrong."""
    with _tenant_scope(request, ctx) as s:
        p = _product_or_404(s, ctx.tenant_id, product_id)
        try:
            row = catalog.save_tracking_config(s, ctx.tenant_id, p, body)
        except CatalogError as exc:
            _fail(exc)
        return {"config": row.config, "version": row.version, "stored": True}


@router.delete("/products/{product_id}/tracking")
def reset_tracking(product_id: int, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        p = _product_or_404(s, ctx.tenant_id, product_id)
        catalog.reset_tracking_config(s, ctx.tenant_id, p)
        a_list = catalog.product_assets(s, ctx.tenant_id, [p.id]).get(p.id, [])
        cfg, stored = catalog.tracking_config(s, ctx.tenant_id, p, a_list)
        return {"config": cfg, "stored": stored}


@router.post("/products/{product_id}/test-session")
def test_session(product_id: int, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Open the real widget for this product from the dashboard ('Test in widget'): same session token the SDK gets,
    bound to the dashboard's own origin."""
    settings = request.app.state.settings
    with _tenant_scope(request, ctx) as s:
        p = _product_or_404(s, ctx.tenant_id, product_id)
        a_list = catalog.product_assets(s, ctx.tenant_id, [p.id]).get(p.id, [])
        ok, reason, message = catalog.readiness(p, a_list, _caps(request))
        if not ok:
            raise HTTPException(409, {"code": reason, "message": message})
        origin = (request.headers.get("origin") or settings.public_url).rstrip("/")      # where the dashboard runs
        sid = catalog.start_session(s, ctx.tenant_id, p, origin, request.headers.get("user-agent", ""), "dashboard")
        sku = p.sku
    token = security.sign_token("widget", {"tid": ctx.tenant_id, "tp": ctx.tenant_public_id, "sku": sku, "org": origin, "sid": sid},
                                settings.secret_key, settings.widget_session_minutes * 60)
    return {"token": token, "widget_url": f"/widget?s={token}", "origin": origin}


