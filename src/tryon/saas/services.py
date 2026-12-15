"""Business logic: tenants, store connection, product synchronisation, 3D assets, analytics."""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tryon.saas import security
from tryon.saas.db import Database
from tryon.saas.library import DemoLibrary
from tryon.saas.models import (
    ApiKey,
    Asset,
    ConnectedStore,
    Event,
    Product,
    ProductVariant,
    Tenant,
    TenantMember,
    User,
    WidgetSettings,
)
from tryon.saas.storage import LocalStorage
from tryon.saas.sync_logic import (
    SyncError,
    changed_fields,
    fetch_feed_model,
    normalize_product,
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


# ═══ tenants ══════════════════════════════════════════════════════════════
def slugify(text_: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text_.lower()).strip("-")
    return slug[:60] or "retailer"


def create_tenant(s: Session, name: str, owner: User | None = None) -> tuple[Tenant, str, str]:
    """A tenant with its first API key pair and default widget settings. Returns (tenant, public_key, secret_key).
    The secret key is only ever returned here (and when rotated): the database keeps its hash."""
    base = slugify(name)
    slug, n = base, 1
    while s.scalar(select(Tenant.id).where(Tenant.slug == slug)):
        n += 1
        slug = f"{base}-{n}"
    tenant = Tenant(public_id=security.new_tenant_public_id(), name=name.strip(), slug=slug, status="active")
    s.add(tenant)
    s.flush()
    public, secret = security.new_public_key(), security.new_secret_key()
    s.add(ApiKey(tenant_id=tenant.id, label="Default", public_key=public, secret_prefix=secret[:12], secret_hash=security.hash_secret(secret)))
    s.add(WidgetSettings(tenant_id=tenant.id, settings_json={"theme": "light", "radius": "soft"}))
    if owner is not None:
        s.add(TenantMember(tenant_id=tenant.id, user_id=owner.id, role="owner"))
    s.flush()
    return tenant, public, secret


def rotate_secret(s: Session, tenant_id: int) -> str:
    key = s.scalar(select(ApiKey).where(ApiKey.tenant_id == tenant_id, ApiKey.status == "active").order_by(ApiKey.id))
    secret = security.new_secret_key()
    key.secret_prefix, key.secret_hash, key.rotated_at = secret[:12], security.hash_secret(secret), utcnow()
    return secret


# ═══ connected store ══════════════════════════════════════════════════════
def clean_store_url(value: str) -> str:
    v = (value or "").strip()
    if "://" not in v:
        v = "http://" + v
    p = urlparse(v)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("Enter the full address of the website, for example http://localhost:3000")
    return f"{p.scheme}://{p.netloc}"


def catalog_url(store: ConnectedStore) -> str:
    return urljoin(store.store_url.rstrip("/") + "/", (store.catalog_path or "/api/integration/products").lstrip("/"))


def fetch_catalog(store: ConnectedStore, timeout: float = 15.0) -> list[dict]:
    """Pull the retailer's catalogue from its integration endpoint (the retailer owns the data; we only read it)."""
    url = catalog_url(store)
    headers = {"Accept": "application/json", "User-Agent": "TryOn-Sync/1.0"}
    if store.sync_token:
        headers["Authorization"] = f"Bearer {store.sync_token}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as res:
            body = res.read(8 * 1024 * 1024 + 1)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise SyncError(f"{store.store_name} rejected the integration token (HTTP {exc.code}). Check the token you entered.") from exc
        if exc.code == 404:
            raise SyncError(f"Nothing found at {url} (HTTP 404). Check the catalogue path.") from exc
        raise SyncError(f"{store.store_name} answered with HTTP {exc.code} at {url}.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SyncError(f"Could not reach {store.store_url}. Is the website running? ({getattr(exc, 'reason', exc)})") from exc
    if len(body) > 8 * 1024 * 1024:
        raise SyncError("The catalogue is larger than 8 MB.")
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise SyncError(f"{url} did not return JSON.") from exc
    products = data.get("products") if isinstance(data, dict) else data
    if not isinstance(products, list):
        raise SyncError('The catalogue must be a JSON list, or an object with a "products" list.')
    return products


# ═══ product synchronisation ══════════════════════════════════════════════
def sync_products(db: Database, tenant_id: int, incoming: list[dict], *, library: DemoLibrary, storage: LocalStorage,
                  automatch: bool = True, full: bool = True, settings=None, store_url: str | None = None) -> dict:
    """Create or update the tenant's products from the retailer's data. Never creates duplicates (external id and SKU are
    unique per tenant) and never touches 3D assets, widget settings or the `published` switch of existing products.
    New products are linked to a 3D model by SKU: first an unassigned model the tenant uploaded, then the demo library."""
    started = time.perf_counter()
    summary = {"received": len(incoming), "created": 0, "updated": 0, "unchanged": 0, "deactivated": 0,
               "models_matched": 0, "models_imported": 0, "errors": []}
    model_urls: dict[str, str] = {}
    image_urls: dict[str, str] = {}
    now = utcnow()
    clean, seen = [], set()
    for raw in incoming:
        try:
            row = normalize_product(raw)
        except ValueError as exc:
            summary["errors"].append(str(exc))
            continue
        if row["external_product_id"] in seen:
            summary["errors"].append(f"{row['sku']}: duplicate product id in the same synchronisation")
            continue
        seen.add(row["external_product_id"])
        clean.append(row)

    with db.tenant(tenant_id) as s:
        existing = {p.external_product_id: p for p in s.scalars(select(Product).where(Product.tenant_id == tenant_id))}
        by_sku = {p.sku: p for p in existing.values()}
        new_ids: set[int] = set()
        for row in clean:
            variants = row.pop("variants")
            if (url := row.pop("model_url", "")):
                model_urls[row["sku"]] = url
            if (url := row.pop("overlay_image_url", "")):
                image_urls[row["sku"]] = url
            product = existing.get(row["external_product_id"])
            clash = by_sku.get(row["sku"])
            if clash is not None and clash is not product:
                summary["errors"].append(f"{row['sku']}: another product already uses this SKU")
                continue
            if product is None:
                product = Product(tenant_id=tenant_id, published=True, last_synced_at=now, **row)
                s.add(product)
                s.flush()
                existing[row["external_product_id"]] = product
                by_sku[product.sku] = product
                new_ids.add(product.id)
                summary["created"] += 1
            else:
                diff = changed_fields(product, row)
                if diff:
                    for f in diff:
                        setattr(product, f, row[f])
                    product.updated_at = now
                    summary["updated"] += 1
                else:
                    summary["unchanged"] += 1
                product.last_synced_at = now
            _sync_variants(s, tenant_id, product, variants)
        if full:
            for p in existing.values():
                if p.external_product_id not in seen and p.status != "inactive":
                    p.status = "inactive"
                    summary["deactivated"] += 1
        s.flush()
        summary["models_matched"] = match_assets(s, tenant_id, storage=storage, library=library,
                                                 library_for=new_ids if automatch else set())
        total = s.scalar(select(func.count()).select_from(Product).where(Product.tenant_id == tenant_id))
        with_model = s.scalar(select(func.count()).select_from(Asset).where(
            Asset.tenant_id == tenant_id, Asset.product_id.is_not(None), Asset.status == "ready"))
        summary.update(total_products=total, products_with_models=with_model, without_model=total - with_model)
    if model_urls:
        if settings is None or not store_url:
            summary["errors"].append("model_url is only imported when your website is connected in TryOn (Website integration).")
        else:
            imported = import_feed_models(db, tenant_id, model_urls, settings=settings, storage=storage, store_url=store_url,
                                          errors=summary["errors"])
            summary["models_imported"] = imported
            if imported:
                summary["products_with_models"] = min(summary["total_products"], summary["products_with_models"] + imported)
                summary["without_model"] = summary["total_products"] - summary["products_with_models"]
    if image_urls:
        if settings is None or not store_url:
            summary["errors"].append("overlay_image_url is only imported when your website is connected in TryOn (Website integration).")
        else:
            summary["images_imported"] = import_feed_images(db, tenant_id, image_urls, storage=storage, store_url=store_url,
                                                            errors=summary["errors"])
    summary["duration_ms"] = round((time.perf_counter() - started) * 1000)
    summary["synced_at"] = now.isoformat()
    return summary


MAX_FEED_MODELS = 200          # models downloaded in one synchronisation (the rest come with the next one)


def import_feed_models(db: Database, tenant_id: int, model_urls: dict[str, str], *, settings, storage: LocalStorage, store_url: str,
                       errors: list[str]) -> int:
    """Give products the 3D model their feed points to (model_url). A product's model is only replaced when it came from the
    feed itself and the address changed; models the merchant uploaded or picked in the dashboard are never overwritten."""
    from tryon.saas import ingest
    from tryon.saas.catalog import CatalogError
    todo: list[tuple[str, str]] = []
    with db.tenant(tenant_id) as s:
        products = {p.sku: p for p in s.scalars(select(Product).where(Product.tenant_id == tenant_id, Product.sku.in_(list(model_urls))))}
        assets = {}
        for a in s.scalars(select(Asset).where(Asset.tenant_id == tenant_id, Asset.product_id.in_([p.id for p in products.values()] or [0]))):
            assets.setdefault(a.product_id, []).append(a)
        for sku, url in model_urls.items():
            p = products.get(sku)
            if p is None:
                continue
            current = [a for a in assets.get(p.id, []) if a.status == "ready" and a.asset_type != "image"]
            full = urljoin(store_url.rstrip("/") + "/", url)
            if not current or all(a.source == "feed" and (a.meta or {}).get("source_url") != full for a in current):
                todo.append((sku, url))
    imported = 0
    limit = max(settings.max_glb_mb, settings.max_asset_upload_mb) * 1024 * 1024
    for sku, url in todo[:MAX_FEED_MODELS]:
        try:
            name, data, full = fetch_feed_model(url, store_url, limit)
        except SyncError as exc:
            errors.append(f"{sku}: 3D model not imported: {exc}")
            continue
        try:
            with db.tenant(tenant_id) as s:
                p = s.scalar(select(Product).where(Product.tenant_id == tenant_id, Product.sku == sku))
                asset = ingest.ingest(s, tenant_id, settings=settings, storage=storage, files={name: data}, category=p.category_key,
                                      unit=None, product=p, slot=None, name=f"{p.name} (from your website)", sku_hint=sku)
                asset.source = "feed"
                asset.meta = {**(asset.meta or {}), "source_url": full}
            imported += 1
        except CatalogError as exc:
            errors.append(f"{sku}: 3D model not imported: {exc}")
    if len(todo) > MAX_FEED_MODELS:
        errors.append(f"{len(todo) - MAX_FEED_MODELS} more 3D models will be imported by the next synchronisation.")
    return imported


def import_feed_images(db: Database, tenant_id: int, image_urls: dict[str, str], *, storage: LocalStorage, store_url: str,
                       errors: list[str]) -> int:
    """3.2: give products the try-on image their feed points to (overlay_image_url). Like models, an image is only replaced
    when it came from the feed and the address changed; a picture the merchant uploaded is never overwritten."""
    from tryon.saas import overlay
    todo: list[str] = []
    with db.tenant(tenant_id) as s:
        products = {p.sku: p for p in s.scalars(select(Product).where(Product.tenant_id == tenant_id, Product.sku.in_(list(image_urls))))}
        current = {a.product_id: a for a in s.scalars(select(Asset).where(
            Asset.tenant_id == tenant_id, Asset.asset_type == "image", Asset.product_id.in_([p.id for p in products.values()] or [0])))}
        for sku, url in image_urls.items():
            p = products.get(sku)
            if p is None:
                continue
            a = current.get(p.id)
            full = urljoin(store_url.rstrip("/") + "/", url)
            if a is None or a.source == "feed" and (a.meta or {}).get("source_url") != full:
                todo.append(sku)
    imported = 0
    for sku in todo[:MAX_FEED_MODELS]:
        try:
            _name, data, full = fetch_feed_model(image_urls[sku], store_url, overlay.MAX_UPLOAD_BYTES, kind="image")
            webp, w, h = overlay.process_upload(data)
        except (SyncError, overlay.OverlayError) as exc:
            errors.append(f"{sku}: try-on image not imported: {exc}")
            continue
        with db.tenant(tenant_id) as s:
            p = s.scalar(select(Product).where(Product.tenant_id == tenant_id, Product.sku == sku))
            old = s.scalar(select(Asset).where(Asset.tenant_id == tenant_id, Asset.product_id == p.id, Asset.asset_type == "image"))
            placement = overlay.placement_of(old) if old is not None and old.category_key == p.category_key else overlay.default_placement(p.category_key)
            if old is not None:
                s.delete(old)
                s.flush()
            path = storage.product_overlay_path(tenant_id, p.id)
            size = storage.save(path, webp)
            s.add(Asset(tenant_id=tenant_id, product_id=p.id, asset_type="image", name=f"{p.name} (from your website)"[:255],
                        sku_hint=sku, source="feed", storage_path=path, size_bytes=size, status="ready", category_key=p.category_key,
                        slot="image", format="webp",
                        meta={"width_px": w, "height_px": h, "placement": placement, "source_url": full}))
        imported += 1
    if len(todo) > MAX_FEED_MODELS:
        errors.append(f"{len(todo) - MAX_FEED_MODELS} more try-on images will be imported by the next synchronisation.")
    return imported


def _sync_variants(s: Session, tenant_id: int, product: Product, variants: list[dict]) -> None:
    have = {v.external_variant_id: v for v in s.scalars(select(ProductVariant).where(ProductVariant.product_id == product.id))}
    keep = set()
    for v in variants:
        keep.add(v["external_variant_id"])
        row = have.get(v["external_variant_id"])
        if row is None:
            s.add(ProductVariant(tenant_id=tenant_id, product_id=product.id, **v))
        else:
            row.color, row.sku = v["color"], v["sku"]
    for vid, row in have.items():
        if vid not in keep:
            s.delete(row)


def match_assets(s: Session, tenant_id: int, *, storage: LocalStorage, library: DemoLibrary, library_for: set[int]) -> int:
    """Give products without a 3D model one, matched by SKU. Products that already have a model are never touched.
    An unassigned model the tenant uploaded (its SKU hint equals the product SKU) is linked for any product; the bundled
    demo library is only used for products that are new in this synchronisation, so removing a model stays removed."""
    linked = {a.product_id for a in s.scalars(select(Asset).where(Asset.tenant_id == tenant_id, Asset.product_id.is_not(None),
                                                               Asset.asset_type != "image"))}
    loose = {a.sku_hint.upper(): a for a in s.scalars(select(Asset).where(
        Asset.tenant_id == tenant_id, Asset.product_id.is_(None), Asset.sku_hint != "")) if a.sku_hint}
    matched = 0
    for p in s.scalars(select(Product).where(Product.tenant_id == tenant_id).order_by(Product.id)):
        if p.id in linked:
            continue
        sku = p.sku.upper()
        asset = loose.get(sku)
        if asset is not None:
            assign_asset(s, tenant_id, asset, p, storage)
            matched += 1
        elif p.id in library_for and library.path(sku) and (library.get(sku) or {}).get("category", "sunglasses") == p.category_key:
            add_library_asset(s, tenant_id, p, library, storage)
            matched += 1
    return matched


# ═══ 3D assets ════════════════════════════════════════════════════════════
def _asset_url(a: Asset) -> str:
    return f"/api/v1/dashboard/assets/{a.id}/file"


def assign_asset(s: Session, tenant_id: int, asset: Asset, product: Product, storage: LocalStorage) -> None:
    """Link an asset to a product (replacing that product's current model) and move its file into the product folder."""
    if product.tenant_id != tenant_id or asset.tenant_id != tenant_id:
        raise PermissionError("wrong tenant")
    from tryon.platform import categories as _cats
    slot = asset.slot if asset.slot in _cats.get(product.category_key).slots else _cats.get(product.category_key).slots[0]
    for old in s.scalars(select(Asset).where(Asset.tenant_id == tenant_id, Asset.product_id == product.id, Asset.slot == slot,
                                            Asset.asset_type != "image", Asset.id != asset.id)).all():
        storage.delete(old.storage_path)
        s.delete(old)
    s.flush()
    new_path = storage.product_model_path(tenant_id, product.id, slot)
    storage.move(asset.storage_path, new_path)
    asset.storage_path, asset.product_id, asset.slot = new_path, product.id, slot
    asset.category_key = asset.category_key or product.category_key
    if not asset.sku_hint:
        asset.sku_hint = product.sku
    s.flush()


def add_library_asset(s: Session, tenant_id: int, product: Product, library: DemoLibrary, storage: LocalStorage) -> Asset:
    """Link a product to the demo model that has the same SKU."""
    return add_library_model_by_sku(s, tenant_id, product.sku, product, library, storage)


def add_library_model_by_sku(s: Session, tenant_id: int, library_sku: str, product: Product, library: DemoLibrary, storage: LocalStorage) -> Asset:
    """Assign a specific demo model (its SKU may differ from the product's SKU)."""
    from tryon.platform import categories as _cats
    from tryon.platform import tracking as _tracking
    from tryon.saas.models import TrackingConfig
    item, src = library.get(library_sku), library.path(library_sku)
    if not item or not src:
        raise ValueError("That demo model does not exist.")
    category = item.get("category", "sunglasses")
    if category != (product.category_key or "sunglasses"):
        raise ValueError(f"That demo model is {_cats.get(category).label.lower()}; the product is "
                         f"{_cats.get(product.category_key).label.lower()}.")
    slot = _cats.get(category).slots[0]
    for old in s.scalars(select(Asset).where(Asset.tenant_id == tenant_id, Asset.product_id == product.id,
                                            Asset.asset_type != "image")).all():
        storage.delete(old.storage_path)
        s.delete(old)
    s.flush()
    path = storage.product_model_path(tenant_id, product.id, slot)
    size = storage.copy_in(path, src)
    asset = Asset(tenant_id=tenant_id, product_id=product.id, asset_type="glb", name=item["name"], sku_hint=product.sku,
                  source="demo_library", storage_path=path, size_bytes=size, status="ready", category_key=category, slot=slot,
                  meta={"library_sku": item["sku"], "frame_width_mm": item.get("frame_width_mm"), "triangles": item.get("triangles"),
                        "frame_shape": item.get("frame_shape")})
    s.add(asset)
    s.flush()
    asset.file_url = _asset_url(asset)
    if item.get("tracking"):                         # the demo model's own placement becomes the product's configuration
        cfg = _tracking.validate(item["tracking"], category)
        row = s.scalar(select(TrackingConfig).where(TrackingConfig.tenant_id == tenant_id, TrackingConfig.product_id == product.id))
        if row is None:
            s.add(TrackingConfig(tenant_id=tenant_id, product_id=product.id, category_key=category, config=cfg, version=1))
        else:
            row.category_key, row.config, row.version = category, cfg, row.version + 1
        s.flush()
    return asset


def asset_json(a: Asset, product: Product | None = None) -> dict:
    return {"id": a.id, "name": a.name, "status": a.status, "status_message": a.status_message, "source": a.source,
            "sku_hint": a.sku_hint, "size_bytes": a.size_bytes, "meta": a.meta or {}, "created_at": iso(a.created_at),
            "category": a.category_key or "sunglasses", "slot": a.slot, "format": a.format, "validation": a.validation or None,
            "product_id": a.product_id, "product_sku": product.sku if product else None, "product_name": product.name if product else None}


# ═══ events & analytics ═══════════════════════════════════════════════════
EVENT_TYPES = {"widget_opened", "photo_analyzed", "live_started", "product_switched", "snapshot_saved", "widget_closed", "analysis_failed"}


def record_event(db: Database, tenant_id: int, event_type: str, *, session_id: str = "", sku: str = "", origin: str = "", meta: dict | None = None) -> None:
    with db.tenant(tenant_id) as s:
        pid = s.scalar(select(Product.id).where(Product.tenant_id == tenant_id, Product.sku == sku)) if sku else None
        s.add(Event(tenant_id=tenant_id, session_id=session_id[:64], product_id=pid, sku=sku[:80], event_type=event_type,
                    origin=origin[:255], meta=meta))


def analytics(s: Session, tenant_id: int, days: int = 14) -> dict:
    since = utcnow() - timedelta(days=days)
    base = Event.tenant_id == tenant_id
    totals = dict(s.execute(select(Event.event_type, func.count()).where(base).group_by(Event.event_type)).all())
    sessions = s.scalar(select(func.count(func.distinct(Event.session_id))).where(base, Event.event_type == "widget_opened")) or 0
    day = func.date_trunc("day", Event.created_at)
    per_day = {r[0].date().isoformat(): r[1] for r in s.execute(
        select(day, func.count(func.distinct(Event.session_id))).where(base, Event.event_type == "widget_opened", Event.created_at >= since)
        .group_by(day)).all()}
    series = [{"date": (since + timedelta(days=i + 1)).date().isoformat()} for i in range(days)]
    for point in series:
        point["sessions"] = per_day.get(point["date"], 0)
    top = s.execute(select(Event.sku, func.count()).where(base, Event.event_type == "widget_opened", Event.sku != "")
                    .group_by(Event.sku).order_by(func.count().desc()).limit(6)).all()
    names = dict(s.execute(select(Product.sku, Product.name).where(Product.tenant_id == tenant_id)).all())
    recent = s.scalars(select(Event).where(base).order_by(Event.id.desc()).limit(15)).all()
    return {
        "sessions": sessions, "photos_analyzed": totals.get("photo_analyzed", 0), "live_sessions": totals.get("live_started", 0),
        "product_switches": totals.get("product_switched", 0), "snapshots": totals.get("snapshot_saved", 0),
        "series": series, "top_products": [{"sku": k, "name": names.get(k, k), "opens": v} for k, v in top],
        "recent": [{"type": e.event_type, "sku": e.sku, "name": names.get(e.sku, ""), "origin": e.origin, "at": iso(e.created_at)} for e in recent],
    }
