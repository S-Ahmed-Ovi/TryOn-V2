"""TryOn 3.2 admin console additions and the landing page endpoints, against PostgreSQL.

    TRYON_TEST_DATABASE_URL=postgresql+psycopg://...   (migrated to head = 0005)
"""
# ruff: noqa: F811  (the pytest fixtures imported from test_production_integration are used as parameters)
import os
import uuid

import pytest

from test_dashboards_integration import _make_admin, _tid
from test_production_integration import _shop, client, feed_url, mailer  # noqa: F401  (shared fixtures)

pytestmark = pytest.mark.skipif(not os.environ.get("TRYON_TEST_DATABASE_URL"), reason="set TRYON_TEST_DATABASE_URL")


def _admin(client, feed_url):
    email, h, _me, pk = _shop(client, feed_url)
    _make_admin(client, email)
    return h, pk


def test_new_admin_endpoints_are_for_platform_admins_only(client, feed_url):
    _e, h, _me, pk = _shop(client, feed_url)
    for method, url in [("GET", "/api/v1/admin/console/plan-catalog"), ("GET", "/api/v1/admin/console/announcements"),
                        ("GET", "/api/v1/admin/console/leads"), ("GET", "/api/v1/admin/console/setup"),
                        ("POST", "/api/v1/admin/console/stores"), ("POST", "/api/v1/admin/console/users/1/set-password")]:
        assert client.request(method, url, headers=h, json={}).status_code in (403, 422), url
    assert client.request("POST", "/api/v1/admin/console/stores", headers=h,
                          json={"store_name": "X shop", "email": "x@example.com"}).status_code == 403


def test_create_a_store_and_sign_in_with_the_temporary_password(client, feed_url):
    h, _pk = _admin(client, feed_url)
    email = f"owner-{uuid.uuid4().hex[:6]}@example.com"
    r = client.post("/api/v1/admin/console/stores", headers=h, json={"store_name": "Made by admin", "email": email, "plan_key": "growth"})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["public_key"].startswith("pk_") and len(d["temporary_password"]) >= 15
    login = client.post("/api/v1/auth/login", json={"email": email, "password": d["temporary_password"]})
    assert login.status_code == 200 and login.json()["tenant"]["name"] == "Made by admin"
    home = client.get("/api/v1/dashboard/home", headers={"Authorization": "Bearer " + login.json()["token"]}).json()
    assert home["plan"]["name"] == "Growth" and home["plan"]["sessions_limit"] == 15000
    assert client.post("/api/v1/admin/console/stores", headers=h, json={"store_name": "Again", "email": email}).status_code == 409
    audit = client.get("/api/v1/admin/console/audit?action=admin.store_created", headers=h).json()["items"]
    assert any(a["detail"]["owner"] == email for a in audit)


def test_set_a_password_for_a_locked_out_user(client, feed_url):
    h, _pk = _admin(client, feed_url)
    victim, vh, _me, _vpk = _shop(client, feed_url)
    uid = next(u["user_id"] for u in client.get(f"/api/v1/admin/console/users?q={victim}", headers=h).json()["items"])
    r = client.post(f"/api/v1/admin/console/users/{uid}/set-password", headers=h, json={})
    assert r.status_code == 200
    pw = r.json()["password"]
    assert client.get("/api/v1/auth/me", headers=vh).status_code == 401              # old sessions ended
    assert client.post("/api/v1/auth/login", json={"email": victim, "password": pw}).status_code == 200
    weak = client.post(f"/api/v1/admin/console/users/{uid}/set-password", headers=h, json={"password": "short"})
    assert weak.status_code == 422


