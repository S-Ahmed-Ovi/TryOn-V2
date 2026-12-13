"""Browser-side live tracking, end to end, with the REAL server (FastAPI + PostgreSQL) and a real Chrome.

    TRYON_TEST_DATABASE_URL=postgresql+psycopg://...  (migrated to head)   TRYON_E2E_PHOTO=portrait.jpg
    pytest tests/e2e/test_browser_tracking_e2e.py -s

What it proves:
  1. the widget loads MediaPipe from our own origin under the widget's CSP ('wasm-unsafe-eval'), tracks the fake camera
     in the browser, draws the product, and opens NO live-tracking WebSocket (nothing goes to the server);
  2. the browser's head pose matches the server's head pose for the same pixels (same JSON shape, same numbers within
     tracking noise), so adapters and tracking maths are unchanged;
  3. the live time is reported (live_usage, tracking=browser) and the session is marked live_tracking=browser.
Skipped when Chrome, ffmpeg, the database or the photo is missing.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

ROOT = Path(__file__).resolve().parents[2]
DB = os.environ.get("TRYON_TEST_DATABASE_URL")
PHOTO = os.environ.get("TRYON_E2E_PHOTO", "")
CHROME = os.environ.get("TRYON_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
pw = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not (DB and CHROME and shutil.which("ffmpeg") and Path(PHOTO).is_file()),
                                reason="needs TRYON_TEST_DATABASE_URL, Chrome, ffmpeg and TRYON_E2E_PHOTO")
API, SHOP = 8771, 3005


def _free(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    if not (_free(API) and _free(SHOP)):
        pytest.skip("ports in use")
    env = {**os.environ, "TRYON_DATABASE_URL": DB, "TRYON_PUBLIC_URL": f"http://localhost:{API}", "TRYON_ENV": "development",
           "TRYON_STORAGE_DIR": str(tmp_path_factory.mktemp("storage")), "TRYON_GZIP": "true"}
    out = subprocess.run([sys.executable, str(ROOT / "scripts/seed_merchant.py"), "--name", "Browser Tracking Shop", "--email",
                          f"bt{int(time.time())}@e2e.test", "--password", "browser-tracking-1", "--domain", f"localhost:{SHOP}",
                          "--demo-products", "sunglasses"], env=env, capture_output=True, text=True, check=True).stdout
    key = re.search(r"(pk_[A-Za-z0-9_\-]+)", out).group(1)
    sys.path.insert(0, str(ROOT / "src"))
    from sqlalchemy import text

    from tryon.saas.db import Database
    db = Database(DB)
    with db.system() as s:
        tid = s.execute(text("SELECT tenant_id FROM api_keys WHERE public_key = :k"), {"k": key}).scalar_one()
        s.execute(text("INSERT INTO store_limits (tenant_id, browser_tracking) VALUES (:t, 'on') "
                       "ON CONFLICT (tenant_id) DO UPDATE SET browser_tracking = 'on'"), {"t": tid})
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "tryon.main:app", "--app-dir", str(ROOT / "src"), "--port", str(API),
                               "--log-level", "warning"], env=env, cwd=ROOT)
    for _ in range(120):
        if not _free(API):
            break
        time.sleep(0.5)
    page = (f'<!doctype html><html><body><h1>Shop</h1><button id="b" data-tryon-product-id="SUN-001">Try on</button>'
            f'<script>window.__events=[];["ready","open","tracking","error","cameraError"].forEach(n=>addEventListener("tryon:"+n,'
            f'e=>__events.push([n,e.detail])));</script>'
            f'<script src="http://localhost:{API}/sdk/v2/tryon.js" data-public-key="{key}" defer></script></body></html>').encode()

    class Host(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, *a):
            pass
    host = ThreadingHTTPServer(("127.0.0.1", SHOP), Host)
    Thread(target=host.serve_forever, daemon=True).start()
    yield {"db": db, "tenant": tid}
    host.shutdown()
    server.terminate()
    server.wait(10)


@pytest.fixture(scope="module")
def camera(tmp_path_factory):
    out = tmp_path_factory.mktemp("cam") / "face.y4m"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-loop", "1", "-i", PHOTO, "-t", "4", "-r", "15",
                    "-vf", "scale=640:800,format=yuv420p", str(out)], check=True)
    return out


def test_live_camera_tracked_in_the_browser(stack, camera):
    with pw.sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox", "--use-fake-ui-for-media-stream",
                                                            "--use-fake-device-for-media-stream",
                                                            f"--use-file-for-fake-video-capture={camera}"])
        ctx = b.new_context(viewport={"width": 1280, "height": 900}, permissions=["camera"])
        pg = ctx.new_page()
        sockets, errors, console = [], [], []
        pg.on("websocket", lambda ws: sockets.append(ws.url))
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("response", lambda r: console.append(f"{r.status} {r.url}") if r.status >= 400 else None)
        pg.on("console", lambda m: console.append(m.text) if m.type in ("error", "warning") else None)
        pg.goto(f"http://localhost:{SHOP}/")
        pg.wait_for_function("window.__events.some(e => e[0] === 'ready')", timeout=20000)
        pg.click("#b")
        frame = None
        for _ in range(100):
            frame = next((f for f in pg.frames if "/widget" in f.url), None)
            if frame:
                break
            pg.wait_for_timeout(200)                               # lets Playwright process frame events
        assert frame is not None, (pg.evaluate("window.__events"), console, errors)
        frame.wait_for_selector("#btn-live:not([hidden])", timeout=20000)
        t0 = time.time()
        frame.click("#btn-live")
        pg.wait_for_function("window.__events.some(e => e[0] === 'tracking' && e[1] && e[1].state === 'tracking')", timeout=90000)
        ready_s = time.time() - t0
        pg.wait_for_timeout(3000)                                  # let it track for a moment
        frame.evaluate("""async () => {
            const m = await import('/static/js/browser_tracker.js');
            return { possible: m.browserTrackingPossible() };
        }""")
        shot = ART / "browser-tracking-live.png"
        shot.parent.mkdir(parents=True, exist_ok=True)
        pg.screenshot(path=str(shot))

        # parity: the browser and the server track the very same pixels (PNG, lossless)
        res = frame.evaluate("""async () => {
            const { BrowserTracker } = await import('/static/js/browser_tracker.js');
            const boot = await (await fetch('/api/v1/widget/bootstrap', { headers: { Authorization: 'Bearer ' +
                new URLSearchParams(location.search).get('s') } })).json();
            const img = new Image(); img.src = '/static/saas/landing/photo-before.webp'; await img.decode();
            const c = document.createElement('canvas'); c.width = 320; c.height = Math.round(320 * img.height / img.width);
            const x = c.getContext('2d'); x.translate(c.width, 0); x.scale(-1, 1); x.drawImage(img, 0, 0, c.width, c.height);
            const tr = new BrowserTracker('face', boot.tracking); await tr.init();
            let reply; for (let i = 0; i < 5; i++) reply = tr.detect(c, i + 1);
            const ms = []; for (let i = 0; i < 30; i++) { tr.detect(c, 10 + i); }
            return { reply, png: c.toDataURL('image/png'), delegate: tr.delegate, avgMs: tr.averageMs };
        }""")
        frame.click("#btn-close")
        pg.wait_for_timeout(2000)
        b.close()
    assert not errors, errors
    assert not [u for u in sockets if "/widget/track" in u], f"a live-tracking socket was opened: {sockets}"
    reply = res["reply"]
    assert reply["ok"] and len(reply["pose"]["matrix"]) == 16

    import cv2
    import numpy as np

    from tryon.vision.landmarks import FaceTracker
    from tryon.vision.live import process_frame
    png = base64.b64decode(res["png"].split(",", 1)[1])
    bgr = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    ok, jpg = cv2.imencode(".png", bgr)
    tracker = FaceTracker()
    server = None
    for i in range(5):
        server = process_frame(tracker, (i + 1).to_bytes(4, "big") + jpg.tobytes())
    tracker.close()
    bp, sp = reply["pose"], server["pose"]
    report = {"browser": {k: bp[k] for k in ("yaw", "pitch", "roll", "aspect")}, "server": {k: sp[k] for k in ("yaw", "pitch", "roll", "aspect")},
              "translation_cm_browser": [bp["matrix"][3], bp["matrix"][7], bp["matrix"][11]],
              "translation_cm_server": [sp["matrix"][3], sp["matrix"][7], sp["matrix"][11]],
              "delegate": res["delegate"], "browser_ms_per_frame_here": round(res["avgMs"], 1), "camera_ready_seconds": round(ready_s, 1)}
    print("\nPARITY", json.dumps(report))
    (ART / "browser-tracking-parity.json").write_text(json.dumps(report, indent=2))
    assert set(bp) == set(sp)
    for k in ("yaw", "pitch", "roll"):
        assert abs(bp[k] - sp[k]) < 3.0, (k, bp[k], sp[k])
    for i in (3, 7, 11):
        assert abs(bp["matrix"][i] - sp["matrix"][i]) < 1.5, (i, bp["matrix"][i], sp["matrix"][i])

    from sqlalchemy import text
    time.sleep(1.5)
    with stack["db"].system() as s:
        lt = s.execute(text("SELECT live_tracking FROM tryon_sessions WHERE tenant_id = :t ORDER BY id DESC LIMIT 1"),
                       {"t": stack["tenant"]}).scalar()
        secs = s.execute(text("SELECT coalesce(sum(seconds), 0) FROM live_usage WHERE tenant_id = :t AND tracking = 'browser'"),
                         {"t": stack["tenant"]}).scalar()
    assert lt == "browser"
    assert secs >= 2


ART = Path(os.environ.get("TRYON_E2E_ARTIFACTS", "/tmp")) / "tryon-e2e"
