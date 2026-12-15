"""Live-camera slots of one tracking process, shared fairly between stores.

* At most `capacity` cameras at once (TRYON_MAX_LIVE): each one costs real CPU.
* No store may hold more than `share_pct` % of the slots (TRYON_LIVE_STORE_SHARE, or the store's own value), at least 1,
  so one busy store cannot take every camera.
* A shopper who finds no free slot waits in line for up to `wait_seconds` (TRYON_LIVE_WAIT_SECONDS) and is told their
  place; first come, first served among the shoppers whose store is under its share.
Everything runs on the event loop of one process, so no locks are needed.
"""
from __future__ import annotations

import asyncio
import math
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field


@dataclass(eq=False)
class _Waiter:
    tenant_id: int
    share_pct: int
    since: float = field(default_factory=time.monotonic)


class LiveSlots:
    def __init__(self, capacity: int, share_pct: int = 50) -> None:
        self.capacity = max(1, int(capacity))
        self.default_share = share_pct
        self.active: Counter[int] = Counter()
        self.waiting: list[_Waiter] = []
        self.turned_away = 0                       # gave up waiting ("busy")
        self.served = 0

    @property
    def total(self) -> int:
        return sum(self.active.values())

    def limit_for(self, share_pct: int | None) -> int:
        pct = share_pct or self.default_share
        return max(1, min(self.capacity, math.floor(self.capacity * pct / 100)))

    def _can_take(self, tenant_id: int, share_pct: int | None) -> bool:
        return self.total < self.capacity and self.active[tenant_id] < self.limit_for(share_pct)

    def try_take(self, tenant_id: int, share_pct: int | None = None) -> bool:
        """Take a slot now if one is free for this store and nobody eligible is waiting ahead."""
        if any(self._can_take(w.tenant_id, w.share_pct) for w in self.waiting):
            return False
        if self._can_take(tenant_id, share_pct):
            self.active[tenant_id] += 1
            self.served += 1
            return True
        return False

    def release(self, tenant_id: int) -> None:
        if self.active[tenant_id] > 0:
            self.active[tenant_id] -= 1
            if not self.active[tenant_id]:
                del self.active[tenant_id]

    async def acquire(self, tenant_id: int, share_pct: int | None, wait_seconds: float,
                      on_wait: Callable[[int, int], Awaitable[None]] | None = None, poll: float = 0.5) -> bool:
        """True when a slot was taken (release it later), False when none came free in time."""
        if self.try_take(tenant_id, share_pct):
            return True
        if wait_seconds <= 0:
            self.turned_away += 1
            return False
        me = _Waiter(tenant_id, share_pct or self.default_share)
        self.waiting.append(me)
        deadline = time.monotonic() + wait_seconds
        last_told = -1.0
        try:
            while True:
                eligible = [w for w in self.waiting if self._can_take(w.tenant_id, w.share_pct)]
                if eligible and eligible[0] is me:
                    self.active[tenant_id] += 1
                    self.served += 1
                    return True
                left = deadline - time.monotonic()
                if left <= 0:
                    self.turned_away += 1
                    return False
                if on_wait is not None and time.monotonic() - last_told >= 2:
                    last_told = time.monotonic()
                    await on_wait(self.waiting.index(me) + 1, math.ceil(left))
                await asyncio.sleep(min(poll, left))
        finally:
            self.waiting.remove(me)

    def snapshot(self) -> dict:
        return {"capacity": self.capacity, "in_use": self.total, "waiting": len(self.waiting), "default_share_pct": self.default_share,
                "by_store": {str(k): v for k, v in sorted(self.active.items())}, "served": self.served, "turned_away": self.turned_away}
