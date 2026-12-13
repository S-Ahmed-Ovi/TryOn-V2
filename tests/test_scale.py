"""TryOn 3.1 scale features that need no database: live-camera fair share, latency window, cache policy, CSP, signed model
addresses, caches, browser/server pose parity fixtures."""
import asyncio
import json
import math
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "js" / "fixtures" / "headpose_cases.json"


# ── live-camera slots ─────────────────────────────────────────────────────
def test_one_store_cannot_take_every_live_camera():
    from tryon.api.live_slots import LiveSlots
    slots = LiveSlots(capacity=4, share_pct=50)
    assert slots.try_take(1) and slots.try_take(1)
    assert not slots.try_take(1)                          # store 1 holds its 50 % (2 of 4)
    assert slots.try_take(2) and slots.try_take(2)        # others still get in
    assert not slots.try_take(3)                          # machine full
    slots.release(1)
    assert slots.try_take(3)
    assert slots.snapshot()["by_store"] == {"1": 1, "2": 2, "3": 1}


def test_share_never_below_one_slot_and_store_override():
    from tryon.api.live_slots import LiveSlots
    slots = LiveSlots(capacity=3, share_pct=10)
    assert slots.limit_for(None) == 1 and slots.limit_for(100) == 3
    assert slots.try_take(7, 100) and slots.try_take(7, 100) and slots.try_take(7, 100)


def test_waiting_line_is_first_come_first_served():
    from tryon.api.live_slots import LiveSlots

    async def scenario():
        slots = LiveSlots(capacity=1, share_pct=100)
        assert slots.try_take(1)
        told = []

        async def on_wait(pos, left):
            told.append(pos)
        a = asyncio.create_task(slots.acquire(2, None, 5, on_wait, poll=0.01))
        await asyncio.sleep(0.03)
        b = asyncio.create_task(slots.acquire(3, None, 5, poll=0.01))
        await asyncio.sleep(0.03)
        assert not slots.try_take(4)                     # newcomers do not jump the line
        slots.release(1)
        assert await a is True
        slots.release(2)
        assert await b is True
        return told
    assert asyncio.run(scenario())[0] == 1


def test_waiting_gives_up_after_the_wait():
    from tryon.api.live_slots import LiveSlots

    async def scenario():
        slots = LiveSlots(capacity=1)
        slots.try_take(1)
        return await slots.acquire(2, None, 0.05, poll=0.01), slots.turned_away
    assert asyncio.run(scenario()) == (False, 1)


# ── latency window ────────────────────────────────────────────────────────
def test_rolling_latency_percentiles_and_errors():
    from tryon.api.metrics import RollingLatency, group_of
    now = [1_000_000.0]
    lat = RollingLatency(clock=lambda: now[0])
    for i in range(100):
        lat.record("shopper", 10 if i < 95 else 400, 500 if i == 0 else 200)
    s = lat.summary()["shopper"]
    assert s["requests"] == 100 and s["errors_5xx"] == 1 and s["p50_ms"] == 10 and s["p95_ms"] == 10 and s["p99_ms"] == 500
    now[0] += 3601                                        # an hour later the minute is forgotten
    lat.record("shopper", 5, 200)
    assert lat.summary()["shopper"]["requests"] == 1
    assert group_of("/api/v1/widget/events") == "shopper" and group_of("/static/x.js") is None and group_of("/api/v1/admin/x") == "admin"


# ── cache policy, CSP, compression ────────────────────────────────────────
def test_cache_policy():
    from tryon.api.app import CACHE_CODE, CACHE_FOREVER, CACHE_WEEK, cache_policy
    assert cache_policy("saas/app.js") == CACHE_CODE and cache_policy("widget/widget.css") == CACHE_CODE
    assert cache_policy("fonts/poppins-latin-400.woff") == CACHE_FOREVER
    assert cache_policy("vendor/mediapipe-tasks-vision-1.3.0/wasm/vision_wasm_internal.wasm") == CACHE_FOREVER
    assert cache_policy("saas/landing/og.jpg") == CACHE_WEEK and cache_policy("CAP-DEMO-01.glb") == CACHE_WEEK


def test_static_files_revalidate_with_etag(client):
    r = client.get("/static/widget/widget.js")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache" and r.headers.get("etag")
    again = client.get("/static/widget/widget.js", headers={"If-None-Match": r.headers["etag"]})
    assert again.status_code == 304
    font = client.get("/static/fonts/poppins-latin-400.woff")
    assert "immutable" in font.headers["cache-control"]


def test_only_the_widget_and_landing_may_compile_webassembly(client):
    widget = client.get("/widget", headers={"Accept": "text/html"}).headers.get("content-security-policy", "")
    home = client.get("/", headers={"Accept": "text/html"}).headers.get("content-security-policy", "")
    app = client.get("/app", headers={"Accept": "text/html"}).headers.get("content-security-policy", "")
    admin = client.get("/admin", headers={"Accept": "text/html"}).headers.get("content-security-policy", "")
    assert "'wasm-unsafe-eval'" in widget and "'wasm-unsafe-eval'" in home          # live tracking in the browser (widget, landing demo)
    assert "'wasm-unsafe-eval'" not in app and "'wasm-unsafe-eval'" not in admin
    for csp in (widget, home, app, admin):
        assert "'unsafe-eval'" not in csp.replace("'wasm-unsafe-eval'", "") and "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]


