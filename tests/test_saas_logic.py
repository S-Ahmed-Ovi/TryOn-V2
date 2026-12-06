"""Pure-logic checks for the multi-tenant layer (no database, no web server needed)."""
import time
from types import SimpleNamespace

import pytest

from tryon.saas import security
from tryon.saas.domains import normalize_domain, origin_allowed
from tryon.saas.sync_logic import changed_fields, normalize_product


def test_password_hash_roundtrip():
    h = security.hash_password("correct horse battery")
    assert security.verify_password("correct horse battery", h)
    assert not security.verify_password("wrong", h)


def test_tokens_are_bound_to_kind_secret_and_time():
    t = security.sign_token("widget", {"tid": 7}, "s3cret", 60)
    assert security.read_token(t, "widget", "s3cret")["tid"] == 7
    assert security.read_token(t, "dash", "s3cret") is None
    assert security.read_token(t, "widget", "other") is None
    assert security.read_token(t[:-2] + "xx", "widget", "s3cret") is None
    assert security.read_token(security.sign_token("widget", {}, "s3cret", -1), "widget", "s3cret") is None
    assert security.read_token(None, "widget", "s3cret") is None


def test_secret_key_is_stored_hashed():
    secret = security.new_secret_key()
    assert secret.startswith("sk_") and security.new_public_key().startswith("pk_")
    stored = security.hash_secret(secret)
    assert secret not in stored and security.secret_matches(secret, stored) and not security.secret_matches(secret + "x", stored)


def test_allowed_domains():
    assert normalize_domain("http://localhost:3000/") == "localhost:3000"
    assert origin_allowed("http://localhost:3000", ["localhost:3000"])
    assert not origin_allowed("http://localhost:3001", ["localhost:3000"])
    assert not origin_allowed("http://localhost", ["localhost:3000"])
    assert not origin_allowed("null", ["localhost:3000"]) and not origin_allowed(None, ["localhost:3000"])
    assert origin_allowed("https://shop.example.com", ["*.example.com"])
    assert not origin_allowed("https://example.com", ["*.example.com"])
    assert not origin_allowed("https://evil-example.com", ["*.example.com"])


def test_normalize_product_accepts_common_shapes_and_rejects_bad_rows():
    p = normalize_product({"id": 5, "sku": " AB-1 ", "name": "Frame", "price": "12.5", "images": ["http://x/a.webp"],
                           "variants": [{"id": "v1", "color": "Black"}]})
    assert (p["sku"], p["external_product_id"], str(p["price"]), p["image_url"], p["status"]) == ("AB-1", "5", "12.50", "http://x/a.webp", "active")
    assert p["variants"][0]["external_variant_id"] == "v1"
    assert normalize_product({"sku": "Z", "name": "n", "is_active": False})["status"] == "inactive"
    for bad in ({"name": "no sku"}, {"sku": "no name"}, {"sku": "A", "name": "n", "price": "abc"}, "text"):
        with pytest.raises(ValueError):
            normalize_product(bad)


def test_changed_fields_detects_only_real_changes():
    inc = normalize_product({"id": 1, "sku": "A", "name": "Frame", "price": 10})
    cur = SimpleNamespace(**{k: inc[k] for k in ("sku", "name", "description", "price", "currency", "image_url", "category", "status")})
    assert changed_fields(cur, inc) == []
    inc2 = normalize_product({"id": 1, "sku": "A", "name": "Frame 2", "price": 12})
    assert set(changed_fields(cur, inc2)) == {"name", "price"}
    assert time.time() > 0
