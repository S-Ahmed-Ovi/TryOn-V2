"""Retailer dashboard API: Analytics and account settings. The tenant always comes from the signed-in user's token (dash_ctx)."""
from __future__ import annotations

from fastapi import Depends, Request
from pydantic import BaseModel, Field

from tryon.platform import categories
from tryon.saas import catalog, rollups, services  # noqa: F401
from tryon.saas.events_writer import drain
from tryon.saas.api.dashboard._common import (  # noqa: F401
    _store,
    _store_json,
    _tenant_scope,
    now,
    router,
)
from tryon.saas.deps import (
    DashCtx,
    dash_ctx,
    database,
)
from tryon.saas.models import (
    Tenant,
)


# ═══ analytics & settings ═════════════════════════════════════════════════
@router.get("/analytics")
def analytics(request: Request, days: int = 30, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """3.1: read from the daily rollups (plus today, computed live) instead of counting raw events on every load.
    Same JSON as 3.0. 'photos_analyzed' and 'top_products' now cover the chosen period (3.0: all time)."""
    days = max(1, min(days, 365))
    drain(request.app)                                   # events queued a moment ago are counted
    tz = request.app.state.settings.report_timezone
    with _tenant_scope(request, ctx) as s:
        out = rollups.analytics(s, ctx.tenant_id, days=days, tz=tz)
        out["recent"] = rollups.recent_events(s, ctx.tenant_id)
        out["legacy"] = {"photos_analyzed": out["photos_analyzed"], "top_products": out["top_products"]}
        return out


class SettingsBody(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    sells: list[str] | None = Field(None, max_length=4)


@router.get("/settings")
def get_settings(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with database(request).system() as s:
        t = s.get(Tenant, ctx.tenant_id)
        return {"tenant": {"id": t.id, "public_id": t.public_id, "name": t.name, "slug": t.slug, "status": t.status,
                           "created_at": services.iso(t.created_at), "sells": [c for c in (t.sells or "").split(",") if c]},
                "user": {"email": ctx.email, "name": ctx.name, "role": ctx.role},
                "categories": [{"key": c.key, "label": c.label} for c in categories.CATEGORIES.values()],
                "email_enabled": request.app.state.mailer.enabled}


@router.put("/settings")
def put_settings(body: SettingsBody, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with database(request).system() as s:
        t = s.get(Tenant, ctx.tenant_id)
        t.name = body.name.strip()
        if body.sells is not None:
            t.sells = ",".join(c for c in dict.fromkeys(body.sells) if categories.is_valid(c))
        return {"tenant": {"name": t.name, "sells": [c for c in (t.sells or "").split(",") if c]}}
