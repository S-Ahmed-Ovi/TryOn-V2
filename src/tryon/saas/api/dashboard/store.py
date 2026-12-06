"""Retailer dashboard API: Store connection and product synchronisation. The tenant always comes from the signed-in user's token (dash_ctx)."""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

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
    database,
)
from tryon.saas.domains import normalize_domain
from tryon.saas.models import (
    AllowedDomain,
    ConnectedStore,
)
from tryon.saas.sync_logic import SyncError


# ═══ store connection & synchronisation ═══════════════════════════════════
class StoreBody(BaseModel):
    store_name: str = Field(min_length=1, max_length=160)
    store_url: str = Field(min_length=3, max_length=500)
    catalog_path: str = Field("/api/integration/products", max_length=300)
    sync_token: str | None = Field(None, max_length=255, description="Bearer token the website expects. Omit to keep the saved one.")


@router.get("/store")
def get_store(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        return {"store": _store_json(_store(s, ctx.tenant_id))}


@router.put("/store")
def save_store(body: StoreBody, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Connect (or update) the retailer's website. Its address also becomes an allowed domain for the widget."""
    try:
        url = services.clean_store_url(body.store_url)
        domain = normalize_domain(url)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    path = "/" + body.catalog_path.strip().lstrip("/")
    with _tenant_scope(request, ctx) as s:
        st = _store(s, ctx.tenant_id)
        if st is None:
            st = ConnectedStore(tenant_id=ctx.tenant_id, store_name=body.store_name.strip(), store_url=url, catalog_path=path,
                                sync_token=body.sync_token or "", status="pending")
            s.add(st)
        else:
            st.store_name, st.store_url, st.catalog_path = body.store_name.strip(), url, path
            if body.sync_token is not None and body.sync_token != "":
                st.sync_token = body.sync_token
            st.status, st.last_error = "pending", None
        if not s.scalar(select(AllowedDomain.id).where(AllowedDomain.tenant_id == ctx.tenant_id, AllowedDomain.domain == domain)):
            s.add(AllowedDomain(tenant_id=ctx.tenant_id, domain=domain, status="active"))
        s.flush()
        return {"store": _store_json(st), "allowed_domain": domain}


@router.post("/store/test")
def test_store(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Check that TryOn can read the website's product feed (does not change any product)."""
    with _tenant_scope(request, ctx) as s:
        st = _store(s, ctx.tenant_id)
        if st is None:
            raise HTTPException(409, "Connect your website first.")
        try:
            products = services.fetch_catalog(st)
        except SyncError as exc:
            st.status, st.last_error = "error", str(exc)
            return {"ok": False, "message": str(exc), "url": services.catalog_url(st)}
        st.status, st.last_error = "connected", None
        return {"ok": True, "url": services.catalog_url(st), "count": len(products),
                "sample": [str(p.get("name", p.get("title", "?"))) for p in products[:4] if isinstance(p, dict)]}


@router.post("/sync")
def sync_now(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """'Sync Products': read the website's catalogue and create/update this tenant's products."""
    app = request.app
    with _tenant_scope(request, ctx) as s:
        st = _store(s, ctx.tenant_id)
        if st is None:
            raise HTTPException(409, "Connect your website first (Website integration).")
        store_copy = ConnectedStore(store_name=st.store_name, store_url=st.store_url, catalog_path=st.catalog_path, sync_token=st.sync_token)
    try:
        incoming = services.fetch_catalog(store_copy)
    except SyncError as exc:
        with _tenant_scope(request, ctx) as s:
            st = _store(s, ctx.tenant_id)
            st.status, st.last_error = "error", str(exc)
        raise HTTPException(502, str(exc)) from exc
    summary = services.sync_products(database(request), ctx.tenant_id, incoming, library=app.state.library, storage=app.state.storage,
                                     automatch=app.state.settings.demo_library_automatch, full=True,
                                     settings=app.state.settings, store_url=store_copy.store_url)
    with _tenant_scope(request, ctx) as s:
        st = _store(s, ctx.tenant_id)
        st.status, st.last_error, st.last_synced_at, st.last_sync_summary = "connected", None, now(), summary
    return summary


