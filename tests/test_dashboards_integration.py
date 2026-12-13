"""TryOn 3.1 dashboards against PostgreSQL: the admin console API (only platform admins; every change audited; read-only
"view as store"), and the merchant workspace API (home, Shoppers inbox with filters and paging, team).

    TRYON_TEST_DATABASE_URL=postgresql+psycopg://...   (migrated to head = 0004)
"""
# ruff: noqa: F811  (the pytest fixtures imported from test_production_integration are used as parameters)
import os

import pytest

from test_production_integration import _session, _shop, client, feed_url, mailer  # noqa: F401  (shared fixtures)

pytestmark = pytest.mark.skipif(not os.environ.get("TRYON_TEST_DATABASE_URL"), reason="set TRYON_TEST_DATABASE_URL")


def _make_admin(client, email):
    from sqlalchemy import select

    from tryon.saas.models import User
    with client.app.state.db.system() as s:
        s.scalar(select(User).where(User.email == email)).is_platform_admin = True


def _tid(client, pk):
    from sqlalchemy import select

    from tryon.saas.models import ApiKey
    with client.app.state.db.system() as s:
        return s.scalar(select(ApiKey.tenant_id).where(ApiKey.public_key == pk))


# ── admin console ─────────────────────────────────────────────────────────
CONSOLE_GETS = ["/api/v1/admin/console/overview", "/api/v1/admin/console/stores", "/api/v1/admin/console/users",
                "/api/v1/admin/console/plans", "/api/v1/admin/console/audit", "/api/v1/admin/console/search?q=ab"]


def test_console_is_for_platform_admins_only(client, feed_url):
    _e, h, _me, pk = _shop(client, feed_url)
    for url in CONSOLE_GETS + [f"/api/v1/admin/console/stores/{_tid(client, pk)}"]:
        assert client.get(url, headers=h).status_code == 403, url
    assert client.post(f"/api/v1/admin/console/stores/{_tid(client, pk)}/view-as", headers=h).status_code == 403
    page = client.get("/admin")
    assert page.status_code == 200 and "noindex" in page.headers.get("x-robots-tag", "")
    assert "/static/saas/admin/boot.js" in page.text and "/static/saas/admin/console.js" not in page.text
    assert "/saas/admin/" not in client.get("/app").text                      # merchants never load console code


def test_console_pages_answer_for_an_admin(client, feed_url):
    email, h, _me, pk = _shop(client, feed_url)
    _make_admin(client, email)
    for url in CONSOLE_GETS:
        r = client.get(url, headers=h)
        assert r.status_code == 200, (url, r.text[:200])
    tid = _tid(client, pk)
    stores = client.get("/api/v1/admin/console/stores?q=" + email.split("@")[0] + "&sort=sessions_30d&dir=desc", headers=h).json()
    assert any(x["id"] == tid for x in stores["items"]) and stores["total"] >= 1
    d = client.get(f"/api/v1/admin/console/stores/{tid}", headers=h).json()
    assert d["store"]["id"] == tid and d["team"][0]["email"] == email and len(d["activity"]) == 30
    hits = client.get(f"/api/v1/admin/console/search?q={email[:6]}", headers=h).json()
    assert any(u["email"] == email for u in hits["users"])


def test_suspend_needs_a_reason_and_is_audited(client, feed_url):
    email, h, _me, pk = _shop(client, feed_url)
    _e2, h2, _me2, pk2 = _shop(client, feed_url)
    _make_admin(client, email)
    other = _tid(client, pk2)
    assert client.post(f"/api/v1/admin/console/stores/{other}/status", headers=h, json={"status": "suspended", "reason": ""}).status_code == 422
    r = client.post(f"/api/v1/admin/console/stores/{other}/status", headers=h, json={"status": "suspended", "reason": "Unpaid invoice"})
    assert r.json()["status"] == "suspended"
    assert client.get("/api/v1/dashboard/home", headers=h2).status_code == 403          # the store's own dashboard is closed
    log = client.get(f"/api/v1/admin/console/audit?store={other}&action=admin.", headers=h).json()
    assert log["items"][0]["action"] == "admin.store_suspended" and log["items"][0]["detail"]["reason"] == "Unpaid invoice"
    client.post(f"/api/v1/admin/console/stores/{other}/status", headers=h, json={"status": "active", "reason": ""})
    assert client.get("/api/v1/dashboard/home", headers=h2).status_code == 200


