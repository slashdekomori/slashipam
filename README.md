# Minimal IPAM v0.1

A human-info IPAM: people name devices, a device can hold many IPs, and scans only make life easier
(they never create, edit or delete devices or addresses).

```
base/      FastAPI + PostgreSQL. API, migrations, tests. Also serves the web UI.
scanner/   polls the shared PostgreSQL DB every minute, runs arp-scan (l2) / nmap ping sweep (routed) on due subnets, writes runs + sightings
redos-gateway/  FastAPI receiver for redos-agent heartbeats and reports
redos-agent/    Go agent for RedOS PCs (static linux/amd64 binary, systemd unit, env file config)
redadm-exporter/  syncs RedADM computers (DNS names + resolved IPs) into redos_devices
webui/     Plain HTML/JS/CSS, no build step
docs/      openapi.json + example run and claim payloads (M0)
```

## Run (M4)

```
cp .env.example .env           # set POSTGRES_PASSWORD and the per-service DB role passwords
docker compose up -d --build
```
Open http://localhost:8080, add a subnet (with its interface for l2; scan interval defaults to every 5 min),
then use **Unclaimed -> Claim**. The one-shot `migrate` service owns the schema (`base/migrations`) and provisions one DB role per service (web, scanner, gateway, pinger, controller, exporter) with only the table privileges it needs. Base and scanner talk to the same Postgres `db` service and never call each other:
the scanner checks the DB every minute and scans a subnet when its interval has elapsed, so either service can be down independently.
Postgres is published only on 127.0.0.1 (`POSTGRES_PORT`, default 15432) so the host-networked scanner can reach it.
The scanner uses host networking and NET_RAW so arp-scan can see the real LAN (Linux hosts).
Docker Desktop on Mac/Windows can't do this; run the scanner on a Linux box with the same Postgres service.

## Develop / test

```
pip install -r base/requirements.txt -r scanner/requirements.txt pytest httpx
# tests need a Postgres server (CI provides one as a service)
docker run -d --name slashipam-test-pg -e POSTGRES_PASSWORD=postgres -p 127.0.0.1:5432:5432 postgres:17-alpine
TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5432/postgres DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5432/postgres sh -c '(cd base && pytest) && (cd scanner && pytest)'
python tools/export_openapi.py       # regenerates docs/openapi.json
# local app: run migrations with the admin URL, then run uvicorn with the web role URL
# (or just use docker compose up -d --build, where the migrate job does this automatically)
MIGRATION_DATABASE_URL=postgresql://slashipam:pass@127.0.0.1:15432/slashipam \
  WEB_DB_PASSWORD=... SCANNER_DB_PASSWORD=... GATEWAY_DB_PASSWORD=... \
  PINGER_DB_PASSWORD=... CONTROLLER_DB_PASSWORD=... EXPORTER_DB_PASSWORD=... \
  PYTHONPATH=base python -m app.migrate
DATABASE_URL=postgresql://slashipam_web:...@127.0.0.1:15432/slashipam uvicorn app.main:app --reload --app-dir base
```
Interactive API docs live at `/docs`.

## Rules implemented

- Delete device: **blocked (409)** while it has addresses. Same for deleting a subnet with claimed addresses.
- Claim: unique IP, a concurrent claim returns **409**. A new device is created in the same transaction, so a failed claim leaves no stray device.
- Scanner writes: failed runs and **suspiciously empty** runs (0 hosts when a run in the last 7 days saw some) are recorded but write no sightings;
  MAC and vendor dropped on routed subnets; out-of-subnet, excluded, network and broadcast IPs ignored.
- Free IPs: no address record, not excluded, no sighting for N days (default 30), labelled "probably free".
- Last seen: per address, and per device the most recent of its addresses.
- Subnets may not overlap. IPv4 only.

## RedOS presence (dev)

