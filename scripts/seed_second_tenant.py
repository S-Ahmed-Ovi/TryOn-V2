"""OPTIONAL second demo tenant, to show that two retailers share one TryOn without seeing each other's data.

    python scripts/seed_second_tenant.py

Creates the retailer "Demo Shop Two" (login: demo@shoptwo.test / demo-shop-two-pass) with its own API key, allowed domain,
six products of all four categories linked to the demo 3D models, and its own widget colours. It is only here to show tenant isolation:
every other retailer registers and connects itself through the dashboard. Safe to run more than once.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sqlalchemy import select  # noqa: E402

from tryon.config import load_settings  # noqa: E402
from tryon.saas import security, services  # noqa: E402
from tryon.saas.db import Database, DatabaseError  # noqa: E402
from tryon.saas.library import DemoLibrary  # noqa: E402
from tryon.saas.models import (  # noqa: E402
    AllowedDomain,
    ApiKey,
    ConnectedStore,
    Product,
    Tenant,
    User,
    WidgetSettings,
)
from tryon.saas.storage import LocalStorage  # noqa: E402

PRODUCTS = [  # (sku, name, price, TryOn category, demo model sku) - one or two per category
    ("DS-100", "Downtown Aviator", "119.00", "sunglasses", "SUN-DEMO-01"), ("DS-101", "Metro Round", "109.00", "sunglasses", "SUN-DEMO-02"),
    ("DS-102", "Street Cap", "29.00", "headwear", "CAP-DEMO-01"), ("DS-103", "Gold Hoops", "45.00", "earrings", "EAR-DEMO-01"),
    ("DS-104", "Evening A-line Dress", "89.00", "clothing", "DRS-DEMO-01"), ("DS-105", "Sand Bucket Hat", "35.00", "headwear", "HAT-DEMO-01"),
]


def main() -> int:
    settings = load_settings()
    if not settings.database_url:
        print("TRYON_DATABASE_URL is not set (see .env.example).")
        return 1
    db = Database(settings.database_url)
    try:
        db.check()
    except DatabaseError as exc:
        print(exc)
        return 1
    lib, storage = DemoLibrary(settings), LocalStorage(settings.storage_dir)
    with db.system() as s:
        tenant = s.scalar(select(Tenant).where(Tenant.slug == "demo-shop-two"))
        if tenant is None:
            user = s.scalar(select(User).where(User.email == "demo@shoptwo.test"))
            if user is None:
                user = User(email="demo@shoptwo.test", name="Demo Shop Two Demo", password_hash=security.hash_password("demo-shop-two-pass"),
                            email_verified_at=services.utcnow())
                s.add(user)
                s.flush()
            tenant, public, _secret = services.create_tenant(s, "Demo Shop Two", owner=user)
            tenant.slug = "demo-shop-two"
        key = s.scalar(select(ApiKey).where(ApiKey.tenant_id == tenant.id))
        tid, public_key = tenant.id, key.public_key
        w = s.scalar(select(WidgetSettings).where(WidgetSettings.tenant_id == tid))
        w.primary_color, w.secondary_color, w.button_text, w.settings_json = "#c4572e", "#1b1b1b", "Virtual Try-On", {"theme": "dark", "radius": "round"}
        if not s.scalar(select(ConnectedStore.id).where(ConnectedStore.tenant_id == tid)):
            s.add(ConnectedStore(tenant_id=tid, store_name="Demo Shop Two", store_url="http://localhost:3001", status="connected", sync_token=""))
        if not s.scalar(select(AllowedDomain.id).where(AllowedDomain.tenant_id == tid)):
            s.add(AllowedDomain(tenant_id=tid, domain="localhost:3001", status="active"))
    incoming = [{"id": f"ds-{sku}", "sku": sku, "name": name, "price": price, "currency": "USD", "tryon_category": cat,
                 "description": f"{name} by Demo Shop Two."}
                for sku, name, price, cat, model in PRODUCTS]
    summary = services.sync_products(db, tid, incoming, library=lib, storage=storage, automatch=False, full=False)
    with db.tenant(tid) as s:                        # link each product to its own demo model (SKUs differ from the library's)
        for sku, _n, _p, _c, model in PRODUCTS:
            p = s.scalar(select(Product).where(Product.tenant_id == tid, Product.sku == sku))
            services.add_library_model_by_sku(s, tid, model, p, lib, storage)
    print(f"Demo Shop Two ready: {summary['created']} new, {summary['updated']} updated. Public key: {public_key}")
    print("Sign in at http://localhost:8000/app with demo@shoptwo.test / demo-shop-two-pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
