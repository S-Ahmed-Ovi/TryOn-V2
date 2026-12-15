"""Create the database named in TRYON_DATABASE_URL if it does not exist yet (no psql or pgAdmin needed).

    python scripts/create_database.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tryon.config import load_settings  # noqa: E402


def main() -> int:
    url = load_settings().database_url
    if not url:
        print("TRYON_DATABASE_URL is not set. Copy .env.example to .env and put your PostgreSQL password in it.")
        return 1
    from sqlalchemy.engine import make_url
    u = make_url(url)
    name = u.database
    if not name or not name.replace("_", "").isalnum():
        print(f"Unusable database name in TRYON_DATABASE_URL: {name!r}")
        return 1
    import psycopg
    try:
        with psycopg.connect(host=u.host or "localhost", port=u.port or 5432, user=u.username, password=u.password, dbname="postgres",
                             autocommit=True, connect_timeout=8) as conn:
            exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
            if exists:
                print(f"Database {name} already exists.")
            else:
                conn.execute(f'CREATE DATABASE "{name}"')
                print(f"Created database {name}.")
    except psycopg.OperationalError as exc:
        print(f"Cannot connect to PostgreSQL at {u.host}:{u.port or 5432} as {u.username}: {str(exc).strip().splitlines()[0]}")
        print("Is PostgreSQL running, and are the user and password in TRYON_DATABASE_URL right?")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