def test_plan_limits_and_the_merchants_usage_warning(client, feed_url):
    email, h, _me, pk = _shop(client, feed_url)
    _e2, h2, _me2, pk2 = _shop(client, feed_url)
    _make_admin(client, email)
    other = _tid(client, pk2)
    for _ in range(2):
        _session(client, pk2, "CAP-DEMO-01")
    r = client.put(f"/api/v1/admin/console/stores/{other}/limits", headers=h, json={"plan_name": "Starter", "monthly_sessions": 2,
                                                                                     "live_share_pct": 25, "browser_tracking": "on",
                                                                                     "change_ai_cap": True, "ai_monthly_cap": 500})
    assert r.status_code == 200 and r.json()["limits"]["plan_name"] == "Starter" and r.json()["ai_monthly_cap"] == 500
    assert client.put(f"/api/v1/admin/console/stores/{other}/limits", headers=h, json={"live_share_pct": 0}).status_code == 422
    home = client.get("/api/v1/dashboard/home", headers=h2).json()
    assert home["plan"]["state"] == "reached" and "Try-ons keep working" in home["plan"]["message"]
    assert _session(client, pk2, "CAP-DEMO-01")["token"]                       # shoppers are never blocked by a plan limit
    plans = client.get("/api/v1/admin/console/plans", headers=h).json()
    row = next(x for x in plans["items"] if x["store_id"] == other)
    assert row["limits"]["monthly_sessions"] == 2 and row["sessions"] >= 3 and row["sessions_pct"] >= 100
    boot = client.get("/api/v1/widget/bootstrap", headers={"Authorization": f"Bearer {_session(client, pk2, 'CAP-DEMO-01')['token']}"}).json()
    assert boot["tracking"]["browser"] is True                                  # the store's own browser-tracking switch


