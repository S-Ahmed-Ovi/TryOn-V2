"""Create (or promote) a platform administrator.

    python scripts/create_admin.py --email admin@tryon.local --password "choose-a-password"

The admin signs in at /app like any retailer and additionally sees the "Platform admin" page.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sqlalchemy import select  # noqa: E402

from tryon.config import load_settings  # noqa: E402
from tryon.saas import security, services  # noqa: E402
from tryon.saas.db import Database, DatabaseError  # noqa: E402
from tryon.saas.models import TenantMember, User  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True, help="at least 10 characters, not easy to guess")
    args = ap.parse_args()
    problem = security.password_problem(args.password, args.email)
    if problem:
        print(problem)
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
    with db.system() as s:
        user = s.scalar(select(User).where(User.email == args.email.lower()))
        if user is None:
            user = User(email=args.email.lower(), name="Platform admin", password_hash=security.hash_password(args.password),
                        email_verified_at=services.utcnow())
            s.add(user)
            s.flush()
        user.is_platform_admin = True
        if not s.scalar(select(TenantMember.id).where(TenantMember.user_id == user.id)):
            services.create_tenant(s, "TryOn Platform", owner=user)
    print(f"Platform admin ready: {args.email}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
