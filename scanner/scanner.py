"""IPAM scanner: runs arp-scan (l2) or nmap ping sweep (routed) and POSTs results to Base."""
import json, os, re, subprocess, sys, time, urllib.request, uuid
from datetime import datetime, timezone

BASE = os.environ.get("BASE_URL", "http://127.0.0.1:8080").rstrip("/")
TOKEN = os.environ.get("SCANNER_TOKEN", "")
INTERVAL = int(os.environ.get("SCAN_INTERVAL_SECONDS", "300"))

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


def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {TOKEN}"} if TOKEN else {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def post_run(payload):
    for attempt in range(3):  # same run id every attempt, so retries are safe
        try:
            return call("POST", "/api/scanner/runs", payload)
        except Exception as e:
            print(f"post failed ({e}), attempt {attempt + 1}", flush=True)
            time.sleep(2 ** attempt)


def scan_once():
    for sub in call("GET", "/api/scanner/config")["subnets"]:
        started, t0, err, hosts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), time.time(), "", []
        try:
            hosts = scan(sub)
        except Exception as e:
            err = str(e)
        res = post_run({"id": str(uuid.uuid4()), "subnet_id": sub["id"], "started_at": started,
                        "duration_ms": int((time.time() - t0) * 1000), "ok": not err, "error": err, "hosts": hosts})
        print(f"{sub['cidr']}: {len(hosts)} hosts, {err or 'ok'} -> {res}", flush=True)


if __name__ == "__main__":
    while True:
        try:
            scan_once()
        except Exception as e:
            print(f"scan pass failed: {e}", flush=True)
        if "--once" in sys.argv:
            break
        time.sleep(INTERVAL)
