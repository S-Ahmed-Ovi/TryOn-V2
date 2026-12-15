"""Multi-category product catalogue: manual products, categories, 3D models per slot, tracking configurations, try-on
readiness, try-on sessions and analytics. Used by the dashboard, the SDK/public API, the widget and the server-to-server
integration API, so the same rules apply whichever way a merchant works.

Every function takes the tenant id explicitly and filters by it (and the session is a tenant session with row-level security
when available), so one merchant can never read or change another's rows.
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import Numeric, func, select
from sqlalchemy.orm import Session

from tryon.platform import assets as asset_intake
from tryon.platform import categories, tracking, useragent
from tryon.saas import overlay
from tryon.saas.models import (
    Asset,
    Event,
    Product,
    ProductImage,
    TrackingConfig,
    TryOnSession,
)
from tryon.saas.services import iso, utcnow

SKU_RE = re.compile(r"^[A-Za-z0-9._\-]{1,80}$")
SLOT_RE = re.compile(r"^(main|pair|left|right)$")


class CatalogError(ValueError):
    """A request the merchant can fix; `status` is the HTTP status to answer with."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Capabilities:
    """Which trackers this server can run right now (face model loaded, pose model present)."""
    face: bool
    pose: bool

    def tracker_ok(self, category_key: str) -> bool:
        return self.face if categories.get(category_key).tracker == "face" else self.pose


# ═══ products ═════════════════════════════════════════════════════════════
def _clean_text(v: Any, limit: int) -> str:
    return ("" if v is None else str(v)).strip()[:limit]


def _price(v: Any) -> Decimal | None:
    if v in (None, ""):
        return None
    try:
        d = Decimal(str(v)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError) as exc:
        raise CatalogError("price must be a number.") from exc
    if d < 0 or d > Decimal("99999999"):
        raise CatalogError("price is out of range.")
    return d


def _url(v: Any, field: str) -> str:
    u = _clean_text(v, 1000)
    if u and not re.match(r"^https?://[^\s]+$", u):
        raise CatalogError(f"{field} must be an http(s) address.")
    return u


MANUAL_FIELDS = ("sku", "name", "description", "price", "currency", "image_url", "product_url", "status")
TRYON_FIELDS = ("category_key", "published", "attributes", "tryon_mode")
TRYON_MODES = ("auto", "model", "image")


def create_product(s: Session, tenant_id: int, data: dict, *, source: str = "manual") -> Product:
    sku = _clean_text(data.get("sku"), 80)
    if not SKU_RE.match(sku):
        raise CatalogError("The product ID (SKU) may only contain letters, digits, '.', '_' and '-' (1-80 characters).")
    name = _clean_text(data.get("name"), 255)
    if not name:
        raise CatalogError("Give the product a name.")
    cat = data.get("category_key") or data.get("category") or ""
    if not categories.is_valid(cat):
        raise CatalogError(f"Choose a category: {', '.join(categories.CATEGORIES)}.")
    external = _clean_text(data.get("external_id"), 120) or sku
    if s.scalar(select(Product.id).where(Product.tenant_id == tenant_id, (Product.sku == sku) | (Product.external_product_id == external))):
        raise CatalogError(f"A product with the ID '{sku}' already exists.", 409)
    status = data.get("status", "active")
    if status not in ("active", "inactive"):
        raise CatalogError("status must be active or inactive.")
    p = Product(tenant_id=tenant_id, external_product_id=external, sku=sku, name=name,
                description=_clean_text(data.get("description"), 5000), price=_price(data.get("price")),
                currency=(_clean_text(data.get("currency"), 8) or "USD").upper(), image_url=_url(data.get("image_url"), "image_url"),
                product_url=_url(data.get("product_url"), "product_url"), category=categories.get(cat).label,
                category_key=cat, status=status, published=bool(data.get("published", True)), source=source,
                attributes=_attributes(data.get("attributes")))
    s.add(p)
    s.flush()
    if data.get("images") is not None:
        set_images(s, tenant_id, p, data["images"])
    return p


def _attributes(v: Any) -> dict | None:
    if v is None:
        return None
    if not isinstance(v, dict) or len(v) > 40:
        raise CatalogError("attributes must be an object with at most 40 keys.")
    out = {}
    for k, val in v.items():
        if not isinstance(k, str) or len(k) > 60 or not isinstance(val, (str, int, float, bool)) or (isinstance(val, str) and len(val) > 500):
            raise CatalogError("attributes may only hold short text, number or true/false values.")
        out[k] = val
    return out


