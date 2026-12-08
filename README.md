# slashipam

Minimal ARP-based network inventory. It scans a subnet with `arp-scan`, stores one
row per MAC address, and tells you when each device was last seen.

This is **v0**: presence only. The long-term design (events, host detail, NocoDB,
missing-device alerts) is in [FUTURE.md](FUTURE.md).

## What it does

- `scan` — reads CIDR subnets from `config.toml` and runs `arp-scan` for each,
  upserting every responder by MAC and logging the run (success/failure, host count,
  duration). Also works as a one-off with `--cidr`.
- `list` — shows known devices: MAC, IP, vendor, manual label/owner/location,
  last seen, and whether they are online.
- Postgres stores the data; Adminer is available for browsing and editing.
- A systemd user timer runs `scan` automatically every 5 minutes.

## Requirements

- Linux with `arp-scan` (tested with 1.10). The binary needs `cap_net_raw`;
  the Arch/CachyOS package already sets it, so no `sudo` is required.
- Docker + Docker Compose (Postgres 16 and Adminer).
- Python 3.10+ and `psycopg`.

## Setup

```bash
# 1. Database + Adminer (schema is applied automatically on a fresh volume)
docker compose up -d

# 2. Python dependencies
python -m venv .venv
.venv/bin/pip install -r requirements.txt
```

If the `pgdata` volume already existed before `schema.sql` was added, apply the
schema manually:

```bash
docker compose exec -T db psql -U dekomori -d ipam < schema.sql
```

Adminer: <http://localhost:8080> — system `PostgreSQL`, server `db`, and the
user/password/database from `.env`.

## Usage

Configure subnets in `config.toml`:

```toml
# Subnets to scan. One CIDR per entry.
subnets = [
  "192.168.0.0/24",
  # "192.168.10.0/24",
]
```

Run:

```bash
# Scan every subnet listed in config.toml
.venv/bin/python main.py scan

# One-off scan of a single subnet (ignores config)
.venv/bin/python main.py scan --cidr 192.168.10.0/24

# Show all known devices, most recently seen first
.venv/bin/python main.py list

# Show only devices seen in the last 15 minutes
.venv/bin/python main.py list --online
```

Example scan output:

```
scan 192.168.0.0/24: 108 hosts, 108 new, 0 updated in 1.9s
```

If the subnets you scan are on different L2 segments, make sure `arp-scan` can
reach them (run on a host/interface that is actually on that segment). ARP does
not cross routers.

## Automatic scanning (systemd timer)

Unit files are in `systemd/`. They run `main.py scan` every 5 minutes (and 2
minutes after boot), and `Persistent=true` catches up after downtime.

```bash
mkdir -p ~/.config/systemd/user
cp systemd/slashipam-scan.service systemd/slashipam-scan.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now slashipam-scan.timer

# Keep running when logged out
loginctl enable-linger $USER
```

Check status and logs:

```bash
systemctl --user list-timers --all
journalctl --user -u slashipam-scan.service -f
```

The service uses absolute paths to this repo and `.venv`; if you move the
project, update the paths in `~/.config/systemd/user/slashipam-scan.service`
and run `systemctl --user daemon-reload`.

## How identity works

The primary key is the **MAC address**:

| Change | Result |
|---|---|
| Same MAC, new IP | Same row, `ip` and `last_seen` updated. No new entry. The old IP is not remembered in v0. |
| Same IP, new MAC (hardware swap) | New row/device. The old MAC keeps its old `last_seen`. |
| Several MACs on one IP (proxy ARP, virtual IPs) | Several rows share that IP. arp-scan's `(DUP: n)` lines are kept and the suffix is stripped from the vendor. |

Manual fields (`label`, `owner`, `location`) and `first_seen` are never
overwritten by a scan.

## Editing manual fields

Use Adminer or `psql`:

```sql
UPDATE netmap.devices
SET label = 'Reception printer', owner = 'IT', location = 'Floor 1'
WHERE mac = 'aa:bb:cc:dd:ee:ff';
```

## Failure behavior

Every attempt is logged in `netmap.runs`. A non-zero exit code or an empty
result marks the run `ok = false` and leaves all device rows untouched, so a
broken scan can never make devices look gone. Offline is not stored either:
it is derived from `last_seen` (15-minute window, `netmap.devices_online`).

## What is not in v0

- No events, new-device inbox, or missing-device alerts.
- No IP history (an IP change overwrites the old IP).
- No hostname/OS/user data (the future layer 2).
- No notifications — a failed scan is logged in `runs` and the journal, but nobody is paged.
- No NocoDB — Adminer is enough for now.

## Files

```
main.py                          CLI: scan + list
config.toml                      subnets to scan
schema.sql                       v0 schema (devices, runs, devices_online view)
requirements.txt                 Python dependency
docker-compose.yaml              Postgres + Adminer
systemd/slashipam-scan.*         5-minute timer + one-shot service
FUTURE.md                        long-term design
parsers/mikrotik/                old MikroTik collector (unused by v0)
```
