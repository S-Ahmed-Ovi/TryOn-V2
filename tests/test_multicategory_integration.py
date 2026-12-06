"""Multi-category platform against a real PostgreSQL database: manual products, model upload and validation, tracking
configuration, SDK 2 public API, widget API per category, secret-key integration API, tenant isolation, rate limiting,
analytics, SDK files and docs.

Skipped unless TRYON_TEST_DATABASE_URL points at a database migrated to head (0002):

    set TRYON_TEST_DATABASE_URL=postgresql+psycopg://postgres:PASSWORD@localhost:5432/tryon_test
    set TRYON_DATABASE_URL=%TRYON_TEST_DATABASE_URL% && .venv\\Scripts\\python -m alembic upgrade head
    .venv\\Scripts\\python -m pytest tests\\test_multicategory_integration.py -v
"""
import dataclasses
import io
import json
import os
import uuid
import zipfile
from pathlib import Path

import pytest

DB_URL = os.environ.get("TRYON_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="set TRYON_TEST_DATABASE_URL to run the PostgreSQL integration tests")
ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data" / "demo_models"
ORIGIN = {"Origin": "http://localhost:5173"}


class FakePoseDetector:
    def detect(self, bgr):
        lm = [[0.5, 0.5, 0.0, 0.99] for _ in range(33)]
        lm[11], lm[12], lm[23], lm[24] = [0.62, 0.3, 0, 0.99], [0.38, 0.3, 0, 0.99], [0.58, 0.6, 0, 0.99], [0.42, 0.6, 0, 0.99]
        return {"landmarks": lm, "world": [[0, 0, 0]] * 33, "usable": True}

    def close(self):
        pass


@pytest.fixture(scope="module")
def make_client(tmp_path_factory):
    from conftest import FakeDetector, FakeTracker
    from fastapi.testclient import TestClient

    from tryon.api.app import create_app
    from tryon.config import load_settings
    from tryon.platform.ratelimit import Limit, RateLimiter

    clients = []

    def make(pose=False, limits=None):
        s = dataclasses.replace(load_settings(), database_url=DB_URL, secret_key="test-secret", storage_dir=tmp_path_factory.mktemp("storage"),
                                public_url="http://testserver")
        big = {k: Limit(10_000, 1000.0) for k in ("public", "session", "widget", "login", "upload")}
        app = create_app(s, detector=FakeDetector(), tracker_factory=FakeTracker, rate_limiter=RateLimiter({**big, **(limits or {})}),
                         pose_detector=FakePoseDetector() if pose else None, pose_tracker_factory=(lambda: None) if pose else None)
        c = TestClient(app)
        c.__enter__()
        clients.append(c)
        return c

    yield make
    for c in clients:
        c.__exit__(None, None, None)


@pytest.fixture(scope="module")
def client(make_client):
    return make_client()


def merchant(client, name, domain="localhost:5173"):
    r = client.post("/api/v1/auth/register", json={"company": name, "email": f"{uuid.uuid4().hex[:8]}@example.com", "password": "a-long-test-passphrase", "accept_terms": True})
    assert r.status_code == 200, r.text
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    assert client.post("/api/v1/dashboard/domains", headers=h, json={"domain": domain}).status_code == 200
    integ = client.get("/api/v1/dashboard/integration", headers=h).json()
    return h, integ["public_key"]


def product(client, h, pid, category, name=None):
    r = client.post("/api/v1/dashboard/products", headers=h, json={"sku": pid, "name": name or pid, "category": category, "price": 10})
    assert r.status_code == 201, r.text
    return r.json()


def upload(client, h, product_id, files, **form):
    data = {"product_id": str(product_id), **{k: str(v) for k, v in form.items()}}
    return client.post("/api/v1/dashboard/assets", headers=h, data=data, files=[("files", (n, b, "application/octet-stream")) for n, b in files])


def demo(name):
    return (DEMO / f"{name}.glb").read_bytes()


def test_categories_and_manual_products(client):
    h, _ = merchant(client, "Cats A")
    cats = client.get("/api/v1/dashboard/categories", headers=h).json()["items"]
    assert {c["key"] for c in cats} == {"sunglasses", "headwear", "earrings", "clothing"}
    p = product(client, h, "CAP-001", "headwear", "Navy cap")
    assert p["category"] == "headwear" and p["source"] == "manual" and p["tryon"]["reason"] == "no_model"
    assert client.post("/api/v1/dashboard/products", headers=h, json={"sku": "CAP-001", "name": "dup", "category": "headwear"}).status_code == 409
    assert client.post("/api/v1/dashboard/products", headers=h, json={"sku": "X 1", "name": "bad id", "category": "headwear"}).status_code == 422
    assert client.post("/api/v1/dashboard/products", headers=h, json={"sku": "X1", "name": "bad cat", "category": "shoes"}).status_code == 422
    r = client.patch(f"/api/v1/dashboard/products/{p['id']}", headers=h, json={"name": "Navy cap v2", "price": 12.5, "images": ["https://img.test/1.jpg"]})
    assert r.status_code == 200 and r.json()["name"] == "Navy cap v2"
    got = client.get(f"/api/v1/dashboard/products/{p['id']}", headers=h).json()
    assert got["images"][0]["url"] == "https://img.test/1.jpg" and got["tracking"]["category"] == "headwear"
    items = client.get("/api/v1/dashboard/products?category=headwear&q=navy", headers=h).json()["items"]
    assert [i["sku"] for i in items] == ["CAP-001"]
    assert client.get("/api/v1/dashboard/products?category=clothing", headers=h).json()["items"] == []


def test_model_upload_validation_and_tracking_config(client):
    h, _ = merchant(client, "Models A")
    p = product(client, h, "CAP-1", "headwear")
    r = upload(client, h, p["id"], [("cap.glb", demo("CAP-DEMO-01"))])
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["validation"]["report"]["ok"] and a["validation"]["report"]["triangles"] > 1000
    assert a["category"] == "headwear" and a["slot"] == "main" and a["product_sku"] == "CAP-1"
    t = client.get(f"/api/v1/dashboard/products/{p['id']}/tracking", headers=h).json()
    assert t["stored"] and t["config"]["schema"] == "tryon.tracking/1" and t["models"]["main"]
    cfg = {**t["config"], "scale": 1.1, "offset": [0, 0.005, 0]}
    r = client.put(f"/api/v1/dashboard/products/{p['id']}/tracking", headers=h, json=cfg)
    assert r.status_code == 200 and r.json()["version"] == 2 and r.json()["config"]["scale"] == 1.1
    bad = client.put(f"/api/v1/dashboard/products/{p['id']}/tracking", headers=h, json={**cfg, "scale": 0})
    assert bad.status_code == 422 and "scale" in bad.text
    assert client.get(f"/api/v1/dashboard/products/{p['id']}", headers=h).json()["tryon"]["available"] is True
    # glTF + bin, a zip, and a refused file
    from tryon.platform import assets
    doc, binary = assets.split_glb(demo("HAT-DEMO-01"))
    doc["buffers"] = [{"uri": "hat.bin", "byteLength": len(binary)}]
    p2 = product(client, h, "HAT-1", "headwear")
    r = upload(client, h, p2["id"], [("hat.gltf", json.dumps(doc).encode()), ("hat.bin", binary)])
    assert r.status_code == 200 and r.json()["format"] == "gltf"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("hat/hat.gltf", json.dumps(doc)); z.writestr("hat/hat.bin", binary)
    assert upload(client, h, p2["id"], [("hat.zip", buf.getvalue())]).status_code == 200
    doc2, b2 = assets.split_glb(demo("HAT-DEMO-01"))
    doc2["extensionsRequired"] = doc2["extensionsUsed"] = ["KHR_draco_mesh_compression"]
    r = upload(client, h, p2["id"], [("draco.glb", assets.pack_glb(doc2, b2))])
    assert r.status_code == 422 and r.json()["detail"]["report"]["ok"] is False
    # a model checked as headwear cannot go on a clothing product
    dress = product(client, h, "DRS-1", "clothing")
    assert client.post(f"/api/v1/dashboard/assets/{a['id']}/assign", headers=h, json={"product_id": dress["id"]}).status_code == 409


def test_earring_slots(client):
    h, _ = merchant(client, "Ears A")
    p = product(client, h, "EAR-1", "earrings")
    assert upload(client, h, p["id"], [("l.glb", demo("EAR-DEMO-01"))], slot="left").status_code == 200
    assert upload(client, h, p["id"], [("r.glb", demo("EAR-DEMO-02"))], slot="right").status_code == 200
    slots = sorted(m["slot"] for m in client.get(f"/api/v1/dashboard/products/{p['id']}", headers=h).json()["models"])
    assert slots == ["left", "right"]
    assert upload(client, h, p["id"], [("pair.glb", demo("EAR-DEMO-01"))], slot="pair").status_code == 200
    assert [m["slot"] for m in client.get(f"/api/v1/dashboard/products/{p['id']}", headers=h).json()["models"]] == ["pair"]
    assert upload(client, h, p["id"], [("x.glb", demo("EAR-DEMO-01"))], slot="main").json()["slot"] == "pair"


def test_sdk2_public_api_and_widget_per_category(client):
    h, pk = merchant(client, "Shop SDK")
    cap = product(client, h, "CAP-001", "headwear")
    upload(client, h, cap["id"], [("cap.glb", demo("CAP-DEMO-01"))])
    dress = product(client, h, "DRS-001", "clothing")
    upload(client, h, dress["id"], [("d.glb", demo("DRS-DEMO-01"))])
    product(client, h, "NOMODEL", "earrings")
    hk = {**ORIGIN, "X-TryOn-Key": pk}
    conf = client.get("/api/v1/public/config", headers=hk).json()
    assert conf["widget"]["button_text"] and {c["key"]: c["available"] for c in conf["categories"]}["clothing"] is False
    res = client.post("/api/v1/public/products/resolve", headers=hk, json={"product_ids": ["CAP-001", "DRS-001", "NOMODEL", "NOPE"]}).json()["products"]
    assert res["CAP-001"] == {"available": True, "category": "headwear", "name": "CAP-001"}
    assert res["DRS-001"]["reason"] == "tracker_unavailable" and res["NOMODEL"]["reason"] == "no_model" and res["NOPE"]["reason"] == "not_found"
    r = client.post("/api/v1/public/sessions", headers=hk, json={"product_id": "DRS-001", "sdk_version": "2.0.0"})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "tracker_unavailable"
    s = client.post("/api/v1/public/sessions", headers={**hk, "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Mobile/15E148 Safari/604.1"},
                    json={"product_id": "CAP-001", "sdk_version": "2.0.0"}).json()
    assert s["product"]["category"] == "headwear" and s["api_version"] == "2"
    boot = client.get("/api/v1/widget/bootstrap", params={"s": s["token"]}).json()
    assert boot["category"]["key"] == "headwear" and [p["sku"] for p in boot["products"]] == ["CAP-001"]
    sel = boot["products"][0]
    assert sel["adapter"] == "headwear" and sel["tracking"]["category"] == "headwear" and sel["models"]["main"]
    assert client.get(sel["models"]["main"]).content[:4] == b"glTF"
    out = client.post("/api/v1/widget/analyze", params={"s": s["token"], "sku": "CAP-001"}, files={"photo": ("p.jpg", _jpeg(), "image/jpeg")}).json()
    assert out["category"] == "headwear" and out["pose"]["matrix"] and "ranking" not in out
    assert client.post("/api/v1/widget/event", params={"s": s["token"]}, json={"type": "mode_live"}).json()["ok"]
    assert client.post("/api/v1/widget/event", params={"s": s["token"]}, json={"type": "hack"}).status_code == 422
    an = client.get("/api/v1/dashboard/analytics", headers=h).json()
    assert an["sessions"] >= 1 and any(c["category"] == "headwear" for c in an["categories"])
    assert any(d["device"] == "mobile" for d in an["devices"])
    # wrong origin / wrong key
    assert client.post("/api/v1/public/products/resolve", headers={"Origin": "http://evil.test", "X-TryOn-Key": pk}, json={"product_ids": ["CAP-001"]}).status_code == 403
    assert client.get("/api/v1/public/config", headers={**ORIGIN, "X-TryOn-Key": "pk_test_nope"}).status_code == 401


def test_clothing_with_a_pose_model(make_client):
    c = make_client(pose=True)
    h, pk = merchant(c, "Dress shop")
    d = product(c, h, "DRS-1", "clothing")
    upload(c, h, d["id"], [("d.glb", demo("DRS-DEMO-01"))])
    hk = {**ORIGIN, "X-TryOn-Key": pk}
    s = c.post("/api/v1/public/sessions", headers=hk, json={"product_id": "DRS-1"}).json()
    out = c.post("/api/v1/widget/analyze", params={"s": s["token"]}, files={"photo": ("p.jpg", _jpeg(), "image/jpeg")}).json()
    assert out["status"] == "ok" and len(out["body"]["landmarks"]) == 33


def test_tenant_isolation_across_all_new_endpoints(client):
    ha, pka = merchant(client, "Iso A")
    hb, pkb = merchant(client, "Iso B")
    pa = product(client, ha, "SAME-ID", "headwear")
    a = upload(client, ha, pa["id"], [("cap.glb", demo("CAP-DEMO-01"))]).json()
    pb = product(client, hb, "SAME-ID", "earrings")             # the same product id in another account is a different product
    assert client.get(f"/api/v1/dashboard/products/{pa['id']}", headers=hb).status_code == 404
    assert client.patch(f"/api/v1/dashboard/products/{pa['id']}", headers=hb, json={"name": "x"}).status_code == 404
    assert client.delete(f"/api/v1/dashboard/products/{pa['id']}", headers=hb).status_code == 404
    assert client.put(f"/api/v1/dashboard/products/{pa['id']}/tracking", headers=hb, json={"category": "headwear"}).status_code == 404
    assert client.post(f"/api/v1/dashboard/assets/{a['id']}/assign", headers=hb, json={"product_id": pb["id"]}).status_code == 404
    assert client.get(f"/api/v1/dashboard/assets/{a['id']}/file", params={"t": hb["Authorization"][7:]}).status_code == 404
    rb = client.post("/api/v1/public/products/resolve", headers={**ORIGIN, "X-TryOn-Key": pkb}, json={"product_ids": ["SAME-ID"]}).json()
    assert rb["products"]["SAME-ID"]["category"] == "earrings" and rb["products"]["SAME-ID"]["reason"] == "no_model"
    sa = client.post("/api/v1/public/sessions", headers={**ORIGIN, "X-TryOn-Key": pka}, json={"product_id": "SAME-ID"}).json()
    boot = client.get("/api/v1/widget/bootstrap", params={"s": sa["token"]}).json()
    assert boot["tenant"]["name"] == "Iso A"
    assert client.get("/api/v1/dashboard/products?q=SAME", headers=hb).json()["items"][0]["category"] == "earrings"


def test_secret_key_integration_api(client):
    h, pk = merchant(client, "Backend shop")
    reg = client.post("/api/v1/dashboard/integration/rotate-secret", headers=h).json()["secret_key"]
    sk = {"Authorization": f"Bearer {reg}"}
    assert client.get("/api/v1/integrations/ping", headers=sk).json()["ok"]
    assert client.get("/api/v1/integrations/ping", headers={"Authorization": f"Bearer {pk}"}).status_code == 401
    r = client.put("/api/v1/integrations/products/CAP-9", headers=sk, json={"product_id": "CAP-9", "name": "API cap", "category": "headwear", "price": 30})
    assert r.status_code == 200 and r.json()["created"] and r.json()["source"] == "api"
    assert client.put("/api/v1/integrations/products/CAP-9", headers=sk, json={"product_id": "CAP-9", "name": "API cap 2", "category": "headwear"}).json()["created"] is False
    m = client.post("/api/v1/integrations/products/CAP-9/model", headers=sk, files=[("files", ("cap.glb", demo("CAP-DEMO-01"), "model/gltf-binary"))])
    assert m.status_code == 200 and m.json()["tracking"]["category"] == "headwear"
    t = client.put("/api/v1/integrations/products/CAP-9/tracking", headers=sk, json={**m.json()["tracking"], "scale": 0.95})
    assert t.status_code == 200 and t.json()["config"]["scale"] == 0.95
    assert client.get("/api/v1/integrations/products/CAP-9", headers=sk).json()["tryon"]["available"] is True
    assert client.get("/api/v1/integrations/products/NOPE", headers=sk).status_code == 404
    summary = client.post("/api/v1/integrations/products/sync", headers=sk, json={"products": [{"id": "s1", "sku": "DRS-77", "name": "Feed dress", "category": "Dresses"}]}).json()
    assert summary["created"] == 1
    assert client.get("/api/v1/integrations/products/DRS-77", headers=sk).json()["category"] == "clothing"


def test_widget_settings_validation(client):
    h, _ = merchant(client, "Widget shop")
    r = client.put("/api/v1/dashboard/widget", headers=h, json={"button_text": "See it on you", "modal": {"size": "fullscreen"}, "camera": {"default_mode": "photo"}})
    assert r.status_code == 200
    st = r.json()["settings"]
    assert st["button_text"] == "See it on you" and st["modal"]["size"] == "fullscreen" and st["modal"]["backdrop_close"] is True
    assert client.put("/api/v1/dashboard/widget", headers=h, json={"modal": {"size": "huge"}}).status_code == 422
    assert client.put("/api/v1/dashboard/widget", headers=h, json={"camera": {"allow_photo": False, "allow_live": False}}).status_code == 422
    assert client.put("/api/v1/dashboard/widget", headers=h, json={"primary_color": "red"}).status_code == 422


def test_rate_limits(make_client):
    from tryon.platform.ratelimit import Limit
    c = make_client(limits={"public": Limit(3, 0.001), "login": Limit(50, 1.0)})
    h, pk = merchant(c, "Busy shop")
    hk = {**ORIGIN, "X-TryOn-Key": pk}
    codes = [c.get("/api/v1/public/config", headers=hk).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429
    assert c.get("/api/v1/public/config", headers=hk).headers.get("retry-after")


def test_sdk_files_versions_and_docs(client):
    js = client.get("/sdk/v2/tryon.js", headers=ORIGIN)
    assert js.status_code == 200 and 'VERSION = "2.' in js.text and js.headers.get("access-control-allow-origin")
    assert client.get("/widget.js").text == js.text
    v = client.get("/sdk/versions.json").json()
    assert client.get(f"/sdk/{v['latest']}/tryon.js").status_code == 200 and client.get("/sdk/9.9.9/tryon.js").status_code == 404
    assert client.get("/sdk/loader.js").status_code == 200                                    # 1.x still served
    assert client.get("/docs/integration/PUBLIC_SDK_SPEC.md").status_code == 200
    assert client.get("/docs/integration/schemas/tracking-config.schema.json").json()["$id"]
    assert client.get("/docs/integration/../../README.md").status_code == 404


def test_delete_product_removes_models(client):
    h, _ = merchant(client, "Delete shop")
    p = product(client, h, "CAP-DEL", "headwear")
    a = upload(client, h, p["id"], [("cap.glb", demo("CAP-DEMO-01"))]).json()
    tok = h["Authorization"][7:]
    assert client.get(f"/api/v1/dashboard/assets/{a['id']}/file", params={"t": tok}).status_code == 200
    r = client.delete(f"/api/v1/dashboard/products/{p['id']}", headers=h).json()
    assert r["models_deleted"] == 1
    assert client.get(f"/api/v1/dashboard/assets/{a['id']}/file", params={"t": tok}).status_code == 404


def _jpeg():
    import cv2
    import numpy as np
    ok, buf = cv2.imencode(".jpg", np.full((240, 320, 3), 128, np.uint8))
    return buf.tobytes()
