"""TryOn 3.1 scale features against a real PostgreSQL database (row-level security on): batched events and the background
writer, rollups that give the same numbers as the 3.0 raw queries, safe retention, signed model addresses and X-Accel,
per-store budgets, cache invalidation, live-camera fair share and usage, and no connection held during the AI call.

    TRYON_TEST_DATABASE_URL=postgresql+psycopg://...   (migrated to head = 0004)
"""
# ruff: noqa: F811  (the pytest fixtures imported from test_production_integration are used as parameters)
import dataclasses
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from test_production_integration import _session, _shop, client, feed_url, mailer  # noqa: F401  (shared fixtures)

DB_URL = os.environ.get("TRYON_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="set TRYON_TEST_DATABASE_URL to run the PostgreSQL integration tests")
ORIGIN = "http://localhost:3000"


def _tid(client, pk):
    from sqlalchemy import select

    from tryon.saas.models import ApiKey
    with client.app.state.db.system() as s:
        return s.scalar(select(ApiKey.tenant_id).where(ApiKey.public_key == pk))


# ── events: batches, beacon, background writer ────────────────────────────
def test_batched_events_with_the_token_in_the_body(client, feed_url):
    _e, h, _me, pk = _shop(client, feed_url)
    sess = _session(client, pk, "CAP-DEMO-01")
    batch = {"s": sess["token"], "events": [{"type": "product_switched", "sku": "HAT-DEMO-01"}, {"type": "snapshot_saved"},
                                            {"type": "no_such_event"}, {"type": "mode_live"}]}
    r = client.post("/api/v1/widget/events", json=batch)                       # sendBeacon: no Authorization header
    assert r.status_code == 200 and r.json()["accepted"] == 3
    assert client.post("/api/v1/widget/events", json={"s": "forged", "events": [{"type": "snapshot_saved"}]}).status_code == 401
    assert client.post("/api/v1/widget/events", json={"s": sess["token"], "events": [{"type": "x"}] * 51}).status_code == 422
    a = client.get("/api/v1/dashboard/analytics", headers=h).json()           # drains the queue first
    assert a["product_switches"] == 1 and a["snapshots"] == 1 and a["live_sessions"] == 1 and a["source"] == "rollups"


def test_writer_bulk_insert_counters_and_drop_oldest():
    from sqlalchemy import select, text

    from tryon.saas.db import Database
    from tryon.saas.events_writer import EventWriter, Item
    from tryon.saas.models import Event, TryOnSession
    db = Database(DB_URL)
    with db.system() as s:
        tid = s.execute(text("INSERT INTO tenants (public_id, name, slug, status) VALUES (:p, 'W', :p, 'active') RETURNING id"),
                        {"p": f"tn_{uuid.uuid4().hex[:12]}"}).scalar_one()
        s.execute(text("INSERT INTO products (tenant_id, external_product_id, sku, name, category, category_key, status, published, source, "
                       "currency) VALUES (:t, 'P1', 'P1', 'p', 'Headwear', 'headwear', 'active', true, 'manual', 'USD')"), {"t": tid})
        s.execute(text("INSERT INTO tryon_sessions (tenant_id, session_id, sku, category_key, events_count) VALUES (:t, 'S1', 'P1', 'headwear', 1)"),
                  {"t": tid})
    w = EventWriter(db, maxsize=5)                                            # not started: we flush by hand
    for i in range(7):
        w.put(Item("event", tid, "S1", "product_switched" if i % 2 else "photo_analyzed", "P1"))
    w.put(Item("shop", tid, "S1", "add_to_cart", "P1", {"order_id": "1"}, origin=ORIGIN))
    assert w.stats()["dropped"] == 3 and w.stats()["queued"] == 5
    w.flush_now()
    st = w.stats()
    assert st["written"] == 5 and st["batches"] == 1 and st["failed"] == 0 and st["queued"] == 0
    with db.system() as s:
        sess = s.scalar(select(TryOnSession).where(TryOnSession.tenant_id == tid))
        assert sess.events_count == 1 + 4 and sess.modes == "photo" and sess.added_to_cart is True
        assert s.scalar(select(Event.product_id).where(Event.tenant_id == tid).limit(1)) is not None
        s.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tid})
    db.close()


