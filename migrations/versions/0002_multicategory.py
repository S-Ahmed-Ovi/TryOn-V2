"""Multi-category try-on: categories, product category/source, product images, asset slots + validation, tracking
configurations, try-on sessions, event category/device, key last-used. Row-level security on the new tenant tables.

Revision ID: 0002
Revises: 0001
"""
from pathlib import Path

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "src" / "tryon" / "saas" / "sql" / "0002_multicategory.sql"


def upgrade() -> None:
    for statement in SQL.read_text(encoding="utf-8").split("\n;;\n"):
        statement = "\n".join(l for l in statement.splitlines() if not l.strip().startswith("--")).strip()
        if statement:
            op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS tryon_sessions CASCADE")
    op.execute("DROP TABLE IF EXISTS tracking_configs CASCADE")
    op.execute("DROP TABLE IF EXISTS product_images CASCADE")
    op.execute("ALTER TABLE api_keys DROP COLUMN IF EXISTS last_used_at")
    op.execute("ALTER TABLE events DROP COLUMN IF EXISTS category_key, DROP COLUMN IF EXISTS device")
    op.execute("DROP INDEX IF EXISTS uq_assets_product_slot")
    op.execute("DELETE FROM assets WHERE slot <> 'main'")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_assets_product ON assets (product_id) WHERE product_id IS NOT NULL")
    op.execute("ALTER TABLE assets DROP COLUMN IF EXISTS category_key, DROP COLUMN IF EXISTS slot, DROP COLUMN IF EXISTS format, "
               "DROP COLUMN IF EXISTS validation")
    op.execute("DROP INDEX IF EXISTS ix_products_tenant_category")
    op.execute("ALTER TABLE products DROP COLUMN IF EXISTS category_key, DROP COLUMN IF EXISTS source, "
               "DROP COLUMN IF EXISTS product_url, DROP COLUMN IF EXISTS attributes")
    op.execute("DROP TABLE IF EXISTS categories CASCADE")
