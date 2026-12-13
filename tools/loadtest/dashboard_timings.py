"""Time the dashboard API end to end (HTTP layer + database) on a filled TEST database (tools/loadtest/gen_events.py):
the merchant workspace (Home, Shoppers inbox, Analytics) and the admin console (Overview, Stores, store page, search).

    python tools/loadtest/dashboard_timings.py --database-url postgresql+psycopg://.../tryon_load [--store load-store-01]

It registers a throw-away user, makes it a platform admin and an owner of the measured store for the run, and removes
the membership at the end. Never run it against production.
"""
from __future__ import annotations

import argparse
import dataclasses
import logging
import statistics
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import delete, select  # noqa: E402

from tryon.api.app import create_app  # noqa: E402
from tryon.config import load_settings  # noqa: E402
from tryon.saas import security  # noqa: E402
from tryon.saas.models import Tenant, TenantMember, User  # noqa: E402


class _NoTracker:                                    # the live camera is not measured here
    def __init__(self, *a, **k):
        pass

    def close(self):
        pass


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--database-url", required=True)
    ap.add_argument("--store", default="load-store-01", help="slug of the store to measure")
    ap.add_argument("--repeat", type=int, default=20)
    ap.add_argument("--timezone", default="Asia/Dhaka")
    a = ap.parse_args()
    s = dataclasses.replace(load_settings(), database_url=a.database_url, secret_key="dashboard-timings-" + uuid.uuid4().hex,
                            storage_dir=Path(tempfile.mkdtemp()), public_url="http://testserver", report_timezone=a.timezone)
    with TestClient(create_app(s, detector=object(), tracker_factory=_NoTracker)) as c:
        for name in ("tryon", "tryon.access", "tryon.mail"):       # only the table on stdout
            logging.getLogger(name).setLevel(logging.WARNING)
        email = f"timings-{uuid.uuid4().hex[:8]}@example.invalid"
        r = c.post("/api/v1/auth/register", json={"company": "Dashboard timings", "email": email,
                                                  "password": "a-long-test-passphrase", "accept_terms": True})
        r.raise_for_status()
        db = c.app.state.db
        with db.system() as ss:
            tid = ss.scalar(select(Tenant.id).where(Tenant.slug == a.store))
            if tid is None:
                sys.exit(f"no store with slug {a.store!r}")
            user = ss.scalar(select(User).where(User.email == email))
            uid = user.id
            user.is_platform_admin = True
            ss.add(TenantMember(tenant_id=tid, user_id=uid, role="owner"))
        h = {"Authorization": "Bearer " + security.sign_token("dash", {"uid": uid, "tid": tid, "v": 0}, s.secret_key, 3600)}
        try:
            urls = ["/api/v1/dashboard/home", "/api/v1/dashboard/shoppers?limit=25",
                    "/api/v1/dashboard/shoppers?limit=25&outcome=cart&device=mobile",
                    "/api/v1/dashboard/analytics?days=30", "/api/v1/dashboard/analytics?days=365",
                    "/api/v1/admin/console/overview", "/api/v1/admin/console/stores?sort=sessions_30d&dir=desc",
                    f"/api/v1/admin/console/stores/{tid}", "/api/v1/admin/console/search?q=load"]
            first = c.get(urls[1], headers=h).json()
            if first.get("next_cursor"):
                urls.append(urls[1] + "&cursor=" + first["next_cursor"])
            if first.get("items"):
                urls.append("/api/v1/dashboard/shoppers/" + first["items"][0]["id"])
            print("| Endpoint | first call | median (warm) | p95 |\n|---|---|---|---|")
            for u in urls:
                t0 = time.perf_counter()
                rr = c.get(u, headers=h)
                cold = (time.perf_counter() - t0) * 1000
                if rr.status_code != 200:
                    sys.exit(f"{u}: HTTP {rr.status_code} {rr.text[:200]}")
                xs = []
                for _ in range(a.repeat):
                    t0 = time.perf_counter()
                    c.get(u, headers=h)
                    xs.append((time.perf_counter() - t0) * 1000)
                xs.sort()
                label = u.replace(f"stores/{tid}", "stores/{id}").split("&cursor=")[0] + ("&cursor=..." if "cursor=" in u else "")
                if "/shoppers/" in label:
                    label = "/api/v1/dashboard/shoppers/{id}"
                print(f"| `{label}` | {cold:.0f} ms | {statistics.median(xs):.1f} ms | {xs[int(len(xs) * .95) - 1]:.1f} ms |")
        finally:
            with db.system() as ss:
                ss.execute(delete(TenantMember).where(TenantMember.user_id == uid, TenantMember.tenant_id == tid))


if __name__ == "__main__":
    main()
