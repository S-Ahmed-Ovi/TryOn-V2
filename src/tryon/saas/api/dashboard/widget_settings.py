"""Retailer dashboard API: Widget customisation. The tenant always comes from the signed-in user's token (dash_ctx)."""
from __future__ import annotations

import time
from pathlib import Path

from fastapi import Depends, File, HTTPException, Request, UploadFile
from sqlalchemy import select

from tryon.platform import widget_config as wcfg
from tryon.saas.api.dashboard._common import (  # noqa: F401
    _store,
    _store_json,
    _tenant_scope,
    now,
    router,
)
from tryon.saas.api.widget import settings_of
from tryon.saas.deps import (
    DashCtx,
    dash_ctx,
)
from tryon.saas.models import (
    WidgetSettings,
)


# ═══ widget customisation ═════════════════════════════════════════════════
def _widget_json(w: WidgetSettings) -> dict:
    return settings_of(w)


@router.get("/widget")
def get_widget(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        w = s.scalar(select(WidgetSettings).where(WidgetSettings.tenant_id == ctx.tenant_id))
        return {"settings": _widget_json(w), "tenant_name": ctx.tenant_name, "defaults": wcfg.DEFAULTS}


@router.put("/widget")
def put_widget(body: dict, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Save the widget's look and behaviour. Fields you leave out keep their current value."""
    with _tenant_scope(request, ctx) as s:
        w = s.scalar(select(WidgetSettings).where(WidgetSettings.tenant_id == ctx.tenant_id))
        current = _widget_json(w)
        merged = {k: ({**current[k], **body[k]} if isinstance(current.get(k), dict) and isinstance(body.get(k), dict) else body.get(k, current[k]))
                  for k in current}
        extra = sorted(set(body) - set(current))
        if extra:
            raise HTTPException(422, f"Unknown setting(s): {', '.join(extra)}.")
        try:
            cfg = wcfg.validate(merged)
        except wcfg.WidgetConfigError as exc:
            raise HTTPException(422, str(exc)) from exc
        w.primary_color, w.secondary_color, w.button_text = cfg["primary_color"], cfg["secondary_color"], cfg["button_text"]
        w.logo_url, w.language = cfg["logo_url"], cfg["language"]
        w.settings_json = {k: cfg[k] for k in ("theme", "radius", "modal", "camera", "mobile", "behavior")}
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


