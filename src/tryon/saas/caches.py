"""Small in-process caches for the hot paths (SDK calls, events). Each process (API, tracking) has its own copy.

Everything here is a *copy* of rows the database already enforces; a cache entry only ever saves a lookup for the same tenant
it was loaded for (keys always contain the tenant id or the public key that identifies it). Entries expire after a short
TTL, and the code that changes the underlying rows calls `invalidate_*` so the same process sees the change at once.
A change made by another process is picked up when its TTL runs out (30-60 s).
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any


class TTLCache:
    def __init__(self, ttl: float, max_items: int = 10_000, clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl, self.max_items, self.clock = ttl, max_items, clock
        self._data: dict[Any, tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self.hits = self.misses = 0

    def get(self, key, load: Callable[[], Any]):
        now = self.clock()
        with self._lock:
            hit = self._data.get(key)
            if hit is not None and hit[0] > now:
                self.hits += 1
                return hit[1]
        self.misses += 1
        value = load()                                      # outside the lock: may run a query
        with self._lock:
            if len(self._data) >= self.max_items:
                self._data.clear()                          # crude but bounded; the caches are small
            self._data[key] = (now + self.ttl, value)
        return value

    def invalidate(self, key=None) -> None:
        with self._lock:
            if key is None:
                self._data.clear()
            else:
                self._data.pop(key, None)

    def stats(self) -> dict:
        with self._lock:
            return {"items": len(self._data), "hits": self.hits, "misses": self.misses}


# tenant_id -> {sku: (product_id, category_key)}  (used by the event writer)
PRODUCTS = TTLCache(ttl=60)
# public key -> (key_id, key_status, tenant_id, tenant_public_id, tenant_name, tenant_status) or None
PUBLIC_KEYS = TTLCache(ttl=30)
# tenant_id -> [allowed domain, ...]
DOMAINS = TTLCache(ttl=30)
# tenant_id -> dict of the store's limits row (or {})
LIMITS = TTLCache(ttl=30)
# (tenant_id, sku, days) -> {sku: sessions tried together}  (AI recommendations; a statistic, 10 minutes old is fine)
ALSO_TRIED = TTLCache(ttl=600)
# (tenant_id, asset_id) -> storage path of a downloadable (ready, published) model, or None
ASSETS = TTLCache(ttl=60)


def invalidate_products(tenant_id: int) -> None:
    PRODUCTS.invalidate(tenant_id)
    ASSETS.invalidate()                          # keyed by (tenant, asset): clear all (rare: product or model edits)


def invalidate_tenant(tenant_id: int) -> None:
    """A store's keys, domains, status or limits changed (suspend, key rotation, domain edit, limits edit)."""
    DOMAINS.invalidate(tenant_id)
    LIMITS.invalidate(tenant_id)
    PRODUCTS.invalidate(tenant_id)
    ASSETS.invalidate()
    PUBLIC_KEYS.invalidate()                     # keyed by key, not tenant: clear all (cheap, rare)


def all_stats() -> dict:
    return {"products": PRODUCTS.stats(), "public_keys": PUBLIC_KEYS.stats(), "domains": DOMAINS.stats(), "limits": LIMITS.stats(),
            "assets": ASSETS.stats()}


_hooked = False


def install_invalidation_hooks() -> None:
    """Clear the caches whenever the ORM writes a row they copy, whichever code path does it (dashboard, admin console,
    sync, CLI). Registered once per process at start-up."""
    global _hooked
    if _hooked:
        return
    from sqlalchemy import event
    from sqlalchemy.orm import Session

    from tryon.saas.models import AllowedDomain, ApiKey, Asset, Product, StoreLimits, Tenant

    tenant_rows = (AllowedDomain, ApiKey, StoreLimits)

    def after_flush(session, _ctx) -> None:
        for obj in list(session.new) + list(session.dirty) + list(session.deleted):
            if isinstance(obj, Tenant):
                invalidate_tenant(obj.id)
            elif isinstance(obj, tenant_rows):
                invalidate_tenant(obj.tenant_id)
            elif isinstance(obj, (Product, Asset)):
                invalidate_products(obj.tenant_id)

    event.listen(Session, "after_flush", after_flush)
    _hooked = True