def update_product(s: Session, tenant_id: int, p: Product, data: dict) -> Product:
    """Synced products: only TryOn's own fields change (name, price, images come from the retailer's feed). Manual
    products: everything except the external id."""
    if p.tenant_id != tenant_id:
        raise CatalogError("Product not found.", 404)
    unknown = set(data) - set(MANUAL_FIELDS) - set(TRYON_FIELDS) - {"images"}
    if unknown:
        raise CatalogError(f"Unknown field(s): {', '.join(sorted(unknown))}.")
    if p.source == "sync":
        locked = [f for f in MANUAL_FIELDS if f in data]
        if locked:
            raise CatalogError(f"{', '.join(locked)} come(s) from your store's product feed; change them there and sync again.", 409)
    if "category_key" in data and data["category_key"] != p.category_key:
        if not categories.is_valid(data["category_key"]):
            raise CatalogError(f"Choose a category: {', '.join(categories.CATEGORIES)}.")
        p.category_key = data["category_key"]
        p.category = p.category or categories.get(p.category_key).label
        # a configuration made for another category no longer applies
        cfg = s.scalar(select(TrackingConfig).where(TrackingConfig.tenant_id == tenant_id, TrackingConfig.product_id == p.id))
        if cfg is not None:
            s.delete(cfg)
        for a in s.scalars(select(Asset).where(Asset.tenant_id == tenant_id, Asset.product_id == p.id)):
            a.category_key = p.category_key
    if "sku" in data:
        sku = _clean_text(data["sku"], 80)
        if not SKU_RE.match(sku):
            raise CatalogError("The product ID (SKU) may only contain letters, digits, '.', '_' and '-'.")
        if sku != p.sku and s.scalar(select(Product.id).where(Product.tenant_id == tenant_id, Product.sku == sku)):
            raise CatalogError(f"A product with the ID '{sku}' already exists.", 409)
        p.sku = sku
    if "name" in data:
        name = _clean_text(data["name"], 255)
        if not name:
            raise CatalogError("Give the product a name.")
        p.name = name
    if "description" in data:
        p.description = _clean_text(data["description"], 5000)
    if "price" in data:
        p.price = _price(data["price"])
    if "currency" in data:
        p.currency = (_clean_text(data["currency"], 8) or "USD").upper()
    if "image_url" in data:
        p.image_url = _url(data["image_url"], "image_url")
    if "product_url" in data:
        p.product_url = _url(data["product_url"], "product_url")
    if "status" in data:
        if data["status"] not in ("active", "inactive"):
            raise CatalogError("status must be active or inactive.")
        p.status = data["status"]
    if "published" in data:
        p.published = bool(data["published"])
    if "tryon_mode" in data:
        if data["tryon_mode"] not in TRYON_MODES:
            raise CatalogError("tryon_mode must be 'auto' (3D model first, else the image), 'model' or 'image'.")
        p.tryon_mode = data["tryon_mode"]
    if "attributes" in data:
        p.attributes = _attributes(data["attributes"])
    if data.get("images") is not None:
        set_images(s, tenant_id, p, data["images"])
    p.updated_at = utcnow()
    s.flush()
    return p


def set_images(s: Session, tenant_id: int, p: Product, images: list) -> list[ProductImage]:
    if not isinstance(images, list) or len(images) > 12:
        raise CatalogError("images must be a list of at most 12 picture addresses.")
    for old in s.scalars(select(ProductImage).where(ProductImage.tenant_id == tenant_id, ProductImage.product_id == p.id)):
        s.delete(old)
    out = []
    for i, img in enumerate(images):
        url, alt = (img.get("url"), img.get("alt", "")) if isinstance(img, dict) else (img, "")
        row = ProductImage(tenant_id=tenant_id, product_id=p.id, url=_url(url, "images[].url") or "", alt=_clean_text(alt, 255), position=i)
        if not row.url:
            raise CatalogError("Every image needs an http(s) address.")
        s.add(row)
        out.append(row)
    if out and not p.image_url:
        p.image_url = out[0].url
    s.flush()
    return out


