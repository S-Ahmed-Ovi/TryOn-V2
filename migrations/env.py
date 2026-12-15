"""Alembic environment: connects with TRYON_DATABASE_URL (from the environment or the .env file)."""
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from tryon.config import load_settings
from tryon.saas.models import Base

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)

url = load_settings().database_url
if not url:
    raise SystemExit("TRYON_DATABASE_URL is not set. Copy .env.example to .env and fill it in, e.g.\n"
                     "  TRYON_DATABASE_URL=postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/tryon_db")


def run_migrations_offline() -> None:
    context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
