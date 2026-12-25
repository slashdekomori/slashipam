import os
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"

SERVICE_ROLES = (
    ("slashipam_web", "WEB_DB_PASSWORD"),
    ("slashipam_scanner", "SCANNER_DB_PASSWORD"),
    ("slashipam_gateway", "GATEWAY_DB_PASSWORD"),
    ("slashipam_pinger", "PINGER_DB_PASSWORD"),
    ("slashipam_controller", "CONTROLLER_DB_PASSWORD"),
    ("slashipam_exporter", "EXPORTER_DB_PASSWORD"),
)


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, connect_timeout=10, autocommit=True)


def _migration_connect():
    url = os.environ.get("MIGRATION_DATABASE_URL") or os.environ["DATABASE_URL"]
    return psycopg.connect(url, row_factory=dict_row, connect_timeout=10, autocommit=True)


def ensure_roles(c):
    dbname = c.execute("SELECT current_database() AS db").fetchone()["db"]
    c.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(dbname)))
    for role, env_name in SERVICE_ROLES:
        password = os.environ.get(env_name)
        if not password:
            raise RuntimeError(f"{env_name} is required to provision database role {role}")
        exists = c.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone()
        if exists:
            c.execute(
                sql.SQL("ALTER ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(password)))
        else:
            c.execute(
                sql.SQL("CREATE ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(password)))
        c.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
            sql.Identifier(dbname), sql.Identifier(role)))


def migrate():
    c = _migration_connect()
    try:
        ensure_roles(c)
        c.execute("CREATE TABLE IF NOT EXISTS schema_migrations(name TEXT PRIMARY KEY)")
        done = {r["name"] for r in c.execute("SELECT name FROM schema_migrations")}
        for f in sorted(MIGRATIONS.glob("*.sql")):
            if f.name not in done:
                with c.transaction():
                    c.execute(f.read_text())
                    c.execute("INSERT INTO schema_migrations(name) VALUES(%s)", (f.name,))
    finally:
        c.close()
