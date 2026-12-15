"""TryOn 3.2.1 against PostgreSQL: one sign-in page; platform admins without a store get an admin-console-only session;
new stores wait for approval; no email; team members get a temporary password; the old "TryOn Platform" stores go.

    TRYON_TEST_DATABASE_URL=postgresql+psycopg://...   (migrated to head = 0006)
"""
import dataclasses
import os
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not os.environ.get("TRYON_TEST_DATABASE_URL"), reason="set TRYON_TEST_DATABASE_URL")
DB_URL = os.environ.get("TRYON_TEST_DATABASE_URL")
PASSWORD = "a-long-test-passphrase"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    from conftest import FakeDetector, FakeTracker
    from fastapi.testclient import TestClient

    from tryon.api.app import create_app
    from tryon.config import load_settings
    from tryon.platform.ratelimit import Limit, RateLimiter

    s = dataclasses.replace(load_settings(), database_url=DB_URL, secret_key="p" * 40, storage_dir=tmp_path_factory.mktemp("storage"),
                            public_url="http://testserver", env="development", require_store_approval=True)
    generous = RateLimiter({k: Limit(10_000, 1000.0) for k in ("public", "session", "widget", "login", "account", "email", "recommend", "upload")})
    with TestClient(create_app(s, detector=FakeDetector(), tracker_factory=FakeTracker, rate_limiter=generous)) as c:
        yield c


def _admin_without_store(client):
    from tryon.saas import security
    from tryon.saas.models import User
    email = f"admin-{uuid.uuid4().hex[:8]}@example.com"
    with client.app.state.db.system() as s:
        s.add(User(email=email, name="Ops", password_hash=security.hash_password(PASSWORD), is_platform_admin=True))
    r = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return r.json(), {"Authorization": f"Bearer {r.json()['token']}"}


def _register(client, company="Waiting shop"):
    email = f"{uuid.uuid4().hex[:10]}@example.com"
    r = client.post("/api/v1/auth/register", json={"company": company, "email": email, "password": PASSWORD, "accept_terms": True})
    assert r.status_code == 200, r.text
    return email, {"Authorization": f"Bearer {r.json()['token']}"}, r.json()


def test_an_admin_without_a_store_gets_the_admin_console_only(client):
    me, h = _admin_without_store(client)
    assert me["platform"] is True and me["tenant"] is None and me["home"] == "/admin"
    again = client.get("/api/v1/auth/me", headers=h).json()
    assert again["platform"] is True and again["announcement"] is None
    assert client.get("/api/v1/admin/console/overview", headers=h).status_code == 200
    for url in ("/api/v1/dashboard/home", "/api/v1/dashboard/products", "/api/v1/dashboard/billing"):
        r = client.get(url, headers=h)
        assert r.status_code == 403 and r.json()["detail"]["code"] == "platform_session", url
    pw = client.post("/api/v1/auth/password", headers=h, json={"current_password": PASSWORD, "new_password": "another long passphrase"})
    assert pw.status_code == 200
    h2 = {"Authorization": f"Bearer {pw.json()['token']}"}
    assert client.get("/api/v1/admin/console/overview", headers=h2).status_code == 200


def test_a_merchant_session_never_opens_the_admin_console(client):
    _e, h, me = _register(client)
    assert me["home"] == "/app" and me["tenant"]["status"] == "pending"
    assert client.get("/api/v1/admin/console/overview", headers=h).status_code == 403


def test_new_stores_wait_for_approval(client):
    _me, ah = _admin_without_store(client)
    email, h, me = _register(client, "Approval shop")
    tid = me["tenant"]["id"]
    # the store can set up while it waits
    assert client.post("/api/v1/dashboard/domains", headers=h, json={"domain": "localhost:5173"}).status_code == 200
    pk = client.get("/api/v1/dashboard/integration", headers=h).json()["public_key"]
    hk = {"Origin": "http://localhost:5173", "X-TryOn-Key": pk}
    r = client.get("/api/v1/public/config", headers=hk)
    assert r.status_code == 403 and "waiting" in r.json()["detail"]
    ov = client.get("/api/v1/admin/console/overview", headers=ah).json()
    assert ov["stores"]["pending"] >= 1 and any(a["store_id"] == tid and a["kind"] == "pending" for a in ov["attention"])
    waiting = client.get("/api/v1/admin/console/stores?status=pending&per=100", headers=ah).json()["items"]
    assert any(x["id"] == tid for x in waiting)
    assert client.post(f"/api/v1/admin/console/stores/{tid}/status", headers=ah, json={"status": "active"}).status_code == 200
    assert client.get("/api/v1/public/config", headers=hk).status_code == 200
    log = client.get("/api/v1/admin/console/audit?action=admin.store_approved&per=200", headers=ah).json()["items"]
    assert log and all(x["action"] == "admin.store_approved" for x in log)


def test_a_store_that_is_not_approved_sees_why(client):
    _me, ah = _admin_without_store(client)
    email, _h, me = _register(client, "Rejected shop")
    tid = me["tenant"]["id"]
    assert client.post(f"/api/v1/admin/console/stores/{tid}/status", headers=ah, json={"status": "rejected"}).status_code == 422
    assert client.post(f"/api/v1/admin/console/stores/{tid}/status", headers=ah,
                       json={"status": "rejected", "reason": "Not a real store"}).status_code == 200
    r = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 403 and "Not a real store" in r.json()["detail"]


def test_team_members_get_a_temporary_password(client):
    _e, h, _me = _register(client, "Team shop")
    mate = f"mate-{uuid.uuid4().hex[:6]}@example.com"
    r = client.post("/api/v1/dashboard/team", headers=h, json={"email": mate, "role": "member"})
    assert r.status_code == 200 and "temporary_password" in r.json() and "link" not in r.json()
    assert client.post("/api/v1/auth/login", json={"email": mate, "password": r.json()["temporary_password"]}).status_code == 200


def test_migration_0006_removes_only_empty_admin_stores(client):
    from sqlalchemy import select, text

    from tryon.saas import security, services
    from tryon.saas.models import Product, Tenant, User
    sql = (ROOT / "src" / "tryon" / "saas" / "sql" / "0006_admin_sessions.sql").read_text(encoding="utf-8")
    sql = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    with client.app.state.db.system() as s:
        admin = User(email=f"old-admin-{uuid.uuid4().hex[:6]}@example.com", password_hash=security.hash_password(PASSWORD), is_platform_admin=True)
        s.add(admin)
        s.flush()
        empty, _p, _s = services.create_tenant(s, "TryOn Platform", owner=admin)
        used, _p2, _s2 = services.create_tenant(s, "TryOn Platform", owner=admin)
        s.add(Product(tenant_id=used.id, external_product_id="X1", sku="X1", name="Kept"))
        ids = (empty.id, used.id)
    with client.app.state.db.system() as s:
        s.execute(text(sql))
    with client.app.state.db.system() as s:
        left = set(s.scalars(select(Tenant.id).where(Tenant.id.in_(ids))))
    assert left == {ids[1]}
