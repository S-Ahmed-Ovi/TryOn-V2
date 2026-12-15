"""End-to-end checks of the multi-tenant platform against a real PostgreSQL database.

Skipped unless TRYON_TEST_DATABASE_URL points at a *migrated* scratch database (run `alembic upgrade head` on it first), e.g.

    set TRYON_TEST_DATABASE_URL=postgresql+psycopg://postgres:PASSWORD@localhost:5432/tryon_test
    pytest tests/test_saas_integration.py

The tests create their own tenants (random e-mails) and a throw-away retailer feed served from this process, so they never
need any other website. Covered: connect + migrate, tenant creation, sync into the right tenant, repeated sync (no duplicates),
tenant isolation through the widget/SDK API, per-tenant widget settings, the right 3D file, and the loader script.
"""
import dataclasses
import json
import os
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

DB_URL = os.environ.get("TRYON_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="set TRYON_TEST_DATABASE_URL to run the PostgreSQL integration tests")

TOKEN = "feed_test_token"
FEED = [
    {"id": 1, "sku": "SUN-DEMO-01", "name": "Wayfarer One", "price": 120, "image_url": "http://feed.local/1.webp", "variants": [{"id": "1a", "color": "Black"}]},
    {"id": 2, "sku": "SUN-DEMO-02", "name": "Wayfarer Two", "price": 130, "image_url": "http://feed.local/2.webp"},
    {"id": 3, "sku": "NO-MODEL-1", "name": "Frame without a model", "price": 99},
]


class _Feed(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            self.send_response(401); self.end_headers(); return
        body = json.dumps({"products": FEED}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def feed_url():
    srv = HTTPServer(("127.0.0.1", 0), _Feed)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    from conftest import FakeTracker
    from fastapi.testclient import TestClient

    from tryon.api.app import create_app
    from tryon.config import load_settings

    s = dataclasses.replace(load_settings(), database_url=DB_URL, secret_key="test-secret", storage_dir=tmp_path_factory.mktemp("storage"),
                            public_url="http://testserver")
    with TestClient(create_app(s, detector=object(), tracker_factory=FakeTracker)) as c:
        yield c


def _register(client, name):
    r = client.post("/api/v1/auth/register", json={"company": name, "email": f"{uuid.uuid4().hex[:8]}@example.com", "password": "a-long-test-passphrase", "accept_terms": True})
    assert r.status_code == 200, r.text
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    integ = client.get("/api/v1/dashboard/integration", headers=h).json()
    return h, integ["public_key"], r.json()


def _connect(client, h, feed_url, domain="localhost:3000"):
    assert client.put("/api/v1/dashboard/store", headers=h, json={"store_name": "Test shop", "store_url": feed_url, "catalog_path": "/products", "sync_token": TOKEN}).status_code == 200
    assert client.post("/api/v1/dashboard/domains", headers=h, json={"domain": domain}).status_code in (200, 201)


def test_1_tryon_connects_to_its_database(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert client.app.state.db.check()["database"]


def test_3_tenant_created_with_keys_and_default_settings(client):
    h, pk, me = _register(client, "Tenant A")
    assert pk.startswith("pk_") and me["tenant"]["name"] == "Tenant A"
    assert client.get("/api/v1/dashboard/widget", headers=h).json()["settings"]["button_text"]


def test_4_5_sync_goes_to_right_tenant_and_repeat_does_not_duplicate(client, feed_url):
    ha, _, _ = _register(client, "Tenant A2")
    hb, _, _ = _register(client, "Tenant B2")
    _connect(client, ha, feed_url)
    first = client.post("/api/v1/dashboard/sync", headers=ha).json()
    assert first["created"] == 3 and first["models_matched"] == 2
    again = client.post("/api/v1/dashboard/sync", headers=ha).json()
    assert again["created"] == 0 and again["unchanged"] == 3
    prods = client.get("/api/v1/dashboard/products", headers=ha).json()["items"]
    assert len(prods) == 3 and {p["sku"] for p in prods} == {"SUN-DEMO-01", "SUN-DEMO-02", "NO-MODEL-1"}
    by_sku = {p["sku"]: p for p in prods}
    assert by_sku["SUN-DEMO-01"]["model"] and by_sku["NO-MODEL-1"]["model"] is None
    assert client.get("/api/v1/dashboard/products", headers=hb).json()["items"] == []


def test_6_7_8_9_widget_api_isolation_settings_model_and_loader(client, feed_url):
    ha, pka, _ = _register(client, "Tenant A3")
    hb, pkb, _ = _register(client, "Tenant B3")
    _connect(client, ha, feed_url)
    _connect(client, hb, feed_url, domain="localhost:3000")
    client.post("/api/v1/dashboard/sync", headers=ha)           # only A has products
    client.put("/api/v1/dashboard/widget", headers=ha, json={"primary_color": "#112233", "secondary_color": "#445566", "button_text": "Try them on",
                                                             "language": "en", "theme": "light", "radius": "soft"})
    origin = {"Origin": "http://localhost:3000"}

    # 6: B's key never sees A's products
    av_b = client.post("/api/v1/public/availability", headers={**origin, "X-TryOn-Key": pkb}, json={"skus": ["SUN-DEMO-01"]}).json()
    assert av_b["products"]["SUN-DEMO-01"]["available"] is False
    assert client.post("/api/v1/public/widget/session", headers={**origin, "X-TryOn-Key": pkb}, json={"sku": "SUN-DEMO-01"}).status_code == 404
    av_a = client.post("/api/v1/public/availability", headers={**origin, "X-TryOn-Key": pka}, json={"skus": ["SUN-DEMO-01", "NO-MODEL-1"]}).json()
    assert av_a["products"]["SUN-DEMO-01"]["available"] is True and av_a["products"]["NO-MODEL-1"]["available"] is False

    # an origin that is not an allowed domain is refused
    assert client.post("/api/v1/public/availability", headers={"Origin": "http://evil.example", "X-TryOn-Key": pka}, json={"skus": ["SUN-DEMO-01"]}).status_code == 403

    # 7: settings of A are what the widget loads
    sess = client.post("/api/v1/public/widget/session", headers={**origin, "X-TryOn-Key": pka}, json={"sku": "SUN-DEMO-01"})
    assert sess.status_code == 200, sess.text
    token = sess.json()["token"]
    boot = client.get("/api/v1/widget/bootstrap", params={"s": token}).json()
    assert boot["settings"]["primary_color"] == "#112233" and boot["settings"]["button_text"] == "Try them on"
    assert [p["sku"] for p in boot["products"]] == ["SUN-DEMO-01", "SUN-DEMO-02"]

    # 8: the 3D file served is a GLB belonging to the selected product
    sel = next(p for p in boot["products"] if p["sku"] == boot["selected"])
    glb = client.get(sel["model_url"])
    assert glb.status_code == 200 and glb.content[:4] == b"glTF"
    # a token for A cannot read an asset id that is not offered to A
    assert client.get("/api/v1/widget/assets/999999999/file", params={"s": token}).status_code == 404

    # 9: the loader script is served with CORS and the widget page is frameable only by the allowed origin
    js = client.get("/sdk/loader.js", headers=origin)
    assert js.status_code == 200 and "data-key" in js.text and js.headers.get("access-control-allow-origin")
    page = client.get("/widget", params={"s": token})
    assert page.status_code == 200 and "frame-ancestors http://localhost:3000" in page.headers.get("content-security-policy", "")
