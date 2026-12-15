"""Shared by the dashboard modules: the router and small helpers."""
from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import select

from tryon.saas import services
from tryon.saas.deps import (
    DashCtx,
    database,
)
from tryon.saas.models import (
    ConnectedStore,
)

router = APIRouter(prefix="/api/v1/dashboard", tags=["dashboard"])
now = services.utcnow


def _tenant_scope(request: Request, ctx: DashCtx):
    return database(request).tenant(ctx.tenant_id)


def _store(s, tenant_id: int) -> ConnectedStore | None:
    return s.scalar(select(ConnectedStore).where(ConnectedStore.tenant_id == tenant_id))


def _store_json(st: ConnectedStore | None) -> dict | None:
    if st is None:
        return None
    return {"store_name": st.store_name, "store_url": st.store_url, "integration_type": st.integration_type,
            "catalog_path": st.catalog_path, "catalog_url": services.catalog_url(st), "has_token": bool(st.sync_token),
            "token_hint": ("…" + st.sync_token[-4:]) if len(st.sync_token) > 6 else "", "status": st.status,
            "last_error": st.last_error, "last_synced_at": services.iso(st.last_synced_at), "last_sync_summary": st.last_sync_summary,
            "sdk_last_seen_at": services.iso(st.sdk_last_seen_at)}