def test_conversion_marks_the_shopper_session(client, feed_url):
    from sqlalchemy import select

    from tryon.saas.events_writer import drain
    from tryon.saas.models import TryOnSession
    _e, _h, _me, pk = _shop(client, feed_url)
    sess = _session(client, pk, "SUN-DEMO-01")
    hdr = {"Origin": ORIGIN, "X-TryOn-Key": pk}
    client.post("/api/v1/public/events", headers=hdr, json={"type": "purchase", "product_ids": ["SUN-DEMO-01"], "sessions": [sess["session_id"]]})
    drain(client.app)
    with client.app.state.db.system() as s:
        row = s.scalar(select(TryOnSession).where(TryOnSession.session_id == sess["session_id"]))
        assert row.purchased is True and row.added_to_cart is False


# ── rollups ───────────────────────────────────────────────────────────────
def _fill(db, tid, days_ago_list, rng_seed=3):
    """Raw sessions and events, like 3.0 would have written them, at noon UTC on the given past days."""
    import random

    from sqlalchemy import insert

    from tryon.saas.models import Event, TryOnSession
    rnd = random.Random(rng_seed)
    now = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    sessions, events = [], []
    for d in days_ago_list:
        for i in range(rnd.randint(3, 9)):
            sid = uuid.uuid4().hex
            at = now - timedelta(days=d, minutes=rnd.randint(0, 600))
            n = rnd.randint(1, 6)
            sku = rnd.choice(["CAP-DEMO-01", "HAT-DEMO-01", "SUN-DEMO-01", ""])
            sessions.append(dict(tenant_id=tid, session_id=sid, sku=sku, category_key=rnd.choice(["headwear", "sunglasses"]),
                                 device=rnd.choice(["mobile", "desktop"]), os=rnd.choice(["Android", "iOS", "Windows"]),
                                 modes=rnd.choice(["", "photo", "live", "photo,live"]), events_count=n, started_at=at,
                                 last_event_at=at + timedelta(seconds=rnd.randint(5, 300))))
            for _ in range(n):
                t = rnd.choice(["product_switched", "snapshot_saved", "camera_error", "photo_analyzed", "recommendation_shown",
                                "add_to_cart", "purchase"])
                meta = {"order_id": f"o-{sid[:8]}", "value": 10} if t == "purchase" else None      # one order per session
                events.append(dict(tenant_id=tid, session_id=rnd.choice([sid, ""]), sku=sku, event_type=t, meta=meta,
                                   created_at=at + timedelta(seconds=rnd.randint(0, 60)), category_key="", device=""))
    with db.tenant(tid) as s:
        s.execute(insert(TryOnSession), sessions)
        s.execute(insert(Event), events)


def test_rollups_give_the_same_numbers_as_the_raw_queries(client, feed_url):
    from tryon.saas import catalog, rollups
    _e, _h, _me, pk = _shop(client, feed_url)
    tid = _tid(client, pk)
    db = client.app.state.db
    _fill(db, tid, [1, 2, 5, 9, 20, 28])
    with db.tenant(tid) as s:
        raw = catalog.analytics(s, tid, days=30)
        rolled = rollups.analytics(s, tid, days=30, tz="UTC")                 # builds the missing days on the way
        again = rollups.analytics(s, tid, days=30, tz="UTC")                  # now read from stored rollups
    for out in (rolled, again):
        for k in ("sessions", "live_sessions", "photo_sessions", "engaged_sessions", "avg_events_per_session", "avg_duration_seconds",
                  "snapshots", "product_switches", "camera_errors", "funnel", "recommendations", "categories", "devices", "products"):
            assert out[k] == raw[k] or (k in ("categories", "devices", "products") and sorted(map(str, out[k])) == sorted(map(str, raw[k]))), k
        assert [p["sessions"] for p in out["series"]] == [p["sessions"] for p in raw["series"]]
        assert sorted(out["os"], key=str) == sorted(raw["os"], key=str)


