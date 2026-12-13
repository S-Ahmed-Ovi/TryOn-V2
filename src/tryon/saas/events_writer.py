"""Shopper events without a database transaction per event.

Requests put events into a bounded in-memory queue and return at once (never blocking, never touching the database). One
background thread takes up to `batch` events every `interval` seconds, groups them by store and writes each store's group
in ONE tenant transaction (row-level security as before): one SELECT for the sessions involved, one multi-row INSERT into
`events`, the session counters/flags, and live-camera usage.

When the queue is full the OLDEST event is dropped and counted (`dropped`): a burst can cost some analytics, never a
shopper's request. Events still queued when the process stops are written during shutdown (`stop`). A hard crash loses
what is queued (at most a fraction of a second of events at normal load) - acceptable for analytics; nothing billed
goes through here (AI usage is metered directly in ai_usage).
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from tryon.saas import caches
from tryon.saas.models import Event, LiveUsage, Product, TryOnSession
from tryon.saas.timezones import zone

log = logging.getLogger("tryon.events")
MODE_OF = {"photo_analyzed": "photo", "live_started": "live", "mode_photo": "photo", "mode_live": "live"}
MAX_LIVE_SECONDS = 2 * 3600            # one live-camera report can't claim more than this


@dataclass
class Item:
    kind: str                       # event | shop | live
    tenant_id: int
    session_id: str = ""
    type: str = ""
    sku: str = ""
    meta: dict | None = None
    origin: str = ""
    at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    seconds: int = 0                # kind=live: camera seconds
    tracking: str = ""              # kind=live: server | browser
    seq: int = 0


def _products(s, tenant_id: int) -> dict[str, tuple[int, str]]:
    return caches.PRODUCTS.get(tenant_id, lambda: {sku: (pid, cat) for pid, sku, cat in s.execute(
        select(Product.id, Product.sku, Product.category_key).where(Product.tenant_id == tenant_id)).all()})


def write_tenant(db, tenant_id: int, items: list[Item], tz: str = "UTC") -> int:
    """Write one store's events in one transaction. Returns the number of event rows inserted."""
    tzinfo = zone(tz)
    with db.tenant(tenant_id) as s:
        products = _products(s, tenant_id)
        sids = {i.session_id for i in items if i.session_id}
        sessions = {r.session_id: r for r in s.scalars(select(TryOnSession).where(
            TryOnSession.tenant_id == tenant_id, TryOnSession.session_id.in_(sids)))} if sids else {}
        rows: list[dict] = []
        usage: dict[tuple, list[int]] = {}
        for i in items:
            if i.kind == "live":
                k = (i.at.astimezone(tzinfo).date(), i.tracking or "server")
                u = usage.setdefault(k, [0, 0])
                u[0] += max(0, min(int(i.seconds), MAX_LIVE_SECONDS))
                u[1] += 1
                sess = sessions.get(i.session_id)
                if sess is not None and not sess.live_tracking:
                    sess.live_tracking = i.tracking[:10]
                continue
            p = products.get(i.sku) if i.sku else None
            sess = sessions.get(i.session_id) if i.session_id else None
            sid = i.session_id[:64]
            if i.kind == "shop":
                # a product counts as tried on only when the session is this store's and was opened for that product
                if sess is None or (p is not None and sess.sku != i.sku and sess.product_id != p[0]):
                    sid, sess = "", None
                rows.append(dict(tenant_id=tenant_id, session_id=sid, product_id=p[0] if p else None, sku=i.sku[:80],
                                 event_type=i.type, origin=i.origin[:255], category_key=p[1] if p else "", device="",
                                 meta=i.meta, created_at=i.at))
                if sess is not None:
                    if i.type == "add_to_cart":
                        sess.added_to_cart = True
                    elif i.type == "purchase":
                        sess.purchased = True
                continue
            rows.append(dict(tenant_id=tenant_id, session_id=sid, product_id=p[0] if p else None, sku=i.sku[:80],
                             event_type=i.type, origin=sess.origin if sess else "",
                             category_key=p[1] if p else (sess.category_key if sess else ""),
                             device=sess.device if sess else "", meta=i.meta, created_at=i.at))
            if sess is not None:
                sess.events_count += 1
                if sess.last_event_at is None or i.at > sess.last_event_at:
                    sess.last_event_at = i.at
                mode = MODE_OF.get(i.type)
                if mode and mode not in sess.modes.split(","):
                    sess.modes = ",".join(x for x in (sess.modes.split(",") + [mode]) if x)
                if i.type == "live_started" and not sess.live_tracking:
                    sess.live_tracking = str((i.meta or {}).get("tracking", "server"))[:10]
        if rows:
            s.execute(insert(Event), rows)                  # one multi-row INSERT
        for (day, tracking), (secs, n) in usage.items():
            stmt = pg_insert(LiveUsage).values(tenant_id=tenant_id, day=day, tracking=tracking, seconds=secs, sessions=n)
            s.execute(stmt.on_conflict_do_update(index_elements=["tenant_id", "day", "tracking"],
                                                 set_={"seconds": LiveUsage.seconds + secs, "sessions": LiveUsage.sessions + n}))
    return len(rows)


