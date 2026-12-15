"""Server-to-server integration API. Authenticated with the tenant's SECRET key (Authorization: Bearer sk_...); never call
it from a browser. Everything the dashboard can do with products, models and placement, a store's backend can do here -
useful for stores that generate their own 3D models (e.g. a build step that registers products and uploads .glb files)."""
from __future__ import annotations

from typing import NoReturn

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select

from tryon.platform import categories
from tryon.saas import catalog, ingest, services
from tryon.saas.catalog import CatalogError
from tryon.saas.deps import KeyCtx, capabilities, database, rate_limit, secret_key_ctx
from tryon.saas.models import ConnectedStore, Product

router = APIRouter(prefix="/api/v1/integrations", tags=["integrations"])


def _fail(exc: CatalogError) -> NoReturn:
    report = getattr(exc, "report", None)
    raise HTTPException(exc.status, {"code": "invalid_request" if exc.status == 422 else "conflict" if exc.status == 409 else "error",
                                     "message": str(exc), **({"report": report} if report else {})}) from exc


class SyncBody(BaseModel):
    products: list[dict]
    mode: str = "partial"          # "full": products missing from this list are marked inactive


@router.get("/ping")
def ping(ctx: KeyCtx = Depends(secret_key_ctx)) -> dict:
    return {"ok": True, "tenant": ctx.tenant_public_id, "name": ctx.tenant_name}


@router.get("/categories")
def list_categories(request: Request, ctx: KeyCtx = Depends(secret_key_ctx)) -> dict:
    caps = capabilities(request.app)
    return {"items": [{**c.public(), "available_on_server": caps.tracker_ok(c.key)} for c in categories.CATEGORIES.values()]}


@router.post("/products/sync")
def push_sync(body: SyncBody, request: Request, ctx: KeyCtx = Depends(secret_key_ctx)) -> dict:
    """The retailer's backend pushes its products. The tenant comes from the secret key, never from the request body.
    Same upsert as the dashboard's Sync Products button: repeating it updates products instead of duplicating them.
    A product may carry "tryon_category" (sunglasses | headwear | earrings | clothing); it is used when the product is new."""
    if body.mode not in ("partial", "full"):
        raise HTTPException(422, "mode must be 'partial' or 'full'.")
    if len(body.products) > 5000:
        raise HTTPException(413, "At most 5000 products per request.")
    app = request.app
    with database(request).tenant(ctx.tenant_id) as s:
        connected = s.scalar(select(ConnectedStore.store_url).where(ConnectedStore.tenant_id == ctx.tenant_id))
    summary = services.sync_products(database(request), ctx.tenant_id, body.products, library=app.state.library, storage=app.state.storage,
                                     automatch=app.state.settings.demo_library_automatch, full=body.mode == "full",
                                     settings=app.state.settings, store_url=connected)
    with database(request).tenant(ctx.tenant_id) as s:
        st = s.scalar(select(ConnectedStore).where(ConnectedStore.tenant_id == ctx.tenant_id))
        if st is not None:
            st.last_synced_at, st.last_sync_summary, st.status = services.utcnow(), summary, "connected"
    return summary


def _by_sku(s, tid: int, product_id: str) -> Product:
    p = s.scalar(select(Product).where(Product.tenant_id == tid, Product.sku == product_id))
    if p is None:
        raise HTTPException(404, {"code": "not_found", "message": f"No product '{product_id}' in this TryOn account."})
    return p


@router.get("/products")
def list_products(request: Request, category: str = "", ctx: KeyCtx = Depends(secret_key_ctx)) -> dict:
    caps = capabilities(request.app)
    with database(request).tenant(ctx.tenant_id) as s:
        stmt = select(Product).where(Product.tenant_id == ctx.tenant_id).order_by(Product.sku)
        if category:
            stmt = stmt.where(Product.category_key == category)
        products = list(s.scalars(stmt))
        by_pid = catalog.product_assets(s, ctx.tenant_id, [p.id for p in products]) if products else {}
        return {"items": [catalog.product_json(p, by_pid.get(p.id, []), caps) for p in products]}


class ProductBody(BaseModel):
    product_id: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=255)
    category: str
    description: str = Field("", max_length=5000)
    price: float | None = None
    currency: str = Field("USD", max_length=8)
    image_url: str = Field("", max_length=1000)
    product_url: str = Field("", max_length=1000)
    images: list[str] | None = None
    published: bool = True
    attributes: dict | None = None


