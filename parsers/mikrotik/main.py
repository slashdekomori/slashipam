import re
import subprocess
import json
from datetime import datetime

HOST = "mikrotik-hospital"

def ssh(cmd):
    r = subprocess.run(["ssh", "-T", HOST, cmd],
                       capture_output=True, text=True, timeout=90)
    return r.stdout.replace("\r", "")

# 1. IP scan (columns: ADDRESS, TIME, SNMP)
scan = ssh("/tool ip-scan interface=LAN address-range=192.168.0.0/24 duration=30s")
devices = {}
for line in scan.splitlines():
    m = re.match(r"\s*(\d+\.\d+\.\d+\.\d+)\s+(\d+ms)\s*(.*)", line)
    if m:
        ip, time, snmp = m.groups()
        devices[ip] = {"ip": ip, "time": time, "snmp": snmp.strip(), "mac": "", "port": ""}

# 2. ARP: map IP -> MAC (only works for hosts the router talks to directly)
arp = ssh("/ip arp print terse where interface=LAN")
for line in arp.splitlines():
    ip = re.search(r"address=(\d+\.\d+\.\d+\.\d+)", line)
    mac = re.search(r"mac-address=([0-9A-F:]{17})", line, re.I)
    if ip and mac and ip.group(1) in devices:
        devices[ip.group(1)]["mac"] = mac.group(1).upper()

# 3. Bridge hosts: map MAC -> port
hosts = ssh("/interface bridge host print terse where bridge=LAN")
macport = {}
for line in hosts.splitlines():
    mac = re.search(r"mac-address=([0-9A-F:]{17})", line, re.I)
    port = re.search(r"on-interface=(\S+)", line)
    if mac and port:
        macport[mac.group(1).upper()] = port.group(1)
for d in devices.values():
    d["port"] = macport.get(d["mac"], "")

# 4. Output
rows = sorted(devices.values(), key=lambda d: tuple(map(int, d["ip"].split("."))))
result = {
    "scanned_at": datetime.now().isoformat(timespec="seconds"),
    "count": len(rows),
    "devices": rows,
}
with open("devices.json", "w") as f:
    json.dump(result, f, indent=2)
print(json.dumps(result, indent=2))
