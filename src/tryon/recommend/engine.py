"""Multi-category recommendations: which of THIS merchant's products suit THIS shopper.

    sunglasses   face shape (probability weighted) x frame shape (rules.json) + frame depth vs face length
    headwear     face shape x hat style (STYLE_FIT below)
    earrings     face shape x earring style
    clothing     body proportions (shoulder / hip width from the pose model's world landmarks) x garment style
    every one    + "often tried together" (other shoppers' sessions) as a small boost

Pure Python and deterministic: no images are kept, and nothing here calls an outside service. The optional AI-written
explanation (tryon.ai.providers) only rewrites the reasons produced here, it never changes the ranking.

Style conventions, not science. A product's style comes from its attributes (`style`, `frame_shape`, `fit`, `neckline`)
and otherwise from keywords in its name and description; products whose style is unknown get a neutral score.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from tryon.recommend import explain
from tryon.recommend.rules import Rules

SHAPES = ("oval", "round", "square", "heart", "oblong")      # the same five as tryon.vision.face_shape.SHAPES

TOP_PICKS = 6
NEUTRAL = 0.6
_IDEAL_ASPECT_K = 3.5          # ideal frame width/height = K / (face length / face width)

# ── styles per category: keyword -> canonical style ─────────────────────────
KEYWORDS: dict[str, list[tuple[str, str]]] = {
    "sunglasses": [("wayfarer", "wayfarer"), ("cat eye", "cat-eye"), ("cat-eye", "cat-eye"), ("aviator", "aviator"), ("pilot", "aviator"),
                   ("round", "round"), ("oval", "oval"), ("square", "square"), ("rectang", "rectangle"), ("hexagon", "geometric"),
                   ("geometric", "geometric"), ("octagon", "geometric"), ("hex", "geometric"), ("angular", "geometric")],
    "headwear": [("baseball", "baseball"), ("snapback", "baseball"), ("trucker", "baseball"), ("dad cap", "baseball"), ("cap", "baseball"),
                 ("fedora", "fedora"), ("trilby", "fedora"), ("panama", "fedora"), ("bucket", "bucket"), ("beanie", "beanie"),
                 ("wide brim", "wide-brim"), ("wide-brim", "wide-brim"), ("sun hat", "wide-brim"), ("floppy", "wide-brim"),
                 ("cowboy", "wide-brim"), ("beret", "beret"), ("boater", "boater"), ("newsboy", "beret"), ("flat cap", "beret")],
    "earrings": [("chandelier", "chandelier"), ("teardrop", "teardrop"), ("huggie", "huggie"), ("threader", "drop"), ("hoop", "hoop"),
                 ("drop", "drop"), ("dangle", "drop"), ("linear", "drop"), ("stud", "stud"), ("cluster", "stud"), ("button", "stud")],
    "clothing": [("wrap", "wrap"), ("a-line", "a-line"), ("a line", "a-line"), ("skater", "fit-and-flare"), ("fit and flare", "fit-and-flare"),
                 ("fit-and-flare", "fit-and-flare"), ("peplum", "peplum"), ("empire", "empire"), ("bodycon", "bodycon"), ("sheath", "sheath"),
                 ("shift", "shift"), ("off-shoulder", "off-shoulder"), ("off shoulder", "off-shoulder"), ("boat neck", "boat-neck"),
                 ("v-neck", "v-neck"), ("v neck", "v-neck"), ("halter", "halter"), ("oversized", "oversized"), ("relaxed", "oversized"),
                 ("fitted", "fitted"), ("slim", "fitted"), ("knit", "fitted"), ("tank", "tank"), ("cami", "tank"), ("maxi", "maxi")],
}

# face shape -> style -> 0..1   (sunglasses use rules.json instead)
STYLE_FIT: dict[str, dict[str, dict[str, float]]] = {
    "headwear": {
        "oval":   {"baseball": 0.9, "fedora": 0.95, "bucket": 0.85, "beanie": 0.9, "wide-brim": 0.9, "beret": 0.85, "boater": 0.85},
        "round":  {"baseball": 0.85, "fedora": 0.95, "bucket": 0.55, "beanie": 0.7, "wide-brim": 0.6, "beret": 0.5, "boater": 0.8},
        "square": {"baseball": 0.7, "fedora": 0.85, "bucket": 0.85, "beanie": 0.8, "wide-brim": 0.9, "beret": 0.85, "boater": 0.6},
        "heart":  {"baseball": 0.75, "fedora": 0.8, "bucket": 0.9, "beanie": 0.7, "wide-brim": 0.8, "beret": 0.85, "boater": 0.75},
        "oblong": {"baseball": 0.75, "fedora": 0.7, "bucket": 0.9, "beanie": 0.6, "wide-brim": 0.95, "beret": 0.85, "boater": 0.85},
    },
    "earrings": {
        "oval":   {"stud": 0.9, "hoop": 0.9, "huggie": 0.85, "drop": 0.9, "teardrop": 0.9, "chandelier": 0.85},
        "round":  {"stud": 0.6, "hoop": 0.55, "huggie": 0.6, "drop": 0.95, "teardrop": 0.85, "chandelier": 0.75},
        "square": {"stud": 0.7, "hoop": 0.95, "huggie": 0.85, "drop": 0.8, "teardrop": 0.9, "chandelier": 0.8},
        "heart":  {"stud": 0.75, "hoop": 0.8, "huggie": 0.75, "drop": 0.8, "teardrop": 0.95, "chandelier": 0.95},
        "oblong": {"stud": 0.9, "hoop": 0.9, "huggie": 0.95, "drop": 0.55, "teardrop": 0.7, "chandelier": 0.6},
    },
}
BODY_FIT: dict[str, dict[str, float]] = {           # body proportion -> garment style -> 0..1
    "broad-shoulders": {"a-line": 0.95, "fit-and-flare": 0.95, "v-neck": 0.9, "wrap": 0.9, "halter": 0.85, "maxi": 0.8, "peplum": 0.7,
                        "empire": 0.8, "shift": 0.7, "sheath": 0.7, "bodycon": 0.6, "fitted": 0.7, "oversized": 0.7, "tank": 0.75,
                        "off-shoulder": 0.5, "boat-neck": 0.5},
    "balanced":        {"a-line": 0.85, "fit-and-flare": 0.85, "v-neck": 0.85, "wrap": 0.95, "halter": 0.85, "maxi": 0.85, "peplum": 0.85,
                        "empire": 0.8, "shift": 0.8, "sheath": 0.9, "bodycon": 0.9, "fitted": 0.9, "oversized": 0.75, "tank": 0.85,
                        "off-shoulder": 0.85, "boat-neck": 0.85},
    "fuller-hips":     {"a-line": 0.95, "fit-and-flare": 0.9, "v-neck": 0.8, "wrap": 0.9, "halter": 0.75, "maxi": 0.8, "peplum": 0.6,
                        "empire": 0.85, "shift": 0.7, "sheath": 0.65, "bodycon": 0.55, "fitted": 0.75, "oversized": 0.6, "tank": 0.7,
                        "off-shoulder": 0.95, "boat-neck": 0.95},
}
STYLE_LABELS = {"cat-eye": "cat-eye", "wide-brim": "wide-brimmed", "fit-and-flare": "fit-and-flare", "a-line": "A-line",
                "off-shoulder": "off-the-shoulder", "boat-neck": "boat-neck", "v-neck": "V-neck"}
REASONS: dict[str, dict[str, str]] = {
    "headwear": {"fedora": "A defined crown adds height and structure.", "baseball": "A curved peak frames the face without adding width.",
                 "bucket": "A soft, slightly dropped brim softens strong angles.", "beanie": "A close fit keeps the look clean and balanced.",
                 "wide-brim": "A wide brim balances a longer face.", "beret": "Worn at an angle, it softens the jawline.",
                 "boater": "A flat crown and straight brim add structure."},
    "earrings": {"stud": "Neat and close to the ear, so they never compete with your features.", "hoop": "Curves soften an angular jawline.",
                 "huggie": "Small and close, ideal when you want width rather than length.",
                 "drop": "Length draws the eye downwards and makes the face look longer.",
                 "teardrop": "Wider at the bottom, which balances a broader forehead.",
                 "chandelier": "Volume at jaw level balances the upper half of the face."},
    "clothing": {"a-line": "Flares from the waist, which balances your shoulders and hips.",
                 "fit-and-flare": "A fitted top and a fuller skirt even out your proportions.",
                 "wrap": "The wrap line defines the waist on almost every figure.", "v-neck": "A V neckline draws the eye down and narrows the shoulders.",
                 "off-shoulder": "An open neckline adds width at the shoulders to balance fuller hips.",
                 "boat-neck": "A wide neckline balances fuller hips.", "halter": "Halter straps draw the eye inwards from broad shoulders.",
                 "sheath": "A straight, close cut suits balanced proportions.", "bodycon": "A close fit follows balanced proportions.",
                 "fitted": "A close fit shows your natural shape.", "empire": "A high waistline lengthens the silhouette.",
                 "maxi": "A long line elongates the whole figure.", "peplum": "The flared hem adds shape at the waist.",
                 "shift": "A straight, easy cut that skims the body.", "oversized": "A relaxed cut that doesn't cling.",
                 "tank": "Simple straps keep the shoulders uncluttered."},
}


@dataclass(frozen=True)
class FaceProfile:
    probabilities: dict[str, float]               # over all five face shapes, sums to 1
    measurements: dict[str, float] | None = None
    overridden: bool = False                      # True when the person chose the shape themselves

    @property
    def primary(self) -> str:
        return max(self.probabilities, key=self.probabilities.get)


@dataclass(frozen=True)
class BodyProfile:
    shape: str                                    # broad-shoulders | balanced | fuller-hips
    shoulder_hip_ratio: float
    shoulder_cm: float | None = None


@dataclass(frozen=True)
class Item:
    """One of the merchant's products, as the recommender sees it."""
    sku: str
    name: str
    category: str
    attributes: dict = field(default_factory=dict)
    description: str = ""
    frame_shape: str = ""
    popularity: int = 0                           # try-on sessions in the last 30 days


