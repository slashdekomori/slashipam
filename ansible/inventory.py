#!/usr/bin/env python3
"""Ansible dynamic inventory read from the redos_devices table.

Ansible calls it with --list or --host NAME (no arguments also prints --list).
It reads .env from the repo root for defaults. Hosts are keyed by DNS name;
ansible_host is the table IP where known, otherwise the DNS name. If a host is
unreachable on its IP, the playbook retries it using redos_dns_name.

Database access, in order:
  * DATABASE_URL set (and psycopg installed): connect directly;
  * REDOS_DB_SSH set (e.g. "slashipam"): run psql in the database container on
    that host over SSH (REDOS_DB_CONTAINER, REDOS_DB_USER, REDOS_DB_NAME).
"""
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path


def load_dotenv():
    root = Path(__file__).resolve().parents[1]
    for p in (Path.cwd() / ".env", root / ".env"):
        if not p.is_file():
            continue
        try:
            for raw in p.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                if line.startswith("export "):
                    line = line[7:].strip()
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                    v = v[1:-1]
                if k:
                    os.environ.setdefault(k, v)
        except OSError:
            pass
        break


def load_rows():
    url = os.environ.get("DATABASE_URL")
    if url:
        import psycopg
        from psycopg.rows import dict_row
        with psycopg.connect(url, row_factory=dict_row, connect_timeout=10) as c:
            exists = c.execute(
                "SELECT 1 FROM information_schema.tables WHERE table_schema=current_schema() AND table_name='redos_devices'"
            ).fetchone()
            if not exists:
                return []
            return c.execute("SELECT dns_name, ip FROM redos_devices ORDER BY lower(dns_name)").fetchall()

    ssh_host = os.environ.get("REDOS_DB_SSH")
    if ssh_host:
        container = os.environ.get("REDOS_DB_CONTAINER", "slashipam-prod-db")
        user = os.environ.get("REDOS_DB_USER", "slashipam")
        db = os.environ.get("REDOS_DB_NAME", "slashipam")
        sql = "SELECT dns_name, COALESCE(ip, '') FROM redos_devices ORDER BY lower(dns_name)"
        remote = (
            f"docker exec {shlex.quote(container)} psql -U {shlex.quote(user)} -d {shlex.quote(db)} "
            f"-t -A -F '|' -c {shlex.quote(sql)}"
        )
        proc = subprocess.run(["ssh", ssh_host, remote], text=True, capture_output=True)
        if proc.returncode != 0:
            print(proc.stderr.strip(), file=sys.stderr)
            raise SystemExit(proc.returncode)
        out = proc.stdout
        rows = []
        for line in out.splitlines():
            if not line.strip():
                continue
            name, _, ip = line.partition("|")
            rows.append({"dns_name": name, "ip": ip})
        return rows

    print("inventory: set DATABASE_URL (with psycopg) or REDOS_DB_SSH in .env/environment", file=sys.stderr)
    sys.exit(2)


def load_hosts():
    hosts = {}
    for row in load_rows():
        name = (row["dns_name"] or "").strip()
        if not name:
            continue
        if name in hosts:
            print(f"inventory: duplicate dns_name {name!r} skipped", file=sys.stderr)
            continue
        ip = (row["ip"] or "").strip()
        hosts[name] = {
            "ansible_host": ip or name,
            "ansible_user": os.environ.get("REDOS_SSH_USER") or os.environ.get("REDOS_ANSIBLE_USER") or "root",
            "ansible_ssh_common_args": os.environ.get("REDOS_SSH_COMMON_ARGS")
            or "-o ConnectTimeout=5 -o ConnectionAttempts=1 -o GSSAPIAuthentication=no -o PreferredAuthentications=password,publickey",
            "redos_ip": ip,
            "redos_dns_name": name,
        }
    return hosts


def main():
    load_dotenv()
    arg = sys.argv[1] if len(sys.argv) > 1 else "--list"
    hosts = load_hosts()
    if arg == "--host":
        print(json.dumps(hosts.get(sys.argv[2], {}) if len(sys.argv) > 2 else {}))
        return
    if arg == "--list":
        print(json.dumps({
            "_meta": {"hostvars": hosts},
            "redos_agents": {"hosts": sorted(hosts)},
            "redos_agents_dns": {"hosts": []},
        }))
        return
    print("usage: inventory.py [--list] | --host NAME", file=sys.stderr)
    sys.exit(2)


if __name__ == "__main__":
    main()
