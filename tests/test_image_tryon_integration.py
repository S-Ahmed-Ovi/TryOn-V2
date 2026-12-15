"""TryOn 3.2 image try-on against PostgreSQL: a product photo with a transparent background instead of a 3D model.

    TRYON_TEST_DATABASE_URL=postgresql+psycopg://...   (migrated to head = 0005)
"""
# ruff: noqa: F811  (pytest fixtures imported from test_multicategory_integration are used as parameters)
import io
import os

import pytest

from test_multicategory_integration import ORIGIN, client, demo, make_client, merchant, product, upload  # noqa: F401

pytestmark = pytest.mark.skipif(not os.environ.get("TRYON_TEST_DATABASE_URL"), reason="set TRYON_TEST_DATABASE_URL")


def picture(w=400, h=200, fmt="PNG", transparent=True):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0) if transparent else (255, 255, 255, 255))
    ImageDraw.Draw(im).ellipse((40, 30, w - 40, h - 30), fill=(20, 40, 160, 255))
    out = io.BytesIO()
    im.convert("RGB").save(out, fmt) if fmt == "JPEG" else im.save(out, fmt)
    return out.getvalue()


def put_image(client, h, pid, data, name="cap.png"):
    return client.post(f"/api/v1/dashboard/products/{pid}/overlay", headers=h, files={"file": (name, data, "image/png")})


def session(client, pk, sku):
    hk = {**ORIGIN, "X-TryOn-Key": pk}
    s = client.post("/api/v1/public/sessions", headers=hk, json={"product_id": sku, "sdk_version": "2.0.0"})
    assert s.status_code == 200, s.text
    return client.get("/api/v1/widget/bootstrap", params={"s": s.json()["token"]}).json()


def test_an_image_makes_a_product_ready_and_reaches_the_widget(client):
    h, pk = merchant(client, "Image shop")
    cap = product(client, h, "IMG-CAP-1", "headwear")
    assert cap["tryon"]["reason"] == "no_model" and cap["tryon_kind"] is None
    r = put_image(client, h, cap["id"], picture())
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["tryon"]["available"] and p["tryon_kind"] == "image" and p["models"] == []
    ov = p["overlay"]
    assert ov["placement"] == {"anchor": [0.5, 0.92], "width_cm": 20.0, "rotate_deg": 0.0}
    assert ov["width_px"] <= 400 and ov["height_px"] <= 200           # cropped to the product
    f = client.get(ov["file_url"], params={"t": h["Authorization"].split()[1]})
    assert f.status_code == 200 and f.content[:4] == b"RIFF" and f.content[8:12] == b"WEBP"

    boot = session(client, pk, "IMG-CAP-1")
    sel = boot["products"][0]
    assert sel["kind"] == "image" and sel["adapter"] == "headwear" and sel["quality"] == "estimated"
    assert sel["model_url"].endswith("#tryon-image=20") and sel["models"]["main"] == sel["model_url"]
    cfg = sel["tracking"]
    assert cfg["units"] == "cm" and cfg["occlusion"]["head"] is False and cfg["options"]["tilt_deg"] == 9.0
    w, hgt = ov["width_px"], ov["height_px"]
    assert cfg["pivot"][0] == pytest.approx(0.5 * 20 / 100, abs=1e-4)
    assert cfg["pivot"][1] == pytest.approx(-0.92 * 20 * hgt / w / 100, abs=1e-4)
    served = client.get(sel["model_url"].split("#")[0])
    assert served.status_code == 200 and served.content[8:12] == b"WEBP"