def test_view_as_store_is_read_only_short_and_audited(client, feed_url):
    email, h, _me, pk = _shop(client, feed_url)
    _e2, _h2, _me2, pk2 = _shop(client, feed_url)
    _make_admin(client, email)
    other = _tid(client, pk2)
    r = client.post(f"/api/v1/admin/console/stores/{other}/view-as", headers=h).json()
    va = {"Authorization": f"Bearer {r['token']}"}
    me = client.get("/api/v1/auth/me", headers=va).json()
    assert me["view_as"] is True and me["tenant"]["id"] == other and r["minutes"] == 30
    assert client.get("/api/v1/dashboard/home", headers=va).status_code == 200
    assert client.get("/api/v1/dashboard/products", headers=va).status_code == 200
    for method, url, body in (("put", "/api/v1/dashboard/settings", {"name": "Hacked", "sells": []}), ("post", "/api/v1/dashboard/team", {"email": "x@y.z"}),
                              ("post", "/api/v1/dashboard/integration/rotate-secret", None), ("post", "/auth/logout-all", None)):
        resp = getattr(client, method)(url if url.startswith("/api") else "/api/v1" + url, headers=va, json=body)
        assert resp.status_code == 403, (url, resp.status_code)
    log = client.get(f"/api/v1/admin/console/audit?store={other}", headers=h).json()
    assert any(x["action"] == "admin.view_as_store" for x in log["items"])
    # a non-admin cannot forge one: the claim is only honoured for platform admins
    from tryon.saas import security
    from sqlalchemy import select

    from tryon.saas.models import User
    with client.app.state.db.system() as s:
        u = s.scalar(select(User).where(User.email == _e2))
    forged = security.sign_token("dash", {"uid": u.id, "tid": _tid(client, pk), "v": 0, "va": 1}, client.app.state.settings.secret_key, 600)
    assert client.get("/api/v1/dashboard/home", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_sign_out_everywhere_from_the_console(client, feed_url):
    email, h, _me, pk = _shop(client, feed_url)
    e2, h2, _me2, pk2 = _shop(client, feed_url)
    _make_admin(client, email)
    users = client.get(f"/api/v1/admin/console/users?q={e2}", headers=h).json()["items"]
    client.post(f"/api/v1/admin/console/users/{users[0]['user_id']}/sign-out", headers=h)
    assert client.get("/api/v1/dashboard/home", headers=h2).status_code == 401
    link = client.post(f"/api/v1/admin/console/users/{users[0]['user_id']}/reset-link", headers=h).json()
    assert "#/reset?token=" in link["link"]


# ── merchant workspace ────────────────────────────────────────────────────
def test_shoppers_inbox_filters_paging_and_detail(client, feed_url):
    _e, h, _me, pk = _shop(client, feed_url)
    toks = [_session(client, pk, sku) for sku in ("CAP-DEMO-01", "HAT-DEMO-01", "CAP-DEMO-01")]
    client.post("/api/v1/widget/events", json={"s": toks[0]["token"], "events": [{"type": "mode_photo"}, {"type": "product_switched", "sku": "HAT-DEMO-01"}]})
    client.post("/api/v1/public/events", headers={"Origin": "http://localhost:3000", "X-TryOn-Key": pk},
                json={"type": "add_to_cart", "product_ids": ["CAP-DEMO-01"], "sessions": [toks[0]["session_id"]]})
    page1 = client.get("/api/v1/dashboard/shoppers?limit=10", headers=h).json()
    assert len(page1["items"]) == 3 and page1["items"][0]["id"] == toks[2]["session_id"]        # newest first
    caps = client.get("/api/v1/dashboard/shoppers?sku=CAP-DEMO-01", headers=h).json()["items"]
    assert {x["id"] for x in caps} == {toks[0]["session_id"], toks[2]["session_id"]}
    cart = client.get("/api/v1/dashboard/shoppers?outcome=cart", headers=h).json()["items"]
    assert [x["id"] for x in cart] == [toks[0]["session_id"]] and cart[0]["added_to_cart"] is True
    # keyset paging
    for _ in range(12):
        _session(client, pk, "HAT-DEMO-01")
    a = client.get("/api/v1/dashboard/shoppers?limit=10", headers=h).json()
    b = client.get(f"/api/v1/dashboard/shoppers?limit=10&cursor={a['next_cursor']}", headers=h).json()
    assert a["next_cursor"] and len(a["items"]) == 10 and len(b["items"]) == 5 and b["next_cursor"] is None
    assert not {x["id"] for x in a["items"]} & {x["id"] for x in b["items"]}
    d = client.get(f"/api/v1/dashboard/shoppers/{toks[0]['session_id']}", headers=h).json()
    assert [p["sku"] for p in d["products_tried"]] == ["CAP-DEMO-01", "HAT-DEMO-01"]
    assert {e["type"] for e in d["events"]} >= {"widget_opened", "mode_photo", "product_switched", "add_to_cart"}
    assert "ip" not in str(d).lower().replace("tip", "") and "email" not in str(d)                   # anonymous


def test_shoppers_are_isolated_per_store(client, feed_url):
    _e, h, _me, pk = _shop(client, feed_url)
    _e2, h2, _me2, _pk2 = _shop(client, feed_url)
    sid = _session(client, pk, "CAP-DEMO-01")["session_id"]
    assert client.get(f"/api/v1/dashboard/shoppers/{sid}", headers=h2).status_code == 404
    assert sid not in str(client.get("/api/v1/dashboard/shoppers", headers=h2).json())


def test_home_counts_today(client, feed_url):
    _e, h, _me, pk = _shop(client, feed_url)
    t = _session(client, pk, "CAP-DEMO-01")
    client.post("/api/v1/widget/events", json={"s": t["token"], "events": [{"type": "mode_photo"}]})
    d = client.get("/api/v1/dashboard/home", headers=h).json()
    assert d["today"]["shoppers"] >= 1 and len(d["week"]) == 7 and d["plan"]["state"] == "none"


def test_team_add_role_remove(client, feed_url):
    email, h, _me, _pk = _shop(client, feed_url)
    r = client.post("/api/v1/dashboard/team", headers=h, json={"email": f"colleague-{email}", "role": "member"})
    assert r.status_code == 200 and "#/reset?token=" in r.json()["link"]
    uid = r.json()["member"]["user_id"]
    assert client.post("/api/v1/dashboard/team", headers=h, json={"email": f"colleague-{email}"}).status_code == 409
    team = client.get("/api/v1/dashboard/team", headers=h).json()
    assert len(team["members"]) == 2 and team["can_edit"]
    me_id = next(m["user_id"] for m in team["members"] if m["you"])
    assert client.patch(f"/api/v1/dashboard/team/{me_id}", headers=h, json={"role": "member"}).status_code == 409   # last owner
    assert client.delete(f"/api/v1/dashboard/team/{me_id}", headers=h).status_code == 409
    assert client.patch(f"/api/v1/dashboard/team/{uid}", headers=h, json={"role": "owner"}).json()["role"] == "owner"
    assert client.delete(f"/api/v1/dashboard/team/{uid}", headers=h).json()["ok"]
    assert len(client.get("/api/v1/dashboard/team", headers=h).json()["members"]) == 1


def test_a_member_cannot_change_the_team(client, feed_url):
    email, h, _me, _pk = _shop(client, feed_url)
    r = client.post("/api/v1/dashboard/team", headers=h, json={"email": f"m2-{email}", "role": "member"}).json()
    link = r["link"]
    token = link.split("token=")[1]
    client.post("/api/v1/auth/reset", json={"token": token, "new_password": "member-password-123"})
    login = client.post("/api/v1/auth/login", json={"email": f"m2-{email}", "password": "member-password-123"}).json()
    mh = {"Authorization": f"Bearer {login['token']}"}
    assert client.get("/api/v1/dashboard/team", headers=mh).json()["can_edit"] is False
    assert client.post("/api/v1/dashboard/team", headers=mh, json={"email": f"m3-{email}"}).status_code == 403
