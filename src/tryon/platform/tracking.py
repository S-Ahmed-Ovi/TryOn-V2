"""Tracking configuration: how one 3D model is placed on what the tracker finds.

Every model a merchant uploads has its own origin, orientation and units. Instead of rewriting the file, TryOn stores a
small configuration next to it and the browser adapter applies it:

    p_m      = units_to_metres * p_file                       (the file's own coordinates, in metres)
    p_anchor = R(rotation) * ((p_m - pivot) * scale) + offset  (the anchor frame of the category)

`pivot` is the point of the model (metres, model space) that is put on the category's anchor; `rotation` (degrees, applied
as X, then Y, then Z, about the pivot) turns the model into TryOn's axes (+x to the image right, +y up, +z towards the
camera / out of the face); `offset` (metres, anchor frame) is a fine adjustment. Category options are in `options`.

The full contract (also used by the external WearCap / WearDress teams) is docs/integration/TRACKING_CONFIG_SPEC.md and
the JSON Schema docs/integration/schemas/tracking-config.schema.json. Keep the three in step.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from tryon.platform import categories

SCHEMA = "tryon.tracking/1"
UNITS = {"m": 1.0, "cm": 0.01, "mm": 0.001, "in": 0.0254}

# Per-category option defaults and the allowed values / ranges of each option.
OPTION_DEFAULTS: dict[str, dict[str, Any]] = {
    "sunglasses": {"tilt_deg": 4.0},
    "headwear": {"tilt_deg": 0.0, "head_occluder_scale": 0.97},
    "earrings": {"ears": "both", "hang": "gravity", "face_angle_deg": 65.0, "mirror_right": True, "lobe_offset_cm": [0.0, 0.0, 0.0]},
    "clothing": {"region": "upper", "reference": {"width_m": 0.36, "length_m": 0.48}, "fit": {"width": 1.0, "length": 1.0},
                 "occlusion": {"arms": True}},
}
REGIONS = ("upper", "lower", "full")
REGION_REFERENCE = {                                # body distances the reference values describe (MediaPipe joints)
    "upper": {"width_m": 0.36, "length_m": 0.48},   # shoulder joints apart; shoulder-joint midpoint -> hip-joint midpoint
    "full": {"width_m": 0.36, "length_m": 0.48},
    "lower": {"width_m": 0.28, "length_m": 0.42},   # hip joints apart; hip-joint midpoint -> knee midpoint
}


class ConfigError(ValueError):
    """A configuration that cannot be used. The message says which field and why (shown in the dashboard)."""


def _num(value: Any, name: str, lo: float, hi: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{name} must be a number.") from exc
    if not math.isfinite(v) or not lo <= v <= hi:
        raise ConfigError(f"{name} must be between {lo:g} and {hi:g}.")
    return round(v, 6)


def _vec(value: Any, name: str, limit: float) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ConfigError(f"{name} must be a list of three numbers [x, y, z].")
    return [_num(v, f"{name}[{i}]", -limit, limit) for i, v in enumerate(value)]


def default_config(category_key: str, units: str = "m") -> dict:
    cat = categories.get(category_key)
    return {"schema": SCHEMA, "category": cat.key, "anchor": cat.anchors[0], "units": units, "pivot": [0.0, 0.0, 0.0],
            "rotation": [0.0, 0.0, 0.0], "scale": 1.0, "offset": [0.0, 0.0, 0.0], "occlusion": {"head": cat.tracker == "face"},
            "options": _deep_copy(OPTION_DEFAULTS[cat.key])}


def _deep_copy(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: _deep_copy(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_deep_copy(x) for x in v]
    return v


def validate(raw: Any, category_key: str | None = None) -> dict:
    """A complete, normalised configuration, or ConfigError. Missing fields take their defaults; unknown fields are refused
    (a typo would otherwise be silently ignored)."""
    if not isinstance(raw, dict):
        raise ConfigError("The tracking configuration must be a JSON object.")
    cat_key = raw.get("category") or category_key
    if category_key and raw.get("category") and raw["category"] != category_key:
        raise ConfigError(f"This configuration is for '{raw['category']}' but the product is '{category_key}'.")
    try:
        cat = categories.get(cat_key)
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
    allowed = {"schema", "category", "anchor", "units", "pivot", "rotation", "scale", "offset", "occlusion", "options"}
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise ConfigError(f"Unknown field(s): {', '.join(unknown)}.")
    if raw.get("schema", SCHEMA) != SCHEMA:
        raise ConfigError(f"schema must be '{SCHEMA}'.")
    out = default_config(cat.key)
    anchor = raw.get("anchor", cat.anchors[0])
    if anchor not in cat.anchors:
        raise ConfigError(f"anchor must be one of: {', '.join(cat.anchors)}.")
    out["anchor"] = anchor
    units = raw.get("units", "m")
    if units not in UNITS:
        raise ConfigError(f"units must be one of: {', '.join(UNITS)}.")
    out["units"] = units
    if "pivot" in raw:
        out["pivot"] = _vec(raw["pivot"], "pivot", 10.0)
    if "rotation" in raw:
        out["rotation"] = _vec(raw["rotation"], "rotation", 360.0)
    if "scale" in raw:
        out["scale"] = _num(raw["scale"], "scale", 0.05, 20.0)
    if "offset" in raw:
        out["offset"] = _vec(raw["offset"], "offset", 1.0)
    occ = raw.get("occlusion", {})
    if not isinstance(occ, dict) or set(occ) - {"head"}:
        raise ConfigError("occlusion may only contain {\"head\": true|false}.")
    if "head" in occ:
        out["occlusion"]["head"] = bool(occ["head"])
    out["options"] = _options(cat.key, raw.get("options", {}))
    return out


def _options(key: str, raw: Any) -> dict:
    if not isinstance(raw, dict):
        raise ConfigError("options must be a JSON object.")
    defaults = OPTION_DEFAULTS[key]
    unknown = sorted(set(raw) - set(defaults))
    if unknown:
        raise ConfigError(f"Unknown option(s) for {key}: {', '.join(unknown)}.")
    o = _deep_copy(defaults)
    if key == "sunglasses":
        if "tilt_deg" in raw:
            o["tilt_deg"] = _num(raw["tilt_deg"], "options.tilt_deg", -30, 30)
    elif key == "headwear":
        if "tilt_deg" in raw:
            o["tilt_deg"] = _num(raw["tilt_deg"], "options.tilt_deg", -45, 45)
        if "head_occluder_scale" in raw:
            o["head_occluder_scale"] = _num(raw["head_occluder_scale"], "options.head_occluder_scale", 0.7, 1.2)
    elif key == "earrings":
        if "ears" in raw:
            if raw["ears"] not in ("both", "left", "right"):
                raise ConfigError("options.ears must be 'both', 'left' or 'right'.")
            o["ears"] = raw["ears"]
        if "hang" in raw:
            if raw["hang"] not in ("gravity", "rigid"):
                raise ConfigError("options.hang must be 'gravity' or 'rigid'.")
            o["hang"] = raw["hang"]
        if "face_angle_deg" in raw:
            o["face_angle_deg"] = _num(raw["face_angle_deg"], "options.face_angle_deg", -90, 90)
        if "mirror_right" in raw:
            o["mirror_right"] = bool(raw["mirror_right"])
        if "lobe_offset_cm" in raw:
            o["lobe_offset_cm"] = _vec(raw["lobe_offset_cm"], "options.lobe_offset_cm", 3.0)
    elif key == "clothing":
        if "region" in raw:
            if raw["region"] not in REGIONS:
                raise ConfigError(f"options.region must be one of: {', '.join(REGIONS)}.")
            o["region"] = raw["region"]
            o["reference"] = dict(REGION_REFERENCE[o["region"]])
        if "reference" in raw:
            ref = raw["reference"]
            if not isinstance(ref, dict) or set(ref) - {"width_m", "length_m"}:
                raise ConfigError("options.reference must be {\"width_m\": number, \"length_m\": number}.")
            if "width_m" in ref:
                o["reference"]["width_m"] = _num(ref["width_m"], "options.reference.width_m", 0.05, 1.5)
            if "length_m" in ref:
                o["reference"]["length_m"] = _num(ref["length_m"], "options.reference.length_m", 0.05, 2.0)
        if "fit" in raw:
            fit = raw["fit"]
            if not isinstance(fit, dict) or set(fit) - {"width", "length"}:
                raise ConfigError("options.fit must be {\"width\": number, \"length\": number}.")
            for k in ("width", "length"):
                if k in fit:
                    o["fit"][k] = _num(fit[k], f"options.fit.{k}", 0.5, 2.0)
        if "occlusion" in raw:
            occ = raw["occlusion"]
            if not isinstance(occ, dict) or set(occ) - {"arms"}:
                raise ConfigError("options.occlusion must be {\"arms\": true|false}.")
            if "arms" in occ:
                o["occlusion"]["arms"] = bool(occ["arms"])
    return o


# ── automatic first guess from a model's geometry ─────────────────────────
def guess_units(category_key: str, largest_dimension_file_units: float) -> str:
    """The unit that makes the model's largest dimension most plausible for its category."""
    lo, hi = categories.get(category_key).size_range_m
    target = math.sqrt(lo * hi)
    best, best_err = "m", float("inf")
    for unit in ("m", "cm", "mm", "in"):
        size = largest_dimension_file_units * UNITS[unit]
        err = abs(math.log(max(size, 1e-12) / target)) + (0 if lo <= size <= hi else 4)
        if err < best_err:
            best, best_err = unit, err
    return best