def delete_product(s: Session, tenant_id: int, p: Product, storage) -> dict:
    if p.tenant_id != tenant_id:
        raise CatalogError("Product not found.", 404)
    files = 0
    for a in s.scalars(select(Asset).where(Asset.tenant_id == tenant_id, Asset.product_id == p.id)):
        storage.delete(a.storage_path)
        s.delete(a)
        files += 1
    warning = ("This product comes from your store's feed: the next full synchronisation will create it again unless it is "
               "removed from the feed.") if p.source == "sync" else None
    pid = p.id
    s.delete(p)
    s.flush()
    return {"deleted": pid, "models_deleted": files, "warning": warning}


# ═══ models, slots and tracking configurations ════════════════════════════
def product_assets(s: Session, tenant_id: int, product_ids: list[int] | None = None) -> dict[int, list[Asset]]:
    stmt = select(Asset).where(Asset.tenant_id == tenant_id, Asset.product_id.is_not(None))
    if product_ids is not None:
        stmt = stmt.where(Asset.product_id.in_(product_ids))
    out: dict[int, list[Asset]] = {}
    for a in s.scalars(stmt.order_by(Asset.id)):
        out.setdefault(a.product_id, []).append(a)
    return out


def tracking_config(s: Session, tenant_id: int, p: Product, assets_: list[Asset] | None = None) -> tuple[dict, bool]:
    """(configuration, stored?) for a product. Without a stored one: the suggestion made when its model was checked, else
    the category default. Always valid for the product's category."""
    row = s.scalar(select(TrackingConfig).where(TrackingConfig.tenant_id == tenant_id, TrackingConfig.product_id == p.id))
    if row is not None and row.category_key == p.category_key:
        try:
            return tracking.validate(row.config, p.category_key), True
        except tracking.ConfigError:
            pass
    for a in assets_ if assets_ is not None else []:
        if is_image(a):
            continue
        sug = (a.validation or {}).get("suggested_config")
        if sug and sug.get("category") == p.category_key:
            try:
                return tracking.validate(sug, p.category_key), False
            except tracking.ConfigError:
                continue
    return tracking.default_config(p.category_key), False


def save_tracking_config(s: Session, tenant_id: int, p: Product, raw: dict) -> TrackingConfig:
    try:
        cfg = tracking.validate(raw, p.category_key)
    except tracking.ConfigError as exc:
        raise CatalogError(str(exc)) from exc
    row = s.scalar(select(TrackingConfig).where(TrackingConfig.tenant_id == tenant_id, TrackingConfig.product_id == p.id))
    if row is None:
        row = TrackingConfig(tenant_id=tenant_id, product_id=p.id, category_key=p.category_key, config=cfg, version=1)
        s.add(row)
    else:
        row.category_key, row.config, row.version, row.updated_at = p.category_key, cfg, row.version + 1, utcnow()
    s.flush()
    return row


def reset_tracking_config(s: Session, tenant_id: int, p: Product) -> None:
    row = s.scalar(select(TrackingConfig).where(TrackingConfig.tenant_id == tenant_id, TrackingConfig.product_id == p.id))
    if row is not None:
        s.delete(row)
        s.flush()


def check_slot(category_key: str, slot: str) -> str:
    cat = categories.get(category_key)
    slot = slot or cat.slots[0]
    if slot == "main" and "main" not in cat.slots:
        slot = cat.slots[0]
    if slot not in cat.slots:
        raise CatalogError(f"{cat.label} models go in one of these slots: {', '.join(cat.slots)}.")
    return slot


def inspect_upload(files: dict[str, bytes], category_key: str, unit: str | None, max_bytes: int) -> tuple[bytes, dict]:
    """Uploaded files -> (one .glb, validation dict with report, suggested configuration and notes). Raises CatalogError
    with the full report when the model cannot be used."""
    if not categories.is_valid(category_key):
        raise CatalogError(f"Choose a category: {', '.join(categories.CATEGORIES)}.")
    if unit and unit not in tracking.UNITS:
        raise CatalogError(f"unit must be one of: {', '.join(tracking.UNITS)} (or leave it empty to detect it).")
    try:
        glb, fmt = asset_intake.read_upload(files, max_bytes)
    except asset_intake.AssetError as exc:
        raise CatalogError(str(exc)) from exc
    if len(glb) > max_bytes:
        raise CatalogError(f"The model is larger than {max_bytes // (1024 * 1024)} MB once packed.", 413)
    report, pts = asset_intake.inspect(glb, fmt)
    if not report.ok or pts is None:
        err = CatalogError("The model cannot be used: " + " ".join(report.errors))
        err.report = report.as_dict()        # type: ignore[attr-defined]
        raise err
    suggested, notes = tracking.suggest_config(category_key, pts, unit or None)
    return glb, {"report": report.as_dict(), "suggested_config": suggested, "notes": notes, "format": fmt}


