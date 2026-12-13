"""Retailer dashboard API: Overview and onboarding status. The tenant always comes from the signed-in user's token (dash_ctx)."""
from __future__ import annotations

from fastapi import Depends, Request
from sqlalchemy import func, select

from tryon.platform import categories
from tryon.saas import services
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
)
from tryon.saas.models import (
    AllowedDomain,
    Asset,
    Event,
    Product,
    TryOnSession,
)
from tryon.saas.events_writer import drain


# ═══ overview & onboarding status ═════════════════════════════════════════
def _counts(s, tid: int) -> dict:
    total = s.scalar(select(func.count()).select_from(Product).where(Product.tenant_id == tid)) or 0
    active = s.scalar(select(func.count()).select_from(Product).where(Product.tenant_id == tid, Product.status == "active")) or 0
    with_model = s.scalar(select(func.count(func.distinct(Asset.product_id))).where(
        Asset.tenant_id == tid, Asset.product_id.is_not(None), Asset.status == "ready")) or 0
    # 3.1: one row per try-on in tryon_sessions (index-only scan) instead of DISTINCT over every raw event
    sessions = s.scalar(select(func.count()).select_from(TryOnSession).where(TryOnSession.tenant_id == tid)) or 0
    by_cat = dict(s.execute(select(Product.category_key, func.count()).where(Product.tenant_id == tid).group_by(Product.category_key)).all())
    return {"products": total, "active_products": active, "with_model": with_model, "without_model": max(total - with_model, 0), "sessions": sessions,
            "by_category": [{"category": k, "label": categories.get(k).label, "products": by_cat.get(k, 0)} for k in categories.CATEGORIES]}


@router.get("/overview")
def overview(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    drain(request.app)                                   # the merchant sees their own test try-ons at once
    with _tenant_scope(request, ctx) as s:
        store = _store(s, ctx.tenant_id)
        feed = []
        if store:
            feed.append({"at": services.iso(store.created_at), "text": f"Connected {store.store_name} ({store.store_url})"})
            if store.last_synced_at:
                sm = store.last_sync_summary or {}
                feed.append({"at": services.iso(store.last_synced_at), "text": f"Synchronised products: {sm.get('created', 0)} new, "
                             f"{sm.get('updated', 0)} updated, {sm.get('models_matched', 0)} linked to 3D models"})
        for a in s.scalars(select(Asset).where(Asset.tenant_id == ctx.tenant_id).order_by(Asset.id.desc()).limit(5)):
            feed.append({"at": services.iso(a.created_at), "text": f"3D model {a.name or a.sku_hint or a.id} added ({'demo library' if a.source == 'demo_library' else 'uploaded'})"})
        for e in s.scalars(select(Event).where(Event.tenant_id == ctx.tenant_id, Event.event_type == "widget_opened").order_by(Event.created_at.desc()).limit(5)):
            feed.append({"at": services.iso(e.created_at), "text": f"A customer opened the try-on for {e.sku or 'a product'}"})
        feed.sort(key=lambda x: x["at"] or "", reverse=True)
        return {"tenant": {"id": ctx.tenant_id, "public_id": ctx.tenant_public_id, "name": ctx.tenant_name},
                "store": _store_json(store), "counts": _counts(s, ctx.tenant_id), "activity": feed[:8]}


@router.get("/status")
def connection_status(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """The onboarding checklist the retailer works through (also the 'connection status' on the integration page)."""
    drain(request.app)
    with _tenant_scope(request, ctx) as s:
        store = _store(s, ctx.tenant_id)
        domains = s.scalar(select(func.count()).select_from(AllowedDomain).where(AllowedDomain.tenant_id == ctx.tenant_id, AllowedDomain.status == "active")) or 0
        c = _counts(s, ctx.tenant_id)
        opened = s.scalar(select(TryOnSession.id).where(TryOnSession.tenant_id == ctx.tenant_id).limit(1)) is not None
        steps = [
            {"key": "store", "label": "Connect your website", "done": store is not None},
            {"key": "sync", "label": "Synchronise products", "done": bool(store and store.last_synced_at)},
            {"key": "models", "label": "Add 3D models", "done": c["with_model"] > 0},
            {"key": "script", "label": "Install the script on your website", "done": bool(store and store.sdk_last_seen_at)},
            {"key": "tryon", "label": "Run a try-on from your website", "done": opened > 0},
        ]
        return {"steps": steps, "domains": domains, "store_status": store.status if store else "not_connected",
                "sdk_last_seen_at": services.iso(store.sdk_last_seen_at) if store else None}


