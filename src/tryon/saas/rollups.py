"""Daily analytics rollups: what dashboards read instead of raw sessions and events.

One row per (store, day, dimension, key); dimensions: total, category, device, os, product. A day is a calendar day in
TRYON_REPORT_TIMEZONE. Built from the raw tables:
  * finished days by `tryon maintenance` (and on demand by a dashboard when a recent day is missing, at most
    MAX_LAZY_DAYS at a time);
  * "today" is computed on read from the raw rows of today only (index range scan), never stored.
Every built day has a 'total' row, even with zero sessions, so a missing day can be told from a quiet one.

Counting rules are the same as catalog.analytics (the 3.0 raw-row version), so the numbers do not change, with one
documented difference: purchases after a try-on are counted per day (distinct order or session per day) and summed.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import delete, func, insert, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tryon.platform import categories
from tryon.saas.models import DailyRollup, Event, Product
from tryon.saas.timezones import zone

log = logging.getLogger("tryon")

DIMS = ("total", "category", "device", "os", "product")
METRICS = ("sessions", "live_sessions", "photo_sessions", "engaged_sessions", "events_in_sessions", "duration_seconds",
           "duration_sessions", "snapshots", "product_switches", "camera_errors", "photos_analyzed", "add_to_cart", "purchases",
           "add_to_cart_tried", "purchases_tried", "revenue_tried", "recs_shown", "recs_clicked")
MAX_LAZY_DAYS = 62

_SESSIONS_SQL = text("""
SELECT d, category_key, device, os, sku,
       GROUPING(category_key) AS g_cat, GROUPING(device) AS g_dev, GROUPING(os) AS g_os, GROUPING(sku) AS g_sku,
       count(*) AS sessions,
       count(*) FILTER (WHERE modes LIKE '%live%') AS live_sessions,
       count(*) FILTER (WHERE modes LIKE '%photo%') AS photo_sessions,
       count(*) FILTER (WHERE events_count >= 3) AS engaged_sessions,
       coalesce(sum(events_count), 0) AS events_in_sessions,
       coalesce(sum(extract(epoch FROM last_event_at - started_at)) FILTER (WHERE events_count > 1), 0) AS duration_seconds,
       count(*) FILTER (WHERE events_count > 1) AS duration_sessions
FROM (SELECT (started_at AT TIME ZONE :tz)::date AS d, category_key, device, os, sku, modes, events_count, started_at, last_event_at
      FROM tryon_sessions WHERE tenant_id = :t AND started_at >= :a AND started_at < :b) x
GROUP BY GROUPING SETS ((d), (d, category_key), (d, device), (d, os), (d, sku))
""")

_EVENTS_SQL = text("""
SELECT d, sku, GROUPING(sku) AS g_sku,
       count(*) FILTER (WHERE event_type = 'snapshot_saved') AS snapshots,
       count(*) FILTER (WHERE event_type = 'product_switched') AS product_switches,
       count(*) FILTER (WHERE event_type IN ('camera_error', 'camera_denied')) AS camera_errors,
       count(*) FILTER (WHERE event_type = 'photo_analyzed') AS photos_analyzed,
       count(*) FILTER (WHERE event_type = 'add_to_cart') AS add_to_cart,
       count(*) FILTER (WHERE event_type = 'purchase') AS purchases,
       count(*) FILTER (WHERE event_type = 'add_to_cart' AND session_id <> '') AS add_to_cart_tried,
       count(DISTINCT coalesce(meta->>'order_id', session_id)) FILTER (WHERE event_type = 'purchase' AND session_id <> '') AS purchases_tried,
       coalesce(sum((meta->>'value')::numeric) FILTER (WHERE event_type = 'purchase' AND session_id <> ''), 0) AS revenue_tried,
       count(*) FILTER (WHERE event_type = 'recommendation_shown') AS recs_shown,
       count(*) FILTER (WHERE event_type = 'recommendation_clicked') AS recs_clicked
FROM (SELECT (created_at AT TIME ZONE :tz)::date AS d, sku, event_type, session_id, meta
      FROM events WHERE tenant_id = :t AND created_at >= :a AND created_at < :b) x