def assign(s: Session, tenant_id: int, asset: Asset, p: Product, slot: str, storage) -> Asset:
    """Put a model on a product slot (replacing what was there) and move its file into the product's folder."""
    if asset.tenant_id != tenant_id or p.tenant_id != tenant_id:
        raise CatalogError("Model or product not found.", 404)
    if asset.category_key and asset.category_key != p.category_key:
        raise CatalogError(f"This model was checked as {categories.get(asset.category_key).label.lower()}, but the product is "
                           f"{categories.get(p.category_key).label.lower()}. Upload it again for this category.", 409)
    slot = check_slot(p.category_key, slot)
    # a 'pair' replaces separate left/right models and the other way round
    clash = {"pair": ("pair", "left", "right"), "left": ("pair", "left"), "right": ("pair", "right")}.get(slot, (slot,))
    for old in s.scalars(select(Asset).where(Asset.tenant_id == tenant_id, Asset.product_id == p.id, Asset.slot.in_(clash), Asset.id != asset.id,
                                            Asset.asset_type != "image")):
        storage.delete(old.storage_path)
        s.delete(old)
    s.flush()
    new_path = storage.product_model_path(tenant_id, p.id, slot)
    storage.move(asset.storage_path, new_path)
    asset.storage_path, asset.product_id, asset.slot, asset.category_key = new_path, p.id, slot, p.category_key
    if not asset.sku_hint:
        asset.sku_hint = p.sku
    s.flush()
    # first model of a product: start from the suggestion made when it was checked
    if not s.scalar(select(TrackingConfig.id).where(TrackingConfig.tenant_id == tenant_id, TrackingConfig.product_id == p.id)):
        sug = (asset.validation or {}).get("suggested_config")
        if sug and sug.get("category") == p.category_key:
            save_tracking_config(s, tenant_id, p, sug)
    return asset


# ═══ readiness (what the SDK and widget may offer) ═════════════════════════
def is_image(a: Asset) -> bool:
    """3.2: a try-on image (asset_type 'image'), not a 3D model."""
    return a.asset_type == "image"


def tryon_kind(p: Product, assets_: list[Asset]) -> str | None:
    """What the widget shows for this product: "model" (3D), "image" (3.2 image try-on) or None (nothing ready).
    tryon_mode: auto = the 3D model when there is one, else the image; model / image = only that one."""
    cat = categories.get(p.category_key)
    has_model = bool({a.slot for a in assets_ if a.status == "ready" and not is_image(a)} & set(cat.slots))
    has_image = any(a.status == "ready" and is_image(a) for a in assets_)
    mode = getattr(p, "tryon_mode", "auto") or "auto"
    if mode == "image":
        return "image" if has_image else None
    if mode == "model":
        return "model" if has_model else None
    return "model" if has_model else "image" if has_image else None


def readiness(p: Product | None, assets_: list[Asset], caps: Capabilities) -> tuple[bool, str | None, str]:
    """(available, reason code, message). Reason codes are part of the public contract (docs/integration/API_REFERENCE.md)."""
    if p is None:
        return False, "not_found", "This product is not registered in TryOn."
    if p.status != "active":
        return False, "inactive", "This product is inactive."
    if not p.published:
        return False, "unpublished", "Try-on is switched off for this product."
    cat = categories.get(p.category_key)
    if tryon_kind(p, assets_) is None:
        mode = getattr(p, "tryon_mode", "auto") or "auto"
        msg = {"model": "This product is set to 3D try-on but has no 3D model yet.",
               "image": "This product is set to image try-on but has no try-on image yet."}.get(
            mode, "This product has no 3D model or try-on image yet.")
        return False, "no_model", msg
    if not caps.tracker_ok(p.category_key):
        what = "face tracking model" if cat.tracker == "face" else "body tracking model (run scripts/fetch_models.py)"
        return False, "tracker_unavailable", f"The TryOn server is missing its {what}."
    return True, None, ""


