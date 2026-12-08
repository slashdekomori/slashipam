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
- The `scanner` container runs `scan` automatically every 5 minutes.

## Requirements

- Linux host with Docker + Docker Compose.
- ARP scanning runs in a container with host networking and `NET_RAW`, so
  `arp-scan` and Python are not needed on the host.

## Setup

```bash
# Create .env with the Postgres settings (KEY=VALUE):
#   POSTGRES_USER=...
#   POSTGRES_PASSWORD=...
#   POSTGRES_DB=...

# Build and start the database, Adminer and the scanner
docker compose up -d --build
```

The schema is applied automatically on a fresh `pgdata` volume. If the volume
already existed before `schema.sql` was added, apply it manually:

```bash
docker compose exec -T db psql -U dekomori -d ipam < schema.sql
```

Adminer: <http://localhost:8080> — system `PostgreSQL`, server `db`, and the
user/password/database from `.env`.

## Production deployment

The live instance runs on `192.168.0.121` (Debian 13) from a clone at
`~/slashipam`, entirely in Docker — no host systemd units.

```bash
ssh dekomori@192.168.0.121
git clone https://github.com/slashdekomori/slashipam.git ~/slashipam
cd ~/slashipam
cp env-example .env        # then edit the values; format is KEY=VALUE
chmod 600 .env
docker compose up -d --build
```

`env-example` is in `KEY=VALUE` format because Docker Compose `env_file`
requires it.

### Migrating data from another host

```bash
# source host
docker compose exec -T db pg_dump -U <user> -d <db> -Fc > /tmp/ipam.dump
scp /tmp/ipam.dump dekomori@192.168.0.121:/tmp/

# prod host, with only the database running
docker compose up -d db
docker compose exec -T db pg_restore -U <user> -d <db> \
  --clean --if-exists --no-owner --no-privileges < /tmp/ipam.dump
```

Verify the `netmap.devices` and `netmap.runs` counts, then run
`docker compose up -d --build`.

### Operations

```bash
docker compose ps
docker compose logs -f scanner
docker compose exec scanner python main.py list --online
```

Adminer: <http://192.168.0.121:8080>.

### Development instance on the same host

A second instance lives in `~/slashipam-dev` (branch `dev`) and is isolated by
`docker-compose.override.yaml`, which Compose loads automatically:

- project `slashipam-dev`, containers `postgres-dev`, `adminer-dev`,
  `scanner-dev`, and volume `slashipam-dev_pgdata`;
- Postgres on `127.0.0.1:5433`, Adminer on `127.0.0.1:8081`;
- the scanner loops every 5 minutes against the dev database only.

Both scanners share the same L2 segment, so the dev instance adds extra ARP
traffic — that is expected.

Reach dev Adminer through an SSH tunnel:

```bash
ssh -L 8081:127.0.0.1:8081 dekomori@192.168.0.121
# then open http://localhost:8081
```

Seed the dev database from prod (read-only dump, separate volume):

```bash
cd ~/slashipam && docker compose exec -T db pg_dump -U dekomori -d ipam -Fc > /tmp/ipam-dev.dump
cd ~/slashipam-dev && docker compose exec -T db pg_restore -U dekomori -d ipam \
  --clean --if-exists --no-owner --no-privileges < /tmp/ipam-dev.dump
```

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
# Scan every subnet listed in config.toml (the container does this every 5 min)
docker compose exec scanner python main.py scan

# One-off scan of a single subnet (ignores config)
docker compose run --rm scanner python main.py scan --cidr 192.168.10.0/24

# Show all known devices, most recently seen first
docker compose exec scanner python main.py list

# Show only devices seen in the last 15 minutes
docker compose exec scanner python main.py list --online
```

Example scan output:

```
scan 192.168.0.0/24: 108 hosts, 108 new, 0 updated in 1.9s
```

If the subnets you scan are on different L2 segments, make sure `arp-scan` can
reach them (run on a host/interface that is actually on that segment). ARP does
not cross routers.

## Automatic scanning (container)

The `scanner` service in `docker-compose.yaml` loops:

```sh
while true; do python main.py scan || true; sleep 300; done
```

It uses `network_mode: host` and `cap_add: [NET_RAW]` so `arp-scan` can see the
LAN. `restart: unless-stopped` keeps it running across reboots.

Check status and logs:

```bash
docker compose ps
docker compose logs -f scanner
```

To change the interval, edit `sleep 300` in `docker-compose.yaml` and run
`docker compose up -d scanner`.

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
- No notifications — a failed scan is logged in `runs` and the container logs, but nobody is paged.
- No NocoDB — Adminer is enough for now.

## Files

```
main.py                          CLI: scan + list
config.toml                      subnets to scan
schema.sql                       v0 schema (devices, runs, devices_online view)
requirements.txt                 Python dependency
Dockerfile                       scanner image (Python + psycopg + arp-scan)
docker-compose.yaml              Postgres + Adminer + scanner
docker-compose.override.yaml     dev instance: separate project, containers, ports
env-example                      Postgres settings template (KEY=VALUE)
FUTURE.md                        long-term design
parsers/mikrotik/                old MikroTik collector (unused by v0)
```
