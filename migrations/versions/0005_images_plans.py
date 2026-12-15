"""TryOn 3.2: image try-on (products.tryon_mode), editable plans, announcements and contact requests.
Additive only: TryOn 3.1.x still runs on a database migrated to 0005.

Revision ID: 0005
Revises: 0004
"""
from pathlib import Path

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "src" / "tryon" / "saas" / "sql" / "0005_images_plans.sql"


def upgrade() -> None:
    for statement in SQL.read_text(encoding="utf-8").split("\n;;\n"):
        statement = "\n".join(l for l in statement.splitlines() if not l.strip().startswith("--")).strip()
        if statement:
            op.execute(statement)


def downgrade() -> None:
    for table in ("contact_requests", "announcements", "plans"):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    op.execute("ALTER TABLE products DROP COLUMN IF EXISTS tryon_mode")