def find_products(s: Session, tenant_id: int, product_ids: list[str]) -> dict[str, Product]:
    ids = [i for i in {str(x).strip() for x in product_ids} if SKU_RE.match(i)]
    if not ids:
        return {}
    return {p.sku: p for p in s.scalars(select(Product).where(Product.tenant_id == tenant_id, Product.sku.in_(ids)))}


def resolve(s: Session, tenant_id: int, product_ids: list[str], caps: Capabilities) -> dict[str, dict]:
    found = find_products(s, tenant_id, product_ids)
    by_pid = product_assets(s, tenant_id, [p.id for p in found.values()]) if found else {}
    out = {}
    for pid in {str(x).strip() for x in product_ids if str(x).strip()}:
        p = found.get(pid)
        ok, reason, message = readiness(p, by_pid.get(p.id, []) if p else [], caps)
        row: dict[str, Any] = {"available": ok}
        if p is not None:
            row.update(category=p.category_key, name=p.name)
        if not ok:
            row.update(reason=reason, message=message)
        out[pid] = row
    return out


def model_url(asset: Asset, token: str, *, secret: str | None = None, storage=None) -> str:
    """The address the widget downloads a 3D model from.
    3.0: carries the widget session token, so it changes with every shopper and the browser never reuses a download.
    3.1 (secret given): signed for this store and model, stable for a week and versioned by the file's size and date, so
    a browser downloads each model once a week at most and a replaced model gets a new address."""
    if secret is None:
        return f"/api/v1/widget/assets/{asset.id}/file?s={token}"
    from tryon.saas import security
    version = asset_version(asset, storage)
    period = security.asset_period()
    sig = security.asset_signature(secret, asset.tenant_id, asset.id, version, period)
    return f"/api/v1/widget/assets/{asset.id}/file?t={asset.tenant_id}&v={version}&p={period}&k={sig}"


def asset_version(asset: Asset, storage=None) -> str:
    """Short version string of a model file: its size and modification time (changes when the file is replaced)."""
    import os
    path = storage.read_path(asset.storage_path) if storage is not None else None
    try:
        st = os.stat(path) if path is not None else None
    except OSError:
        st = None
    if st is None:
        return f"{asset.size_bytes or 0:x}"
    return f"{st.st_size:x}{int(st.st_mtime):x}"


def widget_products(s: Session, tenant_id: int, token: str, caps: Capabilities, *, secret: str | None = None,
                    storage=None) -> list[dict]:
    """Every product this tenant can show in the widget right now, with its models and tracking configuration."""
    rows = list(s.scalars(select(Product).where(Product.tenant_id == tenant_id, Product.status == "active", Product.published.is_(True))
                          .order_by(Product.name)))
    by_pid = product_assets(s, tenant_id, [p.id for p in rows]) if rows else {}
    out = []
    for p in rows:
        a_list = [a for a in by_pid.get(p.id, []) if a.status == "ready"]
        ok, _reason, _msg = readiness(p, a_list, caps)
        if not ok:
            continue
        cat = categories.get(p.category_key)
        kind = tryon_kind(p, a_list)
        if kind == "image":
            img = next(a for a in a_list if is_image(a))
            pl = overlay.placement_of(img)
            w, h = (img.meta or {}).get("width_px") or 1, (img.meta or {}).get("height_px") or 1
            url = model_url(img, token, secret=secret, storage=storage) + overlay.image_url_fragment(p.category_key, pl, w, h)
            cfg = overlay.tracking_config(p.category_key, pl, w, h)
            models, frame_shape = {cat.slots[0]: url}, p.frame_shape or ""
        else:
            a_list = [a for a in a_list if not is_image(a)]
            cfg, _stored = tracking_config(s, tenant_id, p, a_list)
            main = next((a for a in a_list if a.slot in ("main", "pair")), a_list[0])
            url = model_url(main, token, secret=secret, storage=storage)
            models = {a.slot: model_url(a, token, secret=secret, storage=storage) for a in a_list}
            frame_shape = p.frame_shape or (main.meta or {}).get("frame_shape", "")
        out.append({"sku": p.sku, "product_id": p.sku, "name": p.name, "price": float(p.price) if p.price is not None else None,
                    "currency": p.currency, "image_url": p.image_url, "product_url": p.product_url, "category": p.category_key,
                    "category_label": cat.label, "adapter": cat.adapter, "tracker": cat.tracker,
                    "quality": "estimated" if kind == "image" else cat.quality, "kind": kind,
                    "frame_shape": frame_shape, "model_url": url, "models": models, "tracking": cfg})
    return out


