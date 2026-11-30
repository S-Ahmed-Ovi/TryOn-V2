"""Server-to-server integration API. Authenticated with the tenant's SECRET key; never call this from a browser."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select

from tryon.saas import services
from tryon.saas.deps import KeyCtx, database, secret_key_ctx
from tryon.saas.models import ConnectedStore

router = APIRouter(prefix="/api/v1/integrations", tags=["integrations"])


class SyncBody(BaseModel):
    products: list[dict]
    mode: str = "partial"          # "full": products missing from this list are marked inactive


@router.get("/ping")
def ping(ctx: KeyCtx = Depends(secret_key_ctx)) -> dict:
    return {"ok": True, "tenant": ctx.tenant_public_id, "name": ctx.tenant_name}


@router.post("/products/sync")
def push_sync(body: SyncBody, request: Request, ctx: KeyCtx = Depends(secret_key_ctx)) -> dict:
    """The retailer's backend pushes its products. The tenant comes from the secret key, never from the request body.
    Same upsert as the dashboard's Sync Products button: repeating it updates products instead of duplicating them."""
    if body.mode not in ("partial", "full"):
        raise HTTPException(422, "mode must be 'partial' or 'full'.")
    if len(body.products) > 5000:
        raise HTTPException(413, "At most 5000 products per request.")
    app = request.app
    summary = services.sync_products(database(request), ctx.tenant_id, body.products, library=app.state.library, storage=app.state.storage,
                                     automatch=app.state.settings.demo_library_automatch, full=body.mode == "full")
    with database(request).tenant(ctx.tenant_id) as s:
        st = s.scalar(select(ConnectedStore).where(ConnectedStore.tenant_id == ctx.tenant_id))
        if st is not None:
            st.last_synced_at, st.last_sync_summary, st.status = services.utcnow(), summary, "connected"
    return summary