@dataclass
class Pick:
    sku: str
    category: str
    percent: int
    label: str
    style: str
    reasons: list[str]
    basis: str                                    # face | body | popularity
    top_pick: bool = False

    def as_dict(self) -> dict:
        return {"sku": self.sku, "category": self.category, "percent": self.percent, "label": self.label, "style": self.style,
                "reasons": self.reasons, "reason": self.reasons[0] if self.reasons else "", "basis": self.basis, "top_pick": self.top_pick}


# ── profiles ────────────────────────────────────────────────────────────────
def make_profile(shape: str | None = None, probabilities: dict[str, float] | None = None,
                 measurements: dict[str, float] | None = None, overridden: bool = False) -> FaceProfile:
    """`overridden` (or no probabilities) means the shape is certain: all the weight goes on `shape`."""
    if shape not in SHAPES and not probabilities:
        raise ValueError(f"Unknown face shape: {shape!r}")
    if overridden or not probabilities:
        return FaceProfile({s: 1.0 if s == shape else 0.0 for s in SHAPES}, measurements, overridden)
    total = sum(max(probabilities.get(s, 0.0), 0.0) for s in SHAPES) or 1.0
    return FaceProfile({s: max(probabilities.get(s, 0.0), 0.0) / total for s in SHAPES}, measurements, False)