`redos-gateway` listens on `gateway-dev-local.<DOMAIN>` and `gateway-dev-private.<DOMAIN>` (local-and-private networks, no login prompt; agents authenticate with
`Authorization: Bearer $AGENT_TOKEN`). `POST /heartbeat` keeps the last 3 timestamps per machine ID;
`POST /report` logs a row only when the reported data changed. Tables are created by the gateway with
`CREATE TABLE IF NOT EXISTS`.

`redos-agent` reads `/etc/redos-agent/agent.env` (`GATEWAY_URL`, `AGENT_TOKEN`), sends a heartbeat every 30s
and a report every 5m (plus on startup), and runs from `redos-agent/redos-agent.service`.
The agent version comes from `redos-agent/VERSION`; build a static binary with
`make -C redos-agent build` (or override with `VERSION=...`). The note lives on the PC in
`/etc/redos-agent/note.txt` and is preserved by deploy/update.

`redos-pinger` is a separate host-network container that pings every `redos_devices.ip` every
`PING_INTERVAL_SECONDS` (default 60) and writes `redos_reachability(dns_name, ip, last_checked_at, last_ok_at)`.
The RedOS page shows `alive` (agent heartbeat within 90s, green), `online` (ping succeeded within
`REDOS_PING_TTL_SECONDS`, default 180s, amber) or `offline` (neither), joined by reported FQDN to
`redos_devices.dns_name`. The table shows DNS name, IP, hostname, status and numeric OS version
(`RED OS MUROM (7.3)` is shown as `7.3`); the search bar matches all fields, including OS version,
agent version, note and machine ID. Clicking a row opens a read-only detail modal with all fields
(last heartbeat, last reachable, agent version, note, machine ID, conflict warning, motherboard
serial, disk serials, `klnagent64` status and KESL version; the hardware/security fields are
reported by agents 0.2.1+ and shown only in the detail modal). Agents 0.3.0+ also report all
currently logged-in usernames (`current_users`) and the recent unique login history (`last_users`);
the API joins them with `redos_users` to show people's display names, with the raw login as fallback.

Agents also report package-update state and installed kernels: `pending_updates` (from `dnf check-update`),
`security_updates` (from `dnf updateinfo list --security`), `updates_status` (`ok`, `partial` when
updateinfo is unavailable, or `error`), `updates_checked_at`, `last_pkg_change_at` (newest rpm
`INSTALLTIME`, used as an offline fallback for stale hosts) and `kernels` (installed `kernel*` RPM
name/version pairs). The update check runs on startup and then every `UPDATE_CHECK_INTERVAL`
(default 24h) in the background, so it does not delay heartbeats. `pending_updates` is empty/null
when the check has never succeeded, never `0`, so unreachable or EOL repos do not look up to date.
The RedOS table shows an Updates column (pending count, plus security count when present) and a
Last updated age column; the page summary counts PCs with updates, security updates and >1y stale.

`redos-controller` is a separate host-network container that runs every `DEPLOY_INTERVAL_SECONDS`
(default 3600): it loads `redos_devices`, pings each IP, skips unreachable PCs, and deploys the
current agent via Ansible to pingable PCs that have no fresh heartbeat or report a different
`agent_version` from `redos-agent/VERSION`. `DEPLOY_EXCLUDE` (comma-separated IPv4, CIDR, wildcard
like `10.210.10.*`, or hostname pattern) keeps matching PCs out of auto-deploy while the pinger
continues to show them as online/offline. The dev compose service runs with `DEPLOY_DRY_RUN=true`
so it only logs candidates; prod compose runs it for real. Container configuration lives in the
compose `environment:` block; `.env` holds only secrets (Postgres and per-service role passwords,
`AGENT_TOKEN`, `REDOS_SSH_PASSWORD`). All schema objects live in `base/migrations`; services do not
create tables at runtime.

