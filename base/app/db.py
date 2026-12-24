import os, sqlite3
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"

def connect():
    c = sqlite3.connect(os.environ.get("IPAM_DB", "/data/ipam.db"), timeout=10, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=10000")
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA journal_mode=WAL")
    return c

def migrate():
    c = connect()
    c.execute("CREATE TABLE IF NOT EXISTS schema_migrations(name TEXT PRIMARY KEY)")
    done = {r[0] for r in c.execute("SELECT name FROM schema_migrations")}
    for f in sorted(MIGRATIONS.glob("*.sql")):
        if f.name not in done:
            c.executescript(f.read_text())
            c.execute("INSERT INTO schema_migrations VALUES(?)", (f.name,))
            c.commit()
    c.close()
