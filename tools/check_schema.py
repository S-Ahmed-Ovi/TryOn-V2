"""Check that the SQLAlchemy models (saas/models.py) and a migrated database agree, column by column.

    python tools/check_schema.py "host=localhost port=5432 user=postgres dbname=tryon_db"

Needs only `psql` on PATH (it reads information_schema); the models are read with `ast`, so no Python packages are needed.
"""
import ast
import subprocess
import sys
from pathlib import Path

MODELS = Path(__file__).resolve().parents[1] / "src" / "tryon" / "saas" / "models.py"


def model_columns() -> dict[str, list[str]]:
    out = {}
    for c in ast.parse(MODELS.read_text(encoding="utf-8")).body:
        if isinstance(c, ast.ClassDef):
            name, cols = None, []
            for st in c.body:
                if isinstance(st, ast.Assign) and getattr(st.targets[0], "id", "") == "__tablename__":
                    name = st.value.value
                elif isinstance(st, ast.AnnAssign):
                    cols.append(st.target.id)
            if name:
                out[name] = cols
    return out


def main(dsn: str) -> int:
    rows = subprocess.run(["psql", dsn, "-At", "-c", "select table_name, column_name from information_schema.columns where table_schema='public'"],
                          capture_output=True, text=True, check=True).stdout
    db: dict[str, set[str]] = {}
    for line in rows.splitlines():
        t, c = line.split("|")
        db.setdefault(t, set()).add(c)
    bad = 0
    for table, cols in model_columns().items():
        missing = [c for c in cols if c not in db.get(table, set())]
        extra = sorted(db.get(table, set()) - set(cols))
        if missing or extra:
            bad += 1
            print(f"{table}: missing in database {missing}, not in models {extra}")
    print(f"{len(model_columns())} tables checked, {bad} mismatch(es)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "dbname=tryon_db"))
