"""Image try-on (3.2): a product photo with a transparent background, placed on the face or body like a 3D model.

A product's try-on image is an `assets` row with asset_type = "image" (a .webp in the product's folder). Its placement -
where on the picture the anchor point is and how big the product really is - lives in the asset's `meta["placement"]`:

  sunglasses / headwear / earrings:  {"anchor": [u, v], "width_cm": number, "rotate_deg": number}
      u, v: the point of the picture (0..1 from the left / top) that goes on the bridge of the nose (sunglasses), the
      band of the hat at the forehead (headwear) or the earlobe (earrings: ONE earring; the other ear gets a mirror copy).
  clothing:  {"region": "upper"|"lower"|"full", "left": u, "right": u, "top": v, "bottom": v}
      left/right: where the shoulders (upper, full) or the hips (lower) are across the picture; top: the shoulder line
      (or the waist for lower); bottom: the hip line (or the knees for lower).

From the placement TryOn makes an ordinary tracking configuration (units "cm", pivot = the anchor point of a card as
wide as the product) and the browser draws the picture as a flat card with the category's own adapter
(static/js/image_model.js). So photo try-on, the live camera, the sliders and earring mirroring work as for 3D models.
Honest limit: the card is flat. It follows head turns and distance, but a strongly turned head shows it edgewise.
"""
from __future__ import annotations

import io
import math
from typing import Any

from tryon.platform import categories, tracking

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_SIDE = 1024                 # stored pictures are at most this many pixels on the long side
MIN_SIDE = 48
MIN_TRANSPARENT = 0.02          # at least 2 % of the picture must be see-through (the background)

DEFAULTS: dict[str, dict[str, Any]] = {
    "sunglasses": {"anchor": [0.5, 0.45], "width_cm": 14.0, "rotate_deg": 0.0},
    "headwear": {"anchor": [0.5, 0.92], "width_cm": 20.0, "rotate_deg": 0.0},
    "earrings": {"anchor": [0.5, 0.04], "width_cm": 2.0, "rotate_deg": 0.0},
    "clothing": {"region": "upper", "left": 0.2, "right": 0.8, "top": 0.12, "bottom": 0.62},
}
WIDTH_RANGE_CM = {"sunglasses": (8.0, 22.0), "headwear": (12.0, 45.0), "earrings": (0.5, 12.0)}
# what the anchor point is called in the dashboard
ANCHOR_HELP = {
    "sunglasses": "the middle of the bridge, between the lenses",
    "headwear": "the middle of the band, where it sits on the forehead",
    "earrings": "the hook or stud (where it goes through the earlobe)",
}


class OverlayError(ValueError):
    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


# ═══ the picture ═══════════════════════════════════════════════════════════
def process_upload(data: bytes) -> tuple[bytes, int, int]:
    """Check an uploaded picture and make the stored copy: RGBA, cropped to the product, at most MAX_SIDE pixels, WebP.
    Returns (webp bytes, width, height)."""
    from PIL import Image, UnidentifiedImageError
    if not data:
        raise OverlayError("The file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise OverlayError(f"The picture is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.", 413)
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = (probe.format or "").upper()
            probe.verify()
        im = Image.open(io.BytesIO(data))
        im.load()
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise OverlayError("This is not a picture TryOn can read. Upload a PNG or WebP file.") from exc
    if fmt not in ("PNG", "WEBP"):
        raise OverlayError("Upload a PNG or WebP picture with a transparent background (JPEG has no transparency). "
                           "If your photo has a plain background, use \"Remove plain background\" first.")
    if max(im.size) > 8000:
        raise OverlayError("The picture is too large (more than 8000 pixels on a side).")
    im = im.convert("RGBA")
    alpha = im.getchannel("A")
    hist = alpha.histogram()
    total = im.width * im.height
    clear = sum(hist[:16]) / total
    if clear < MIN_TRANSPARENT:
        raise OverlayError("This picture has no transparent background, so the whole rectangle would cover the shopper. "
                           "Use \"Remove plain background\" in TryOn, or upload a PNG with a transparent background.")
    box = alpha.point(lambda a: 255 if a > 12 else 0).getbbox()
    if box is None:
        raise OverlayError("The picture is completely transparent.")
    pad = round(0.02 * max(box[2] - box[0], box[3] - box[1]))
    box = (max(0, box[0] - pad), max(0, box[1] - pad), min(im.width, box[2] + pad), min(im.height, box[3] + pad))
    im = im.crop(box)
    if min(im.size) < MIN_SIDE:
        raise OverlayError(f"The product in the picture is too small (less than {MIN_SIDE} pixels). Upload a larger picture.")
    k = min(1.0, MAX_SIDE / max(im.size))
    if k < 1:
        im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "WEBP", quality=90, method=6, exact=True)
    return out.getvalue(), im.width, im.height


# ═══ placement ═════════════════════════════════════════════════════════════
def default_placement(category_key: str) -> dict:
    cat = categories.get(category_key)
    return {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULTS[cat.key].items()}


def _unit(v: Any, name: str) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError) as exc:
        raise OverlayError(f"{name} must be a number between 0 and 1.") from exc
    if not math.isfinite(x) or not 0.0 <= x <= 1.0:
        raise OverlayError(f"{name} must be between 0 and 1.")
    return round(x, 4)