# MediaPipe world landmarks: 11/12 shoulders, 23/24 hips (hip JOINTS, so narrower than the hips' outline).
_SHOULDERS, _HIPS = (11, 12), (23, 24)


def body_profile(body: dict | None) -> BodyProfile | None:
    """From the pose result (tryon.vision.body.body_json). None when the body was not usable."""
    if not body or not body.get("usable"):
        return None
    world = body.get("world") or []
    pts = world if len(world) >= 25 else [lm[:3] for lm in body.get("landmarks") or []]
    if len(pts) < 25:
        return None

    def dist(a: int, b: int) -> float:
        return math.dist(pts[a][:3], pts[b][:3])

    shoulders, hips = dist(*_SHOULDERS), dist(*_HIPS)
    if hips <= 1e-6 or shoulders <= 1e-6:
        return None
    ratio = shoulders / hips
    # Typical shoulder-landmark / hip-joint ratio is ~1.35-1.55 (the hip joints sit inside the hips' outline).
    shape = "broad-shoulders" if ratio > 1.6 else "fuller-hips" if ratio < 1.3 else "balanced"
    return BodyProfile(shape, round(ratio, 3), round(shoulders * 100, 1) if len(world) >= 25 else None)


# ── style of a product ──────────────────────────────────────────────────────
def style_of(item: Item) -> str:
    a = {str(k).lower(): v for k, v in (item.attributes or {}).items()}
    if item.category == "sunglasses":
        for v in (item.frame_shape, a.get("frame_shape"), a.get("shape"), a.get("style")):
            if isinstance(v, str) and v.strip():
                found = _keyword(item.category, v)
                if found:
                    return found
    else:
        for key in ("style", "type", "fit", "neckline", "silhouette"):
            v = a.get(key)
            if isinstance(v, str) and v.strip():
                found = _keyword(item.category, v)
                if found:
                    return found
    return _keyword(item.category, f"{item.name} {item.description[:300]}") or ""


def _keyword(category: str, text: str) -> str:
    t = " " + re.sub(r"\s+", " ", text.lower()) + " "
    for word, style in KEYWORDS.get(category, []):
        if word in t:
            return style
    return ""


def _label(percent: int, rules: Rules | None) -> str:
    if rules is not None:
        return rules.label_for(percent)
    return "Excellent match" if percent >= 90 else "Great match" if percent >= 80 else "Good match" if percent >= 70 else "Worth a try"


def _pretty(style: str) -> str:
    return STYLE_LABELS.get(style, style.replace("-", " "))