@router.put("/products/{product_id}")
def upsert_product(product_id: str, body: ProductBody, request: Request, ctx: KeyCtx = Depends(secret_key_ctx)) -> dict:
    """Create or update one product by its ID (idempotent). Products created here are source 'api'."""
    if body.product_id != product_id:
        raise HTTPException(422, {"code": "invalid_request", "message": "product_id in the body must match the URL."})
    data = body.model_dump()
    with database(request).tenant(ctx.tenant_id) as s:
        p = s.scalar(select(Product).where(Product.tenant_id == ctx.tenant_id, Product.sku == product_id))
        try:
            if p is None:
                p = catalog.create_product(s, ctx.tenant_id, {**data, "sku": product_id, "category_key": body.category}, source="api")
                created = True
            else:
                fields = {k: data[k] for k in ("name", "description", "price", "currency", "image_url", "product_url", "published",
                                               "attributes", "images") if data.get(k) is not None or k in ("price",)}
                if body.category != p.category_key:
                    fields["category_key"] = body.category
                if p.source == "sync":
                    fields = {k: v for k, v in fields.items() if k in ("category_key", "published", "attributes")}
                catalog.update_product(s, ctx.tenant_id, p, fields)
                created = False
        except CatalogError as exc:
            _fail(exc)
        a_list = catalog.product_assets(s, ctx.tenant_id, [p.id]).get(p.id, [])
        return {"created": created, **catalog.product_json(p, a_list, capabilities(request.app))}


@router.get("/products/{product_id}")
def get_product(product_id: str, request: Request, ctx: KeyCtx = Depends(secret_key_ctx)) -> dict:
    with database(request).tenant(ctx.tenant_id) as s:
        p = _by_sku(s, ctx.tenant_id, product_id)
        a_list = catalog.product_assets(s, ctx.tenant_id, [p.id]).get(p.id, [])
        cfg, stored = catalog.tracking_config(s, ctx.tenant_id, p, a_list)
        return {**catalog.product_json(p, a_list, capabilities(request.app), stored), "tracking": cfg,
                "validation": {a.slot: a.validation for a in a_list}}


@router.delete("/products/{product_id}")
def delete_product(product_id: str, request: Request, ctx: KeyCtx = Depends(secret_key_ctx)) -> dict:
    with database(request).tenant(ctx.tenant_id) as s:
        return catalog.delete_product(s, ctx.tenant_id, _by_sku(s, ctx.tenant_id, product_id), request.app.state.storage)


@router.post("/products/{product_id}/model")
def upload_model(product_id: str, request: Request, files: list[UploadFile] = File(...), slot: str = Form(""), unit: str = Form(""),
                 ctx: KeyCtx = Depends(secret_key_ctx)) -> dict:
    """Upload the product's 3D model (.glb, or .gltf + .bin + textures, or a .zip). Replaces the model in that slot."""
    settings = request.app.state.settings
    rate_limit(request, "upload", str(ctx.tenant_id))
    with database(request).tenant(ctx.tenant_id) as s:
        p = _by_sku(s, ctx.tenant_id, product_id)
        try:
            raw = ingest.read_files(files, settings.max_asset_upload_mb * 1024 * 1024)
            asset = ingest.ingest(s, ctx.tenant_id, settings=settings, storage=request.app.state.storage, files=raw,
                                  category=p.category_key, unit=unit or None, product=p, slot=slot or None)
        except CatalogError as exc:
            _fail(exc)
        cfg, stored = catalog.tracking_config(s, ctx.tenant_id, p, [asset])
        return {"asset": services.asset_json(asset, p), "tracking": cfg, "tracking_stored": stored}


@router.put("/products/{product_id}/tracking")
def put_tracking(product_id: str, body: dict, request: Request, ctx: KeyCtx = Depends(secret_key_ctx)) -> dict:
    with database(request).tenant(ctx.tenant_id) as s:
        p = _by_sku(s, ctx.tenant_id, product_id)
        try:
            row = catalog.save_tracking_config(s, ctx.tenant_id, p, body)
        except CatalogError as exc:
            _fail(exc)
        return {"config": row.config, "version": row.version}
