"""Retailer dashboard API. Every route resolves the tenant from the signed-in user's token (dash_ctx)."""
from __future__ import annotations

import re
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from tryon.models3d.importer import ImportError_, import_model
from tryon.saas import services
from tryon.saas.deps import DashCtx, dash_ctx, dash_ctx_query, database
from tryon.saas.domains import normalize_domain
from tryon.saas.models import (
    AllowedDomain,
    ApiKey,
    Asset,
    ConnectedStore,
    Event,
    Product,
    ProductVariant,
    Tenant,
    WidgetSettings,
)
from tryon.saas.sync_logic import SyncError

router = APIRouter(prefix="/api/v1/dashboard", tags=["dashboard"])
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
now = services.utcnow


def _tenant_scope(request: Request, ctx: DashCtx):
    return database(request).tenant(ctx.tenant_id)


def _store(s, tenant_id: int) -> ConnectedStore | None:
    return s.scalar(select(ConnectedStore).where(ConnectedStore.tenant_id == tenant_id))


def _store_json(st: ConnectedStore | None) -> dict | None:
    if st is None:
        return None
    return {"store_name": st.store_name, "store_url": st.store_url, "integration_type": st.integration_type,
            "catalog_path": st.catalog_path, "catalog_url": services.catalog_url(st), "has_token": bool(st.sync_token),
            "token_hint": ("…" + st.sync_token[-4:]) if len(st.sync_token) > 6 else "", "status": st.status,
            "last_error": st.last_error, "last_synced_at": services.iso(st.last_synced_at), "last_sync_summary": st.last_sync_summary,
            "sdk_last_seen_at": services.iso(st.sdk_last_seen_at)}


# ═══ overview & onboarding status ═════════════════════════════════════════
def _counts(s, tid: int) -> dict:
    total = s.scalar(select(func.count()).select_from(Product).where(Product.tenant_id == tid)) or 0
    active = s.scalar(select(func.count()).select_from(Product).where(Product.tenant_id == tid, Product.status == "active")) or 0
    with_model = s.scalar(select(func.count()).select_from(Asset).where(
        Asset.tenant_id == tid, Asset.product_id.is_not(None), Asset.status == "ready")) or 0
    sessions = s.scalar(select(func.count(func.distinct(Event.session_id))).where(Event.tenant_id == tid, Event.event_type == "widget_opened")) or 0
    return {"products": total, "active_products": active, "with_model": with_model, "without_model": max(total - with_model, 0), "sessions": sessions}


