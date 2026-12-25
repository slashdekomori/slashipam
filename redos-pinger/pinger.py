"""RedOS reachability pinger.

Long-running loop that pings RedOS device IPs concurrently and records
reachability in the `redos_reachability` table.
"""
import ipaddress
import logging
import math
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone

import psycopg

log = logging.getLogger("redos-pinger")

DEFAULT_INTERVAL_SECONDS = 60.0
DEFAULT_TIMEOUT_SECONDS = 1.0
DEFAULT_CONCURRENCY = 64

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS redos_reachability(
  dns_name TEXT PRIMARY KEY,
  ip TEXT NOT NULL DEFAULT '',
  last_checked_at TIMESTAMPTZ NOT NULL,
  last_ok_at TIMESTAMPTZ
)
"""

SELECT_DEVICES_SQL = (
    "SELECT dns_name, ip FROM redos_devices "
    "WHERE ip IS NOT NULL AND btrim(ip) <> '' ORDER BY dns_name"
)

UPSERT_SQL = """
INSERT INTO redos_reachability(dns_name, ip, last_checked_at, last_ok_at)
VALUES (%s, %s, %s, %s)
ON CONFLICT (dns_name) DO UPDATE SET
  ip = EXCLUDED.ip,
  last_checked_at = EXCLUDED.last_checked_at,
  last_ok_at = COALESCE(EXCLUDED.last_ok_at, redos_reachability.last_ok_at)
