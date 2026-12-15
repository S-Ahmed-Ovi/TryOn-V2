"""Set a new password for any TryOn account (platform admin or merchant) - for when someone is locked out.

    python scripts/reset_password.py --list                       # who can sign in (platform admins first)
    python scripts/reset_password.py EMAIL                         # a strong random password is made and printed
    python scripts/reset_password.py EMAIL --password "my-new-long-password"

The account is signed out on every device (its old sessions stop working). Run it on the machine that has the database
settings (.env), from the TryOn folder. Windows: reset_password.bat EMAIL.  Server: deploy/reset_password.sh EMAIL.
"""
import argparse
import secrets
import string
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sqlalchemy import select  # noqa: E402

from tryon.config import load_settings  # noqa: E402
from tryon.saas import security  # noqa: E402
from tryon.saas.db import Database, DatabaseError  # noqa: E402
from tryon.saas.models import Tenant, TenantMember, User  # noqa: E402


def strong_password(n: int = 16) -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(n))
        if any(c.isdigit() for c in pw) and any(c.isupper() for c in pw) and any(c.islower() for c in pw):
            return pw[:4] + "-" + pw[4:8] + "-" + pw[8:12] + "-" + pw[12:]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("email", nargs="?", help="the account's email address")
    ap.add_argument("--password", help="the new password (at least 10 characters); left out = a random one is made")
    ap.add_argument("--list", action="store_true", help="list the accounts")
    a = ap.parse_args()
    settings = load_settings()
    if not settings.database_url:
        print("TRYON_DATABASE_URL is not set. Run this from the TryOn folder that has your .env file.")
        return 1
    db = Database(settings.database_url)
    try:
        db.check()
    except DatabaseError as exc:
        print(exc)
        return 1
    if a.list or not a.email:
        with db.system() as s:
            rows = s.execute(select(User.email, User.is_platform_admin, Tenant.name).outerjoin(TenantMember, TenantMember.user_id == User.id)
                             .outerjoin(Tenant, Tenant.id == TenantMember.tenant_id).order_by(User.is_platform_admin.desc(), User.email)).all()
        if not rows:
            print("There are no accounts yet. Make the first administrator with create_admin.bat (or scripts/create_admin.py).")
            return 0
        print("Accounts (email - store):")
        for email, admin, store in rows:
            print(f"  {email:<40} {'PLATFORM ADMIN' if admin else ''}  {store or ''}")
        if not a.email:
            print("\nTo set a new password:  reset_password.bat EMAIL   (server: deploy/reset_password.sh EMAIL)")
        return 0
    email = a.email.strip().lower()
    password = a.password or strong_password()
    problem = security.password_problem(password, email)
    if problem:
        print(problem)
        return 1
    with db.system() as s:
        user = s.scalar(select(User).where(User.email == email))
        if user is None:
            print(f"No account uses {email}. Run with --list to see the accounts.")
            return 1
        user.password_hash = security.hash_password(password)
        user.token_version = (user.token_version or 0) + 1
        if hasattr(user, "failed_logins"):
            user.failed_logins = 0
        if hasattr(user, "locked_until"):
            user.locked_until = None
    print(f"\nNew password for {email}:\n\n    {password}\n")
    print("Sign in with it, then change it under Settings. The account was signed out everywhere else.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
