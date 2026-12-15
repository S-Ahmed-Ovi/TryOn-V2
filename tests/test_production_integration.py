"""Production features against a real PostgreSQL database: account security, AI recommendations with metering and caps,
conversion events, invoices. Skipped unless TRYON_TEST_DATABASE_URL points at a database migrated to head (0003):

    set TRYON_TEST_DATABASE_URL=postgresql+psycopg://postgres:PASSWORD@localhost:5432/tryon_test
    alembic upgrade head          (with TRYON_DATABASE_URL set to the same database)
    pytest tests/test_production_integration.py
"""
import dataclasses
import json
import os
import re
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

DB_URL = os.environ.get("TRYON_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="set TRYON_TEST_DATABASE_URL to run the PostgreSQL integration tests")

PASSWORD = "a-long-test-passphrase"
FEED = [
    {"id": "c1", "sku": "CAP-DEMO-01", "name": "Navy baseball cap", "price": 25, "tryon_category": "headwear"},
    {"id": "h1", "sku": "HAT-DEMO-01", "name": "Sand bucket hat", "price": 35, "tryon_category": "headwear"},
    {"id": "s1", "sku": "SUN-DEMO-01", "name": "Gold aviator", "price": 140, "tryon_category": "sunglasses"},
]


class _Feed(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = json.dumps({"products": FEED}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)

    def log_message(self, *a):
        pass


class FakeMailer:
    enabled = True

    def __init__(self):
        self.sent = []

    def send(self, to, subject, text):
        self.sent.append({"to": to, "subject": subject, "text": text})
        return True

    def link_for(self, to, route):
        for m in reversed(self.sent):
            if m["to"] == to and f"#/{route}?token=" in m["text"]:
                return re.search(r"token=(\S+)", m["text"]).group(1)
        raise AssertionError(f"no {route} email to {to}")


@pytest.fixture(scope="module")
def feed_url():
    srv = HTTPServer(("127.0.0.1", 0), _Feed)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture(scope="module")
def mailer():
    return FakeMailer()


@pytest.fixture(scope="module")
def client(tmp_path_factory, mailer):
    from conftest import FakeDetector, FakeTracker
    from fastapi.testclient import TestClient

    from tryon.api.app import create_app
    from tryon.config import load_settings
    from tryon.platform.ratelimit import Limit, RateLimiter

    s = dataclasses.replace(load_settings(), database_url=DB_URL, secret_key="t" * 40, storage_dir=tmp_path_factory.mktemp("storage"),
                            public_url="http://testserver", env="development", ai_provider="none", ai_free_per_month=0,
                            ai_price_per_1000=1000.0, billing_currency="BDT")
    generous = RateLimiter({k: Limit(10_000, 1000.0) for k in ("public", "session", "widget", "login", "account", "email", "recommend", "upload")})
    with TestClient(create_app(s, detector=FakeDetector(), tracker_factory=FakeTracker, rate_limiter=generous, mailer=mailer)) as c:
        yield c


def _register(client, **extra):
    email = f"{uuid.uuid4().hex[:10]}@example.com"
    body = {"company": "Prod Test Shop", "email": email, "password": PASSWORD, "accept_terms": True, **extra}
    r = client.post("/api/v1/auth/register", json=body)
    assert r.status_code == 200, r.text
    return email, {"Authorization": f"Bearer {r.json()['token']}"}, r.json()


def test_registration_rules(client):
    base = {"company": "Shop", "email": f"{uuid.uuid4().hex[:8]}@example.com", "accept_terms": True}
    assert client.post("/api/v1/auth/register", json={**base, "password": "short"}).status_code == 422
    assert client.post("/api/v1/auth/register", json={**base, "password": "password123"}).status_code == 422
    assert client.post("/api/v1/auth/register", json={**base, "password": PASSWORD, "accept_terms": False}).status_code == 422
    _email, _h, me = _register(client, sells=["headwear", "clothing", "nonsense"])
    assert me["tenant"]["sells"] == ["headwear", "clothing"] and "email_verified" not in me["user"]


def test_no_email_endpoints(client):
    """3.2.1: TryOn sends no email - no 'forgot password' mail, no email confirmation."""
    assert client.post("/api/v1/auth/forgot", json={"email": "x@example.com"}).status_code in (404, 405)
    assert client.post("/api/v1/auth/verify", json={"token": "x"}).status_code in (404, 405)


def test_lockout_after_wrong_passwords(client):
    email, _h, _ = _register(client)
    for _ in range(5):
        assert client.post("/api/v1/auth/login", json={"email": email, "password": "wrong-password!"}).status_code == 401
    r = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 429 and "Too many wrong passwords" in r.json()["detail"]


def test_password_change_and_sign_out_everywhere_end_old_sessions(client):
    email, h, _ = _register(client)
    other = {"Authorization": f"Bearer {client.post('/api/v1/auth/login', json={'email': email, 'password': PASSWORD}).json()['token']}"}
    assert client.post("/api/v1/auth/password", headers=h, json={"current_password": "nope-nope-nope", "new_password": "another long passphrase"}).status_code == 403
    r = client.post("/api/v1/auth/password", headers=h, json={"current_password": PASSWORD, "new_password": "another long passphrase"})
    assert r.status_code == 200
    assert client.get("/api/v1/auth/me", headers=other).status_code == 401            # the other device is signed out
    fresh = {"Authorization": f"Bearer {r.json()['token']}"}
    assert client.get("/api/v1/auth/me", headers=fresh).status_code == 200
    assert client.post("/api/v1/auth/logout-all", headers=fresh).status_code == 200
    assert client.get("/api/v1/auth/me", headers=fresh).status_code == 401


def test_password_reset_link_works_once(client):
    """A reset link is made by a platform admin in the console (and passed on by hand)."""
    from sqlalchemy import select

    from tryon.saas.models import User
    email, _h, _ = _register(client)
    admin_email, ah, _ = _register(client)
    with client.app.state.db.system() as s:
        s.scalar(select(User).where(User.email == admin_email)).is_platform_admin = True
        uid = s.scalar(select(User.id).where(User.email == email))
    link = client.post(f"/api/v1/admin/console/users/{uid}/reset-link", headers=ah).json()["link"]
    token = link.split("token=")[1]
    assert client.post("/api/v1/auth/reset", json={"token": token, "new_password": "brand new passphrase"}).status_code == 200
    assert client.post("/api/v1/auth/reset", json={"token": token, "new_password": "yet another passphrase"}).status_code == 400
    assert client.post("/api/v1/auth/login", json={"email": email, "password": "brand new passphrase"}).status_code == 200


def _shop(client, feed_url):
    email, h, me = _register(client)
    assert client.put("/api/v1/dashboard/store", headers=h, json={"store_name": "AI shop", "store_url": feed_url, "catalog_path": "/p"}).status_code == 200
    assert client.post("/api/v1/dashboard/domains", headers=h, json={"domain": "localhost:3000"}).status_code in (200, 201, 409)
    assert client.post("/api/v1/dashboard/sync", headers=h).status_code == 200
    pk = client.get("/api/v1/dashboard/integration", headers=h).json()["public_key"]
    return email, h, me, pk


def _session(client, pk, sku):
    r = client.post("/api/v1/public/sessions", headers={"Origin": "http://localhost:3000", "X-TryOn-Key": pk}, json={"product_id": sku})
    assert r.status_code == 200, r.text
    return r.json()


def test_ai_recommendations_opt_in_metering_and_cap(client, feed_url):
    _email, h, _me, pk = _shop(client, feed_url)
    sess = _session(client, pk, "CAP-DEMO-01")
    auth = {"Authorization": f"Bearer {sess['token']}"}
    body = {"sku": "CAP-DEMO-01", "face": {"shape": "oblong"}}

    assert client.get("/api/v1/widget/bootstrap", headers=auth).json()["ai"]["enabled"] is False
    off = client.post("/api/v1/widget/recommendations", headers=auth, json=body).json()
    assert off["available"] is False and off["code"] == "disabled"

    assert client.put("/api/v1/dashboard/ai", headers=h, json={"enabled": True}).status_code == 422      # price not accepted
    on = client.put("/api/v1/dashboard/ai", headers=h, json={"enabled": True, "accept_pricing": True, "monthly_cap": 2})
    assert on.status_code == 200 and on.json()["enabled"] is True

    r = client.post("/api/v1/widget/recommendations", headers=auth, json=body).json()
    assert r["available"] is True and r["shopper"]["face_shape"]["key"] == "oblong"
    skus = [p["sku"] for p in r["picks"]]
    assert "CAP-DEMO-01" not in skus and "HAT-DEMO-01" in skus
    assert client.post("/api/v1/widget/recommendations", headers=auth, json=body).json()["available"] is True
    capped = client.post("/api/v1/widget/recommendations", headers=auth, json=body).json()
    assert capped["available"] is False and capped["code"] == "cap_reached"

    ai = client.get("/api/v1/dashboard/ai", headers=h).json()
    assert ai["usage"]["recommend"] == 2 and ai["cap_reached"] is True and ai["estimate"]["so_far"]["amount"] == "2.00"

    assert client.put("/api/v1/dashboard/ai", headers=h, json={"enabled": False}).json()["enabled"] is False


def test_conversion_events_feed_the_funnel(client, feed_url):
    _email, h, _me, pk = _shop(client, feed_url)
    sess = _session(client, pk, "SUN-DEMO-01")
    origin = {"Origin": "http://localhost:3000", "X-TryOn-Key": pk}
    assert client.post("/api/v1/public/events", headers=origin, json={"type": "add_to_cart", "product_ids": ["SUN-DEMO-01"], "sessions": [sess["session_id"]]}).json()["recorded"] == 1
    assert client.post("/api/v1/public/events", headers=origin, json={"type": "purchase", "product_ids": ["SUN-DEMO-01"], "sessions": [sess["session_id"]],
                                                                      "order_id": "1001", "value": 140, "currency": "BDT"}).status_code == 200
    assert client.post("/api/v1/public/events", headers=origin, json={"type": "add_to_cart", "product_ids": ["SUN-DEMO-01"], "sessions": ["forged-session"]}).status_code == 200
    assert client.post("/api/v1/public/events", headers=origin, json={"type": "refund", "product_ids": ["SUN-DEMO-01"]}).status_code == 422
    assert client.post("/api/v1/public/events", headers={**origin, "Origin": "http://evil.example"}, json={"type": "purchase", "product_ids": ["X"]}).status_code == 403
    f = client.get("/api/v1/dashboard/analytics", headers=h).json()["funnel"]
    assert f["add_to_cart_after_tryon"] == 1 and f["add_to_cart_total"] == 2 and f["purchases_after_tryon"] == 1 and f["revenue_after_tryon"] == 140.0


def test_invoices_for_a_past_month(client, feed_url):
    from sqlalchemy import select

    from tryon.saas.models import AiUsage, Tenant, User
    email, h, me, _pk = _shop(client, feed_url)
    db = client.app.state.db
    with db.system() as s:
        tid = s.scalar(select(Tenant.id).where(Tenant.public_id == me["tenant"]["public_id"]))
        s.add(AiUsage(tenant_id=tid, period="2020-01", requests=1500, ai_calls=0, tokens_in=0, tokens_out=0))
        s.scalar(select(User).where(User.email == email)).is_platform_admin = True
    assert client.post("/api/v1/admin/billing/generate", headers=h, json={"period": "2999-01"}).status_code == 422     # not ended
    out = client.post("/api/v1/admin/billing/generate", headers=h, json={"period": "2020-01"}).json()
    assert any(n.startswith("INV-202001-") for n in out["invoices"])
    again = client.post("/api/v1/admin/billing/generate", headers=h, json={"period": "2020-01"}).json()
    assert set(out["invoices"]) <= set(again["invoices"])                                                  # idempotent: same invoices

    b = client.get("/api/v1/dashboard/billing", headers=h).json()
    inv = next(i for i in b["invoices"] if i["period"] == "2020-01")
    assert inv["amount"] == "1500.00" and inv["status"] == "open" and b["methods"] == []
    assert client.post(f"/api/v1/dashboard/billing/invoices/{inv['number']}/pay", headers=h, json={"provider": "bkash"}).status_code == 422
    paid = client.post(f"/api/v1/admin/invoices/{inv['id']}", headers=h, json={"action": "paid", "note": "bank transfer 42"}).json()
    assert paid["status"] == "paid"
    actions = {a["action"] for a in client.get("/api/v1/admin/audit", headers=h).json()["items"]}
    assert {"billing.invoices_generated", "billing.invoice_paid", "account.registered"} <= actions


def test_gateway_return_with_a_forged_signature_is_refused(client):
    r = client.get("/api/v1/billing/return/bkash/1/forged", params={"paymentID": "x", "status": "success"}, follow_redirects=False)
    assert r.status_code == 303 and "failed=1" in r.headers["location"]


def test_feed_model_urls_are_imported_on_sync(client):
    from pathlib import Path
    glb = (Path(__file__).resolve().parents[1] / "data" / "demo_models" / "HAT-DEMO-01.glb").read_bytes()

    class Shop(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path.startswith("/models/"):
                self.send_response(200); self.send_header("Content-Type", "model/gltf-binary"); self.end_headers(); self.wfile.write(glb); return
            body = json.dumps({"products": [{"id": "m1", "sku": "FEED-HAT-1", "name": "Feed bucket hat", "tryon_category": "headwear",
                                             "model_url": "/models/FEED-HAT-1.glb"},
                                            {"id": "m2", "sku": "FEED-HAT-2", "name": "Elsewhere", "tryon_category": "headwear",
                                             "model_url": "http://example.com/x.glb"}]}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Shop)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        _email, h, _ = _register(client)
        assert client.put("/api/v1/dashboard/store", headers=h, json={"store_name": "Feed shop", "store_url": f"http://127.0.0.1:{srv.server_port}",
                                                                      "catalog_path": "/feed"}).status_code == 200
        s = client.post("/api/v1/dashboard/sync", headers=h).json()
        assert s["models_imported"] == 1 and any("FEED-HAT-2" in e and "own website" in e for e in s["errors"])
        again = client.post("/api/v1/dashboard/sync", headers=h).json()
        assert again["models_imported"] == 0                                           # same address: not downloaded again
        prods = {p["sku"]: p for p in client.get("/api/v1/dashboard/products", headers=h).json()["items"]}
        assert prods["FEED-HAT-1"]["tryon"]["available"] is True and prods["FEED-HAT-2"]["tryon"]["available"] is False
    finally:
        srv.shutdown()
