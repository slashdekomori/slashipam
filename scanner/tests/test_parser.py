import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scanner

FX = Path(__file__).parent / "fixtures"


def test_arp_scan_fixtures():
    hosts = scanner.parse_arp_scan(next(iter(sorted(FX.glob("arp-scan*.txt")))).read_text())
    assert hosts[0] == {"ip": "192.168.1.1", "mac": "aa:bb:cc:00:00:01", "vendor": "Ubiquiti Networks Inc."}
    assert len([h for h in hosts if h["ip"] == "192.168.1.10"]) == 1
    assert {h["ip"]: h["vendor"] for h in hosts}["192.168.1.23"] == ""
    assert len(hosts) == 4


def test_nmap():
    assert [h["ip"] for h in scanner.parse_nmap_grepable((FX / "nmap-sample.txt").read_text())] == ["10.1.0.1", "10.1.0.9"]
