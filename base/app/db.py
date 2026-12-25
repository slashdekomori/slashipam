import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, connect_timeout=10, autocommit=True)


def migrate():
    c = connect()
    try:
        c.execute("CREATE TABLE IF NOT EXISTS schema_migrations(name TEXT PRIMARY KEY)")
        done = {r["name"] for r in c.execute("SELECT name FROM schema_migrations")}
        for f in sorted(MIGRATIONS.glob("*.sql")):
            if f.name not in done:
                with c.transaction():
                    c.execute(f.read_text())
                    c.execute("INSERT INTO schema_migrations(name) VALUES(%s)", (f.name,))
    finally:
        c.close()
