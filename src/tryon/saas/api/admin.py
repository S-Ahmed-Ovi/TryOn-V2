"""Simple platform administrator view: all tenants at a glance."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select

from tryon.saas import services
from tryon.saas.deps import DashCtx, admin_ctx, database
from tryon.saas.models import Asset, ConnectedStore, Event, Product, Tenant, User

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


@router.get("/overview")
def overview(request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:                 # system session: sees every tenant
        products = dict(s.execute(select(Product.tenant_id, func.count()).group_by(Product.tenant_id)).all())
        models = dict(s.execute(select(Asset.tenant_id, func.count()).where(Asset.product_id.is_not(None)).group_by(Asset.tenant_id)).all())
        sessions = dict(s.execute(select(Event.tenant_id, func.count(func.distinct(Event.session_id))).where(Event.event_type == "widget_opened").group_by(Event.tenant_id)).all())
        stores = {st.tenant_id: st for st in s.scalars(select(ConnectedStore))}
        rows = []
        for t in s.scalars(select(Tenant).order_by(Tenant.id)):
            st = stores.get(t.id)
            rows.append({"id": t.id, "public_id": t.public_id, "name": t.name, "slug": t.slug, "status": t.status, "created_at": services.iso(t.created_at),
                         "store_url": st.store_url if st else None, "last_synced_at": services.iso(st.last_synced_at) if st else None,
                         "products": products.get(t.id, 0), "models": models.get(t.id, 0), "sessions": sessions.get(t.id, 0)})
        return {"totals": {"tenants": len(rows), "users": s.scalar(select(func.count()).select_from(User)),
                           "products": sum(products.values()), "models": sum(models.values()), "sessions": sum(sessions.values())},
                "tenants": rows}


class StatusBody(BaseModel):
    status: str


@router.patch("/tenants/{tenant_id}")
def set_status(tenant_id: int, body: StatusBody, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    if body.status not in ("active", "suspended"):
        raise HTTPException(422, "status must be active or suspended.")
    with database(request).system() as s:
        t = s.get(Tenant, tenant_id)
        if t is None:
            raise HTTPException(404, "Tenant not found.")
        t.status = body.status
        return {"id": t.id, "status": t.status}
