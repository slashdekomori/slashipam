#!/usr/bin/env python3
"""Ansible dynamic inventory read from the redos_devices table.

Ansible calls it with --list or --host NAME. Needs DATABASE_URL pointing at
the shared PostgreSQL database. Hosts are keyed by DNS name; ansible_host is
the table IP where known, otherwise the DNS name. If a host is unreachable on
its IP, the playbook retries it using redos_dns_name.
"""
import json
import os
import sys

import psycopg
from psycopg.rows import dict_row


def load_hosts():
    c = psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, connect_timeout=10)
    try:
        exists = c.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema=current_schema() AND table_name='redos_devices'"
        ).fetchone()
        if not exists:
            return {}
        rows = c.execute("SELECT dns_name, ip FROM redos_devices ORDER BY lower(dns_name)").fetchall()
    finally:
        c.close()

    hosts = {}
    for row in rows:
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
            "redos_ip": ip,
            "redos_dns_name": name,
        }
    return hosts


def main():
    hosts = load_hosts()
    if len(sys.argv) > 1 and sys.argv[1] == "--host" and len(sys.argv) > 2:
        print(json.dumps(hosts.get(sys.argv[2], {})))
        return
    if len(sys.argv) > 1 and sys.argv[1] == "--list":
        print(json.dumps({
            "_meta": {"hostvars": hosts},
            "redos_agents": {"hosts": sorted(hosts)},
            "redos_agents_dns": {"hosts": []},
        }))
        return
    if len(sys.argv) > 1 and sys.argv[1] == "--host":
        print("{}")
        return
    print("usage: inventory.py --list | --host NAME", file=sys.stderr)
    sys.exit(2)


if __name__ == "__main__":
    main()
