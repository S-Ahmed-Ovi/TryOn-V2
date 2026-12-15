"""Initial TryOn schema: tenants, users, API keys, stores, products, assets, widget settings, events + row-level security.

Revision ID: 0001
Revises:
"""
from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "src" / "tryon" / "saas" / "sql" / "0001_initial.sql"
TABLES = ["events", "widget_settings", "assets", "product_variants", "products", "allowed_domains",
          "connected_stores", "api_keys", "tenant_members", "tenants", "users"]


def upgrade() -> None:
    for statement in SQL.read_text(encoding="utf-8").split("\n;;\n"):
        statement = "\n".join(l for l in statement.splitlines() if not l.strip().startswith("--")).strip()
        if statement:
            op.execute(statement)


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