def test_json_and_text_are_compressed(client):
    r = client.get("/static/saas/app.js", headers={"Accept-Encoding": "gzip"})
    assert r.headers.get("content-encoding") == "gzip"


def test_tracking_model_files_are_served_for_the_browser(client):
    r = client.get("/models/face_landmarker.task")
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"] and len(r.content) > 1_000_000
    assert client.get("/models/../../config.py").status_code == 404
    assert client.get("/models/secret.task").status_code == 404


# ── signed model addresses ────────────────────────────────────────────────
def test_model_address_signature():
    from tryon.saas import security
    now = 1_765_000_000.0
    p = security.asset_period(now)
    sig = security.asset_signature("k" * 40, 5, 77, "abc", p)
    assert security.asset_signature_ok("k" * 40, 5, 77, "abc", p, sig, now)
    assert security.asset_signature_ok("k" * 40, 5, 77, "abc", p, sig, now + 7 * 86400)         # still fine the next week
    assert not security.asset_signature_ok("k" * 40, 5, 77, "abc", p, sig, now + 15 * 86400)    # expired
    assert not security.asset_signature_ok("k" * 40, 6, 77, "abc", p, sig, now)                 # another store
    assert not security.asset_signature_ok("k" * 40, 5, 78, "abc", p, sig, now)                 # another model
    assert not security.asset_signature_ok("k" * 40, 5, 77, "abd", p, sig, now)                 # replaced file
    assert not security.asset_signature_ok("x" * 40, 5, 77, "abc", p, sig, now)                 # other secret


# ── caches ────────────────────────────────────────────────────────────────
def test_ttl_cache_expires_and_invalidates():
    from tryon.saas.caches import TTLCache
    t = [0.0]
    c = TTLCache(ttl=10, clock=lambda: t[0])
    calls = []
    load = lambda: calls.append(1) or len(calls)          # noqa: E731
    assert c.get("a", load) == 1 and c.get("a", load) == 1
    t[0] = 11
    assert c.get("a", load) == 2
    c.invalidate("a")
    assert c.get("a", load) == 3


# ── browser tracking: the JS twin of head_pose must give the same JSON ───
def _cases():
    from tryon.vision.pose3d import head_pose
    rng = np.random.default_rng(7)
    out = []
    for i in range(12):
        yaw, pitch, roll = rng.uniform(-70, 70), rng.uniform(-50, 50), rng.uniform(-50, 50)
        a, b, c = (math.radians(v) for v in (pitch, yaw, roll))
        rx = np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]])
        ry = np.array([[math.cos(b), 0, math.sin(b)], [0, 1, 0], [-math.sin(b), 0, math.cos(b)]])
        rz = np.array([[math.cos(c), -math.sin(c), 0], [math.sin(c), math.cos(c), 0], [0, 0, 1]])
        m = np.eye(4)
        m[:3, :3] = (rz @ ry @ rx) * rng.uniform(0.9, 1.1)
        m[:3, 3] = [rng.uniform(-5, 5), rng.uniform(-5, 5), rng.uniform(-70, -30) if i != 3 else 12.0]   # case 3: behind the camera
        w, h = (320, 400) if i % 2 else (320, 240)
        out.append({"matrix": [round(float(x), 6) for x in m.reshape(-1)], "width": w, "height": h, "expected": head_pose(m, w, h)})
    return out


def test_headpose_fixture_matches_python():
    """tests/js/headpose.test.mjs checks the browser code against this file; it must match the Python code."""
    want = _cases()
    if not FIXTURE.is_file():                             # first run: write it
        FIXTURE.write_text(json.dumps(want, indent=1))
    assert json.loads(FIXTURE.read_text()) == json.loads(json.dumps(want)), "Python head_pose changed: update headpose.js and the fixture"


def test_browser_pose_json_same_shape_as_server():
    from tryon.vision.body import body_json

    class P:
        def __init__(self, x, y, z, v=0.9):
            self.x, self.y, self.z, self.visibility = x, y, z, v
    lm = [P(0.5 + i * 0.001, 0.3 + i * 0.01, -0.1) for i in range(33)]
    lm[11], lm[12] = P(0.6, 0.4, 0), P(0.4, 0.4, 0)
    py = body_json(lm, lm)
    assert py["usable"] and len(py["landmarks"]) == 33 and len(py["world"]) == 33


def test_a_lazy_rollup_build_that_fails_does_not_break_the_page(monkeypatch):
    """A web request builds missing rollup days lazily; a statement timeout there is logged, not raised (maintenance builds them)."""
    import contextlib
    from datetime import timedelta

    from sqlalchemy.exc import OperationalError

    from tryon.saas import rollups

    class FakeSession:
        def begin_nested(self):
            return contextlib.nullcontext()

    def slow(*a, **k):
        raise OperationalError("SELECT ...", {}, Exception("canceling statement due to statement timeout"))

    monkeypatch.setattr(rollups, "built_days", lambda *a, **k: set())
    monkeypatch.setattr(rollups, "save", slow)
    t = rollups.today("UTC")
    assert rollups.ensure(FakeSession(), 1, t - timedelta(days=3), t - timedelta(days=1), "UTC") == 0
    with __import__("pytest").raises(OperationalError):                       # the CLI path still reports errors
        rollups.ensure(FakeSession(), 1, t - timedelta(days=3), t - timedelta(days=1), "UTC", limit=None)
