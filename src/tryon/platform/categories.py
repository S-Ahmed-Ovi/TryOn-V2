"""The product categories TryOn can render, and what each one needs.

A category is data, not code paths: it says which tracker feeds it (face or body), which browser adapter draws it, which
anchors and asset slots it accepts, the plausible real-world size of its models (used to guess units and to warn about
wrongly scaled files) and how reliable its tracking is. Adding a category means adding an entry here, a default tracking
configuration (tracking.py) and a browser adapter (web/static/engine/adapters/).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

LEGACY_CATEGORY = "sunglasses"        # products created before categories existed


@dataclass(frozen=True)
class Category:
    key: str
    label: str
    tracker: str                       # "face" (MediaPipe Face Landmarker) | "pose" (MediaPipe Pose Landmarker)
    adapter: str                       # id of the browser rendering adapter
    anchors: tuple[str, ...]           # anchor ids the tracking configuration may use; the first is the default
    slots: tuple[str, ...]             # asset slots a product of this category can have; the first is the default
    size_range_m: tuple[float, float]  # plausible largest dimension of a model, metres
    quality: str                       # "tracked" | "estimated": shown to shoppers and merchants as-is
    shopper_hint: str                  # what the widget tells the shopper before the camera starts
    limitations: tuple[str, ...] = field(default_factory=tuple)

    def public(self) -> dict:
        return {"key": self.key, "label": self.label, "tracker": self.tracker, "adapter": self.adapter, "anchors": list(self.anchors),
                "slots": list(self.slots), "size_range_m": list(self.size_range_m), "quality": self.quality,
                "shopper_hint": self.shopper_hint, "limitations": list(self.limitations)}


CATEGORIES: dict[str, Category] = {
    "sunglasses": Category(
        key="sunglasses", label="Sunglasses & eyewear", tracker="face", adapter="sunglasses", anchors=("eyes",), slots=("main",),
        size_range_m=(0.10, 0.20), quality="tracked",
        shopper_hint="Face the camera with both eyes visible. Take off any glasses you are wearing.",
        limitations=("Lens prescription and exact frame-to-face fit are not measured.",)),
    "headwear": Category(
        key="headwear", label="Caps & hats", tracker="face", adapter="headwear", anchors=("crown",), slots=("main",),
        size_range_m=(0.14, 0.60), quality="tracked",
        shopper_hint="Face the camera and keep your forehead visible. Remove any hat you are wearing.",
        limitations=("Head pose is tracked from the face; the top and back of the head are a fitted shape, not measured.",
                     "Hair is not simulated: a cap sits on the head shape and may hide or float over voluminous hair.")),
    "earrings": Category(
        key="earrings", label="Earrings", tracker="face", adapter="earrings", anchors=("earlobes",), slots=("pair", "left", "right"),
        size_range_m=(0.004, 0.16), quality="estimated",
        shopper_hint="Tuck your hair behind your ears and look at the camera. Turn your head slowly to see each side.",
        limitations=("Ears are not detected directly: earlobe positions are estimated from the face mesh and head pose.",
                     "Hair covering the ear is not detected, so earrings are drawn on top of it.",
                     "Earrings hang vertically; they do not swing.")),
    "clothing": Category(
        key="clothing", label="Dresses & clothing", tracker="pose", adapter="clothing", anchors=("shoulders", "hips"), slots=("main",),
        size_range_m=(0.20, 1.90), quality="estimated",
        shopper_hint="Stand back until your shoulders and hips are in view, face the camera and keep your arms slightly away from your body.",
        limitations=("This is a fitted 3D overlay, not a cloth simulation: the garment is positioned, turned and stretched to your "
                     "shoulders and hips, but it does not drape, fold or follow bent arms.",
                     "Body shape is not measured: only the distances between shoulders and hips are used.",
                     "Arms in front of the body are cut out of the garment using the tracked arm positions (approximate edges).")),
}

TRACKERS = ("face", "pose")


def get(key: str | None) -> Category:
    """The category for a stored key. Products from before categories existed (empty key) are sunglasses."""
    if not key:
        return CATEGORIES[LEGACY_CATEGORY]
    try:
        return CATEGORIES[key]
    except KeyError as exc:
        raise ValueError(f"Unknown category '{key}'. Use one of: {', '.join(CATEGORIES)}") from exc


def is_valid(key: str) -> bool:
    return key in CATEGORIES


def guess_from_text(text: str) -> str | None:
    """A best guess from a retailer's free-text category ("Baseball caps", "Women > Dresses"). None when unsure."""
    t = (text or "").lower()
    words = {
        "sunglasses": ("sunglass", "eyewear", "glasses", "spectacle", "shades"),
        "headwear": ("cap", "hat", "beanie", "headwear", "snapback", "fedora", "bucket"),
        "earrings": ("earring", "ear ring", "stud", "hoop", "ear cuff"),
        "clothing": ("dress", "shirt", "t-shirt", "tee", "top", "blouse", "jacket", "coat", "hoodie", "sweater", "skirt",
                     "trouser", "pants", "jeans", "clothing", "apparel", "gown", "kurta", "saree"),
    }
    for key, needles in words.items():
        if any(re.search(r"\b" + re.escape(n) + r"(s|es)?\b", t) for n in needles):
            return key
    return None


def listing() -> list[dict]:
    return [c.public() for c in CATEGORIES.values()]
