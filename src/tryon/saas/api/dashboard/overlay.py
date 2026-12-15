"""Retailer dashboard API (3.2): a product's try-on image (image try-on for products without a 3D model).

    POST   /products/{id}/overlay            upload a PNG/WebP with a transparent background (replaces the current one)
    PUT    /products/{id}/overlay/placement  where the anchor is and how big the product really is (saas/overlay.py)
    DELETE /products/{id}/overlay            remove it
    GET    /products/{id}/overlay/file       the stored picture (for the dashboard)
"""
from __future__ import annotations

from fastapi import Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select

from tryon.saas import catalog, overlay
from tryon.saas.api.dashboard._common import _tenant_scope, router
from tryon.saas.api.dashboard.products import _caps, _product_or_404
from tryon.saas.deps import DashCtx, dash_ctx, dash_ctx_query, rate_limit
from tryon.saas.models import Asset, Product


def _image_of(s, tid: int, product_id: int) -> Asset | None:
    return s.scalar(select(Asset).where(Asset.tenant_id == tid, Asset.product_id == product_id, Asset.asset_type == "image")
                    .order_by(Asset.id.desc()))


def _answer(s, request: Request, tid: int, p: Product) -> dict:
    a_list = catalog.product_assets(s, tid, [p.id]).get(p.id, [])
    return catalog.product_json(p, a_list, _caps(request))


def _fail(exc: overlay.OverlayError):
    raise HTTPException(exc.status, str(exc)) from exc


@router.post("/products/{product_id}/overlay")
async def upload_overlay(product_id: int, request: Request, file: UploadFile = File(...), ctx: DashCtx = Depends(dash_ctx)) -> dict:
    rate_limit(request, "upload", str(ctx.tenant_id))
    data = await file.read(overlay.MAX_UPLOAD_BYTES + 1)
    try:
        webp, w, h = overlay.process_upload(data)
    except overlay.OverlayError as exc:
        _fail(exc)
    storage = request.app.state.storage
    with _tenant_scope(request, ctx) as s:
        p = _product_or_404(s, ctx.tenant_id, product_id)
        old = _image_of(s, ctx.tenant_id, p.id)
        keep = overlay.placement_of(old) if old is not None and old.category_key == p.category_key else overlay.default_placement(p.category_key)
        if old is not None:
            s.delete(old)
            s.flush()
        path = storage.product_overlay_path(ctx.tenant_id, p.id)
        size = storage.save(path, webp)
        s.add(Asset(tenant_id=ctx.tenant_id, product_id=p.id, asset_type="image", name=(file.filename or "try-on image")[:255],
                    sku_hint=p.sku, source="upload", storage_path=path, size_bytes=size, status="ready", category_key=p.category_key,
                    slot="image", format="webp", meta={"width_px": w, "height_px": h, "placement": keep}))
        s.flush()
        return _answer(s, request, ctx.tenant_id, p)


@router.put("/products/{product_id}/overlay/placement")
def save_placement(product_id: int, body: dict, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        p = _product_or_404(s, ctx.tenant_id, product_id)
        img = _image_of(s, ctx.tenant_id, p.id)
        if img is None:
            raise HTTPException(404, "This product has no try-on image yet.")
        try:
            placement = overlay.validate_placement(p.category_key, body.get("placement", body))
        except overlay.OverlayError as exc:
            _fail(exc)
        img.meta = {**(img.meta or {}), "placement": placement}
        img.category_key = p.category_key
        s.flush()
        return _answer(s, request, ctx.tenant_id, p)


@router.delete("/products/{product_id}/overlay")
def delete_overlay(product_id: int, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        p = _product_or_404(s, ctx.tenant_id, product_id)
        img = _image_of(s, ctx.tenant_id, p.id)
        if img is None:
            raise HTTPException(404, "This product has no try-on image.")
        request.app.state.storage.delete(img.storage_path)
        s.delete(img)
        s.flush()
        return _answer(s, request, ctx.tenant_id, p)


@router.get("/products/{product_id}/overlay/file")
def overlay_file(product_id: int, request: Request, ctx: DashCtx = Depends(dash_ctx_query)):
    with _tenant_scope(request, ctx) as s:
        img = _image_of(s, ctx.tenant_id, product_id)
        path = request.app.state.storage.read_path(img.storage_path) if img else None
    if path is None:
        raise HTTPException(404, "Try-on image not found.")
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "private, no-cache"})
