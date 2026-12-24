# Minimal IPAM v0.1

A human-info IPAM: people name devices, a device can hold many IPs, and scans only make life easier
(they never create, edit or delete devices or addresses).

```
base/      FastAPI + SQLite. API, migrations, tests. Also serves the web UI.
scanner/   polls the shared SQLite DB every minute, runs arp-scan (l2) / nmap ping sweep (routed) on due subnets, writes runs + sightings
webui/     Plain HTML/JS/CSS, no build step
docs/      openapi.json + example run and claim payloads (M0)
```

## Run (M4)

```
cp .env.example .env
docker compose up -d --build
```
Open http://localhost:8080, add a subnet (with its interface for l2; scan interval defaults to every 5 min),
then use **Unclaimed -> Claim**. Base and scanner both mount the same `ipam-data` SQLite DB and never call each other:
the scanner checks the DB every minute and scans a subnet when its interval has elapsed, so either service can be down independently.
The scanner uses host networking and NET_RAW so arp-scan can see the real LAN (Linux hosts).
Docker Desktop on Mac/Windows can't do this; run the scanner on a Linux box with the same DB volume.

## Develop / test

```
pip install -r base/requirements.txt pytest httpx
(cd base && pytest) && (cd scanner && pytest)
python tools/export_openapi.py       # regenerates docs/openapi.json
IPAM_DB=./dev.db uvicorn app.main:app --reload --app-dir base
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

## Notes

- **M2 fixture**: `scanner/tests/fixtures/arp-scan-sample.txt` is hand-written. Replace it with your own capture
  (`sudo arp-scan --interface=eth0 --plain --localnet > scanner/tests/fixtures/arp-scan-real.txt`) and add a test for it.
  The parser test picks up the first `arp-scan*.txt` alphabetically, so rename or adjust if you keep both.
- No auth on the UI/API (0.1 has no users). Keep it on a trusted network. Scanner endpoints were removed; the scanner talks to the DB directly (shared volume).
- Not in 0.1: states, events, users, audit log, `device_macs`.
