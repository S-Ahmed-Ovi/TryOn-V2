"""TryOn 3.1 scale: store limits, live-camera usage, daily analytics rollups, session outcome flags, and the indexes the
Shoppers list and the event writer need. Additive only: TryOn 3.0.x still runs on a database migrated to 0004.

The indexes on the two big tables (events, tryon_sessions) are built with CREATE INDEX CONCURRENTLY, outside the migration's
transaction, so shoppers' events keep being written while they are built (it can take a few minutes on tens of millions
of rows). If a concurrent build was interrupted, the invalid index is dropped and built again on the next run.

Revision ID: 0004
Revises: 0003
"""
from pathlib import Path

from alembic import op
from sqlalchemy import text

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "src" / "tryon" / "saas" / "sql" / "0004_scale.sql"

# name -> definition (built CONCURRENTLY)
INDEXES = {
    "ix_events_tenant_session": "ON events (tenant_id, session_id)",                                  # Shoppers detail, "also tried"
    "ix_sessions_tenant_cat_time": "ON tryon_sessions (tenant_id, category_key, started_at DESC)",     # Shoppers filter by category
    "ix_sessions_tenant_sku_time": "ON tryon_sessions (tenant_id, sku, started_at DESC)",              # Shoppers search by SKU
    "ix_audit_time": "ON audit_log (created_at DESC)",                                                 # admin security log
}


def upgrade() -> None:
    for statement in SQL.read_text(encoding="utf-8").split("\n;;\n"):
        statement = "\n".join(l for l in statement.splitlines() if not l.strip().startswith("--")).strip()
        if statement:
            op.execute(statement)
    bind = op.get_bind()
    with op.get_context().autocommit_block():
        for name, definition in INDEXES.items():
            valid = bind.execute(text("SELECT i.indisvalid FROM pg_class c JOIN pg_index i ON i.indexrelid = c.oid "
                                      "WHERE c.relname = :n"), {"n": name}).scalar()
            if valid is True:
                continue
            if valid is False:                       # a previous concurrent build was interrupted
                bind.execute(text(f"DROP INDEX CONCURRENTLY IF EXISTS {name}"))
            bind.execute(text(f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} {definition}"))


def downgrade() -> None:
    with op.get_context().autocommit_block():
        for name in INDEXES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
    for table in ("daily_rollups", "live_usage", "store_limits"):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    op.execute("ALTER TABLE tryon_sessions DROP COLUMN IF EXISTS added_to_cart, DROP COLUMN IF EXISTS purchased, "
               "DROP COLUMN IF EXISTS live_tracking")
    op.execute("ALTER TABLE tenants DROP COLUMN IF EXISTS status_reason, DROP COLUMN IF EXISTS status_changed_at")