# ═══ sessions and events ══════════════════════════════════════════════════
EVENT_TYPES = {"widget_opened", "photo_analyzed", "live_started", "product_switched", "snapshot_saved", "widget_closed",
               "analysis_failed", "camera_error", "camera_denied", "render_error", "mode_photo", "mode_live", "product_viewed",
               "recommendation_shown", "recommendation_clicked", "live_stopped"}
# Sent by the merchant's own page through the SDK (TryOn.track): the shop side of the conversion funnel.
SHOP_EVENT_TYPES = {"add_to_cart", "purchase"}


def start_session(s: Session, tenant_id: int, p: Product, origin: str, user_agent: str, sdk_version: str) -> str:
    sid = uuid.uuid4().hex
    ua = useragent.parse(user_agent)
    s.add(TryOnSession(tenant_id=tenant_id, session_id=sid, product_id=p.id, sku=p.sku, category_key=p.category_key, origin=origin[:255],
                       device=ua["device"], os=ua["os"], browser=ua["browser"], sdk_version=(sdk_version or "")[:20], events_count=1))
    s.add(Event(tenant_id=tenant_id, session_id=sid, product_id=p.id, sku=p.sku, event_type="widget_opened", origin=origin[:255],
                category_key=p.category_key, device=ua["device"], meta={"sdk": (sdk_version or "")[:20]}))
    return sid


def record(s: Session, tenant_id: int, session_id: str, event_type: str, sku: str = "", meta: dict | None = None) -> None:
    sess = s.scalar(select(TryOnSession).where(TryOnSession.tenant_id == tenant_id, TryOnSession.session_id == session_id))
    p = s.scalar(select(Product).where(Product.tenant_id == tenant_id, Product.sku == sku)) if sku else None
    s.add(Event(tenant_id=tenant_id, session_id=session_id[:64], product_id=p.id if p else None, sku=sku[:80], event_type=event_type,
                origin=sess.origin if sess else "", category_key=(p.category_key if p else (sess.category_key if sess else "")),
                device=sess.device if sess else "", meta=meta))
    if sess is not None:
        sess.events_count += 1
        sess.last_event_at = utcnow()
        mode = {"photo_analyzed": "photo", "live_started": "live", "mode_photo": "photo", "mode_live": "live"}.get(event_type)
        if mode and mode not in sess.modes.split(","):
            sess.modes = ",".join(x for x in (sess.modes.split(",") + [mode]) if x)


