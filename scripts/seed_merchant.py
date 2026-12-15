"""Create an ordinary merchant account for local development (any name; nothing about it is special-cased in TryOn).

    python scripts/seed_merchant.py --name "WearCap" --email owner@wearcap.test --password "long-password" \
        --domain localhost:5173 --demo-products headwear

    python scripts/seed_merchant.py --name "WearDress" --email owner@weardress.test --password "long-password" \
        --domain localhost:5174 --demo-products clothing

It does exactly what a merchant does in the dashboard: registers (user + tenant + public/secret key pair + default widget
settings), adds the allowed domain(s) and, with --demo-products, creates manual products that use the bundled placeholder
models of that category, so the SDK can be tried before the real 3D models exist. Prints the public key and - once - the
secret key. Safe to re-run: an existing e-mail is reused and its keys are shown again (the secret only if it is rotated with
--rotate-secret).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sqlalchemy import select  # noqa: E402

from tryon.config import load_settings  # noqa: E402
from tryon.platform import categories  # noqa: E402
from tryon.saas import catalog, security, services  # noqa: E402
from tryon.saas.db import Database, DatabaseError  # noqa: E402
from tryon.saas.domains import normalize_domain  # noqa: E402
from tryon.saas.library import DemoLibrary  # noqa: E402
from tryon.saas.models import AllowedDomain, ApiKey, Product, Tenant, TenantMember, User  # noqa: E402
from tryon.saas.storage import LocalStorage  # noqa: E402

DEMO_PRODUCTS = {   # product id suffix, name, price, demo model
    "headwear": [("CAP-001", "Classic Navy Cap", "29.00", "CAP-DEMO-01"), ("HAT-001", "Sand Bucket Hat", "35.00", "HAT-DEMO-01")],
    "earrings": [("EAR-001", "Gold Hoops", "49.00", "EAR-DEMO-01"), ("EAR-002", "Sapphire Drops", "59.00", "EAR-DEMO-02")],
    "clothing": [("DRS-001", "Wine A-line Dress", "89.00", "DRS-DEMO-01"), ("TOP-001", "Ecru Tank Top", "25.00", "TOP-DEMO-01")],
    "sunglasses": [("SUN-001", "Gold Aviator", "140.00", "SUN-DEMO-01"), ("SUN-002", "Round Tortoise", "120.00", "SUN-DEMO-02")],
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--name", required=True)
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--domain", action="append", default=[], help="allowed website, e.g. localhost:5173 (repeatable)")
    ap.add_argument("--demo-products", choices=list(categories.CATEGORIES), action="append", default=[])
    ap.add_argument("--rotate-secret", action="store_true")
    a = ap.parse_args()
    if len(a.password) < 8:
        print("The password must have at least 8 characters.")
        return 1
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
    secret = None
    with db.system() as s:
        user = s.scalar(select(User).where(User.email == a.email.lower()))
        if user is None:
            user = User(email=a.email.lower(), name=a.name, password_hash=security.hash_password(a.password),
                        email_verified_at=services.utcnow())
            s.add(user)
            s.flush()
            tenant, public, secret = services.create_tenant(s, a.name, owner=user)
            print(f"Created merchant '{tenant.name}' ({tenant.public_id}).")
        else:
            member = s.scalar(select(TenantMember).where(TenantMember.user_id == user.id))
            tenant = s.get(Tenant, member.tenant_id)
            public = s.scalar(select(ApiKey.public_key).where(ApiKey.tenant_id == tenant.id, ApiKey.status == "active").order_by(ApiKey.id))
            print(f"Merchant '{tenant.name}' ({tenant.public_id}) already exists; using it.")
            if a.rotate_secret:
                secret = services.rotate_secret(s, tenant.id)
        tid = tenant.id
    lib, storage = DemoLibrary(settings), LocalStorage(settings.storage_dir)
    with db.tenant(tid) as s:
        for d in a.domain:
            dom = normalize_domain(d)
            if not s.scalar(select(AllowedDomain.id).where(AllowedDomain.tenant_id == tid, AllowedDomain.domain == dom)):
                s.add(AllowedDomain(tenant_id=tid, domain=dom, status="active"))
                print(f"Allowed domain: {dom}")
        for cat in a.demo_products:
            for pid, name, price, model in DEMO_PRODUCTS[cat]:
                p = s.scalar(select(Product).where(Product.tenant_id == tid, Product.sku == pid))
                if p is None:
                    p = catalog.create_product(s, tid, {"sku": pid, "name": name, "price": price, "category_key": cat})
                    services.add_library_model_by_sku(s, tid, model, p, lib, storage)
                    print(f"Product {pid} ({cat}) with demo model {model}")
    print(f"\nPublic key (put it in your web pages):  {public}")
    if secret:
        print(f"Secret key (server-to-server only; shown once):  {secret}")
    print(f"Dashboard: {settings.public_url}/app   login: {a.email}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
