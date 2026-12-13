"""A stand-in TryOn server that implements the PUBLIC and WIDGET halves of the integration contract
(docs/integration/API_REFERENCE.md) with the standard library only, so the real SDK, widget, rendering adapters and the
real server-side MediaPipe tracking can be exercised in a real browser where FastAPI/PostgreSQL are not available.

What is real here: the SDK file, the widget page and its JavaScript, the rendering engine, the 3D models, the signed session
tokens (tryon.saas.security), face analysis and live face tracking (tryon.vision, MediaPipe).
What is a stand-in: the product catalogue (a fixed in-memory merchant instead of PostgreSQL) and the HTTP framework.
It is NOT the production server - that is tryon.main:app (FastAPI). Run:  python tests/e2e/contract_server.py 8765
"""
from __future__ import annotations

import base64
import email
import hashlib
import json
import mimetypes
import re
import struct
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from tryon.platform import categories, tracking, widget_config  # noqa: E402
from tryon.saas import security  # noqa: E402
from tryon.saas.domains import origin_allowed  # noqa: E402

WEB = ROOT / "src" / "tryon" / "web"
SECRET = "contract-test-secret"
PUBLIC_KEY = "pk_test_contract"
ALLOWED = ["localhost:3000", "127.0.0.1:3000"]
CAPS = {"face": True, "pose": False}           # no pose model in this environment: clothing must report tracker_unavailable
LOG: list[dict] = []                           # events the widget sent (the tests read them through /__log)
AI = {"enabled": True}                         # the merchant switched AI recommendations on (the real engine ranks; no AI provider)

DEMO = {m["sku"]: m for m in json.loads((ROOT / "data" / "demo_models" / "manifest.json").read_text())["models"]}
SUN_CFG = tracking.default_config("sunglasses")
PRODUCTS = {
    # product id: (name, category, {slot: model file}, tracking config, price)
    "CAP-001": ("Navy Baseball Cap", "headwear", {"main": ROOT / "data/demo_models/CAP-DEMO-01.glb"}, DEMO["CAP-DEMO-01"]["tracking"], 29.0),
    "HAT-002": ("Sand Bucket Hat", "headwear", {"main": ROOT / "data/demo_models/HAT-DEMO-01.glb"}, DEMO["HAT-DEMO-01"]["tracking"], 35.0),
    "EAR-001": ("Gold Hoops", "earrings", {"pair": ROOT / "data/demo_models/EAR-DEMO-01.glb"}, DEMO["EAR-DEMO-01"]["tracking"], 49.0),
    "DRS-001": ("Wine A-line Dress", "clothing", {"main": ROOT / "data/demo_models/DRS-DEMO-01.glb"}, DEMO["DRS-DEMO-01"]["tracking"], 89.0),
    "SUN-001": ("Gold Aviator", "sunglasses", {"main": ROOT / "data/demo_models/SUN-DEMO-01.glb"}, SUN_CFG, 120.0),
    "NOMODEL-1": ("Cap without a model", "headwear", {}, tracking.default_config("headwear"), 19.0),
}
ASSETS = {}
for i, (pid, (_n, _c, models, _t, _p)) in enumerate(PRODUCTS.items()):
    for slot, path in models.items():
        ASSETS[100 + i * 10 + len(ASSETS)] = (pid, slot, path)

_detector = None
_lock = threading.Lock()


def detector():
    global _detector
    with _lock:
        if _detector is None:
            from tryon.vision.face_shape import FaceShapeDetector
            _detector = FaceShapeDetector()
        return _detector


def readiness(pid: str) -> tuple[bool, str | None, str]:
    if pid not in PRODUCTS:
        return False, "not_found", "This product is not registered in TryOn."
    _n, cat, models, _t, _p = PRODUCTS[pid]
    if not models:
        return False, "no_model", "This product has no 3D model yet."
    if not CAPS[categories.get(cat).tracker]:
        return False, "tracker_unavailable", "The TryOn server is missing its body tracking model (run scripts/fetch_models.py)."
    return True, None, ""