def analytics(s: Session, tenant_id: int, days: int = 30) -> dict:
    """Sessions, categories, devices, products and engagement for the dashboard (tenant-scoped)."""
    since = utcnow() - timedelta(days=days)
    T = TryOnSession
    base = (T.tenant_id == tenant_id, T.started_at >= since)
    total = s.scalar(select(func.count()).select_from(T).where(*base)) or 0
    by_cat = dict(s.execute(select(T.category_key, func.count()).where(*base).group_by(T.category_key)).all())
    by_dev = dict(s.execute(select(T.device, func.count()).where(*base).group_by(T.device)).all())
    by_os = dict(s.execute(select(T.os, func.count()).where(*base).group_by(T.os)).all())
    live = s.scalar(select(func.count()).select_from(T).where(*base, T.modes.like("%live%"))) or 0
    photo = s.scalar(select(func.count()).select_from(T).where(*base, T.modes.like("%photo%"))) or 0
    engaged = s.scalar(select(func.count()).select_from(T).where(*base, T.events_count >= 3)) or 0
    avg_events = s.scalar(select(func.avg(T.events_count)).where(*base)) or 0
    dur = s.scalar(select(func.avg(func.extract("epoch", T.last_event_at - T.started_at))).where(*base, T.events_count > 1)) or 0
    per_product = s.execute(select(T.sku, func.count(), func.sum(T.events_count)).where(*base, T.sku != "").group_by(T.sku)
                            .order_by(func.count().desc()).limit(50)).all()
    names = dict(s.execute(select(Product.sku, Product.name).where(Product.tenant_id == tenant_id)).all())
    cats = dict(s.execute(select(Product.sku, Product.category_key).where(Product.tenant_id == tenant_id)).all())
    E = Event
    ev = dict(s.execute(select(E.event_type, func.count()).where(E.tenant_id == tenant_id, E.created_at >= since).group_by(E.event_type)).all())
    snaps = dict(s.execute(select(E.sku, func.count()).where(E.tenant_id == tenant_id, E.created_at >= since, E.event_type == "snapshot_saved")
                           .group_by(E.sku)).all())
    tried = (E.tenant_id == tenant_id, E.created_at >= since, E.session_id != "")
    cart_tried = s.scalar(select(func.count()).select_from(E).where(*tried, E.event_type == "add_to_cart")) or 0
    buy_tried = s.scalar(select(func.count(func.distinct(func.coalesce(E.meta["order_id"].astext, E.session_id))))
                         .where(*tried, E.event_type == "purchase")) or 0
    revenue = s.scalar(select(func.sum(E.meta["value"].astext.cast(Numeric))).where(*tried, E.event_type == "purchase")) or 0
    day = func.date_trunc("day", T.started_at)
    per_day = {r[0].date().isoformat(): r[1] for r in s.execute(select(day, func.count()).where(*base).group_by(day)).all()}
    series = [{"date": (since + timedelta(days=i + 1)).date().isoformat()} for i in range(days)]
    for point in series:
        point["sessions"] = per_day.get(point["date"], 0)
    return {
        "days": days, "sessions": total, "live_sessions": live, "photo_sessions": photo, "engaged_sessions": engaged,
        "avg_events_per_session": round(float(avg_events), 2), "avg_duration_seconds": round(float(dur), 1),
        "snapshots": ev.get("snapshot_saved", 0), "product_switches": ev.get("product_switched", 0),
        "camera_errors": ev.get("camera_error", 0) + ev.get("camera_denied", 0),
        "funnel": {"tryon_sessions": total, "add_to_cart_after_tryon": cart_tried, "purchases_after_tryon": buy_tried,
                   "add_to_cart_total": ev.get("add_to_cart", 0), "purchase_events_total": ev.get("purchase", 0),
                   "revenue_after_tryon": round(float(revenue), 2), "tracking_installed": bool(ev.get("add_to_cart") or ev.get("purchase"))},
        "recommendations": {"shown": ev.get("recommendation_shown", 0), "clicked": ev.get("recommendation_clicked", 0)},
        "categories": [{"category": k or "unknown", "label": categories.get(k).label if categories.is_valid(k or "") else "Unknown",
                        "sessions": v} for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1])],
        "devices": [{"device": k or "unknown", "sessions": v} for k, v in sorted(by_dev.items(), key=lambda kv: -kv[1])],
        "os": [{"os": k or "Other", "sessions": v} for k, v in sorted(by_os.items(), key=lambda kv: -kv[1])],
        "products": [{"sku": sku, "name": names.get(sku, sku), "category": cats.get(sku, ""), "sessions": n, "events": int(e or 0),
                      "snapshots": snaps.get(sku, 0)} for sku, n, e in per_product],
        "series": series,
    }


def product_json(p: Product, assets_: list[Asset], caps: Capabilities, cfg_stored: bool | None = None, images: list | None = None) -> dict:
    ok, reason, message = readiness(p, assets_, caps)
    return {
        "id": p.id, "sku": p.sku, "product_id": p.sku, "external_id": p.external_product_id, "name": p.name, "description": p.description,
        "price": float(p.price) if p.price is not None else None, "currency": p.currency, "image_url": p.image_url,
        "product_url": p.product_url, "category": p.category_key, "category_label": categories.get(p.category_key).label,
        "category_text": p.category, "status": p.status, "published": p.published, "source": p.source, "attributes": p.attributes or {},
        "last_synced_at": iso(p.last_synced_at), "updated_at": iso(p.updated_at),
        "models": [{"asset_id": a.id, "slot": a.slot, "status": a.status, "source": a.source, "name": a.name, "size_bytes": a.size_bytes,
                    "format": a.format} for a in assets_ if not is_image(a)],
        "overlay": next((overlay.overlay_json(a, f"/api/v1/dashboard/products/{p.id}/overlay/file") for a in assets_ if is_image(a)), None),
        "tryon_mode": getattr(p, "tryon_mode", "auto") or "auto", "tryon_kind": tryon_kind(p, assets_),
        "tracking_configured": cfg_stored, "images": [{"url": i.url, "alt": i.alt} for i in images or []],
        "tryon": {"available": ok, "reason": reason, "message": message},
    }
