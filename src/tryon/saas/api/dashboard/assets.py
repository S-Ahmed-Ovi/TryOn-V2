"""Retailer dashboard API: 3D assets and the demo model library. The tenant always comes from the signed-in user's token (dash_ctx)."""
from __future__ import annotations

from fastapi import Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select

from tryon.saas import catalog, ingest, services
from tryon.saas.api.dashboard._common import (  # noqa: F401
    _store,
    _store_json,
    _tenant_scope,
    now,
    router,
)
from tryon.saas.api.dashboard.products import _fail, _product_or_404
from tryon.saas.catalog import CatalogError
from tryon.saas.deps import (
    DashCtx,
    dash_ctx,
    dash_ctx_query,
    rate_limit,
)
from tryon.saas.models import (
    Asset,
    Product,
)


# ═══ 3D assets ════════════════════════════════════════════════════════════
@router.get("/assets")
def list_assets(request: Request, category: str = "", ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        products = {p.id: p for p in s.scalars(select(Product).where(Product.tenant_id == ctx.tenant_id))}
        stmt = select(Asset).where(Asset.tenant_id == ctx.tenant_id, Asset.asset_type != "image").order_by(Asset.id.desc())
        if category:
            stmt = stmt.where(Asset.category_key == category)
        assets_ = s.scalars(stmt).all()
        with_model = {a.product_id for a in assets_}          # (3D models; try-on images are on the product page)
        return {"items": [services.asset_json(a, products.get(a.product_id)) for a in assets_],
                "unassigned_products": [{"id": p.id, "sku": p.sku, "name": p.name, "category": p.category_key} for p in products.values()
                                        if p.id not in with_model]}


@router.post("/assets")
def upload_asset(request: Request, file: UploadFile | None = File(None), files: list[UploadFile] | None = File(None),
                 product_id: int | None = Form(None), sku_hint: str = Form(""), unit: str = Form(""), category: str = Form(""),
                 slot: str = Form(""), name: str = Form(""), ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Upload a model: one .glb, or a .gltf with its .bin and textures (several `files`), or one .zip of those. It is checked
    (format, extensions, geometry, textures, size), stored in this tenant's folder and, with product_id, put on the product.
    The answer includes the validation report and the suggested tracking configuration."""
    app = request.app
    settings = app.state.settings
    rate_limit(request, "upload", str(ctx.tenant_id))
    uploads = [f for f in ([file] if file else []) + list(files or []) if f is not None]
    with _tenant_scope(request, ctx) as s:
        try:
            raw = ingest.read_files(uploads, settings.max_asset_upload_mb * 1024 * 1024)
            product = _product_or_404(s, ctx.tenant_id, product_id) if product_id is not None else None
            asset = ingest.ingest(s, ctx.tenant_id, settings=settings, storage=app.state.storage, files=raw,
                                  category=category or (product.category_key if product else "sunglasses"), unit=unit or None,
                                  product=product, slot=slot or None, name=name, sku_hint=sku_hint)
        except CatalogError as exc:
            _fail(exc)
        return services.asset_json(asset, product)


@router.post("/assets/validate")
def validate_asset(request: Request, files: list[UploadFile] = File(...), category: str = Form("headwear"), unit: str = Form(""),
                   ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Check a model without storing it: the report and the suggested configuration."""
    rate_limit(request, "upload", str(ctx.tenant_id))
    settings = request.app.state.settings
    try:
        raw = ingest.read_files(files, settings.max_asset_upload_mb * 1024 * 1024)
        _glb, validation = catalog.inspect_upload(raw, category, unit or None, settings.max_asset_upload_mb * 1024 * 1024)
    except CatalogError as exc:
        report = getattr(exc, "report", None)
        return {"ok": False, "message": str(exc), "report": report}
    return {"ok": True, **validation}


class AssignBody(BaseModel):
    product_id: int
    slot: str = ""


@router.post("/assets/{asset_id}/assign")
def assign_asset(asset_id: int, body: AssignBody, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        asset = s.scalar(select(Asset).where(Asset.id == asset_id, Asset.tenant_id == ctx.tenant_id))
        product = s.scalar(select(Product).where(Product.id == body.product_id, Product.tenant_id == ctx.tenant_id))
        if asset is None or product is None:
            raise HTTPException(404, "Model or product not found.")
        try:
            catalog.assign(s, ctx.tenant_id, asset, product, body.slot or asset.slot, request.app.state.storage)
        except CatalogError as exc:
            _fail(exc)
        return services.asset_json(asset, product)


@router.delete("/assets/{asset_id}")
def delete_asset(asset_id: int, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        asset = s.scalar(select(Asset).where(Asset.id == asset_id, Asset.tenant_id == ctx.tenant_id))
        if asset is None:
            raise HTTPException(404, "Model not found.")
        request.app.state.storage.delete(asset.storage_path)
        s.delete(asset)
        return {"deleted": asset_id}


@router.get("/assets/{asset_id}/file")
def asset_file(asset_id: int, request: Request, ctx: DashCtx = Depends(dash_ctx_query)):
    """The .glb itself, for the dashboard preview. Only the owning tenant can read it."""
    with _tenant_scope(request, ctx) as s:
        asset = s.scalar(select(Asset).where(Asset.id == asset_id, Asset.tenant_id == ctx.tenant_id))
        path = request.app.state.storage.read_path(asset.storage_path) if asset else None
    if path is None:
        raise HTTPException(404, "Model file not found.")
    return FileResponse(path, media_type="model/gltf-binary", headers={"Cache-Control": "private, max-age=300"})


# ── demo model library (platform-owned sample models every tenant may copy) ──
@router.get("/library")
def library(request: Request, category: str = "", ctx: DashCtx = Depends(dash_ctx)) -> dict:
    lib = request.app.state.library
    with _tenant_scope(request, ctx) as s:
        used = {}
        for a in s.scalars(select(Asset).where(Asset.tenant_id == ctx.tenant_id, Asset.product_id.is_not(None))):
            if (a.meta or {}).get("library_sku"):
                used.setdefault(a.meta["library_sku"], []).append(a.product_id)
    return {"items": [{**i, "thumb_url": f"/media/{i['thumb']}" if i.get("thumb") else None, "used_by": len(used.get(i["sku"], []))}
                      for i in lib.listing(category or None)]}


@router.get("/library/{sku}/file")
def library_file(sku: str, request: Request, ctx: DashCtx = Depends(dash_ctx_query)):
    path = request.app.state.library.path(sku)
    if path is None:
        raise HTTPException(404, "Model not found.")
    return FileResponse(path, media_type="model/gltf-binary", headers={"Cache-Control": "private, max-age=3600"})


class LibraryAssign(BaseModel):
    library_sku: str
    product_id: int


@router.post("/library/assign")
def library_assign(body: LibraryAssign, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    app = request.app
    with _tenant_scope(request, ctx) as s:
        product = s.scalar(select(Product).where(Product.id == body.product_id, Product.tenant_id == ctx.tenant_id))
        if product is None:
            raise HTTPException(404, "Product not found.")
        try:
            asset = services.add_library_model_by_sku(s, ctx.tenant_id, body.library_sku, product, app.state.library, app.state.storage)
        except ValueError as exc:
            raise HTTPException(409 if "the product is" in str(exc) else 404, str(exc)) from exc
        return services.asset_json(asset, product)