def validate_placement(category_key: str, raw: Any) -> dict:
    cat = categories.get(category_key)
    if not isinstance(raw, dict):
        raise OverlayError("The placement must be a JSON object.")
    out = default_placement(cat.key)
    if cat.key == "clothing":
        unknown = set(raw) - {"region", "left", "right", "top", "bottom"}
        if unknown:
            raise OverlayError(f"Unknown placement field(s): {', '.join(sorted(unknown))}.")
        if "region" in raw:
            if raw["region"] not in tracking.REGIONS:
                raise OverlayError(f"region must be one of: {', '.join(tracking.REGIONS)}.")
            out["region"] = raw["region"]
        for k in ("left", "right", "top", "bottom"):
            if k in raw:
                out[k] = _unit(raw[k], k)
        if out["right"] - out["left"] < 0.05:
            raise OverlayError("The right line must be to the right of the left line.")
        if out["bottom"] - out["top"] < 0.05:
            raise OverlayError("The lower line must be below the upper line.")
        return out
    unknown = set(raw) - {"anchor", "width_cm", "rotate_deg"}
    if unknown:
        raise OverlayError(f"Unknown placement field(s): {', '.join(sorted(unknown))}.")
    if "anchor" in raw:
        a = raw["anchor"]
        if not isinstance(a, (list, tuple)) or len(a) != 2:
            raise OverlayError("anchor must be [u, v].")
        out["anchor"] = [_unit(a[0], "anchor[0]"), _unit(a[1], "anchor[1]")]
    lo, hi = WIDTH_RANGE_CM[cat.key]
    if "width_cm" in raw:
        try:
            w = float(raw["width_cm"])
        except (TypeError, ValueError) as exc:
            raise OverlayError("width_cm must be a number.") from exc
        if not math.isfinite(w) or not lo <= w <= hi:
            raise OverlayError(f"The real width must be between {lo:g} and {hi:g} cm for {cat.label.lower()}.")
        out["width_cm"] = round(w, 2)
    if "rotate_deg" in raw:
        try:
            r = float(raw["rotate_deg"])
        except (TypeError, ValueError) as exc:
            raise OverlayError("rotate_deg must be a number.") from exc
        if not math.isfinite(r) or not -45 <= r <= 45:
            raise OverlayError("The rotation must be between -45 and 45 degrees.")
        out["rotate_deg"] = round(r, 2)
    return out


def card_width_cm(category_key: str, placement: dict, width_px: int, height_px: int) -> float:
    """How wide (cm) the card is drawn - the number the browser gets in the address (#tryon-image=<cm>)."""
    if category_key == "clothing":
        ref = tracking.REGION_REFERENCE[placement["region"]]["width_m"] * 100
        return round(ref / (placement["right"] - placement["left"]), 4)
    return float(placement["width_cm"])


def tracking_config(category_key: str, placement: dict, width_px: int, height_px: int) -> dict:
    """The tracking configuration that puts the card (card_width_cm wide, x to the right, y downwards negative) in place."""
    cat = categories.get(category_key)
    W = card_width_cm(cat.key, placement, width_px, height_px)
    H = W * height_px / max(1, width_px)
    raw: dict[str, Any] = {"schema": tracking.SCHEMA, "category": cat.key, "units": "cm", "scale": 1.0,
                           "offset": [0.0, 0.0, 0.0], "occlusion": {"head": False}}
    if cat.key == "clothing":
        cx = (placement["left"] + placement["right"]) / 2
        raw["anchor"] = "hips" if placement["region"] == "lower" else "shoulders"
        raw["pivot"] = [round(cx * W / 100, 6), round(-placement["top"] * H / 100, 6), 0.0]
        raw["rotation"] = [0.0, 0.0, 0.0]
        length_m = min(2.0, max(0.05, (placement["bottom"] - placement["top"]) * H / 100))
        raw["options"] = {"region": placement["region"],
                          "reference": {"width_m": tracking.REGION_REFERENCE[placement["region"]]["width_m"], "length_m": round(length_m, 4)}}
    else:
        u, v = placement["anchor"]
        raw["anchor"] = cat.anchors[0]
        raw["pivot"] = [round(u * W / 100, 6), round(-v * H / 100, 6), 0.0]
        raw["rotation"] = [0.0, 0.0, float(placement.get("rotate_deg", 0.0))]
        if cat.key == "sunglasses":
            raw["options"] = {"tilt_deg": 0.0}
        elif cat.key == "headwear":
            raw["options"] = {"tilt_deg": 9.0}         # cancels the crown band's backward pitch: the card stands upright
        elif cat.key == "earrings":
            raw["options"] = {"face_angle_deg": 0.0, "hang": "gravity", "mirror_right": True}
    return tracking.validate(raw, cat.key)


def image_url_fragment(category_key: str, placement: dict, width_px: int, height_px: int) -> str:
    return f"#tryon-image={card_width_cm(category_key, placement, width_px, height_px):g}"


def placement_of(asset) -> dict:
    """The asset's stored placement, checked; the category default when there is none or it no longer fits."""
    meta = asset.meta or {}
    try:
        return validate_placement(asset.category_key or "sunglasses", meta.get("placement") or {})
    except OverlayError:
        return default_placement(asset.category_key or "sunglasses")


def overlay_json(asset, url: str = "") -> dict:
    meta = asset.meta or {}
    cat = asset.category_key or "sunglasses"
    return {"asset_id": asset.id, "status": asset.status, "width_px": meta.get("width_px"), "height_px": meta.get("height_px"),
            "size_bytes": asset.size_bytes, "source": asset.source, "placement": placement_of(asset),
            "default_placement": default_placement(cat), "anchor_help": ANCHOR_HELP.get(cat, ""),
            "width_range_cm": list(WIDTH_RANGE_CM.get(cat, (0, 0))), "file_url": url}
