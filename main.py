#!/usr/bin/env python3
"""slashipam v0 - minimal ARP-based network inventory.

Scans configured subnets with arp-scan, stores one row per MAC in
Postgres and answers "when was this device last seen?".

Usage:
    python main.py scan
    python main.py scan --cidr 192.168.10.0/24
    python main.py list [--online]
"""

from __future__ import annotations

import argparse
import ipaddress
import os
import re
import subprocess
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent
ENV_FILE = ROOT / ".env"
CONFIG_FILE = ROOT / "config.toml"

ONLINE_WINDOW = "15 minutes"
SCAN_TIMEOUT = 300

ARP_LINE = re.compile(
    r"^(?P<ip>\d{1,3}(?:\.\d{1,3}){3})\s+"
    r"(?P<mac>[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5})\s*"
    r"(?P<vendor>.*?)\s*$"
)
DUP_SUFFIX = re.compile(r"\s*\(DUP(?::\s*\d+)?\)\s*$")
IFACE_INET = re.compile(r"\binet\s+(\S+)")

UPSERT_DEVICE = """
INSERT INTO devices (mac, ip, vendor, first_seen, last_seen)
VALUES (%s, %s, %s, now(), now())
ON CONFLICT (mac) DO UPDATE
SET ip = EXCLUDED.ip,
    vendor = EXCLUDED.vendor,
    last_seen = now()
RETURNING (xmax = 0) AS inserted
"""

INSERT_RUN = """
INSERT INTO runs (source, iface, cidr, started_at, finished_at, ok, seen_count, error)
VALUES ('arp-scan', %s, %s, %s, %s, %s, %s, %s)
"""

HEADERS = ("MAC", "IP", "VENDOR", "LABEL", "OWNER", "LOCATION", "LAST SEEN", "AGE", "ONLINE")
WIDTHS = (17, 15, 26, 16, 12, 14, 19, 6, 6)


def load_env(path: Path = ENV_FILE) -> None:
    """Load KEY=VALUE or KEY: VALUE lines without overriding real env vars."""
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            key, value = line.split("=", 1)
        elif ":" in line:
            key, value = line.split(":", 1)
        else:
            continue
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def connect() -> psycopg.Connection:
    load_env()
    missing = [
        key
        for key in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB")
        if not os.environ.get(key)
    ]
    if missing:
        raise psycopg.OperationalError(f"missing env vars: {', '.join(missing)}")

    conn = psycopg.connect(
        host=os.environ.get("PGHOST", "127.0.0.1"),
        port=os.environ.get("PGPORT", "5432"),
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
    )
    conn.execute("SET search_path TO netmap, public")
    return conn


def parse_arp_output(output: str) -> list[tuple[str, str, str | None]]:
    """Return (mac, ip, vendor) for every responder, deduplicated by MAC."""
    hosts: dict[str, tuple[str, str | None]] = {}
    for line in output.splitlines():
        match = ARP_LINE.match(line)
        if not match:
            continue
        mac = match.group("mac").upper()
        ip = match.group("ip")
        vendor = DUP_SUFFIX.sub("", match.group("vendor")).strip() or None
        hosts[mac] = (ip, vendor)
    return [(mac, ip, vendor) for mac, (ip, vendor) in sorted(hosts.items())]


def interface_cidr(iface: str) -> str | None:
    """Best-effort CIDR of the interface's first IPv4 address."""
    try:
        proc = subprocess.run(
            ["ip", "-o", "-f", "inet", "addr", "show", "dev", iface],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    match = IFACE_INET.search(proc.stdout)
    if not match:
        return None
    try:
        return str(ipaddress.ip_interface(match.group(1)).network)
    except ValueError:
        return None


def run_arp_scan(
    iface: str | None, cidr: str | None
) -> tuple[datetime, datetime, list[tuple[str, str, str | None]] | None, str | None]:
    cmd = ["arp-scan", "--retry=2"]
    if iface:
        cmd.append(f"--interface={iface}")
    if cidr:
        cmd.append(cidr)
    else:
        cmd.append("--localnet")
    started = datetime.now(timezone.utc)

    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=SCAN_TIMEOUT
        )
    except FileNotFoundError:
        return started, datetime.now(timezone.utc), None, "arp-scan is not installed"
    except subprocess.TimeoutExpired:
        return (
            started,
            datetime.now(timezone.utc),
            None,
            f"arp-scan timed out after {SCAN_TIMEOUT}s",
        )

    finished = datetime.now(timezone.utc)
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or f"exit code {proc.returncode}"
        return started, finished, None, detail.splitlines()[-1][:500]

    hosts = parse_arp_output(proc.stdout)
    if not hosts:
        return started, finished, None, "arp-scan returned no hosts"
    return started, finished, hosts, None


def upsert_hosts(
    conn: psycopg.Connection, hosts: list[tuple[str, str, str | None]]
) -> tuple[int, int]:
    created = updated = 0
    with conn.cursor() as cur:
        for mac, ip, vendor in hosts:
            cur.execute(UPSERT_DEVICE, (mac, ip, vendor))
            row = cur.fetchone()
            if row and row[0]:
                created += 1
            else:
                updated += 1
    return created, updated


