"""TryOn 3.2.1: remove the empty "TryOn Platform" stores that older versions made for platform admins (data only; a store
with any data is kept). No schema change: TryOn 3.2.0 still runs on a database migrated to 0006.

Revision ID: 0006
Revises: 0005
"""
from pathlib import Path

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "src" / "tryon" / "saas" / "sql" / "0006_admin_sessions.sql"


def upgrade() -> None:
    statement = "\n".join(l for l in SQL.read_text(encoding="utf-8").splitlines() if not l.strip().startswith("--")).strip()
    op.execute(statement)


def downgrade() -> None:
    pass                     # the removed stores were empty; a platform admin no longer needs one
