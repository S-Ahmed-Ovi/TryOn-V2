"""Widget appearance and behaviour settings: defaults, validation and the public shape the SDK and widget read.

Stored in widget_settings (columns for the original fields, settings_json for the rest), so no migration is needed when an
option is added here.
"""
from __future__ import annotations

import re
from typing import Any

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

DEFAULTS: dict[str, Any] = {
    "primary_color": "#111111",
    "secondary_color": "#f4f1ec",
    "button_text": "Try on virtually",
    "logo_url": "",
    "language": "en",
    "theme": "light",                 # light | dark
    "radius": "soft",                 # sharp | soft | round
    "modal": {"size": "large", "backdrop_close": True, "backdrop_opacity": 0.58},
    "camera": {"default_mode": "choose", "allow_photo": True, "allow_live": True, "mirror": True},
    "mobile": {"fullscreen": True, "prefer_photo_on_slow_devices": True},
    "behavior": {"show_product_list": True, "show_prices": True, "allow_snapshot": True, "show_quality_notice": True,
                 "same_category_only": True},
}

CHOICES = {
    ("theme",): ("light", "dark"),
    ("radius",): ("sharp", "soft", "round"),
    ("language",): ("en",),
    ("modal", "size"): ("medium", "large", "fullscreen"),
    ("camera", "default_mode"): ("choose", "photo", "live"),
}
BOOLS = {("modal", "backdrop_close"), ("camera", "allow_photo"), ("camera", "allow_live"), ("camera", "mirror"),
         ("mobile", "fullscreen"), ("mobile", "prefer_photo_on_slow_devices"), ("behavior", "show_product_list"),
         ("behavior", "show_prices"), ("behavior", "allow_snapshot"), ("behavior", "show_quality_notice"),
         ("behavior", "same_category_only")}


class WidgetConfigError(ValueError):
    pass


def merged(stored: dict | None) -> dict:
    """Defaults overlaid with what is stored (unknown keys are dropped)."""
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULTS.items()}
    for k, v in (stored or {}).items():
        if k not in out:
            continue
        if isinstance(out[k], dict) and isinstance(v, dict):
            out[k].update({kk: vv for kk, vv in v.items() if kk in out[k]})
        elif not isinstance(out[k], dict):
            out[k] = v
    return out


def validate(raw: dict) -> dict:
    """A full, checked settings object from a (possibly partial) request body."""
    if not isinstance(raw, dict):
        raise WidgetConfigError("Settings must be a JSON object.")
    unknown = sorted(set(raw) - set(DEFAULTS))
    if unknown:
        raise WidgetConfigError(f"Unknown setting(s): {', '.join(unknown)}.")
    out = merged({})
    for k, v in raw.items():
        if isinstance(DEFAULTS[k], dict):
            if not isinstance(v, dict):
                raise WidgetConfigError(f"{k} must be an object.")
            bad = sorted(set(v) - set(DEFAULTS[k]))
            if bad:
                raise WidgetConfigError(f"Unknown setting(s) in {k}: {', '.join(bad)}.")
            out[k].update(v)
        else:
            out[k] = v
    for c in ("primary_color", "secondary_color"):
        if not isinstance(out[c], str) or not HEX.match(out[c]):
            raise WidgetConfigError("Colours must look like #1a2b3c.")
        out[c] = out[c].lower()
    text = out["button_text"]
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 40:
        raise WidgetConfigError("The button text must be 1-40 characters.")
    out["button_text"] = text.strip()
    logo = (out["logo_url"] or "").strip()
    if logo and not re.match(r"^(https?://|/brand/)", logo):
        raise WidgetConfigError("The logo address must start with http://, https:// or be an uploaded logo.")
    out["logo_url"] = logo
    for path, allowed in CHOICES.items():
        node = out
        for p in path[:-1]:
            node = node[p]
        if node[path[-1]] not in allowed:
            raise WidgetConfigError(f"{'.'.join(path)} must be one of: {', '.join(allowed)}.")
    for path in BOOLS:
        node = out[path[0]]
        if not isinstance(node[path[1]], bool):
            raise WidgetConfigError(f"{'.'.join(path)} must be true or false.")
    op = out["modal"]["backdrop_opacity"]
    if not isinstance(op, (int, float)) or isinstance(op, bool) or not 0 <= op <= 0.95:
        raise WidgetConfigError("modal.backdrop_opacity must be between 0 and 0.95.")
    if not (out["camera"]["allow_photo"] or out["camera"]["allow_live"]):
        raise WidgetConfigError("Allow at least one of photo and live camera.")
    return out


def public(cfg: dict) -> dict:
    """What the SDK may read with a public key (all of it is presentation; nothing secret)."""
    return {k: cfg[k] for k in ("primary_color", "secondary_color", "button_text", "logo_url", "language", "theme", "radius",
                                "modal", "camera", "mobile", "behavior")}