def widget_products(token: str) -> list[dict]:
    out = []
    for pid, (name, cat, models, cfg, price) in PRODUCTS.items():
        if not readiness(pid)[0]:
            continue
        c = categories.get(cat)
        urls = {slot: f"/api/v1/widget/assets/{aid}/file?s={token}" for aid, (p, slot, _f) in ASSETS.items() if p == pid}
        out.append({"sku": pid, "product_id": pid, "name": name, "price": price, "currency": "USD", "image_url": "", "product_url": "",
                    "category": cat, "category_label": c.label, "adapter": c.adapter, "tracker": c.tracker, "quality": c.quality,
                    "frame_shape": "wayfarer" if cat == "sunglasses" else "", "model_url": next(iter(urls.values())), "models": urls,
                    "tracking": tracking.validate(cfg, cat)})
    return out


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # quiet
        pass

    # ── helpers ──
    def _send(self, status: int, body: bytes, ctype: str, headers: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, data, headers: dict | None = None):
        self._send(status, json.dumps(data).encode(), "application/json", headers)

    def _cors(self) -> dict:
        return {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "Content-Type, X-TryOn-Key",
                "Access-Control-Allow-Methods": "GET, POST, OPTIONS"}

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _public_guard(self) -> str | None:
        if self.headers.get("X-TryOn-Key") != PUBLIC_KEY:
            self._json(401, {"detail": {"code": "invalid_key", "message": "Unknown or disabled TryOn public key."}}, self._cors())
            return None
        origin = self.headers.get("Origin", "")
        if not origin_allowed(origin, ALLOWED):
            self._json(403, {"detail": {"code": "origin_not_allowed", "message": f"{origin or 'an unknown website'} is not an allowed domain for this TryOn account."}}, self._cors())
            return None
        return origin

    def _widget_ctx(self, query: dict) -> dict | None:
        auth = self.headers.get("Authorization", "")
        token = auth[7:] if auth.startswith("Bearer ") else (query.get("s") or [""])[0]
        claims = security.read_token(token, "widget", SECRET)
        if not claims:
            self._json(401, {"detail": "This try-on session has expired. Close the window and open it again."})
            return None
        return {**claims, "token": token}

    def _file(self, path: Path, ctype: str | None = None, headers: dict | None = None):
        if not path.is_file():
            return self._json(404, {"detail": "Not found"})
        ctype = ctype or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if path.suffix in (".js", ".mjs"):
            ctype = "application/javascript"
        self._send(200, path.read_bytes(), ctype, headers)

    # ── routes ──
    def do_OPTIONS(self):  # noqa: N802
        self._send(204, b"", "text/plain", self._cors())

    def do_GET(self):  # noqa: N802
        u = urlparse(self.path)
        q = parse_qs(u.query)
        p = u.path
        if self.headers.get("Upgrade", "").lower() == "websocket" and p == "/api/v1/widget/track":
            return self._websocket(q)
        if p in ("/sdk/v2/tryon.js", "/widget.js"):
            return self._file(WEB / "sdk" / "v2" / "tryon.js", headers=self._cors())
        if p == "/sdk/loader.js":
            return self._file(WEB / "sdk" / "loader.js", headers=self._cors())
        if p.startswith("/static/"):
            target = (WEB / "static" / p[len("/static/"):]).resolve()
            if (WEB / "static").resolve() not in target.parents:
                return self._json(404, {"detail": "Not found"})
            return self._file(target)
        if p == "/":                                               # landing page (static; its showcase models are below)
            return self._send(200, (WEB / "landing.html").read_text().replace("{{SITE_NAME}}", "TryOn").encode(), "text/html; charset=utf-8")
        if p in ("/privacy", "/terms"):                            # the landing page's legal pages
            return self._send(200, (WEB / f"{p[1:]}.html").read_text().replace("{{SITE_NAME}}", "TryOn").encode(), "text/html; charset=utf-8")
        if p == "/__404":                                          # what the app serves browsers for an unknown page
            return self._send(404, (WEB / "404.html").read_text().replace("{{SITE_NAME}}", "TryOn").encode(), "text/html; charset=utf-8")
        if p.startswith("/demo-models/"):
            return self._file(ROOT / "data" / "demo_models" / p[len("/demo-models/"):])
        if p == "/app":                                            # the dashboard shell (its API is mocked by the dashboard test)
            return self._send(200, (WEB / "app.html").read_text().replace("{{SITE_NAME}}", "TryOn").encode(), "text/html; charset=utf-8")
        if p.startswith("/__demo/"):                               # demo models for the mocked dashboard
            return self._file(ROOT / "data" / "demo_models" / p[len("/__demo/"):], "model/gltf-binary")
        if p == "/widget":
            claims = security.read_token((q.get("s") or [""])[0], "widget", SECRET)
            html = (WEB / "widget.html").read_text().replace("{{SITE_NAME}}", "TryOn").encode()
            return self._send(200, html, "text/html; charset=utf-8", {"Content-Security-Policy": f"frame-ancestors {claims['org'] if claims else chr(39) + 'none' + chr(39)}"})
        if p == "/api/v1/public/config":
            if self._public_guard() is None:
                return
            cfg = widget_config.merged({"button_text": "Try it on"})
            return self._json(200, {"widget": widget_config.public(cfg), "tenant": {"name": "Contract Store", "public_id": "tnt_contract"},
                                    "categories": [{"key": c.key, "label": c.label, "available": CAPS[c.tracker], "quality": c.quality}
                                                   for c in categories.CATEGORIES.values()], "api_version": "2"}, self._cors())
        if p == "/api/v1/widget/bootstrap":
            ctx = self._widget_ctx(q)
            if ctx is None:
                return
            products = widget_products(ctx["token"])
            sel = next(x for x in products if x["sku"] == ctx["sku"])
            cfg = widget_config.merged({})
            same = [x for x in products if x["category"] == sel["category"]]
            return self._json(200, {"tenant": {"name": "Contract Store", "public_id": "tnt_contract"}, "settings": cfg, "selected": sel["sku"],
                                    "category": categories.get(sel["category"]).public(), "products": same, "origin": ctx["org"],
                                    "session_id": ctx["sid"], "face_model": True, "live_camera": CAPS[sel["tracker"]], "capabilities": CAPS,
                                    "ai": {"enabled": AI["enabled"] and len(same) > 1}})
        m = re.match(r"^/api/v1/widget/assets/(\d+)/file$", p)
        if m:
            ctx = self._widget_ctx(q)
            if ctx is None:
                return
            a = ASSETS.get(int(m.group(1)))
            return self._file(a[2], "model/gltf-binary") if a else self._json(404, {"detail": "Model not found."})
        if p == "/__log":
            return self._json(200, LOG)
        return self._json(404, {"detail": "Not found"})

    def do_POST(self):  # noqa: N802
        u = urlparse(self.path)
        q = parse_qs(u.query)
        p = u.path
        if p == "/api/v1/public/products/resolve":
            if self._public_guard() is None:
                return
            ids = json.loads(self._body() or b"{}").get("product_ids", [])
            out = {}
            for pid in ids:
                ok, reason, msg = readiness(pid)
                row = {"available": ok}
                if pid in PRODUCTS:
                    row.update(category=PRODUCTS[pid][1], name=PRODUCTS[pid][0])
                if not ok:
                    row.update(reason=reason, message=msg)
                out[pid] = row
            return self._json(200, {"products": out, "api_version": "2"}, self._cors())
        if p == "/api/v1/public/availability":                     # SDK 1.x
            if self._public_guard() is None:
                return
            skus = json.loads(self._body() or b"{}").get("skus", [])
            return self._json(200, {"products": {k: {"available": readiness(k)[0]} for k in skus}}, self._cors())
        if p in ("/api/v1/public/sessions", "/api/v1/public/widget/session"):
            origin = self._public_guard()
            if origin is None:
                return
            body = json.loads(self._body() or b"{}")
            pid = body.get("product_id") or body.get("sku") or ""
            ok, reason, msg = readiness(pid)
            if not ok:
                status = {"not_found": 404, "no_model": 409, "tracker_unavailable": 503}[reason]
                return self._json(status, {"detail": {"code": reason, "message": msg}}, self._cors())
            sid = uuid.uuid4().hex
            token = security.sign_token("widget", {"tid": 1, "tp": "tnt_contract", "sku": pid, "org": origin, "sid": sid}, SECRET, 1200)
            host = self.headers.get("Host")
            LOG.append({"type": "widget_opened", "sku": pid, "sdk": body.get("sdk_version")})
            return self._json(200, {"token": token, "session_id": sid, "widget_url": f"http://{host}/widget?s={token}", "expires_in": 1200,
                                    "product": {"sku": pid, "product_id": pid, "name": PRODUCTS[pid][0], "category": PRODUCTS[pid][1]},
                                    "tenant": {"name": "Contract Store"}, "api_version": "2"}, self._cors())
        if p == "/api/v1/widget/recommendations":
            ctx = self._widget_ctx(q)
            if ctx is None:
                return
            from tryon.recommend import engine
            from tryon.recommend.rules import load_rules
            body = json.loads(self._body() or b"{}")
            if not AI["enabled"]:
                return self._json(200, {"available": False, "code": "disabled", "message": "off", "picks": []})
            f = body.get("face") or {}
            face = engine.make_profile(f.get("shape"), f.get("probabilities"), f.get("measurements")) if f.get("shape") else None
            items = [engine.Item(pid, v[0], v[1]) for pid, v in PRODUCTS.items() if readiness(pid)[0]]
            picks = engine.recommend(load_rules(), items, face=face, body=engine.body_profile(body.get("body")), exclude={body.get("sku") or ctx["sku"]})
            LOG.append({"type": "recommendation_shown", "sku": ctx["sku"], "sid": ctx["sid"]})
            return self._json(200, {"available": True, "picks": [x.as_dict() for x in picks], "ai_written": False,
                                    "shopper": engine.describe_shopper(face, None, load_rules())})
        if p == "/api/v1/widget/event":
            ctx = self._widget_ctx(q)
            if ctx is None:
                return
            LOG.append({**json.loads(self._body() or b"{}"), "sid": ctx["sid"]})
            return self._json(200, {"ok": True})
        if p == "/api/v1/widget/events":                 # 3.1: batches (token in the body for sendBeacon)
            body = json.loads(self._body() or b"{}")
            claims = security.read_token(body.get("s") or "", "widget", SECRET)
            if not claims:
                return self._json(401, {"detail": "expired"})
            for e in body.get("events") or []:
                LOG.append({**e, "sid": claims["sid"]})
            return self._json(200, {"ok": True, "accepted": len(body.get("events") or [])})
        if p == "/api/v1/widget/analyze":
            ctx = self._widget_ctx(q)
            if ctx is None:
                return
            return self._analyze(ctx, (q.get("sku") or [ctx["sku"]])[0])
        return self._json(404, {"detail": "Not found"})

    def _analyze(self, ctx: dict, sku: str):
        import cv2
        import numpy as np
        raw = self._body()
        msg = email.message_from_bytes(b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + raw)
        photo = next((part.get_payload(decode=True) for part in msg.get_payload() if part.get_param("name", header="content-disposition") == "photo"), None)
        bgr = cv2.imdecode(np.frombuffer(photo or b"", np.uint8), cv2.IMREAD_COLOR)
        if bgr is None:
            return self._json(400, {"detail": "That file is not a photo we can read."})
        cat = PRODUCTS[sku][1]
        a = detector().analyze(bgr)
        out = {"status": a.status, "category": cat, "issues": [{"level": i.level, "message": i.message} for i in a.issues]}
        if a.status != "reject":
            out["placement"] = a.placement.as_dict()
            out["pose3d"] = out["pose"] = a.pose3d
            if a.shape:
                from tryon.recommend.faces import face_json
                from tryon.recommend.rules import load_rules
                out["face"] = face_json(a, load_rules())
        LOG.append({"type": "photo_analyzed" if a.status != "reject" else "analysis_failed", "sku": sku, "sid": ctx["sid"]})
        return self._json(200, out)

    # ── a minimal RFC 6455 server, enough for the live camera (binary in, text out) ──
    def _websocket(self, q: dict):
        claims = security.read_token((q.get("s") or [""])[0], "widget", SECRET)
        key = self.headers.get("Sec-WebSocket-Key", "")
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        self.close_connection = True

        def send(obj):
            data = json.dumps(obj).encode()
            head = bytes([0x81]) + (bytes([len(data)]) if len(data) < 126 else bytes([126]) + struct.pack(">H", len(data)) if len(data) < 65536 else bytes([127]) + struct.pack(">Q", len(data)))
            self.wfile.write(head + data)
            self.wfile.flush()

        def recv():
            b1, b2 = self.rfile.read(2)
            op, n = b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self.rfile.read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self.rfile.read(8))[0]
            mask = self.rfile.read(4) if b2 & 0x80 else b"\0\0\0\0"
            data = bytearray(self.rfile.read(n))
            for i in range(len(data)):
                data[i] ^= mask[i % 4]
            return op, bytes(data)

        tracker_kind = (q.get("tracker") or ["face"])[0]
        if not claims:
            return send({"error": "unauthorized", "message": "This try-on session has expired."})
        if tracker_kind == "pose" and not CAPS["pose"]:
            return send({"error": "unavailable", "message": "The body tracking model is not installed on the server."})
        from tryon.vision.landmarks import FaceTracker
        from tryon.vision.live import process_frame
        live = FaceTracker()
        LOG.append({"type": "live_started", "sku": claims["sku"], "sid": claims["sid"], "tracker": tracker_kind})
        send({"ready": True, "fov_y": 63.0, "tracker": tracker_kind})
        frames = 0
        try:
            while True:
                op, data = recv()
                if op == 8:
                    break
                if op == 2:
                    reply = process_frame(live, data)
                    frames += 1
                    if reply.get("ok"):
                        LOG.append({"type": "tracked_frame", "sid": claims["sid"]}) if frames % 10 == 1 else None
                    send(reply)
        except (ConnectionError, ValueError, OSError):
            pass
        finally:
            live.close()


class HostPage(BaseHTTPRequestHandler):
    """The merchant's website (a different origin): serves the page the test writes into PAGES."""
    PAGES: dict[str, str] = {}

    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        body = self.PAGES.get(urlparse(self.path).path, "<h1>not found</h1>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve(port: int, handler=Handler) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", port), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


if __name__ == "__main__":
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8765)
    print("contract server running; Ctrl+C to stop")
    while True:
        time.sleep(3600)