# ── scoring ─────────────────────────────────────────────────────────────────
def _face_score(rules: Rules, face: FaceProfile, item: Item, style: str) -> tuple[float, list[str]]:
    reasons: list[str] = []
    primary = face.primary
    if item.category == "sunglasses":
        if style in rules.frame_shapes:
            score = sum(p * rules.frame_score(f, style) for f, p in face.probabilities.items())
            if (s := rules.pairing(primary, style)):
                reasons.append(s)
        else:
            score = NEUTRAL
        a = item.attributes or {}
        try:
            aspect = float(a["frame_width_mm"]) / float(a["lens_height_mm"])
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            aspect = None
        length = (face.measurements or {}).get("length_cheek")
        if aspect and length:
            ratio = aspect / (_IDEAL_ASPECT_K / length)
            z = math.log(ratio) / 0.22
            prop = math.exp(-0.5 * z * z)
            w = rules.weights
            score = (w["shape"] * score + w["proportion"] * prop) / (w["shape"] + w["proportion"])
            if (s := explain.proportion_note("slim" if ratio > 1.2 else "deep" if ratio < 1 / 1.2 else "balanced")):
                reasons.append(s)
    else:
        table = STYLE_FIT[item.category]
        if style and style in table[primary]:
            score = sum(p * table[f].get(style, NEUTRAL) for f, p in face.probabilities.items())
            if score >= 0.75 and (s := REASONS[item.category].get(style)):
                reasons.append(s)
        else:
            score = NEUTRAL
    if face.measurements and not face.overridden and score >= 0.75 and (s := explain.personal_note(primary, face.measurements)):
        reasons.append(s)
    return score, reasons


def _body_score(body: BodyProfile, style: str) -> tuple[float, list[str]]:
    table = BODY_FIT[body.shape]
    if not style or style not in table:
        return NEUTRAL, []
    score = table[style]
    return score, [REASONS["clothing"][style]] if score >= 0.8 and style in REASONS["clothing"] else []


def recommend(rules: Rules, items: list[Item], *, face: FaceProfile | None = None, body: BodyProfile | None = None,
              also_tried: dict[str, int] | None = None, exclude: set[str] | frozenset = frozenset(),
              limit: int = TOP_PICKS) -> list[Pick]:
    """Best match first. Face categories need `face`, clothing needs `body`; without them the ranking falls back to what
    shoppers try on most, and says so. `also_tried` maps SKU -> sessions where it was tried with the current product."""
    also_tried = also_tried or {}
    most_together = max(also_tried.values(), default=0)
    most_popular = max((i.popularity for i in items), default=0)
    out: list[Pick] = []
    for item in items:
        if item.sku in exclude:
            continue
        style = style_of(item)
        reasons: list[str] = []
        if item.category == "clothing" and body is not None:
            score, reasons = _body_score(body, style)
            basis = "body"
        elif item.category != "clothing" and face is not None:
            score, reasons = _face_score(rules, face, item, style)
            basis = "face"
        else:
            score, basis = NEUTRAL, "popularity"
        if most_popular:
            score += 0.04 * item.popularity / most_popular
        together = also_tried.get(item.sku, 0)
        if together and most_together:
            score += 0.08 * together / most_together
            reasons.append("Shoppers who tried this product also tried this one.")
        if basis == "popularity" and not reasons:
            reasons.append("Popular with other shoppers on this store.")
        if not reasons:
            reasons.append(f"Another {_pretty(style)} style you can try on right now." if style else "Another option you can try on right now.")
        percent = max(35, min(98, round(score * 98)))                     # never promise 100 %
        out.append(Pick(item.sku, item.category, percent, _label(percent, rules), style, reasons[:3], basis))
    out.sort(key=lambda p: (-p.percent, p.sku))
    for n, p in enumerate(out):
        p.top_pick = n < min(limit or TOP_PICKS, TOP_PICKS)
    return out[:limit] if limit else out


def describe_shopper(face: FaceProfile | None, body: BodyProfile | None, rules: Rules | None = None) -> dict:
    """What the ranking was based on, in plain words (shown to the shopper)."""
    out: dict = {}
    if face is not None:
        label = rules.face_shapes[face.primary]["label"] if rules else face.primary.title()
        out["face_shape"] = {"key": face.primary, "label": label}
    if body is not None:
        out["body"] = {"key": body.shape, "label": {"broad-shoulders": "Shoulders broader than hips", "balanced": "Balanced shoulders and hips",
                                                    "fuller-hips": "Hips fuller than shoulders"}[body.shape],
                       "estimated": True}
    return out


def pretty_style(style: str) -> str:
    return _pretty(style)