def test_placement_is_checked_and_changes_the_configuration(client):
    h, pk = merchant(client, "Placement shop")
    sg = product(client, h, "IMG-SUN-1", "sunglasses")
    put_image(client, h, sg["id"], picture())
    url = f"/api/v1/dashboard/products/{sg['id']}/overlay/placement"
    assert client.put(url, headers=h, json={"placement": {"width_cm": 90}}).status_code == 422
    assert client.put(url, headers=h, json={"placement": {"anchor": [2, 0]}}).status_code == 422
    assert client.put(url, headers=h, json={"placement": {"nope": 1}}).status_code == 422
    r = client.put(url, headers=h, json={"placement": {"anchor": [0.5, 0.4], "width_cm": 15, "rotate_deg": 3}})
    assert r.status_code == 200 and r.json()["overlay"]["placement"]["width_cm"] == 15
    sel = session(client, pk, "IMG-SUN-1")["products"][0]
    assert sel["kind"] == "image" and sel["model_url"].endswith("#tryon-image=15")
    assert sel["tracking"]["rotation"] == [0.0, 0.0, 3.0] and sel["tracking"]["options"]["tilt_deg"] == 0.0

    dress = product(client, h, "IMG-DRS-1", "clothing")
    put_image(client, h, dress["id"], picture(300, 500))
    durl = f"/api/v1/dashboard/products/{dress['id']}/overlay/placement"
    assert client.put(durl, headers=h, json={"placement": {"left": 0.6, "right": 0.4}}).status_code == 422
    ok = client.put(durl, headers=h, json={"placement": {"region": "full", "left": 0.25, "right": 0.75, "top": 0.1, "bottom": 0.5}})
    assert ok.status_code == 200 and ok.json()["overlay"]["placement"]["region"] == "full"


def test_pictures_without_transparency_or_not_pictures_are_refused(client):
    h, _pk = merchant(client, "Refusal shop")
    e = product(client, h, "IMG-EAR-1", "earrings")
    jpg = put_image(client, h, e["id"], picture(fmt="JPEG"), "e.jpg")
    assert jpg.status_code == 422 and "transparent" in jpg.json()["detail"]
    flat = put_image(client, h, e["id"], picture(transparent=False))
    assert flat.status_code == 422 and "Remove plain background" in flat.json()["detail"]
    junk = put_image(client, h, e["id"], b"not a picture at all")
    assert junk.status_code == 422
    assert client.get(f"/api/v1/dashboard/products/{e['id']}", headers=h).json()["overlay"] is None


def test_3d_model_comes_first_and_the_mode_switch_works(client):
    h, pk = merchant(client, "Mode shop")
    cap = product(client, h, "IMG-CAP-2", "headwear")
    put_image(client, h, cap["id"], picture())
    upload(client, h, cap["id"], [("cap.glb", demo("CAP-DEMO-01"))])
    p = client.get(f"/api/v1/dashboard/products/{cap['id']}", headers=h).json()
    assert p["tryon_kind"] == "model" and len(p["models"]) == 1 and p["overlay"] is not None     # both kept
    assert session(client, pk, "IMG-CAP-2")["products"][0]["kind"] == "model"
    assert client.patch(f"/api/v1/dashboard/products/{cap['id']}", headers=h, json={"tryon_mode": "image"}).json()["tryon_kind"] == "image"
    assert session(client, pk, "IMG-CAP-2")["products"][0]["kind"] == "image"
    assert client.patch(f"/api/v1/dashboard/products/{cap['id']}", headers=h, json={"tryon_mode": "bogus"}).status_code == 422
    # filter in the product list
    assert [x["sku"] for x in client.get("/api/v1/dashboard/products?ready=image", headers=h).json()["items"]] == ["IMG-CAP-2"]
    # a 3D upload never deletes the image, removing the image leaves the model
    assert client.delete(f"/api/v1/dashboard/products/{cap['id']}/overlay", headers=h).json()["tryon"]["reason"] == "no_model"
    client.patch(f"/api/v1/dashboard/products/{cap['id']}", headers=h, json={"tryon_mode": "auto"})
    assert session(client, pk, "IMG-CAP-2")["products"][0]["kind"] == "model"
    assert client.get("/api/v1/dashboard/assets", headers=h).json()["items"][0]["format"] == "glb"


def test_images_are_isolated_between_stores(client):
    ha, _ = merchant(client, "Store A img")
    hb, _ = merchant(client, "Store B img")
    pa = product(client, ha, "IMG-ISO-1", "headwear")
    put_image(client, ha, pa["id"], picture())
    assert client.post(f"/api/v1/dashboard/products/{pa['id']}/overlay", headers=hb,
                       files={"file": ("x.png", picture(), "image/png")}).status_code == 404
    assert client.get(f"/api/v1/dashboard/products/{pa['id']}/overlay/file", params={"t": hb["Authorization"].split()[1]}).status_code == 404
    assert client.put(f"/api/v1/dashboard/products/{pa['id']}/overlay/placement", headers=hb, json={"placement": {}}).status_code == 404