@router.get("/overview")
def overview(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        store = _store(s, ctx.tenant_id)
        feed = []
        if store:
            feed.append({"at": services.iso(store.created_at), "text": f"Connected {store.store_name} ({store.store_url})"})
            if store.last_synced_at:
                sm = store.last_sync_summary or {}
                feed.append({"at": services.iso(store.last_synced_at), "text": f"Synchronised products: {sm.get('created', 0)} new, "
                             f"{sm.get('updated', 0)} updated, {sm.get('models_matched', 0)} linked to 3D models"})
        for a in s.scalars(select(Asset).where(Asset.tenant_id == ctx.tenant_id).order_by(Asset.id.desc()).limit(5)):
            feed.append({"at": services.iso(a.created_at), "text": f"3D model {a.name or a.sku_hint or a.id} added ({'demo library' if a.source == 'demo_library' else 'uploaded'})"})
        for e in s.scalars(select(Event).where(Event.tenant_id == ctx.tenant_id, Event.event_type == "widget_opened").order_by(Event.id.desc()).limit(5)):
            feed.append({"at": services.iso(e.created_at), "text": f"A customer opened the try-on for {e.sku or 'a product'}"})
        feed.sort(key=lambda x: x["at"] or "", reverse=True)
        return {"tenant": {"id": ctx.tenant_id, "public_id": ctx.tenant_public_id, "name": ctx.tenant_name},
                "store": _store_json(store), "counts": _counts(s, ctx.tenant_id), "activity": feed[:8]}


@router.get("/status")
def connection_status(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """The onboarding checklist the retailer works through (also the 'connection status' on the integration page)."""
    with _tenant_scope(request, ctx) as s:
        store = _store(s, ctx.tenant_id)
        domains = s.scalar(select(func.count()).select_from(AllowedDomain).where(AllowedDomain.tenant_id == ctx.tenant_id, AllowedDomain.status == "active")) or 0
        c = _counts(s, ctx.tenant_id)
        opened = s.scalar(select(func.count()).select_from(Event).where(Event.tenant_id == ctx.tenant_id, Event.event_type == "widget_opened")) or 0
        steps = [
            {"key": "store", "label": "Connect your website", "done": store is not None},
            {"key": "sync", "label": "Synchronise products", "done": bool(store and store.last_synced_at)},
            {"key": "models", "label": "Add 3D models", "done": c["with_model"] > 0},
            {"key": "script", "label": "Install the script on your website", "done": bool(store and store.sdk_last_seen_at)},
            {"key": "tryon", "label": "Run a try-on from your website", "done": opened > 0},
        ]
        return {"steps": steps, "domains": domains, "store_status": store.status if store else "not_connected",
                "sdk_last_seen_at": services.iso(store.sdk_last_seen_at) if store else None}


# ═══ store connection & synchronisation ═══════════════════════════════════
class StoreBody(BaseModel):
    store_name: str = Field(min_length=1, max_length=160)
    store_url: str = Field(min_length=3, max_length=500)
    catalog_path: str = Field("/api/integration/products", max_length=300)
    sync_token: str | None = Field(None, max_length=255, description="Bearer token the website expects. Omit to keep the saved one.")


@router.get("/store")
def get_store(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        return {"store": _store_json(_store(s, ctx.tenant_id))}


@router.put("/store")
def save_store(body: StoreBody, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Connect (or update) the retailer's website. Its address also becomes an allowed domain for the widget."""
    try:
        url = services.clean_store_url(body.store_url)
        domain = normalize_domain(url)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    path = "/" + body.catalog_path.strip().lstrip("/")
    with _tenant_scope(request, ctx) as s:
        st = _store(s, ctx.tenant_id)
        if st is None:
            st = ConnectedStore(tenant_id=ctx.tenant_id, store_name=body.store_name.strip(), store_url=url, catalog_path=path,
                                sync_token=body.sync_token or "", status="pending")
            s.add(st)
        else:
            st.store_name, st.store_url, st.catalog_path = body.store_name.strip(), url, path
            if body.sync_token is not None and body.sync_token != "":
                st.sync_token = body.sync_token
            st.status, st.last_error = "pending", None
        if not s.scalar(select(AllowedDomain.id).where(AllowedDomain.tenant_id == ctx.tenant_id, AllowedDomain.domain == domain)):
            s.add(AllowedDomain(tenant_id=ctx.tenant_id, domain=domain, status="active"))
        s.flush()
        return {"store": _store_json(st), "allowed_domain": domain}


@router.post("/store/test")
def test_store(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Check that TryOn can read the website's product feed (does not change any product)."""
    with _tenant_scope(request, ctx) as s:
        st = _store(s, ctx.tenant_id)
        if st is None:
            raise HTTPException(409, "Connect your website first.")
        try:
            products = services.fetch_catalog(st)
        except SyncError as exc:
            st.status, st.last_error = "error", str(exc)
            return {"ok": False, "message": str(exc), "url": services.catalog_url(st)}
        st.status, st.last_error = "connected", None
        return {"ok": True, "url": services.catalog_url(st), "count": len(products),
                "sample": [str(p.get("name", p.get("title", "?"))) for p in products[:4] if isinstance(p, dict)]}


@router.post("/sync")
def sync_now(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """'Sync Products': read the website's catalogue and create/update this tenant's products."""
    app = request.app
    with _tenant_scope(request, ctx) as s:
        st = _store(s, ctx.tenant_id)
        if st is None:
            raise HTTPException(409, "Connect your website first (Website integration).")
        store_copy = ConnectedStore(store_name=st.store_name, store_url=st.store_url, catalog_path=st.catalog_path, sync_token=st.sync_token)
    try:
        incoming = services.fetch_catalog(store_copy)
    except SyncError as exc:
        with _tenant_scope(request, ctx) as s:
            st = _store(s, ctx.tenant_id)
            st.status, st.last_error = "error", str(exc)
        raise HTTPException(502, str(exc)) from exc
    summary = services.sync_products(database(request), ctx.tenant_id, incoming, library=app.state.library, storage=app.state.storage,
                                     automatch=app.state.settings.demo_library_automatch, full=True)
    with _tenant_scope(request, ctx) as s:
        st = _store(s, ctx.tenant_id)
        st.status, st.last_error, st.last_synced_at, st.last_sync_summary = "connected", None, now(), summary
    return summary


# ═══ products ═════════════════════════════════════════════════════════════
def _product_rows(s, tid: int, q: str = "") -> list[dict]:
    stmt = select(Product, Asset).outerjoin(Asset, Asset.product_id == Product.id).where(Product.tenant_id == tid).order_by(Product.name)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(func.lower(Product.name).like(like) | func.lower(Product.sku).like(like))
    variants: dict[int, list] = {}
    for v in s.scalars(select(ProductVariant).where(ProductVariant.tenant_id == tid)):
        variants.setdefault(v.product_id, []).append({"color": v.color, "sku": v.sku})
    out = []
    for p, a in s.execute(stmt).all():
        out.append({"id": p.id, "sku": p.sku, "external_id": p.external_product_id, "name": p.name, "description": p.description,
                    "price": float(p.price) if p.price is not None else None, "currency": p.currency, "image_url": p.image_url,
                    "category": p.category, "status": p.status, "published": p.published, "last_synced_at": services.iso(p.last_synced_at),
                    "variants": variants.get(p.id, []),
                    "model": None if a is None else {"asset_id": a.id, "status": a.status, "source": a.source, "size_bytes": a.size_bytes, "name": a.name}})
    return out


@router.get("/products")
def list_products(request: Request, q: str = "", ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        return {"items": _product_rows(s, ctx.tenant_id, q.strip())}


class ProductPatch(BaseModel):
    published: bool | None = None


@router.patch("/products/{product_id}")
def patch_product(product_id: int, body: ProductPatch, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Only TryOn-owned settings can be changed here. Name, price and images come from the retailer's website."""
    with _tenant_scope(request, ctx) as s:
        p = s.scalar(select(Product).where(Product.id == product_id, Product.tenant_id == ctx.tenant_id))
        if p is None:
            raise HTTPException(404, "Product not found.")
        if body.published is not None:
            p.published = body.published
        return {"id": p.id, "published": p.published}


# ═══ 3D assets ════════════════════════════════════════════════════════════
@router.get("/assets")
def list_assets(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        products = {p.id: p for p in s.scalars(select(Product).where(Product.tenant_id == ctx.tenant_id))}
        assets = s.scalars(select(Asset).where(Asset.tenant_id == ctx.tenant_id).order_by(Asset.id.desc())).all()
        return {"items": [services.asset_json(a, products.get(a.product_id)) for a in assets],
                "unassigned_products": [{"id": p.id, "sku": p.sku, "name": p.name} for p in products.values()
                                        if p.id not in {a.product_id for a in assets}]}


@router.post("/assets")
def upload_asset(request: Request, file: UploadFile = File(...), product_id: int | None = Form(None), sku_hint: str = Form(""),
                 unit: str = Form("m"), ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Upload a .glb. It is normalised to TryOn's convention (metres, centred on the bridge, front facing +z) and stored in the
    tenant's own folder. Link it to a product now, or leave it unassigned: the next synchronisation links it by SKU."""
    app = request.app
    settings, storage = app.state.settings, app.state.storage
    if unit not in ("m", "cm", "mm"):
        raise HTTPException(422, "unit must be m, cm or mm.")
    name = Path(file.filename or "model.glb").name
    if not name.lower().endswith(".glb"):
        raise HTTPException(422, "Upload a binary glTF file (.glb).")
    limit = settings.max_glb_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"That model is larger than {settings.max_glb_mb} MB.")
    if data[:4] != b"glTF":
        raise HTTPException(422, "That file is not a valid .glb (binary glTF) model.")
    stem = re.sub(r"[^A-Za-z0-9_-]", "", Path(name).stem)[:60] or "MODEL"
    hint = re.sub(r"[^A-Za-z0-9_-]", "", sku_hint)[:60] or stem
    token = uuid.uuid4().hex
    tmp_in, tmp_out = f"tmp/{token}.in.glb", f"tmp/{token}.glb"
    storage.save(tmp_in, data)
    try:
        try:
            rec = import_model(settings, storage.resolve(tmp_in), sku=hint, name=stem, frame_shape="rectangle", unit=unit,
                               out_file=storage.resolve(tmp_out), update_manifest=False)
        except ImportError_ as exc:
            raise HTTPException(422, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - a malformed file must not become a 500
            raise HTTPException(422, f"Could not read this model: {exc}") from exc
        with _tenant_scope(request, ctx) as s:
            product = None
            if product_id is not None:
                product = s.scalar(select(Product).where(Product.id == product_id, Product.tenant_id == ctx.tenant_id))
                if product is None:
                    raise HTTPException(404, "Product not found.")
            asset = Asset(tenant_id=ctx.tenant_id, product_id=None, asset_type="glb", name=stem, sku_hint=product.sku if product else hint,
                          source="upload", storage_path="pending", status="ready",
                          meta={"frame_width_mm": rec["frame_width_mm"], "triangles": rec["triangles"], "unit": unit, "original": name})
            s.add(asset)
            s.flush()
            path = storage.unassigned_path(ctx.tenant_id, asset.id)
            asset.size_bytes = storage.resolve(tmp_out).stat().st_size
            storage.move(tmp_out, path)
            asset.storage_path = path
            asset.file_url = f"/api/v1/dashboard/assets/{asset.id}/file"
            if product is not None:
                services.assign_asset(s, ctx.tenant_id, asset, product, storage)
            return services.asset_json(asset, product)
    finally:
        storage.delete(tmp_in)
        storage.delete(tmp_out)


class AssignBody(BaseModel):
    product_id: int


@router.post("/assets/{asset_id}/assign")
def assign_asset(asset_id: int, body: AssignBody, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        asset = s.scalar(select(Asset).where(Asset.id == asset_id, Asset.tenant_id == ctx.tenant_id))
        product = s.scalar(select(Product).where(Product.id == body.product_id, Product.tenant_id == ctx.tenant_id))
        if asset is None or product is None:
            raise HTTPException(404, "Model or product not found.")
        services.assign_asset(s, ctx.tenant_id, asset, product, request.app.state.storage)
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
def library(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    lib = request.app.state.library
    with _tenant_scope(request, ctx) as s:
        used = {}
        for a in s.scalars(select(Asset).where(Asset.tenant_id == ctx.tenant_id, Asset.product_id.is_not(None))):
            if (a.meta or {}).get("library_sku"):
                used.setdefault(a.meta["library_sku"], []).append(a.product_id)
    return {"items": [{**i, "thumb_url": f"/media/{i['thumb']}" if i.get("thumb") else None, "used_by": len(used.get(i["sku"], []))} for i in lib.listing()]}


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
            raise HTTPException(404, str(exc)) from exc
        return services.asset_json(asset, product)


# ═══ widget customisation ═════════════════════════════════════════════════
class WidgetBody(BaseModel):
    primary_color: str
    secondary_color: str
    button_text: str = Field(min_length=1, max_length=40)
    logo_url: str = Field("", max_length=1000)
    language: str = "en"
    theme: str = "light"
    radius: str = "soft"


def _widget_json(w: WidgetSettings) -> dict:
    extra = w.settings_json or {}
    return {"primary_color": w.primary_color, "secondary_color": w.secondary_color, "logo_url": w.logo_url,
            "button_text": w.button_text, "language": w.language, "theme": extra.get("theme", "light"), "radius": extra.get("radius", "soft")}


@router.get("/widget")
def get_widget(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        w = s.scalar(select(WidgetSettings).where(WidgetSettings.tenant_id == ctx.tenant_id))
        return {"settings": _widget_json(w), "tenant_name": ctx.tenant_name}


@router.put("/widget")
def put_widget(body: WidgetBody, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    if not (HEX.match(body.primary_color) and HEX.match(body.secondary_color)):
        raise HTTPException(422, "Colours must look like #1a2b3c.")
    if body.theme not in ("light", "dark") or body.radius not in ("sharp", "soft", "round"):
        raise HTTPException(422, "Unknown appearance option.")
    if body.language not in ("en",):
        raise HTTPException(422, "Only English is available for now.")
    logo = body.logo_url.strip()
    if logo and not re.match(r"^(https?://|/brand/)", logo):
        raise HTTPException(422, "The logo address must start with http://, https:// or be an uploaded logo.")
    with _tenant_scope(request, ctx) as s:
        w = s.scalar(select(WidgetSettings).where(WidgetSettings.tenant_id == ctx.tenant_id))
        w.primary_color, w.secondary_color, w.button_text = body.primary_color.lower(), body.secondary_color.lower(), body.button_text.strip()
        w.logo_url, w.language = logo, body.language
        w.settings_json = {"theme": body.theme, "radius": body.radius}
        return {"settings": _widget_json(w)}


@router.post("/widget/logo")
def upload_logo(request: Request, file: UploadFile = File(...), ctx: DashCtx = Depends(dash_ctx)) -> dict:
    ext = Path(file.filename or "").suffix.lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".svg"):
        raise HTTPException(422, "Upload a PNG, JPG, WebP or SVG logo.")
    data = file.file.read(512 * 1024 + 1)
    if len(data) > 512 * 1024:
        raise HTTPException(413, "The logo must be smaller than 512 KB.")
    storage = request.app.state.storage
    with _tenant_scope(request, ctx) as s:
        for old in (".png", ".jpg", ".jpeg", ".webp", ".svg"):
            storage.delete(storage.logo_path(ctx.tenant_id, old))
        storage.save(storage.logo_path(ctx.tenant_id, ext), data)
        w = s.scalar(select(WidgetSettings).where(WidgetSettings.tenant_id == ctx.tenant_id))
        w.logo_url = f"/brand/{ctx.tenant_public_id}/logo{ext}?v={int(time.time())}"
        return {"settings": _widget_json(w)}


# ═══ integration: keys, domains, snippet ══════════════════════════════════
@router.get("/integration")
def integration(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    settings = request.app.state.settings
    with _tenant_scope(request, ctx) as s:
        key = s.scalar(select(ApiKey).where(ApiKey.tenant_id == ctx.tenant_id, ApiKey.status == "active").order_by(ApiKey.id))
        w = s.scalar(select(WidgetSettings).where(WidgetSettings.tenant_id == ctx.tenant_id))
        domains = s.scalars(select(AllowedDomain).where(AllowedDomain.tenant_id == ctx.tenant_id).order_by(AllowedDomain.id)).all()
        sample = s.scalar(select(Product.sku).join(Asset, Asset.product_id == Product.id).where(Product.tenant_id == ctx.tenant_id).order_by(Product.id).limit(1))
        base = settings.public_url
        script = f'<script\n  src="{base}/sdk/loader.js"\n  data-key="{key.public_key}"\n  async>\n</script>'
        button = f'<button data-tryon-sku="{sample or "YOUR-SKU"}">\n  {w.button_text}\n</button>'
        return {"public_key": key.public_key, "secret_prefix": key.secret_prefix, "rotated_at": services.iso(key.rotated_at),
                "base_url": base, "script_snippet": script, "button_snippet": button, "sample_sku": sample,
                "domains": [{"id": d.id, "domain": d.domain, "status": d.status} for d in domains]}


@router.post("/integration/rotate-secret")
def rotate_secret(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        return {"secret_key": services.rotate_secret(s, ctx.tenant_id)}


class DomainBody(BaseModel):
    domain: str = Field(min_length=1, max_length=255)


@router.post("/domains")
def add_domain(body: DomainBody, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    try:
        domain = normalize_domain(body.domain)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    with _tenant_scope(request, ctx) as s:
        if s.scalar(select(AllowedDomain.id).where(AllowedDomain.tenant_id == ctx.tenant_id, AllowedDomain.domain == domain)):
            raise HTTPException(409, "That domain is already allowed.")
        d = AllowedDomain(tenant_id=ctx.tenant_id, domain=domain, status="active")
        s.add(d)
        s.flush()
        return {"id": d.id, "domain": d.domain, "status": d.status}


@router.delete("/domains/{domain_id}")
def remove_domain(domain_id: int, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        d = s.scalar(select(AllowedDomain).where(AllowedDomain.id == domain_id, AllowedDomain.tenant_id == ctx.tenant_id))
        if d is None:
            raise HTTPException(404, "Domain not found.")
        s.delete(d)
        return {"deleted": domain_id}


# ═══ analytics & settings ═════════════════════════════════════════════════
@router.get("/analytics")
def analytics(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        return services.analytics(s, ctx.tenant_id)


class SettingsBody(BaseModel):
    name: str = Field(min_length=2, max_length=160)


@router.get("/settings")
def get_settings(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with database(request).system() as s:
        t = s.get(Tenant, ctx.tenant_id)
        return {"tenant": {"id": t.id, "public_id": t.public_id, "name": t.name, "slug": t.slug, "status": t.status, "created_at": services.iso(t.created_at)},
                "user": {"email": ctx.email, "name": ctx.name, "role": ctx.role}, "storage_dir": str(request.app.state.settings.storage_dir)}


@router.put("/settings")
def put_settings(body: SettingsBody, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with database(request).system() as s:
        t = s.get(Tenant, ctx.tenant_id)
        t.name = body.name.strip()
        return {"tenant": {"name": t.name}}