def test_plans_can_be_created_changed_applied_and_shown_on_the_landing_page(client, feed_url):
    h, pk = _admin(client, feed_url)
    key = "t" + uuid.uuid4().hex[:6]
    body = {"key": key, "name": "Test plan " + key, "tagline": "For tests", "features": ["One", " ", "Two"], "monthly_sessions": 500,
            "public": True, "sort": 99}
    p = client.post("/api/v1/admin/console/plan-catalog", headers=h, json=body)
    assert p.status_code == 201 and p.json()["features"] == ["One", "Two"]
    assert client.post("/api/v1/admin/console/plan-catalog", headers=h, json=body).status_code == 409
    assert client.post("/api/v1/admin/console/plan-catalog", headers=h, json={**body, "key": "Bad Key"}).status_code == 422
    shown = client.get("/api/v1/site/plans").json()["items"]
    assert any(x["key"] == key for x in shown) and all("requests_per_second" not in x for x in shown)
    tid = _tid(client, pk)
    assert client.post(f"/api/v1/admin/console/stores/{tid}/apply-plan", headers=h, json={"plan_key": key}).status_code == 200
    d = client.get(f"/api/v1/admin/console/stores/{tid}", headers=h).json()
    assert d["limits"]["plan_name"] == body["name"] and d["limits"]["monthly_sessions"] == 500
    upd = client.put(f"/api/v1/admin/console/plan-catalog/{p.json()['id']}", headers=h, json={**body, "name": "Renamed " + key, "public": False})
    assert upd.status_code == 200
    assert client.get(f"/api/v1/admin/console/stores/{tid}", headers=h).json()["limits"]["plan_name"] == "Renamed " + key
    assert not any(x["key"] == key for x in client.get("/api/v1/site/plans").json()["items"])
    assert client.delete(f"/api/v1/admin/console/plan-catalog/{p.json()['id']}", headers=h).status_code == 200


def test_announcements_reach_every_merchant(client, feed_url):
    h, _pk = _admin(client, feed_url)
    _e, mh, _me, _mpk = _shop(client, feed_url)
    a = client.post("/api/v1/admin/console/announcements", headers=h, json={"message": "Maintenance tonight at 23:00", "level": "warning"})
    assert a.status_code == 201
    me = client.get("/api/v1/auth/me", headers=mh).json()
    assert me["announcement"]["message"] == "Maintenance tonight at 23:00"
    client.put(f"/api/v1/admin/console/announcements/{a.json()['id']}", headers=h, json={"message": "Maintenance tonight at 23:00", "active": False})
    assert client.get("/api/v1/auth/me", headers=mh).json()["announcement"] is None or \
        client.get("/api/v1/auth/me", headers=mh).json()["announcement"]["id"] != a.json()["id"]
    assert client.delete(f"/api/v1/admin/console/announcements/{a.json()['id']}", headers=h).status_code == 200


def test_contact_requests_from_the_landing_page(client, feed_url):
    h, _pk = _admin(client, feed_url)
    tag = uuid.uuid4().hex[:6]
    r = client.post("/api/v1/site/contact", json={"name": "Rahim " + tag, "email": f"rahim{tag}@shop.test", "company": "Shop", "plan_key": "growth",
                                                   "message": "We sell caps."})
    assert r.status_code == 201
    assert client.post("/api/v1/site/contact", json={"name": "x", "email": "not-an-email"}).status_code == 422
    bot = client.post("/api/v1/site/contact", json={"name": "bot " + tag, "email": "bot@x.test", "url": "http://spam"})
    assert bot.status_code == 201
    items = client.get("/api/v1/admin/console/leads?status=new&per=200", headers=h).json()["items"]
    mine = [x for x in items if x["name"].endswith(tag)]
    assert len(mine) == 1 and mine[0]["plan_key"] == "growth"                   # the robot's request was not stored
    upd = client.patch(f"/api/v1/admin/console/leads/{mine[0]['id']}", headers=h, json={"status": "contacted", "note": "Called"})
    assert upd.json()["status"] == "contacted"


def test_setup_status_lists_what_is_missing_without_secrets(client, feed_url):
    h, _pk = _admin(client, feed_url)
    d = client.get("/api/v1/admin/console/setup", headers=h).json()
    areas = {i["area"] for i in d["items"]}
    assert {"Server", "Payments", "Try-on", "Accounts"} <= areas and "Email" not in areas
    assert d["usage"]["database_bytes"] > 0
    text = str(d)
    assert "t" * 40 not in text                                                 # the secret key itself is never shown
