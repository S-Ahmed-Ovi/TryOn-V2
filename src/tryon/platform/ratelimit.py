"""In-process rate limiting (token buckets), for the public SDK endpoints, sign-in and uploads.

One process = one set of buckets. That is the right shape for the single-process deployment TryOn ships with; behind
several worker processes or machines put a shared limiter (e.g. at the reverse proxy, or Redis) in front instead - the
limits are documented in docs/integration/API_REFERENCE.md.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Limit:
    capacity: int            # burst
    per_second: float        # sustained refill rate


LIMITS = {
    "public": Limit(capacity=60, per_second=2.0),        # SDK: availability / resolve / config, per public key + IP
    "session": Limit(capacity=20, per_second=0.5),       # SDK: opening a try-on, per public key + IP
    "widget": Limit(capacity=120, per_second=4.0),       # widget page calls (events, analyze), per session
    "login": Limit(capacity=8, per_second=1 / 30),       # sign-in / sign-up attempts, per IP
    "account": Limit(capacity=5, per_second=1 / 60),     # sign-in attempts per email address (with lock-out in the database)
    "email": Limit(capacity=3, per_second=1 / 300),      # password-reset / verification emails, per address
    "recommend": Limit(capacity=20, per_second=0.2),     # AI recommendations, per widget session
    "upload": Limit(capacity=10, per_second=1 / 20),     # model uploads, per tenant
}


class RateLimiter:
    def __init__(self, limits: dict[str, Limit] | None = None, clock=time.monotonic, max_keys: int = 50_000) -> None:
        self.limits = limits or LIMITS
        self.clock = clock
        self.max_keys = max_keys
        self._buckets: dict[tuple[str, str], tuple[float, float]] = {}
        self._lock = threading.Lock()

    def hit(self, kind: str, key: str, cost: float = 1.0) -> float:
        """Take `cost` tokens. Returns 0 when allowed, otherwise the seconds to wait before retrying."""
        limit = self.limits[kind]
        now = self.clock()
        with self._lock:
            tokens, last = self._buckets.get((kind, key), (float(limit.capacity), now))
            tokens = min(limit.capacity, tokens + (now - last) * limit.per_second)
            if tokens >= cost:
                self._buckets[(kind, key)] = (tokens - cost, now)
                self._evict(now)
                return 0.0
            self._buckets[(kind, key)] = (tokens, now)
            return (cost - tokens) / limit.per_second

    def hit_rate(self, kind: str, key: str, per_second: float, capacity: int, cost: float = 1.0) -> float:
        """Like `hit`, with the rate given by the caller (per-store budgets whose rate depends on the store's plan)."""
        now = self.clock()
        with self._lock:
            tokens, last = self._buckets.get((kind, key), (float(capacity), now))
            tokens = min(capacity, tokens + (now - last) * per_second)
            if tokens >= cost:
                self._buckets[(kind, key)] = (tokens - cost, now)
                return 0.0
            self._buckets[(kind, key)] = (tokens, now)
            return (cost - tokens) / per_second

    def _evict(self, now: float) -> None:
        if len(self._buckets) <= self.max_keys:
            return
        full = [k for k, (t, last) in self._buckets.items()
                if k[0] in self.limits and t + (now - last) * self.limits[k[0]].per_second >= self.limits[k[0]].capacity]
        for k in full:
            del self._buckets[k]
        if len(self._buckets) > self.max_keys:                       # still too many: drop the oldest
            for k, _ in sorted(self._buckets.items(), key=lambda kv: kv[1][1])[: len(self._buckets) - self.max_keys]:
                del self._buckets[k]