def insert_run(
    conn: psycopg.Connection,
    iface: str | None,
    cidr: str | None,
    started: datetime,
    finished: datetime,
    ok: bool,
    count: int | None,
    error: str | None,
) -> None:
    conn.execute(
        INSERT_RUN, (iface, cidr, started, finished, ok, count, error)
    )


def load_config(path: Path) -> list[str]:
    """Load and validate a config file containing CIDR subnets."""
    if not path.exists():
        raise ValueError(f"config not found: {path}")

    with path.open("rb") as f:
        data = tomllib.load(f)

    subnets = data.get("subnets")
    if not isinstance(subnets, list) or not subnets:
        raise ValueError("config must contain a non-empty 'subnets' list")

    validated: list[str] = []
    for i, item in enumerate(subnets, start=1):
        if not isinstance(item, str):
            raise ValueError(f"subnets[{i}] must be a CIDR string")
        try:
            validated.append(str(ipaddress.ip_network(item, strict=False)))
        except ValueError as exc:
            raise ValueError(f"subnets[{i}] invalid CIDR {item!r}: {exc}") from exc
    return validated


def scan_one(conn: psycopg.Connection, cidr: str, iface: str | None) -> bool:
    """Scan one subnet, log the run, and return True on success."""
    started, finished, hosts, error = run_arp_scan(iface, cidr)
    if error:
        insert_run(conn, iface, cidr, started, finished, False, None, error)
        conn.commit()
        print(f"scan failed {cidr}: {error}", file=sys.stderr)
        return False

    created, updated = upsert_hosts(conn, hosts)
    insert_run(conn, iface, cidr, started, finished, True, len(hosts), None)
    conn.commit()
    duration = (finished - started).total_seconds()
    print(
        f"scan {cidr}: {len(hosts)} hosts, "
        f"{created} new, {updated} updated in {duration:.1f}s"
    )
    return True


def cmd_scan(args: argparse.Namespace) -> int:
    config_path = Path(args.config) if args.config else CONFIG_FILE

    if args.cidr:
        try:
            cidrs = [str(ipaddress.ip_network(args.cidr, strict=False))]
        except ValueError as exc:
            print(f"invalid --cidr: {exc}", file=sys.stderr)
            return 2
    else:
        try:
            cidrs = load_config(config_path)
        except ValueError as exc:
            print(f"config error: {exc}", file=sys.stderr)
            return 2

    try:
        with connect() as conn:
            ok = True
            for cidr in cidrs:
                ok = scan_one(conn, cidr, args.iface) and ok
    except psycopg.Error as exc:
        print(f"database error: {exc}", file=sys.stderr)
        return 1

    return 0 if ok else 1


def _clip(value: str, width: int) -> str:
    if len(value) <= width:
        return value
    return value[: width - 3] + "..."


def _age(last_seen: datetime) -> str:
    seconds = max(0, int((datetime.now(timezone.utc) - last_seen).total_seconds()))
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    if hours < 48:
        return f"{hours}h"
    return f"{hours // 24}d"


def print_devices(rows: list[tuple]) -> None:
    print("  ".join(h.ljust(w) for h, w in zip(HEADERS, WIDTHS)).rstrip())
    print("  ".join("-" * w for w in WIDTHS))
    for mac, ip, vendor, label, owner, location, last_seen, online in rows:
        values = (
            mac.upper(),
            ip or "-",
            vendor or "-",
            label or "-",
            owner or "-",
            location or "-",
            last_seen.astimezone().strftime("%Y-%m-%d %H:%M:%S"),
            _age(last_seen),
            "yes" if online else "no",
        )
        line = "  ".join(
            _clip(value, width).ljust(width)
            for value, width in zip(values, WIDTHS)
        )
        print(line.rstrip())


def cmd_list(args: argparse.Namespace) -> int:
    where = (
        f"WHERE last_seen > now() - interval '{ONLINE_WINDOW}'"
        if args.online
        else ""
    )
    query = f"""
        SELECT mac::text, host(ip), vendor, label, owner, location,
               last_seen,
               (last_seen > now() - interval '{ONLINE_WINDOW}') AS online
        FROM devices
        {where}
        ORDER BY last_seen DESC, ip
    """

    try:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                rows = cur.fetchall()
    except psycopg.Error as exc:
        print(f"database error: {exc}", file=sys.stderr)
        return 1

    if not rows:
        print("no devices" + (" seen online" if args.online else ""))
        return 0

    print_devices(rows)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="slashipam", description="ARP-based network inventory (v0)"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser(
        "scan", help="scan configured subnets with arp-scan and store results"
    )
    scan.add_argument(
        "--iface",
        help="override the interface arp-scan uses (default: auto-select)",
    )
    scan.add_argument("--cidr", help="scan one CIDR instead of config.toml")
    scan.add_argument(
        "--config",
        help=f"path to config file (default: {CONFIG_FILE})",
    )
    scan.set_defaults(func=cmd_scan)

    listing = sub.add_parser("list", help="list known devices")
    listing.add_argument(
        "--online",
        action="store_true",
        help=f"only devices seen in the last {ONLINE_WINDOW}",
    )
    listing.set_defaults(func=cmd_list)

    return parser


def main() -> int:
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
