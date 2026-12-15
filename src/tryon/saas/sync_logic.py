"""Pure helpers for product synchronisation (no database), so they are easy to test."""
from __future__ import annotations

import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urljoin, urlparse

FRAME_SHAPES = ("oval", "round", "rectangle", "square", "wayfarer", "cat-eye", "aviator", "geometric")


class SyncError(RuntimeError):
    """A problem the retailer can fix (unreachable store, wrong token, bad payload). The message is shown in the dashboard."""


def _text(value, limit: int) -> str:
    return ("" if value is None else str(value)).strip()[:limit]


def normalize_product(raw: dict) -> dict:
    """One retailer product -> the fields TryOn stores. Accepts a few common spellings. Raises ValueError for unusable rows."""
    if not isinstance(raw, dict):
        raise ValueError("product is not an object")
    external = _text(raw.get("id", raw.get("external_id", raw.get("product_id"))), 120)
    sku = _text(raw.get("sku"), 80)
    name = _text(raw.get("name", raw.get("title")), 255)
    if not sku:
        raise ValueError(f"product {external or name or '?'} has no sku")
    if not name:
        raise ValueError(f"product {sku} has no name")
    external = external or sku
    price = raw.get("price")
    try:
        price = None if price in (None, "") else Decimal(str(price)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"product {sku}: price {price!r} is not a number") from exc
    image = _text(raw.get("image_url") or ((raw.get("images") or [""])[0] if isinstance(raw.get("images"), list) else ""), 1000)
    active = raw.get("is_active", raw.get("active", True))
    if isinstance(raw.get("status"), str):
        active = raw["status"].lower() in ("active", "published", "enabled")
    attrs = raw.get("attributes") if isinstance(raw.get("attributes"), dict) else {}
    shape = _text(attrs.get("frame_shape") or raw.get("frame_shape"), 40).lower()
    variants = []
    for v in raw.get("variants") or []:
        if not isinstance(v, dict):
            continue
        vid = _text(v.get("id", v.get("external_id", v.get("sku"))), 120)
        if vid:
            variants.append({"external_variant_id": vid, "color": _text(v.get("color"), 80), "sku": _text(v.get("sku"), 80)})
    from tryon.platform import categories as _cats
    hint = _text(raw.get("tryon_category") or attrs.get("tryon_category"), 20).lower()
    if hint and not _cats.is_valid(hint):
        raise ValueError(f"product {sku}: tryon_category '{hint}' is not one of {', '.join(_cats.CATEGORIES)}")
    category_key = hint or _cats.guess_from_text(_text(raw.get("category"), 80)) or _cats.LEGACY_CATEGORY
    model_url = _text(raw.get("model_url") or raw.get("model_3d_url") or raw.get("glb_url") or attrs.get("model_url"), 1000)
    overlay_url = _text(raw.get("overlay_image_url") or raw.get("tryon_image_url") or attrs.get("overlay_image_url"), 1000)
    return {
        "model_url": model_url,
        "overlay_image_url": overlay_url,
        "category_key": category_key,
        "external_product_id": external, "sku": sku, "name": name, "description": _text(raw.get("description"), 5000),
        "price": price, "currency": (_text(raw.get("currency"), 8) or "USD").upper(), "image_url": image,
        "category": _text(raw.get("category"), 80), "frame_shape": shape if shape in FRAME_SHAPES else "",
        "status": "active" if active else "inactive", "variants": variants,
    }


SYNCED_FIELDS = ("sku", "name", "description", "price", "currency", "image_url", "category", "status")


def changed_fields(current, incoming: dict) -> list[str]:
    """Which retailer-owned fields differ between the stored product and the incoming data."""
    out = [f for f in SYNCED_FIELDS if getattr(current, f) != incoming[f]]
    if incoming["frame_shape"] and current.frame_shape != incoming["frame_shape"]:
        out.append("frame_shape")
    return out


def fetch_feed_model(url: str, store_url: str, limit: int, timeout: float = 20.0, *, kind: str = "model") -> tuple[str, bytes, str]:
    """Download a .glb (kind "model") or, 3.2, a try-on picture (kind "image": .png / .webp) named in the store's product
    feed. Only from the store's own website (same scheme, host and port as the connected store), so a feed cannot make
    TryOn fetch other addresses. Returns (file name, bytes, absolute url)."""
    what = "3D model" if kind == "model" else "try-on image"
    base = urlparse(store_url)
    full = urljoin(store_url.rstrip("/") + "/", url)
    u = urlparse(full)
    port = lambda x: x.port or (443 if x.scheme == "https" else 80)          # noqa: E731
    if u.scheme not in ("http", "https") or (u.hostname, port(u)) != (base.hostname, port(base)):
        raise SyncError(f"the {what} must be on your own website ({base.scheme}://{base.netloc}), not {u.scheme}://{u.netloc}")
    name = Path(u.path).name or ("model.glb" if kind == "model" else "image.png")
    if kind == "model" and not name.lower().endswith(".glb"):
        raise SyncError("only .glb files can be imported from the feed (upload .gltf or .zip models in the dashboard)")
    if kind == "image" and not name.lower().endswith((".png", ".webp")):
        raise SyncError("overlay_image_url must point to a .png or .webp picture with a transparent background")
    accept = "model/gltf-binary, */*" if kind == "model" else "image/webp, image/png, */*"
    req = urllib.request.Request(full, headers={"User-Agent": "TryOn-Sync/1.0", "Accept": accept})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:          # noqa: S310 - same host as the connected store
            data = res.read(limit + 1)
    except urllib.error.HTTPError as exc:
        raise SyncError(f"HTTP {exc.code} at {full}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SyncError(f"could not download {full} ({getattr(exc, 'reason', exc)})") from exc
    if len(data) > limit:
        raise SyncError(f"{full} is larger than {limit // (1024 * 1024)} MB")
    if kind == "model" and data[:4] != b"glTF":
        raise SyncError(f"{full} is not a .glb file")
    return name, data, full
