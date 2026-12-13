"""Fill a TEST database with realistic analytics volume: N stores, sessions and events over D days (generated inside
PostgreSQL with generate_series, so 10 million events take minutes, not hours).

    python tools/loadtest/gen_events.py --database-url postgresql+psycopg://.../tryon_load --stores 20 --events 10000000 --days 31

Never run it against production: it refuses a database whose name does not contain 'test' or 'load' unless --force.
Rows are tagged: stores are named 'Load store NN' (slug load-store-NN); `--drop` deletes them (and everything of theirs).
Shopper data is synthetic and anonymous (no names, IPs or images), like real TryOn data.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

SKUS_PER_STORE = 40
EVENT_TYPES = ["product_switched"] * 30 + ["photo_analyzed"] * 18 + ["mode_live"] * 6 + ["snapshot_saved"] * 8 + \
              ["widget_closed"] * 20 + ["recommendation_shown"] * 5 + ["camera_error"] * 2 + ["add_to_cart"] * 8 + ["purchase"] * 3


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--database-url", required=True)
    ap.add_argument("--stores", type=int, default=20)
    ap.add_argument("--events", type=int, default=10_000_000)
    ap.add_argument("--events-per-session", type=int, default=8)
    ap.add_argument("--days", type=int, default=31)
    ap.add_argument("--drop", action="store_true", help="delete the generated stores and stop")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    name = make_url(a.database_url).database or ""
    if not a.force and not any(w in name for w in ("test", "load")):
        print(f"Refusing to write to database '{name}' (not a test/load database). Use --force if you are sure.")
        return 1
    eng = create_engine(a.database_url, future=True)
    with eng.begin() as c:
        others = c.execute(text("SELECT count(*) FROM tenants WHERE slug NOT LIKE 'load-store-%'")).scalar()
        if others == 0:      # a database of load stores only: TRUNCATE is instant (a cascading DELETE of 10M rows is not)
            c.execute(text("TRUNCATE events, tryon_sessions, daily_rollups, live_usage, products, tenants RESTART IDENTITY CASCADE"))
        else:
            c.execute(text("DELETE FROM tenants WHERE slug LIKE 'load-store-%'"))
    if a.drop:
        print("Generated stores deleted.")
        return 0
    sessions = a.events // a.events_per_session
    t0 = time.time()
    with eng.begin() as c:
        for i in range(1, a.stores + 1):
            tid = c.execute(text("INSERT INTO tenants (public_id, name, slug, status) VALUES (:p, :n, :s, 'active') RETURNING id"),
                            {"p": f"tn_load{i:04d}", "n": f"Load store {i:02d}", "s": f"load-store-{i:02d}"}).scalar_one()
            c.execute(text("""INSERT INTO products (tenant_id, external_product_id, sku, name, category, category_key, status, published, source, currency)
                              SELECT :t, 'L' || g, 'LOAD-' || g, 'Load product ' || g, 'Headwear',
                                     (ARRAY['sunglasses','headwear','earrings','clothing'])[1 + g % 4], 'active', true, 'manual', 'BDT'
                              FROM generate_series(1, :n) g"""), {"t": tid, "n": SKUS_PER_STORE})
        tenants = [r[0] for r in c.execute(text("SELECT id FROM tenants WHERE slug LIKE 'load-store-%' ORDER BY id"))]
    print(f"{len(tenants)} stores with {SKUS_PER_STORE} products each ({time.time() - t0:.0f}s)")
    t0 = time.time()
    with eng.begin() as c:
        c.execute(text("""
INSERT INTO tryon_sessions (tenant_id, session_id, product_id, sku, category_key, origin, device, os, browser, sdk_version, modes,
                            events_count, started_at, last_event_at, added_to_cart, purchased, live_tracking)
SELECT t.ids[1 + (g % array_length(t.ids, 1))],
       md5('s' || g), NULL, 'LOAD-' || (1 + ((g / 20) * 7 + g / 1000) % :skus),          -- products spread within each store
       (ARRAY['sunglasses','headwear','earrings','clothing'])[1 + (g * 7) % 4],
       'https://shop' || (g % 20) || '.example',
       (ARRAY['mobile','mobile','mobile','desktop','tablet'])[1 + g % 5],
       (ARRAY['Android','Android','iOS','Windows','macOS'])[1 + (g / 5) % 5], 'Chrome', '2.1.0',
       CASE WHEN g % 100 < 15 THEN 'photo,live' ELSE 'photo' END,
       :eps, ts, ts + make_interval(secs => 20 + g % 400), g % 100 < 12, g % 100 < 3,
       CASE WHEN g % 100 < 15 THEN (CASE WHEN g % 2 = 0 THEN 'browser' ELSE 'server' END) ELSE '' END
FROM generate_series(1, :n) g,
     LATERAL (SELECT now() - make_interval(secs => (random() * :days * 86400 + 0 * g)::int) AS ts) x,      -- "0 * g": one draw per row
     (SELECT array_agg(id ORDER BY id) AS ids FROM tenants WHERE slug LIKE 'load-store-%') t
"""), {"n": sessions, "skus": SKUS_PER_STORE, "eps": a.events_per_session, "days": a.days})
    print(f"{sessions:,} sessions ({time.time() - t0:.0f}s)")
    t0 = time.time()
    types = "ARRAY[" + ",".join(f"'{t}'" for t in EVENT_TYPES) + "]"
    with eng.begin() as c:
        c.execute(text(f"""
INSERT INTO events (tenant_id, session_id, product_id, sku, event_type, origin, meta, created_at, category_key, device)
SELECT s.tenant_id, s.session_id, NULL, s.sku,
       CASE WHEN k = 1 THEN 'widget_opened' ELSE ({types})[1 + ((s.id * 31 + k) % {len(EVENT_TYPES)})] END, s.origin,
       CASE WHEN k > 1 AND ({types})[1 + ((s.id * 31 + k) % {len(EVENT_TYPES)})] = 'purchase'
            THEN jsonb_build_object('order_id', 'o' || s.id, 'value', 1000 + s.id % 5000) END,
       s.started_at + make_interval(secs => k * 7), s.category_key, s.device
FROM tryon_sessions s
JOIN tenants t ON t.id = s.tenant_id AND t.slug LIKE 'load-store-%'
CROSS JOIN generate_series(1, :eps) k
"""), {"eps": a.events_per_session})
        c.execute(text("ANALYZE events"))
        c.execute(text("ANALYZE tryon_sessions"))
    total = a.events_per_session * sessions
    print(f"{total:,} events ({time.time() - t0:.0f}s). Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
