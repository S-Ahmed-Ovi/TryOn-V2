"""Request latency and errors for the last hour, kept in memory (no extra service). Each minute has a small histogram per
group of routes, so the admin console can show p50/p95/p99 and the error rate cheaply at any request rate."""
from __future__ import annotations

import bisect
import threading
import time

BOUNDS_MS = (1, 2, 3, 5, 7, 10, 15, 20, 30, 50, 75, 100, 150, 200, 300, 500, 750, 1000, 1500, 2000, 3000, 5000, 10000, 30000)
MINUTES = 60
GROUPS = ("shopper", "dashboard", "admin", "other")


def group_of(path: str) -> str | None:
    if path.startswith(("/static/", "/demo-models/", "/models/", "/healthz", "/readyz")):
        return None                                                  # files and probes are not API latency
    if path.startswith(("/api/v1/public/", "/api/v1/widget/", "/sdk/", "/widget")):
        return "shopper"
    if path.startswith("/api/v1/admin"):
        return "admin"
    if path.startswith(("/api/v1/dashboard", "/api/v1/auth", "/api/v1/billing", "/api/v1/integration")):
        return "dashboard"
    return "other"


class RollingLatency:
    def __init__(self, clock=time.time) -> None:
        self.clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[int, dict[str, list]] = {}               # minute -> group -> [count, errors, histogram]

    def record(self, group: str, ms: float, status: int) -> None:
        minute = int(self.clock() // 60)
        with self._lock:
            b = self._buckets.get(minute)
            if b is None:
                b = self._buckets[minute] = {}
                for old in [m for m in self._buckets if m <= minute - MINUTES]:
                    del self._buckets[old]
            g = b.get(group)
            if g is None:
                g = b[group] = [0, 0, [0] * (len(BOUNDS_MS) + 1)]
            g[0] += 1
            g[1] += status >= 500
            g[2][bisect.bisect_left(BOUNDS_MS, ms)] += 1

    def summary(self, minutes: int = MINUTES) -> dict:
        now_min = int(self.clock() // 60)
        out = {}
        with self._lock:
            for group in GROUPS:
                n = err = 0
                hist = [0] * (len(BOUNDS_MS) + 1)
                for minute, b in self._buckets.items():
                    if minute > now_min - minutes and group in b:
                        g = b[group]
                        n += g[0]
                        err += g[1]
                        hist = [a + c for a, c in zip(hist, g[2])]
                out[group] = {"requests": n, "per_second": round(n / (minutes * 60), 2), "errors_5xx": err,
                              "error_rate": round(err / n, 4) if n else 0.0,
                              "p50_ms": _pct(hist, n, 0.50), "p95_ms": _pct(hist, n, 0.95), "p99_ms": _pct(hist, n, 0.99)}
        return out


def _pct(hist: list[int], n: int, q: float) -> float | None:
    """Upper bound of the bucket holding the q-th request (an over-estimate by at most one bucket)."""
    if not n:
        return None
    need, seen = q * n, 0
    for i, c in enumerate(hist):
        seen += c
        if seen >= need:
            return float(BOUNDS_MS[i]) if i < len(BOUNDS_MS) else float(BOUNDS_MS[-1]) * 2
    return None
