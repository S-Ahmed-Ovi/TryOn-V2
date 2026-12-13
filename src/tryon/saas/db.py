"""Database access. Two kinds of session:

  system()      no tenant filter at all - sign-up, login, API-key lookup, platform admin.
  tenant(id)    everything a tenant does. Application code always filters by tenant_id, and when PostgreSQL row-level
                security is available the session also switches to the restricted role `tryon_tenant` and sets
                app.tenant_id, so the database itself refuses to show another tenant's rows.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

TENANT_ROLE = "tryon_tenant"
REQUIRED_TABLES = ("users", "tenants", "products", "assets", "widget_settings", "events",
                   "categories", "tracking_configs", "tryon_sessions", "product_images",   # 0002 = multi-category
                   "ai_usage", "invoices", "payments", "audit_log")                   # 0003 = production, AI, billing
SCALE_TABLES = ("store_limits", "live_usage", "daily_rollups")                     # 0004 = TryOn 3.1 (checked by doctor)


class DatabaseError(RuntimeError):
    """Raised with a message that tells the person what to do."""


class Database:
    def __init__(self, url: str, *, pool_size: int = 10, max_overflow: int = 10, statement_timeout_ms: int = 0,
                 pool_timeout: float = 10.0, application_name: str = "tryon") -> None:
        """statement_timeout_ms > 0: PostgreSQL cancels any statement of this engine that runs longer (web requests);
        0 = no limit (maintenance, migrations). pool_timeout: how long a request waits for a free connection."""
        self.url = url
        connect_args = {}
        if make_url(url).get_backend_name() == "postgresql":
            opts = f"-c application_name={application_name}"
            if statement_timeout_ms > 0:
                opts += f" -c statement_timeout={int(statement_timeout_ms)}"
            connect_args["options"] = opts
        self.engine = create_engine(url, pool_pre_ping=True, pool_size=pool_size, max_overflow=max_overflow, pool_recycle=1800,
                                    pool_timeout=pool_timeout, connect_args=connect_args, future=True)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False, future=True)
        self.rls = False

    @contextmanager
    def system(self) -> Iterator[Session]:
        session = self._sessions()
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

    @contextmanager
    def tenant(self, tenant_id: int) -> Iterator[Session]:
        session = self._sessions()
        try:
            if self.rls:
                session.execute(text(f"SET LOCAL ROLE {TENANT_ROLE}"))
                session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(int(tenant_id))})
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

    # ── start-up checks ──
    def check(self) -> dict:
        """Connect, confirm the schema was migrated, detect row-level security. Raises DatabaseError with advice."""
        try:
            with self.engine.connect() as conn:
                version = conn.execute(text("select version()")).scalar_one()
                name = conn.execute(text("select current_database()")).scalar_one()
                present = {r[0] for r in conn.execute(text(
                    "select table_name from information_schema.tables where table_schema = 'public'"))}
        except Exception as exc:  # noqa: BLE001 - driver errors differ; the advice is the same
            safe = make_url(self.url).render_as_string(hide_password=True)
            raise DatabaseError(
                f"Cannot connect to the TryOn database ({safe}).\n"
                f"  {type(exc).__name__}: {str(exc).strip().splitlines()[0] if str(exc).strip() else ''}\n"
                "  Check that PostgreSQL is running, that the database exists (CREATE DATABASE tryon_db;) and that "
                "TRYON_DATABASE_URL in .env has the right user, password, host and port.") from exc
        missing = [t for t in REQUIRED_TABLES if t not in present]
        if missing:
            raise DatabaseError(f"The TryOn database '{name}' is reachable but not migrated (missing: {', '.join(missing)}).\n"
                                "  Run:  alembic upgrade head")
        self.rls = self._probe_rls()
        return {"database": name, "server": version.split(",")[0], "row_level_security": self.rls}

    def _probe_rls(self) -> bool:
        try:
            with self.engine.connect() as conn, conn.begin():
                conn.execute(text(f"SET LOCAL ROLE {TENANT_ROLE}"))
                conn.execute(text("select count(*) from products"))
            return True
        except Exception:  # noqa: BLE001 - role missing or not switchable: fall back to application-level scoping
            return False

    def pool_status(self) -> dict:
        pool = self.engine.pool
        try:
            return {"size": pool.size(), "checked_out": pool.checkedout(), "overflow": pool.overflow(), "idle": pool.checkedin()}
        except AttributeError:                         # NullPool / StaticPool in tests
            return {"status": pool.status()}

    def ping(self) -> None:
        with self.engine.connect() as conn:
            conn.execute(text("select 1"))

    def close(self) -> None:
        self.engine.dispose()