GROUP BY GROUPING SETS ((d), (d, sku))
""")


def day_bounds(first: date, last: date, tz: str) -> tuple[datetime, datetime]:
    """[start of `first`, start of the day after `last`) in the report time zone, as UTC datetimes."""
    z = zone(tz)
    a = datetime(first.year, first.month, first.day, tzinfo=z)
    b = datetime(last.year, last.month, last.day, tzinfo=z) + timedelta(days=1)
    return a.astimezone(timezone.utc), b.astimezone(timezone.utc)


def today(tz: str) -> date:
    return datetime.now(zone(tz)).date()


def compute(s: Session, tenant_id: int, first: date, last: date, tz: str) -> dict[tuple, dict]:
    """(day, dim, key) -> metrics for the days first..last, from the raw tables (two grouped queries)."""
    a, b = day_bounds(first, last, tz)
    args = {"t": tenant_id, "a": a, "b": b, "tz": tz}
    out: dict[tuple, dict] = {}

    def row(d, dim, key):
        return out.setdefault((d, dim, (key or "")[:80]), dict.fromkeys(METRICS, 0))

    d = first
    while d <= last:                                     # every day gets a 'total' row (a built day with no traffic)
        row(d, "total", "")
        d += timedelta(days=1)
    for r in s.execute(_SESSIONS_SQL, args).mappings():
        if r["g_cat"] == 0:
            dim, key = "category", r["category_key"]
        elif r["g_dev"] == 0:
            dim, key = "device", r["device"]
        elif r["g_os"] == 0:
            dim, key = "os", r["os"]
        elif r["g_sku"] == 0:
            dim, key = "product", r["sku"]
            if not key:
                continue                                 # same as 3.0: sessions without a SKU are not a product
        else:
            dim, key = "total", ""
        m = row(r["d"], dim, key)
        for k in ("sessions", "live_sessions", "photo_sessions", "engaged_sessions", "events_in_sessions", "duration_sessions"):
            m[k] = int(r[k] or 0)
        m["duration_seconds"] = float(r["duration_seconds"] or 0)
    for r in s.execute(_EVENTS_SQL, args).mappings():
        if r["g_sku"] == 0:
            if not r["sku"]:
                continue
            m = row(r["d"], "product", r["sku"])
        else:
            m = row(r["d"], "total", "")
        for k in ("snapshots", "product_switches", "camera_errors", "photos_analyzed", "add_to_cart", "purchases", "add_to_cart_tried",
                  "purchases_tried", "recs_shown", "recs_clicked"):
            m[k] = int(r[k] or 0)
        m["revenue_tried"] = Decimal(r["revenue_tried"] or 0)
    return out


def save(s: Session, tenant_id: int, first: date, last: date, tz: str) -> int:
    """Rebuild and store the rollups of first..last (replacing what was stored). Returns the number of rows."""
    rows = compute(s, tenant_id, first, last, tz)
    s.execute(delete(DailyRollup).where(DailyRollup.tenant_id == tenant_id, DailyRollup.day >= first, DailyRollup.day <= last))
    if rows:
        s.execute(insert(DailyRollup), [{"tenant_id": tenant_id, "day": d, "dim": dim, "key": key, **m}
                                        for (d, dim, key), m in rows.items()])
    return len(rows)


def built_days(s: Session, tenant_id: int, first: date, last: date) -> set[date]:
    return set(s.scalars(select(DailyRollup.day).where(DailyRollup.tenant_id == tenant_id, DailyRollup.dim == "total",
                                                        DailyRollup.day >= first, DailyRollup.day <= last)))


def missing_ranges(days: list[date]) -> list[tuple[date, date]]:
    """[d1, d2, d3, d7, d8] -> [(d1, d3), (d7, d8)]"""
    out: list[tuple[date, date]] = []
    for d in sorted(days):
        if out and d == out[-1][1] + timedelta(days=1):
            out[-1] = (out[-1][0], d)
        else:
            out.append((d, d))
    return out


def ensure(s: Session, tenant_id: int, first: date, last: date, tz: str, limit: int | None = MAX_LAZY_DAYS) -> int:
    """Build the finished days in first..last that have no rollups yet (newest first, at most `limit`). Returns days built."""
    last = min(last, today(tz) - timedelta(days=1))
    if last < first:
        return 0
    have = built_days(s, tenant_id, first, last)
    missing = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    missing = [d for d in missing if d not in have]
    if limit is not None:
        missing = sorted(missing, reverse=True)[:limit]
    built = 0
    for a, b in missing_ranges(missing):
        if limit is None:                                      # the CLI / maintenance: no statement timeout, errors surface
            save(s, tenant_id, a, b, tz)
        else:                                                  # a web request: a slow or blocked build must not break the page
            try:
                with s.begin_nested():
                    save(s, tenant_id, a, b, tz)
            except OperationalError as e:                      # e.g. statement timeout while another process builds the same days
                log.warning("Rollups for store %s, %s..%s not built in this request (%s); the daily maintenance builds them.",
                            tenant_id, a, b, type(getattr(e, "orig", e)).__name__)
                break
        built += (b - a).days + 1
    return built


# ═══ reading: the dashboard's analytics ═══════════════════════════════════
def _sum(into: dict, m: dict) -> None:
    for k in METRICS:
        into[k] = into.get(k, 0) + (m.get(k) or 0)


def window(s: Session, tenant_id: int, days: int, tz: str) -> tuple[date, date, dict[tuple, dict]]:
    """(first, last, rows) for the last `days` calendar days including today: stored rollups + today computed live."""
    last = today(tz)
    first = last - timedelta(days=days - 1)
    ensure(s, tenant_id, first, last - timedelta(days=1), tz)
    rows: dict[tuple, dict] = {}
    for r in s.scalars(select(DailyRollup).where(DailyRollup.tenant_id == tenant_id, DailyRollup.day >= first,
                                                   DailyRollup.day < last)):
        rows[(r.day, r.dim, r.key)] = {k: getattr(r, k) for k in METRICS}
    rows.update(compute(s, tenant_id, last, last, tz))
    return first, last, rows


def analytics(s: Session, tenant_id: int, days: int = 30, tz: str = "UTC") -> dict:
    """Same JSON as catalog.analytics (3.0), read from rollups. Also returns the 3.0 'legacy' fields from the same data."""
    first, last, rows = window(s, tenant_id, days, tz)
    by: dict[str, dict[str, dict]] = {dim: {} for dim in DIMS}
    per_day: dict[date, int] = {}
    for (d, dim, key), m in rows.items():
        _sum(by[dim].setdefault(key, {}), m)
        if dim == "total":
            per_day[d] = per_day.get(d, 0) + int(m["sessions"])
    tot = by["total"].get("", dict.fromkeys(METRICS, 0))
    sessions = int(tot["sessions"])
    names = dict(s.execute(select(Product.sku, Product.name).where(Product.tenant_id == tenant_id)).all())
    cats = dict(s.execute(select(Product.sku, Product.category_key).where(Product.tenant_id == tenant_id)).all())
    products = sorted(((k, v) for k, v in by["product"].items() if v.get("sessions")), key=lambda kv: (-kv[1]["sessions"], kv[0]))[:50]
    srt = lambda dim: sorted(((k, v) for k, v in by[dim].items() if v.get("sessions")), key=lambda kv: -kv[1]["sessions"])  # noqa: E731
    series = [{"date": (first + timedelta(days=i)).isoformat(), "sessions": per_day.get(first + timedelta(days=i), 0)}
              for i in range((last - first).days + 1)]
    out = {
        "days": days, "sessions": sessions, "live_sessions": int(tot["live_sessions"]), "photo_sessions": int(tot["photo_sessions"]),
        "engaged_sessions": int(tot["engaged_sessions"]),
        "avg_events_per_session": round(float(tot["events_in_sessions"]) / sessions, 2) if sessions else 0.0,
        "avg_duration_seconds": round(float(tot["duration_seconds"]) / tot["duration_sessions"], 1) if tot["duration_sessions"] else 0.0,
        "snapshots": int(tot["snapshots"]), "product_switches": int(tot["product_switches"]), "camera_errors": int(tot["camera_errors"]),
        "funnel": {"tryon_sessions": sessions, "add_to_cart_after_tryon": int(tot["add_to_cart_tried"]),
                   "purchases_after_tryon": int(tot["purchases_tried"]), "add_to_cart_total": int(tot["add_to_cart"]),
                   "purchase_events_total": int(tot["purchases"]), "revenue_after_tryon": round(float(tot["revenue_tried"]), 2),
                   "tracking_installed": bool(tot["add_to_cart"] or tot["purchases"])},
        "recommendations": {"shown": int(tot["recs_shown"]), "clicked": int(tot["recs_clicked"])},
        "categories": [{"category": k or "unknown", "label": categories.get(k).label if categories.is_valid(k or "") else "Unknown",
                        "sessions": int(v["sessions"])} for k, v in srt("category")],
        "devices": [{"device": k or "unknown", "sessions": int(v["sessions"])} for k, v in srt("device")],
        "os": [{"os": k or "Other", "sessions": int(v["sessions"])} for k, v in srt("os")],
        "products": [{"sku": k, "name": names.get(k, k), "category": cats.get(k, ""), "sessions": int(v["sessions"]),
                      "events": int(v["events_in_sessions"]), "snapshots": int(v["snapshots"])} for k, v in products],
        "series": series,
        "photos_analyzed": int(tot["photos_analyzed"]),
        "top_products": [{"sku": k, "name": names.get(k, k), "opens": int(v["sessions"])} for k, v in products[:6]],
        "source": "rollups", "timezone": tz, "from": first.isoformat(), "to": last.isoformat(),
    }
    return out


def recent_events(s: Session, tenant_id: int, limit: int = 15) -> list[dict]:
    """The last few events (the 3.0 'recent' list), newest first: uses the (tenant_id, created_at) index."""
    from tryon.saas.services import iso
    names = dict(s.execute(select(Product.sku, Product.name).where(Product.tenant_id == tenant_id)).all())
    rows = s.scalars(select(Event).where(Event.tenant_id == tenant_id).order_by(Event.created_at.desc()).limit(limit)).all()
    return [{"type": e.event_type, "sku": e.sku, "name": names.get(e.sku, ""), "origin": e.origin, "at": iso(e.created_at)} for e in rows]


def month_usage(s: Session, tenant_id: int, tz: str) -> dict:
    """This calendar month so far: shopper sessions (rollups + today) and live-camera minutes (live_usage)."""
    from tryon.saas.models import LiveUsage
    t = today(tz)
    first = t.replace(day=1)
    ensure(s, tenant_id, first, t - timedelta(days=1), tz)
    stored = s.scalar(select(func.coalesce(func.sum(DailyRollup.sessions), 0)).where(
        DailyRollup.tenant_id == tenant_id, DailyRollup.dim == "total", DailyRollup.day >= first, DailyRollup.day < t)) or 0
    live_today = compute(s, tenant_id, t, t, tz).get((t, "total", ""), {}).get("sessions", 0)
    secs = s.scalar(select(func.coalesce(func.sum(LiveUsage.seconds), 0)).where(LiveUsage.tenant_id == tenant_id,
                                                                              LiveUsage.day >= first)) or 0
    return {"period": first.strftime("%Y-%m"), "sessions": int(stored) + int(live_today), "live_minutes": round(int(secs) / 60, 1)}


# ═══ maintenance ══════════════════════════════════════════════════════════
def maintain(db, settings, *, log=print, rebuild_days: int = 2, backfill: bool = True, purge: bool = True,
             batch: int = 50_000) -> dict:
    """Daily job (tryon maintenance), safe to run any time and more than once:
    1. for every store, build the rollups of every finished day that still has raw rows and no rollups (the first run after
       the upgrade does the whole history once), and rebuild the last `rebuild_days` days (late events, closing beacons);
    2. delete raw events and sessions older than TRYON_RAW_EVENT_DAYS - only for stores whose days are all rolled up;
    3. delete rollups older than TRYON_ROLLUP_DAYS."""
    from sqlalchemy import select as _select

    from tryon.saas.models import Tenant, TryOnSession
    tz = settings.report_timezone
    t = today(tz)
    out = {"stores": 0, "days_built": 0, "events_deleted": 0, "sessions_deleted": 0, "rollups_deleted": 0, "skipped_purge": []}
    with db.system() as s:
        tenants = [r for r in s.execute(_select(Tenant.id, Tenant.name)).all()]
    cutoff_day = t - timedelta(days=settings.raw_event_days)
    for tid, name in tenants:
        out["stores"] += 1
        with db.tenant(tid) as s:
            oldest = s.scalar(_select(func.min(TryOnSession.started_at)).where(TryOnSession.tenant_id == tid))
            oldest_ev = s.scalar(_select(func.min(Event.created_at)).where(Event.tenant_id == tid))
        starts = [x for x in (oldest, oldest_ev) if x is not None]
        if backfill and starts:
            first = min(starts).astimezone(zone(tz)).date()
            with db.tenant(tid) as s:
                n = ensure(s, tid, first, t - timedelta(days=1), tz, limit=None)
            out["days_built"] += n
            if n:
                log(f"  {name}: built {n} day(s) of rollups")
        if rebuild_days > 0:
            with db.tenant(tid) as s:
                save(s, tid, t - timedelta(days=rebuild_days), t - timedelta(days=1), tz)
        if purge and starts:
            a, _ = day_bounds(cutoff_day, cutoff_day, tz)
            with db.tenant(tid) as s:
                first = min(starts).astimezone(zone(tz)).date()
                if first < cutoff_day:
                    have = built_days(s, tid, first, cutoff_day - timedelta(days=1))
                    need = (cutoff_day - first).days
                    if len(have) < need:
                        out["skipped_purge"].append(name)
                        log(f"  {name}: raw events kept: {need - len(have)} old day(s) have no rollups yet")
                        continue
            while True:                                   # in batches: short transactions, no long locks
                with db.tenant(tid) as s:
                    n = s.execute(text("DELETE FROM events WHERE id IN (SELECT id FROM events WHERE tenant_id = :t AND created_at < :a "
                                       "LIMIT :n)"), {"t": tid, "a": a, "n": batch}).rowcount or 0
                out["events_deleted"] += n
                if n < batch:
                    break
            while True:
                with db.tenant(tid) as s:
                    n = s.execute(text("DELETE FROM tryon_sessions WHERE id IN (SELECT id FROM tryon_sessions WHERE tenant_id = :t "
                                       "AND last_event_at < :a LIMIT :n)"), {"t": tid, "a": a, "n": batch}).rowcount or 0
                out["sessions_deleted"] += n
                if n < batch:
                    break
    with db.system() as s:
        out["rollups_deleted"] = s.execute(delete(DailyRollup).where(DailyRollup.day < t - timedelta(days=settings.rollup_days))).rowcount or 0
    return out