class EventWriter:
    def __init__(self, db, *, maxsize: int = 10_000, interval: float = 0.5, batch: int = 1000, tz: str = "UTC") -> None:
        self.db, self.interval, self.batch, self.tz = db, interval, batch, tz
        self._q: deque[Item] = deque(maxlen=maxsize)
        self.maxsize = maxsize
        self._cv = threading.Condition()
        self._seq = 0                       # last sequence number handed out
        self._done = 0                      # every item with seq <= _done is written (or dropped / failed)
        self._stop = False
        self._thread: threading.Thread | None = None
        self.dropped = self.written = self.failed = self.batches = self.max_depth = 0
        self.last_error = ""
        self.last_flush_ms = 0.0

    # ── producer side (request threads) ──
    def put(self, item: Item) -> bool:
        with self._cv:
            if len(self._q) == self.maxsize:
                self.dropped += 1                           # deque(maxlen) drops the oldest on append
            self._seq += 1
            item.seq = self._seq
            self._q.append(item)
            self.max_depth = max(self.max_depth, len(self._q))
            if len(self._q) >= self.batch:
                self._cv.notify()
        return True

    def drain(self, timeout: float = 2.0) -> bool:
        """Wait until everything queued before this call is written (dashboards call it so a merchant sees their own test
        events at once). Cheap when the queue is empty."""
        with self._cv:
            target = self._seq
            if self._done >= target or not self._q:
                return True
            self._cv.notify()
            end = time.monotonic() + timeout
            while self._done < target:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self._cv.wait(left)
            return True

    def stats(self) -> dict:
        with self._cv:
            return {"queued": len(self._q), "max_queue": self.maxsize, "max_seen": self.max_depth, "dropped": self.dropped,
                    "written": self.written, "failed": self.failed, "batches": self.batches,
                    "last_flush_ms": round(self.last_flush_ms, 1), "last_error": self.last_error,
                    "running": bool(self._thread and self._thread.is_alive())}

    # ── consumer side ──
    def start(self) -> "EventWriter":
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="tryon-event-writer", daemon=True)
            self._thread.start()
        return self

    def stop(self, timeout: float = 10.0) -> None:
        with self._cv:
            self._stop = True
            self._cv.notify_all()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None
        self.flush_now()                                    # whatever is left (thread gone or timed out)

    def _take(self) -> list[Item]:
        with self._cv:
            n = min(self.batch, len(self._q))
            return [self._q.popleft() for _ in range(n)]

    def _run(self) -> None:
        while True:
            with self._cv:
                if not self._stop and len(self._q) < self.batch:
                    self._cv.wait(self.interval)
                if self._stop and not self._q:
                    return
            self.flush_now()

    def flush_now(self) -> None:
        while True:
            items = self._take()
            if not items:
                with self._cv:
                    self._done = self._seq if not self._q else self._done
                    self._cv.notify_all()
                return
            t0 = time.perf_counter()
            groups: dict[int, list[Item]] = {}
            for it in items:
                groups.setdefault(it.tenant_id, []).append(it)
            written = failed = 0
            for tid, group in groups.items():
                for attempt in (1, 2):
                    try:
                        written += write_tenant(self.db, tid, group, self.tz)
                        break
                    except IntegrityError as exc:           # e.g. a product deleted by another process: reload and retry once
                        caches.invalidate_products(tid)
                        if attempt == 2:
                            failed += len(group)
                            self._error(exc)
                    except Exception as exc:  # noqa: BLE001 - the database may be briefly unavailable; retry once
                        if attempt == 2:
                            failed += len(group)
                            self._error(exc)
                        else:
                            time.sleep(0.5)
            with self._cv:
                self.written += written
                self.failed += failed
                self.batches += 1
                self.last_flush_ms = (time.perf_counter() - t0) * 1000
                self._done = max(self._done, items[-1].seq)
                self._cv.notify_all()

    def _error(self, exc: Exception) -> None:
        self.last_error = f"{type(exc).__name__}: {str(exc).splitlines()[0][:200] if str(exc) else ''}"
        log.error("Event writer could not save a batch: %s", self.last_error)


# ── helpers for the routes ──
def enqueue(app, item: Item) -> None:
    """Queue an event; without a running writer (tests, CLI) write it immediately."""
    writer = getattr(app.state, "event_writer", None)
    if writer is not None:
        writer.put(item)
    elif getattr(app.state, "db", None) is not None:
        tz = getattr(getattr(app.state, "settings", None), "report_timezone", "UTC")
        write_tenant(app.state.db, item.tenant_id, [item], tz)


def enqueue_event(app, tenant_id: int, session_id: str, event_type: str, sku: str = "", meta: dict | None = None) -> None:
    enqueue(app, Item("event", tenant_id, session_id or "", event_type, sku or "", meta))


def drain(app, timeout: float = 2.0) -> None:
    writer = getattr(app.state, "event_writer", None)
    if writer is not None:
        writer.drain(timeout)
