"""Retailer dashboard API: Analytics and account settings. The tenant always comes from the signed-in user's token (dash_ctx)."""
from __future__ import annotations

from fastapi import Depends, Request
from pydantic import BaseModel, Field

from tryon.platform import categories
from tryon.saas import catalog, services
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
    days = max(1, min(days, 365))
    with _tenant_scope(request, ctx) as s:
        legacy = services.analytics(s, ctx.tenant_id, days=min(days, 60))
        return {**legacy, **catalog.analytics(s, ctx.tenant_id, days=days), "legacy": {"photos_analyzed": legacy["photos_analyzed"],
                                                                                        "top_products": legacy["top_products"]},
                "top_products": legacy["top_products"], "recent": legacy["recent"], "photos_analyzed": legacy["photos_analyzed"]}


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