def test_retention_deletes_raw_rows_only_after_they_are_rolled_up(client, feed_url):
    from sqlalchemy import func, select

    from tryon.saas import rollups
    from tryon.saas.models import DailyRollup, Event
    _e, h, _me, pk = _shop(client, feed_url)
    tid = _tid(client, pk)
    db = client.app.state.db
    _fill(db, tid, [100, 3])
    settings = dataclasses.replace(client.app.state.settings, raw_event_days=90, report_timezone="UTC")
    with db.tenant(tid) as s:
        old_before = s.scalar(select(func.count()).select_from(Event).where(Event.tenant_id == tid,
                                                                            Event.created_at < datetime.now(timezone.utc) - timedelta(days=90)))
    assert old_before > 0
    out = rollups.maintain(db, settings, log=lambda *_: None)
    with db.tenant(tid) as s:
        left_old = s.scalar(select(func.count()).select_from(Event).where(Event.tenant_id == tid,
                                                                          Event.created_at < datetime.now(timezone.utc) - timedelta(days=90)))
        recent = s.scalar(select(func.count()).select_from(Event).where(Event.tenant_id == tid))
        day = (datetime.now(timezone.utc) - timedelta(days=100)).date()
        kept = s.scalar(select(DailyRollup.sessions).where(DailyRollup.tenant_id == tid, DailyRollup.day == day, DailyRollup.dim == "total"))
    assert left_old == 0 and recent > 0 and kept and kept > 0 and out["events_deleted"] >= old_before
    year = client.get("/api/v1/dashboard/analytics?days=365", headers=h).json()
    assert year["sessions"] >= kept                                           # the old day still counts on the dashboard


# ── model files ───────────────────────────────────────────────────────────
def test_model_address_is_signed_cacheable_and_x_accel_ready(client, feed_url):
    _e, _h, _me, pk = _shop(client, feed_url)
    sess = _session(client, pk, "CAP-DEMO-01")
    boot = client.get("/api/v1/widget/bootstrap", headers={"Authorization": f"Bearer {sess['token']}"}).json()
    url = boot["products"][0]["model_url"]
    assert "k=" in url and "s=" not in url
    sess2 = _session(client, pk, "CAP-DEMO-01")
    boot2 = client.get("/api/v1/widget/bootstrap", headers={"Authorization": f"Bearer {sess2['token']}"}).json()
    assert boot2["products"][0]["model_url"] == url                          # the same address for every shopper: cacheable
    r = client.get(url)
    assert r.status_code == 200 and r.content[:4] == b"glTF" and "immutable" in r.headers["cache-control"]
    assert client.get(url.replace("k=", "k=x")).status_code == 403
    st = client.app.state
    old = st.settings
    st.settings = dataclasses.replace(old, x_accel=True)
    try:
        r = client.get(url)
        assert r.status_code == 200 and r.headers["x-accel-redirect"].startswith("/_tryon_storage/") and r.content == b""
    finally:
        st.settings = old
    assert client.get(f"/api/v1/widget/assets/1/file?s={sess['token']}").status_code in (200, 404)   # 3.0 addresses still work


# ── budgets and caches ────────────────────────────────────────────────────
def test_one_busy_store_gets_429_and_the_others_do_not(client, feed_url):
    from sqlalchemy import text
    _e, _h, _me, pk = _shop(client, feed_url)
    _e2, _h2, _me2, other = _shop(client, feed_url)
    with client.app.state.db.system() as s:
        s.execute(text("INSERT INTO store_limits (tenant_id, requests_per_second) VALUES (:t, 1)"), {"t": _tid(client, pk)})
    hdr = {"Origin": ORIGIN, "X-TryOn-Key": pk}
    codes = [client.get("/api/v1/public/config", headers=hdr).status_code for _ in range(12)]
    assert 429 in codes
    r = client.get("/api/v1/public/config", headers=hdr)
    assert r.status_code == 429 and "busy" in r.json()["detail"] and int(r.headers["retry-after"]) >= 1
    assert client.get("/api/v1/public/config", headers={"Origin": ORIGIN, "X-TryOn-Key": other}).status_code == 200