"""

DELETE_STALE_SQL = """
DELETE FROM redos_reachability r
WHERE NOT EXISTS (
  SELECT 1 FROM redos_devices d WHERE d.dns_name = r.dns_name
)
"""


@dataclass(frozen=True)
class Config:
    database_url: str
    interval_seconds: float = DEFAULT_INTERVAL_SECONDS
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    concurrency: int = DEFAULT_CONCURRENCY


def now_utc():
    return datetime.now(timezone.utc)


def _positive_float(env, name, default):
    raw = env.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = float(str(raw).strip())
    except ValueError as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be > 0")
    return value


def _positive_int(env, name, default):
    raw = env.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = int(str(raw).strip())
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if value <= 0:
        raise ValueError(f"{name} must be > 0")
    return value


def load_config(env=None):
    """Build Config from environment variables only."""
    env = os.environ if env is None else env
    database_url = str(env.get("DATABASE_URL") or "").strip()
    if not database_url:
        raise ValueError("DATABASE_URL is required")
    return Config(
        database_url=database_url,
        interval_seconds=_positive_float(env, "PING_INTERVAL_SECONDS", DEFAULT_INTERVAL_SECONDS),
        timeout_seconds=_positive_float(env, "PING_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS),
        concurrency=_positive_int(env, "PING_CONCURRENCY", DEFAULT_CONCURRENCY),
    )


def ping_command(ip, timeout_seconds):
    """Build the ping argv with a whole-second ceil wait timeout."""
    wait_seconds = max(1, math.ceil(float(timeout_seconds)))
    return ["ping", "-n", "-c", "1", "-W", str(wait_seconds), ip]


def parse_ping_result(returncode, stdout="", stderr=""):
    """A ping succeeds only with exit code 0."""
    return returncode == 0


def ping_ip(ip, timeout_seconds, runner=None):
    """Ping one IPv4 address; never raises for command/timeout errors."""
    cmd = ping_command(ip, timeout_seconds)
    runner = subprocess.run if runner is None else runner
    try:
        proc = runner(
            cmd,
            capture_output=True,
            text=True,
            timeout=float(timeout_seconds) + 1.0,
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    return parse_ping_result(
        proc.returncode,
        getattr(proc, "stdout", "") or "",
        getattr(proc, "stderr", "") or "",
    )


def parse_ipv4(value):
    """Return a normalized IPv4 string, or None when invalid/non-IPv4."""
    try:
        return str(ipaddress.IPv4Address(str(value).strip()))
    except (ipaddress.AddressValueError, ValueError):
        return None


def clean_devices(rows):
    """Filter device rows to unique dns_name with a valid IPv4 address."""
    devices = []
    seen = set()
    for row in rows:
        if isinstance(row, dict):
            raw_name, raw_ip = row.get("dns_name"), row.get("ip")
        else:
            raw_name, raw_ip = row[0], row[1]
        dns_name = str(raw_name or "").strip()
        if not dns_name:
            continue
        ip = parse_ipv4(raw_ip)
        if ip is None:
            log.debug("skipping device %s with non-IPv4 address %r", dns_name, raw_ip)
            continue
        if dns_name in seen:
            continue
        seen.add(dns_name)
        devices.append({"dns_name": dns_name, "ip": ip})
    return devices


def ping_all(devices, timeout_seconds, max_workers, ping_fn=None):
    """Ping devices concurrently, returning {dns_name: ok}."""
    ping_fn = ping_ip if ping_fn is None else ping_fn
    if not devices:
        return {}

    def one(device):
        try:
            ok = bool(ping_fn(device["ip"], timeout_seconds))
        except Exception:
            log.debug("ping raised for %s (%s)", device["dns_name"], device["ip"], exc_info=True)
            ok = False
        return device["dns_name"], ok

    workers = max(1, min(int(max_workers), len(devices)))
    results = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(one, device) for device in devices]
        for future in futures:
            dns_name, ok = future.result()
            results[dns_name] = ok
    return results


def build_upsert_rows(devices, reachable, checked_at):
    """Build upsert tuples: last_ok_at only set when reachable this cycle."""
    rows = []
    for device in devices:
        ok = bool(reachable.get(device["dns_name"], False))
        rows.append((
            device["dns_name"],
            device["ip"],
            checked_at,
            checked_at if ok else None,
        ))
    return rows


def is_undefined_table(exc):
    """Recognize Postgres undefined_table (42P01) across drivers/fakes."""
    return getattr(exc, "sqlstate", None) == "42P01" or type(exc).__name__ == "UndefinedTable"


def run_cycle(config, connect_fn=None, now_fn=None, ping_fn=None):
    """Run one ping/upsert/stale-cleanup cycle. Raises on DB errors except missing table."""
    connect_fn = psycopg.connect if connect_fn is None else connect_fn
    checked_at = (now_fn or now_utc)()
    started = time.monotonic()
    conn = connect_fn(config.database_url)
    try:
        try:
            conn.autocommit = True
        except Exception:
            pass
        conn.execute(CREATE_TABLE_SQL)

        try:
            raw_devices = conn.execute(SELECT_DEVICES_SQL).fetchall()
        except Exception as exc:
            if is_undefined_table(exc):
                log.warning("redos_devices table missing; skipping cycle")
                return {
                    "missing_table": True,
                    "devices": 0,
                    "ok": 0,
                    "failed": 0,
                    "skipped": 0,
                    "removed": 0,
                }
            raise

        devices = clean_devices(raw_devices)
        skipped = max(0, len(raw_devices) - len(devices))
        reachable = ping_all(
            devices,
            config.timeout_seconds,
            config.concurrency,
            ping_fn=ping_fn,
        )
        rows = build_upsert_rows(devices, reachable, checked_at)

        with conn.transaction():
            if rows:
                with conn.cursor() as cur:
                    cur.executemany(UPSERT_SQL, rows)
            cur = conn.execute(DELETE_STALE_SQL)
            removed = max(0, int(getattr(cur, "rowcount", 0) or 0))

        ok_count = sum(1 for ok in reachable.values() if ok)
        failed = len(devices) - ok_count
        for device in devices:
            if not reachable.get(device["dns_name"], False):
                log.debug("ping failed dns_name=%s ip=%s", device["dns_name"], device["ip"])

        duration_ms = int((time.monotonic() - started) * 1000)
        log.info(
            "cycle devices=%d ok=%d failed=%d skipped=%d stale_removed=%d duration_ms=%d",
            len(devices), ok_count, failed, skipped, removed, duration_ms,
        )
        return {
            "missing_table": False,
            "devices": len(devices),
            "ok": ok_count,
            "failed": failed,
            "skipped": skipped,
            "removed": removed,
        }
    finally:
        close = getattr(conn, "close", None)
        if callable(close):
            close()


def run_forever(config, cycle_fn=None, sleep_fn=None, monotonic_fn=None):
    """Loop cycles forever, logging and surviving per-cycle errors."""
    cycle_fn = run_cycle if cycle_fn is None else cycle_fn
    sleep_fn = time.sleep if sleep_fn is None else sleep_fn
    monotonic_fn = time.monotonic if monotonic_fn is None else monotonic_fn
    while True:
        started = monotonic_fn()
        try:
            cycle_fn(config)
        except Exception:
            log.exception("cycle failed; will retry")
        elapsed = monotonic_fn() - started
        sleep_fn(max(0.0, config.interval_seconds - elapsed))


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    try:
        config = load_config()
    except ValueError as exc:
        log.error("configuration error: %s", exc)
        return 2
    log.info(
        "starting redos-pinger interval=%ss timeout=%ss concurrency=%d",
        config.interval_seconds,
        config.timeout_seconds,
        config.concurrency,
    )
    try:
        run_forever(config)
    except KeyboardInterrupt:
        log.info("stopping redos-pinger")
    return 0


if __name__ == "__main__":
    sys.exit(main())
