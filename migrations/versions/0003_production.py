"""Production hardening, AI recommendations and billing: account security columns, tenant AI settings, ai_usage, invoices,
payments, audit_log. Row-level security on the new tenant tables.

Revision ID: 0003
Revises: 0002
"""
from pathlib import Path

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "src" / "tryon" / "saas" / "sql" / "0003_production.sql"


def upgrade() -> None:
    for statement in SQL.read_text(encoding="utf-8").split("\n;;\n"):
        statement = "\n".join(l for l in statement.splitlines() if not l.strip().startswith("--")).strip()
        if statement:
            op.execute(statement)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_events_tenant_type_time")
    for table in ("audit_log", "payments", "invoices", "ai_usage"):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    op.execute("ALTER TABLE tenants DROP COLUMN IF EXISTS sells, DROP COLUMN IF EXISTS ai_enabled, DROP COLUMN IF EXISTS ai_explanations, "
               "DROP COLUMN IF EXISTS ai_monthly_cap, DROP COLUMN IF EXISTS ai_enabled_at, DROP COLUMN IF EXISTS ai_enabled_by, "
               "DROP COLUMN IF EXISTS billing_email")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS token_version, DROP COLUMN IF EXISTS email_verified_at, "
               "DROP COLUMN IF EXISTS failed_logins, DROP COLUMN IF EXISTS locked_until, DROP COLUMN IF EXISTS last_login_at, "
               "DROP COLUMN IF EXISTS password_changed_at")