def test_disabling_a_key_takes_effect_at_once_despite_the_cache(client, feed_url):
    from sqlalchemy import select

    from tryon.saas.models import ApiKey
    _e, _h, _me, pk = _shop(client, feed_url)
    hdr = {"Origin": ORIGIN, "X-TryOn-Key": pk}
    assert client.get("/api/v1/public/config", headers=hdr).status_code == 200           # now cached
    with client.app.state.db.system() as s:
        s.scalar(select(ApiKey).where(ApiKey.public_key == pk)).status = "disabled"
    assert client.get("/api/v1/public/config", headers=hdr).status_code == 401


# ── AI: no connection held while the provider answers ─────────────────────
def test_no_database_connection_is_held_during_the_ai_call(client, feed_url, monkeypatch):
    from tryon.saas import ai_service
    _e, h, _me, pk = _shop(client, feed_url)
    client.put("/api/v1/dashboard/ai", headers=h, json={"enabled": True, "accept_pricing": True})
    sess = _session(client, pk, "CAP-DEMO-01")
    seen = {}

    def fake_explain(settings, ranked, language="en", ai_call=None):
        seen["checked_out"] = client.app.state.db.engine.pool.checkedout()
        return None
    monkeypatch.setattr(ai_service, "explain", fake_explain)
    r = client.post("/api/v1/widget/recommendations", headers={"Authorization": f"Bearer {sess['token']}"},
                    json={"sku": "CAP-DEMO-01", "face": {"shape": "oval"}})
    assert r.json()["available"] is True and seen["checked_out"] == 0


# ── live camera: fair share, waiting, usage ───────────────────────────────
def test_live_camera_fair_share_and_usage(client, feed_url):
    from sqlalchemy import func, select

    from tryon.api.live_slots import LiveSlots
    from tryon.saas.events_writer import drain
    from tryon.saas.models import LiveUsage
    _e, _h, _me, pk = _shop(client, feed_url)
    _e2, _h2, _me2, pk2 = _shop(client, feed_url)
    st = client.app.state
    old = st.settings
    st.settings = dataclasses.replace(old, max_live_sessions=2, live_store_share_pct=50)
    st.live_slots = LiveSlots(2, 50)
    try:
        a, b, c = (_session(client, k, "CAP-DEMO-01")["token"] for k in (pk, pk, pk2))
        with client.websocket_connect(f"/api/v1/widget/track?s={a}") as w1:
            assert w1.receive_json()["ready"]
            with client.websocket_connect(f"/api/v1/widget/track?s={b}") as w2:             # same store: over its share
                assert w2.receive_json()["error"] == "busy"
            with client.websocket_connect(f"/api/v1/widget/track?s={c}") as w3:             # another store still gets in
                assert w3.receive_json()["ready"]
            time.sleep(1.1)
        assert st.live_slots.total == 0
    finally:
        st.settings = old
    secs = None
    for _ in range(30):                                   # the socket's clean-up runs on the server side, just after the close
        drain(client.app)
        with st.db.system() as s:
            secs = s.scalar(select(func.sum(LiveUsage.seconds)).where(LiveUsage.tenant_id == _tid(client, pk), LiveUsage.tracking == "server"))
        if secs:
            break
        time.sleep(0.1)
    assert secs is not None and secs >= 1


def test_admin_system_page_data(client, feed_url):
    from sqlalchemy import select

    from tryon.saas.models import User
    email, h, _me, _pk = _shop(client, feed_url)
    assert client.get("/api/v1/admin/system", headers=h).status_code == 403
    with client.app.state.db.system() as s:
        s.scalar(select(User).where(User.email == email)).is_platform_admin = True
    d = client.get("/api/v1/admin/system", headers=h).json()
    assert {"version", "live", "database", "api", "process", "storage", "event_writer"} <= set(d)
    assert d["event_writer"]["running"] is True and "pool" in d["database"] and "shopper" in d["api"]
