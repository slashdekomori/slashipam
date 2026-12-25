#!/usr/bin/env python3
"""Copy all data from the old slashipam SQLite database into PostgreSQL.

Usage: DATABASE_URL=postgresql://... python tools/migrate_sqlite_to_postgres.py [ipam.db]

Creates/migrates the Postgres schema first, then replaces the data in every
table with the SQLite contents in one transaction, preserving ids and
restarting identity sequences. Safe to rerun: the target tables are cleared.
"""
from __future__ import annotations

import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "base"))
from app import db  # noqa: E402

REDOS_SCHEMA = """
CREATE TABLE IF NOT EXISTS redos_devices(
  guid TEXT PRIMARY KEY,
  dns_name TEXT NOT NULL,
  ip TEXT
);
CREATE TABLE IF NOT EXISTS redos_export_status(
  id INTEGER PRIMARY KEY CHECK(id = 1),
  last_ok_at TIMESTAMPTZ,
  host_count INTEGER NOT NULL DEFAULT 0,
  last_attempt_at TIMESTAMPTZ NOT NULL,
  last_error TEXT NOT NULL DEFAULT ''
);
"""


def ts(v):
    if not v:
        return None
    return datetime.fromisoformat(v.replace("Z", "+00:00"))


def main():
    sqlite_path = sys.argv[1] if len(sys.argv) > 1 else "/data/ipam.db"
    db.migrate()

    src = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    dst = psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, autocommit=False)
    with dst:
        dst.execute(REDOS_SCHEMA)
        dst.execute("TRUNCATE subnets, devices, addresses, sightings, runs, redos_devices, redos_export_status RESTART IDENTITY CASCADE")
        if "schema_migrations" in tables:
            dst.execute("DELETE FROM schema_migrations")
            with dst.cursor() as cur:
                cur.executemany("INSERT INTO schema_migrations(name) VALUES(%s)",
                                [(r["name"],) for r in src.execute("SELECT name FROM schema_migrations")])
        else:
            with dst.cursor() as cur:
                cur.executemany("INSERT INTO schema_migrations(name) VALUES(%s)",
                                [("001_init.sql",), ("002_scan_interval.sql",)])

        specs = [
            ("subnets", "id, cidr, name, interface, mode, exclude, scan_enabled, scan_interval_minutes, notes",
             "id, cidr, name, interface, mode, exclude, scan_enabled, scan_interval_minutes, notes",
             lambda r: (r["id"], r["cidr"], r["name"], r["interface"], r["mode"], r["exclude"],
                        bool(r["scan_enabled"]), r["scan_interval_minutes"], r["notes"])),
            ("devices", "id, name, notes", "id, name, notes",
             lambda r: (r["id"], r["name"], r["notes"])),
            ("addresses", "ip, subnet_id, device_id, notes, created_at", "ip, subnet_id, device_id, notes, created_at",
             lambda r: (r["ip"], r["subnet_id"], r["device_id"], r["notes"], ts(r["created_at"]))),
            ("sightings", "ip, mac, vendor, first_seen, last_seen", "ip, mac, vendor, first_seen, last_seen",
             lambda r: (r["ip"], r["mac"], r["vendor"], ts(r["first_seen"]), ts(r["last_seen"]))),
            ("runs", "id, subnet_id, started_at, duration_ms, ok, error, host_count",
             "id, subnet_id, started_at, duration_ms, ok, error, host_count",
             lambda r: (r["id"], r["subnet_id"], ts(r["started_at"]), r["duration_ms"], bool(r["ok"]),
                        r["error"], r["host_count"])),
        ]
        counts = {}
        for name, cols, _, fn in specs:
            rows = [fn(r) for r in src.execute(f"SELECT {cols} FROM {name}")]
            if rows:
                placeholders = ",".join(["%s"] * len(rows[0]))
                with dst.cursor() as cur:
                    cur.executemany(f"INSERT INTO {name}({cols}) VALUES({placeholders})", rows)
            counts[name] = len(rows)

        if "redos_devices" in tables:
            rows = [(r["guid"], r["dns_name"], r["ip"]) for r in src.execute("SELECT guid, dns_name, ip FROM redos_devices")]
            if rows:
                with dst.cursor() as cur:
                    cur.executemany("INSERT INTO redos_devices(guid,dns_name,ip) VALUES(%s,%s,%s)", rows)
            counts["redos_devices"] = len(rows)

        if "redos_export_status" in tables:
            rows = [(r["id"], ts(r["last_ok_at"]), r["host_count"], ts(r["last_attempt_at"]), r["last_error"])
                    for r in src.execute("SELECT id, last_ok_at, host_count, last_attempt_at, last_error FROM redos_export_status")]
            if rows:
                with dst.cursor() as cur:
                    cur.executemany("""INSERT INTO redos_export_status(id,last_ok_at,host_count,last_attempt_at,last_error)
                        VALUES(%s,%s,%s,%s,%s)""", rows)
            counts["redos_export_status"] = len(rows)

        for table in ("subnets", "devices"):
            dst.execute(f"""SELECT setval(pg_get_serial_sequence('{table}', 'id'),
                (SELECT MAX(id) FROM {table}), (SELECT COUNT(*) > 0 FROM {table}))""")

    for table, n in counts.items():
        print(f"{table}: {n}")
    src.close()
    dst.close()


if __name__ == "__main__":
    main()
