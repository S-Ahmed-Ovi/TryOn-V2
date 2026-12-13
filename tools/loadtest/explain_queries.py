"""Time the dashboard queries on a filled test database (tools/loadtest/gen_events.py) and print EXPLAIN ANALYZE of the
3.1 queries: 3.0 raw analytics vs 3.1 rollups, the rollup build of one store-day, the Shoppers list and detail queries.

    python tools/loadtest/explain_queries.py --database-url postgresql+psycopg://.../tryon_load [--explain]
"""
from __future__ import annotations

import argparse
import statistics
import sys
import time
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from sqlalchemy import text  # noqa: E402

from tryon.saas import catalog, rollups, services  # noqa: E402
from tryon.saas.db import Database  # noqa: E402


def timed(fn, n=5):
    out = []
    for _ in range(n):
        t0 = time.perf_counter()
        fn()
        out.append((time.perf_counter() - t0) * 1000)
    return statistics.median(out), max(out)


def explain(s, sql, args):
    rows = s.execute(text("EXPLAIN (ANALYZE, BUFFERS, COSTS OFF, SUMMARY ON) " + sql), args).all()
    return "\n".join(r[0] for r in rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--database-url", required=True)
    ap.add_argument("--explain", action="store_true")
    ap.add_argument("--tz", default="UTC")
    a = ap.parse_args()
    db = Database(a.database_url)
    db.check()
    with db.system() as s:
        tid = s.execute(text("SELECT id FROM tenants WHERE slug = 'load-store-01'")).scalar_one()
        counts = s.execute(text("SELECT (SELECT count(*) FROM events), (SELECT count(*) FROM tryon_sessions), "
                                "(SELECT count(*) FROM events WHERE tenant_id = :t)"), {"t": tid}).one()
    print(f"events {counts[0]:,}  sessions {counts[1]:,}  events of the measured store {counts[2]:,}\n")
    res = {}
    with db.tenant(tid) as s:
        res["3.0 Analytics page (catalog.analytics + services.analytics, 30 days, raw rows)"] = timed(
            lambda: (catalog.analytics(s, tid, 30), services.analytics(s, tid, 30)), 3)
        res["3.0 overview count (DISTINCT session over all events)"] = timed(lambda: s.execute(text(
            "SELECT count(DISTINCT session_id) FROM events WHERE tenant_id = :t AND event_type = 'widget_opened'"), {"t": tid}).scalar(), 3)
        t = rollups.today(a.tz)
        t0 = time.perf_counter()
        n = rollups.ensure(s, tid, t - timedelta(days=40), t - timedelta(days=1), a.tz, limit=None)
        res[f"3.1 build rollups once: {n} days of this store"] = ((time.perf_counter() - t0) * 1000, 0)
        res["3.1 rollup build, one store-day"] = timed(lambda: rollups.compute(s, tid, t - timedelta(days=3), t - timedelta(days=3), a.tz), 5)
        res["3.1 Analytics page (rollups + today live)"] = timed(lambda: rollups.analytics(s, tid, 30, a.tz), 5)
        res["3.1 Analytics page, 365 days"] = timed(lambda: rollups.analytics(s, tid, 365, a.tz), 5)
        res["3.1 overview count (tryon_sessions)"] = timed(lambda: s.execute(text(
            "SELECT count(*) FROM tryon_sessions WHERE tenant_id = :t"), {"t": tid}).scalar(), 5)
        shoppers = ("SELECT session_id, sku, category_key, device, os, modes, events_count, started_at, last_event_at, added_to_cart, "
                    "purchased FROM tryon_sessions WHERE tenant_id = :t AND started_at < now() {extra} ORDER BY started_at DESC LIMIT 50")
        res["3.1 Shoppers list, newest 50"] = timed(lambda: s.execute(text(shoppers.format(extra="")), {"t": tid}).all(), 5)
        res["3.1 Shoppers list, category filter"] = timed(lambda: s.execute(text(shoppers.format(extra="AND category_key = 'earrings'")),
                                                                            {"t": tid}).all(), 5)
        res["3.1 Shoppers list, SKU search"] = timed(lambda: s.execute(text(shoppers.format(extra="AND sku = 'LOAD-7'")), {"t": tid}).all(), 5)
        sid = s.execute(text("SELECT session_id FROM tryon_sessions WHERE tenant_id = :t LIMIT 1"), {"t": tid}).scalar()
        detail = "SELECT event_type, sku, created_at, meta FROM events WHERE tenant_id = :t AND session_id = :sid ORDER BY created_at"
        res["3.1 Shopper detail (events of one session)"] = timed(lambda: s.execute(text(detail), {"t": tid, "sid": sid}).all(), 5)
        from tryon.saas.ai_service import also_tried
        res["AI 'also tried' (90 days, raw self-join)"] = timed(lambda: also_tried(s, tid, "LOAD-7"), 3)
        width = max(len(k) for k in res)
        print(f"{'query'.ljust(width)}  median ms   max ms")
        for k, (med, mx) in res.items():
            print(f"{k.ljust(width)}  {med:9.1f}  {mx:7.1f}")
        if a.explain:
            a_, b_ = rollups.day_bounds(t - timedelta(days=3), t - timedelta(days=3), a.tz)
            args = {"t": tid, "a": a_, "b": b_, "tz": a.tz}
            print("\n--- EXPLAIN rollup build (sessions) ---\n" + explain(s, rollups._SESSIONS_SQL.text, args))
            print("\n--- EXPLAIN rollup build (events) ---\n" + explain(s, rollups._EVENTS_SQL.text, args))
            print("\n--- EXPLAIN analytics read (rollups) ---\n" + explain(s, "SELECT * FROM daily_rollups WHERE tenant_id = :t AND day >= :a AND day < :b",
                                                                        {"t": tid, "a": (t - timedelta(days=29)), "b": t}))
            print("\n--- EXPLAIN Shoppers list, newest 50 ---\n" + explain(s, shoppers.format(extra=""), {"t": tid}))
            print("\n--- EXPLAIN Shoppers list, category filter ---\n" + explain(s, shoppers.format(extra="AND category_key = 'earrings'"), {"t": tid}))
            print("\n--- EXPLAIN Shoppers list, SKU search ---\n" + explain(s, shoppers.format(extra="AND sku = 'LOAD-7'"), {"t": tid}))
            print("\n--- EXPLAIN Shopper detail ---\n" + explain(s, detail, {"t": tid, "sid": sid}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