`redadm-exporter` logs in to RedADM, fetches all computers in strict mode, validates hostnames,
resolves them to IPv4 through `DNS_SERVER` and replaces `redos_devices` in one transaction every
`EXPORT_INTERVAL_SECONDS` (default 43200). It also exports RedADM user accounts (`sAMAccountName`,
`displayName`, UPN) into `redos_users` so the UI can resolve reported logins to people. A run with
no hosts or fewer than `MIN_HOST_RATIO` (default 0.5) of the last good run is rejected and the
previous rows are kept. The last good run and last error are stored in `redos_export_status`. It
connects as the `slashipam_exporter` DB role using `EXPORTER_DB_PASSWORD`; `.env` also holds
`REDADM_URL`, `REDADM_USERNAME`, `REDADM_PASSWORD` and `DNS_SERVER`. Run one export locally with
`cd redadm-exporter && python3 sync.py --once`.

Deploy/update the agent with Ansible (idempotent; copies the binary only when its sha256 differs,
then restarts the service; unreachable hosts are skipped):

```
make -C redos-agent build
ansible-playbook -i ansible/inventory/test.yml ansible/deploy-agent.yml \
  -e gateway_url=https://gateway-dev-private.hospital.dekomori.cc -e agent_token=<token> \
  -e gateway_host=gateway-dev-private.hospital.dekomori.cc -e gateway_host_ip=10.148.170.147
```

Gateway names: dev `gateway-dev-local` / `gateway-dev-private`; prod `gateway-local` / `gateway-private` (`local` = `192.168.0.121`, `private` = `10.148.170.147`). All are HTTPS via Traefik `local-and-private`. The agent ignores HTTP(S)_PROXY for the gateway, and on networks whose DNS does not resolve the public name pass `-e gateway_host=... -e gateway_host_ip=...` to add an `/etc/hosts` entry.

For all PCs, use the dynamic inventory built from `redos_devices` (needs `DATABASE_URL` and psycopg
where ansible-playbook runs; host key is the DNS name, `ansible_host` is the IP or the DNS name when
the IP is missing, SSH user defaults to `root`, override with `REDOS_SSH_USER`):

```
DATABASE_URL=postgresql://slashipam:...@127.0.0.1:15432/slashipam \
  ansible-playbook -i ansible/inventory.py ansible/deploy-agent.yml \
  -e gateway_url=... -e agent_token=...
```

For password SSH, put credentials and gateway settings in the gitignored `.env`
(`REDOS_SSH_USER`, `REDOS_SSH_PASSWORD`, `REDOS_GATEWAY_URL`, `REDOS_GATEWAY_HOST`,
`REDOS_GATEWAY_HOST_IP`, `REDOS_AGENT_TOKEN`) and run through the wrapper (needs `sshpass`,
e.g. `sudo pacman -S sshpass`):

```
ansible/deploy.sh --limit 68arm170.170.zdrav48.lo
```

Set `REDOS_INVENTORY` to point at a generated inventory file/script (default `ansible/inventory.py`,
which needs `DATABASE_URL`). Password/username are passed to ansible-playbook as extra vars from a temporary
0600 file, not via the inventory output.

If a PC is unreachable on its IP, the playbook queues it for a second pass using `redos_dns_name`.

## Notes

- **M2 fixture**: `scanner/tests/fixtures/arp-scan-sample.txt` is hand-written. Replace it with your own capture
  (`sudo arp-scan --interface=eth0 --plain --localnet > scanner/tests/fixtures/arp-scan-real.txt`) and add a test for it.
  The parser test picks up the first `arp-scan*.txt` alphabetically, so rename or adjust if you keep both.
- Auth on the UI/API is one login form user configured by `SLASIPAM_USER` and `SLASIPAM_PASSWORD`
  in `.env`; both must be set or requests fail with 503. Login sets an HttpOnly signed session
  cookie (30 days), and the form uses standard `autocomplete` attributes so password managers can
  fill and save it. Serve through Traefik HTTPS; keep direct HTTP access on localhost only.
- Not in 0.1: states, events, users, audit log, `device_macs`.
