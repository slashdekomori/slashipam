"""IPAM scanner: polls the shared SQLite DB for due subnets, scans them, writes runs + sightings."""
import ipaddress, json, os, re, sqlite3, subprocess, sys, time, uuid
from datetime import datetime, timedelta, timezone

DB_PATH = os.environ.get("IPAM_DB", "/data/ipam.db")
TICK = int(os.environ.get("SCAN_TICK_SECONDS", "60"))
DEFAULT_INTERVAL_MINUTES = 5
TS_FMT = "%Y-%m-%dT%H:%M:%SZ"

ARP_LINE = re.compile(r"^(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})\s*(.*)$")
NMAP_LINE = re.compile(r"^Host:\s+(\d{1,3}(?:\.\d{1,3}){3})\s+\(.*?\)\s+Status:\s+Up")


def parse_arp_scan(text):
    """Parse `arp-scan --plain` output. Duplicates collapse, '(Unknown)' vendors become ''."""
    hosts, seen = [], set()
    for line in text.splitlines():
        m = ARP_LINE.match(line.strip())
        if not m:
            continue
        ip, mac, vendor = m.group(1), m.group(2).lower(), m.group(3).strip()
        vendor = re.sub(r"\s*\(DUP: \d+\)$", "", vendor)
        if vendor.startswith("(Unknown"):
            vendor = ""
        if (ip, mac) not in seen:
            seen.add((ip, mac))
            hosts.append({"ip": ip, "mac": mac, "vendor": vendor})
    return hosts


def parse_nmap_grepable(text):
    return [{"ip": m.group(1), "mac": "", "vendor": ""} for m in map(NMAP_LINE.match, text.splitlines()) if m]


def scan(sub):
    if sub["mode"] == "routed":
        cmd = ["nmap", "-sn", "-n", "-oG", "-", sub["cidr"]]
        if sub["exclude"]:
            cmd += ["--exclude", ",".join(sub["exclude"])]
        parse = parse_nmap_grepable
    else:
        cmd = ["arp-scan", "--plain", "--ignoredups", "--retry=2"]
        if sub["interface"]:
            cmd += ["--interface", sub["interface"]]
        cmd.append(sub["cidr"])
        parse = parse_arp_scan
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout).strip()[-500:] or f"exit {p.returncode}")
    return parse(p.stdout)


def now_ts():
    return datetime.now(timezone.utc).strftime(TS_FMT)


def parse_ts(s):
    return datetime.strptime(s, TS_FMT).replace(tzinfo=timezone.utc)


def norm_mac(m):
    return (m or "").strip().lower().replace("-", ":")


def is_due(sub, last_started, now_dt):
    """True when the subnet has never run or its interval has elapsed."""
    if not last_started:
        return True
    try:
        last = parse_ts(last_started)
    except (TypeError, ValueError):
        return True
    interval = sub.get("scan_interval_minutes") or DEFAULT_INTERVAL_MINUTES
    return (now_dt - last).total_seconds() >= interval * 60


def connect():
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=10000")
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA journal_mode=WAL")
    return c


def record_run(c, sub, rid, started_at, duration_ms, err, hosts):
    """Validate hosts and write one run + sightings in a single transaction."""
    def record(ok, error, count):
        c.execute("INSERT INTO runs(id,subnet_id,started_at,duration_ms,ok,error,host_count) VALUES(?,?,?,?,?,?,?)",
                  (rid, sub["id"], started_at, duration_ms, int(ok), error, count))

    if err:
        with c:
            record(False, err, 0)
        return {"status": "recorded_failed", "host_count": 0, "ignored": 0}

    net = ipaddress.IPv4Network(sub["cidr"])
    excl, routed = set(sub["exclude"]), sub["mode"] == "routed"
    keep, ignored = {}, 0
    for h in hosts:
        try:
            a = ipaddress.IPv4Address(h["ip"].strip())
        except (ValueError, KeyError):
            ignored += 1
            continue
        ip = str(a)
        if a not in net or ip in excl or (net.prefixlen < 31 and a in (net.network_address, net.broadcast_address)):
            ignored += 1
            continue
        keep[ip] = ("" if routed else norm_mac(h.get("mac")), "" if routed else (h.get("vendor") or "").strip())

    with c:
        if not keep:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).strftime(TS_FMT)
            prev = c.execute(
                "SELECT host_count FROM runs WHERE subnet_id=? AND ok=1 AND host_count>0 AND started_at>=? ORDER BY started_at DESC LIMIT 1",
                (sub["id"], cutoff)).fetchone()
            if prev:
                record(False, f"suspiciously empty: 0 hosts, previous run saw {prev[0]}", 0)
                return {"status": "rejected_empty", "host_count": 0, "ignored": ignored}
        t = now_ts()
        for ip, (mac, vendor) in keep.items():
            c.execute("DELETE FROM sightings WHERE ip=? AND mac<>?", (ip, mac))
            c.execute("""INSERT INTO sightings(ip,mac,vendor,first_seen,last_seen) VALUES(?,?,?,?,?)
                ON CONFLICT(ip,mac) DO UPDATE SET last_seen=excluded.last_seen,
                vendor=CASE WHEN excluded.vendor<>'' THEN excluded.vendor ELSE sightings.vendor END""", (ip, mac, vendor, t, t))
        record(True, "", len(keep))
        return {"status": "accepted", "host_count": len(keep), "ignored": ignored}


def scan_once():
    try:
        c = connect()
    except sqlite3.Error as e:
        print(f"db unavailable: {e}", flush=True)
        return
    try:
        try:
            rows = c.execute("SELECT id, cidr, interface, mode, exclude, scan_interval_minutes "
                             "FROM subnets WHERE scan_enabled=1").fetchall()
        except sqlite3.Error as e:
            print(f"db not ready: {e}", flush=True)
            return
        now_dt = datetime.now(timezone.utc)
        for r in rows:
            sub = dict(r)
            sub["exclude"] = json.loads(sub["exclude"] or "[]")
            last = c.execute("SELECT started_at FROM runs WHERE subnet_id=? ORDER BY started_at DESC LIMIT 1",
                             (sub["id"],)).fetchone()
            if not is_due(sub, last["started_at"] if last else None, now_dt):
                continue
            started, t0 = now_ts(), time.time()
            try:
                hosts = scan(sub)
                err = ""
            except Exception as e:
                hosts, err = [], str(e)
            res = record_run(c, sub, str(uuid.uuid4()), started, int((time.time() - t0) * 1000), err, hosts)
            print(f"{sub['cidr']}: {res['host_count']} hosts, {err or 'ok'} -> {res['status']}", flush=True)
    finally:
        c.close()


if __name__ == "__main__":
    while True:
        try:
            scan_once()
        except Exception as e:
            print(f"scan pass failed: {e}", flush=True)
        if "--once" in sys.argv:
            break
        time.sleep(TICK)