def suggest_config(category_key: str, points_file_units: np.ndarray, units: str | None = None) -> tuple[dict, list[str]]:
    """A starting configuration from the model's vertices (file units): units, pivot and, for clothing, the region.
    Returns (config, notes). The merchant refines it in the dashboard preview; nothing is written into the file."""
    cat = categories.get(category_key)
    pts = np.asarray(points_file_units, float)
    if pts.ndim != 2 or pts.shape[1] != 3 or len(pts) == 0:
        raise ConfigError("The model has no vertices.")
    notes: list[str] = []
    extent = float(np.ptp(pts, axis=0).max())
    units = units or guess_units(cat.key, extent)
    k = UNITS[units]
    p = pts * k
    lo, hi = p.min(0), p.max(0)
    size = hi - lo
    largest = float(size.max())
    rlo, rhi = cat.size_range_m
    if not rlo <= largest <= rhi:
        notes.append(f"Read as '{units}', the model is {largest * 100:.1f} cm across; {cat.label.lower()} are usually "
                     f"{rlo * 100:.0f}-{rhi * 100:.0f} cm. Check the units.")
    cfg = default_config(cat.key, units)
    centre = (lo + hi) / 2
    if cat.key == "sunglasses":
        front = p[p[:, 2] > hi[2] - 0.15 * max(size[2], 1e-9)]
        cfg["pivot"] = [float(centre[0]), float((front[:, 1].min() + front[:, 1].max()) / 2), float(hi[2] - 0.004)]
    elif cat.key == "headwear":
        dome = p[p[:, 1] > lo[1] + 0.5 * size[1]]                         # the crown, without the brim
        cx, cz = float(dome[:, 0].mean()), float((dome[:, 2].min() + dome[:, 2].max()) / 2)
        back = p[(np.abs(p[:, 0] - cx) < 0.25 * max(size[0], 1e-9)) & (p[:, 2] < cz)]   # back of the band: no front brim there
        cfg["pivot"] = [cx, float(back[:, 1].min() if len(back) else lo[1]), cz]
        notes.append("Pivot: the bottom of the hat, under the middle of the crown. The crown band sits on the forehead.")
    elif cat.key == "earrings":
        top = p[p[:, 1] > hi[1] - 0.1 * max(size[1], 1e-9)]
        cfg["pivot"] = [float(top[:, 0].mean()), float(hi[1]), float(top[:, 2].mean())]
        notes.append("Pivot: the top of the earring (where it goes through the earlobe).")
    elif cat.key == "clothing":
        # a garment taller than it is wide from the shoulders down is a dress; one that starts at the waist is lower body
        region = "full" if size[1] > 1.4 * size[0] and size[1] > 0.8 else "upper"
        cfg["options"]["region"] = region
        cfg["options"]["reference"] = dict(REGION_REFERENCE[region])
        drop = 0.05 if region != "lower" else 0.10
        cfg["pivot"] = [float(centre[0]), float(hi[1] - drop), float(centre[2])]
        notes.append(f"Region guessed as '{region}'. Pivot: {drop * 100:.0f} cm below the top of the garment, the height of the "
                     "shoulder joints. Change the region for skirts and trousers.")
    return validate(cfg, cat.key), notes


def apply(config: dict, points_file_units: np.ndarray) -> np.ndarray:
    """The model's points in the anchor frame (metres). The browser adapters do the same (static/engine/transform.js)."""
    pts = np.asarray(points_file_units, float) * UNITS[config["units"]]
    pts = (pts - np.asarray(config["pivot"])) * config["scale"]
    return pts @ rotation_matrix(config["rotation"]).T + np.asarray(config["offset"])


def rotation_matrix(deg_xyz) -> np.ndarray:
    """R = Rz @ Ry @ Rx: the X rotation is applied first."""
    ax, ay, az = (math.radians(float(a)) for a in deg_xyz)
    cx, sx, cy, sy, cz, sz = math.cos(ax), math.sin(ax), math.cos(ay), math.sin(ay), math.cos(az), math.sin(az)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Rz @ Ry @ Rx
