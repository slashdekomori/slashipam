from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("IPAM_DB", str(tmp_path / "t.db"))
    from app import db, main
    db.migrate()
    return TestClient(main.app)


def subnet(api, cidr="192.168.1.0/24", **kw):
    r = api.post("/api/subnets", json={"cidr": cidr, "name": "LAN", "interface": "eth0", **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def seed_run(api, sid, hosts, ok=True, error=""):
    """Insert a run + sightings directly into the shared DB (base only reads them)."""
    from app import db
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    c = db.connect()
    with c:
        if ok:
            for h in hosts:
                c.execute("""INSERT INTO sightings(ip,mac,vendor,first_seen,last_seen) VALUES(?,?,?,?,?)
                    ON CONFLICT(ip,mac) DO UPDATE SET last_seen=excluded.last_seen""",
                          (h["ip"], h.get("mac", "").lower(), h.get("vendor", ""), ts, ts))
        c.execute("INSERT INTO runs(id,subnet_id,started_at,duration_ms,ok,error,host_count) VALUES(?,?,?,?,?,?,?)",
                  (f"seed-{ts}-{sid}", sid, ts, 10, int(ok), error, len(hosts) if ok else 0))
    c.close()


def test_redos_empty_when_table_missing(api):
    assert api.get("/api/redos").json() == []


def test_redos_lists_devices_without_guid(api):
    from app import db
    c = db.connect()
    with c:
        c.execute("CREATE TABLE redos_devices(guid TEXT PRIMARY KEY, dns_name TEXT NOT NULL, ip TEXT)")
        c.executemany("INSERT INTO redos_devices VALUES(?,?,?)", [
            ("g1", "pc-02.hospital.lan", "192.168.1.12"),
            ("g2", "pc-01.hospital.lan", None),
        ])
    c.close()
    r = api.get("/api/redos")
    assert r.status_code == 200
    assert r.json() == [
        {"dns_name": "pc-01.hospital.lan", "ip": None},
        {"dns_name": "pc-02.hospital.lan", "ip": "192.168.1.12"},
    ]


def test_claim_new_then_existing_and_409(api):
    subnet(api)
    a = api.post("/api/addresses", json={"ip": "192.168.1.10", "new_device": {"name": "NAS"}}).json()
    assert a["device_name"] == "NAS"
    r = api.post("/api/addresses", json={"ip": "192.168.1.11", "device_id": a["device_id"], "notes": "storage NIC"})
    assert r.status_code == 201
    assert len(api.get(f"/api/devices/{a['device_id']}").json()["addresses"]) == 2
    assert api.post("/api/addresses", json={"ip": "192.168.1.10"}).status_code == 409
    assert api.post("/api/addresses", json={"ip": "10.9.9.9"}).status_code == 422
    assert len(api.get("/api/devices").json()) == 1  # the failed claim created no device


def test_delete_device_blocked_until_released(api):
    subnet(api)
    a = api.post("/api/addresses", json={"ip": "192.168.1.5", "new_device": {"name": "Printer"}}).json()
    assert api.delete(f"/api/devices/{a['device_id']}").status_code == 409
    assert api.delete("/api/addresses/192.168.1.5").status_code == 204
    assert api.delete(f"/api/devices/{a['device_id']}").status_code == 204


def test_unclaimed_hint_same_mac_and_search(api):
    sid = subnet(api)
    seed_run(api, sid, [{"ip": "192.168.1.10", "mac": "aa:aa:aa:aa:aa:01"}, {"ip": "192.168.1.11", "mac": "aa:aa:aa:aa:aa:01"}])
    api.post("/api/addresses", json={"ip": "192.168.1.10", "new_device": {"name": "Server", "notes": "rack 2"}})
    u = api.get(f"/api/subnets/{sid}/unclaimed").json()
    assert [x["ip"] for x in u] == ["192.168.1.11"] and u[0]["suggested_device"]["name"] == "Server"
    for q in ("Server", "rack", "192.168.1.10", "AA-AA-AA-AA-AA-01"):
        assert len(api.get("/api/devices", params={"q": q}).json()) == 1, q
    assert api.get("/api/devices", params={"q": "nothing"}).json() == []


def test_free_suggestion(api):
    sid = subnet(api, "192.168.1.0/29", exclude=["192.168.1.1"])
    api.post("/api/addresses", json={"ip": "192.168.1.2"})
    seed_run(api, sid, [{"ip": "192.168.1.3", "mac": "aa:aa:aa:aa:aa:03"}])
    f = api.get(f"/api/subnets/{sid}/free").json()
    assert [x["ip"] for x in f["ips"]] == ["192.168.1.4", "192.168.1.5", "192.168.1.6"] and f["label"] == "probably free"
    assert all(x["last_seen"] is None for x in f["ips"])


def test_csv_roundtrip(api):
    subnet(api)
    csv = "ip,device,device_notes,notes\n192.168.1.7,Camera,garage,main\n192.168.1.8,Camera,,second\n192.168.1.7,Dup,,\nbad,x,,\n"
    r = api.post("/api/import/addresses.csv", content=csv).json()
    assert r["created"] == 2 and r["skipped"] == 1 and len(r["errors"]) == 1
    assert len(api.get("/api/devices").json()) == 1
    out = api.get("/api/export/addresses.csv").text
    assert "192.168.1.7,Camera,garage,main" in out


def test_claim_rejects_network_and_broadcast(api):
    subnet(api, "10.0.0.0/30")
    assert api.post("/api/addresses", json={"ip": "10.0.0.0"}).status_code == 422
    assert api.post("/api/addresses", json={"ip": "10.0.0.3"}).status_code == 422
    assert api.post("/api/addresses", json={"ip": "10.0.0.1"}).status_code == 201
    subnet(api, "10.0.1.0/31")
    assert api.post("/api/addresses", json={"ip": "10.0.1.0"}).status_code == 201
    assert api.post("/api/addresses", json={"ip": "10.0.1.1"}).status_code == 201
    csv = "ip,device\n10.0.0.0,Net\n10.0.0.3,Bcast\n"
    r = api.post("/api/import/addresses.csv", content=csv).json()
    assert r["created"] == 0 and len(r["errors"]) == 2


def test_device_name_rejects_blank(api):
    assert api.post("/api/devices", json={"name": "   "}).status_code == 422
    assert api.post("/api/devices", json={"name": ""}).status_code == 422
    assert api.post("/api/addresses", json={"ip": "192.168.1.10", "new_device": {"name": " \t\n"}}).status_code == 422
    d = api.post("/api/devices", json={"name": "  NAS  "})
    assert d.status_code == 201 and d.json()["name"] == "NAS"
    assert api.put(f"/api/devices/{d.json()['id']}", json={"name": " \t"}).status_code == 422
    assert api.put(f"/api/devices/{d.json()['id']}", json={"name": " NAS2 "}).json()["name"] == "NAS2"


def test_sightings_pruned_with_subnet(api):
    sid = subnet(api)
    seed_run(api, sid, [{"ip": "192.168.1.10", "mac": "aa:aa:aa:aa:aa:01"}])
    assert api.delete(f"/api/subnets/{sid}").status_code == 204
    sid = subnet(api)
    assert api.get(f"/api/subnets/{sid}/unclaimed").json() == []


def test_sightings_pruned_when_cidr_shrinks(api):
    sid = subnet(api)
    seed_run(api, sid, [{"ip": "192.168.1.10", "mac": "aa:aa:aa:aa:aa:01"}, {"ip": "192.168.1.200", "mac": "aa:aa:aa:aa:aa:02"}])
    r = api.put(f"/api/subnets/{sid}", json={"cidr": "192.168.1.0/28", "name": "LAN", "interface": "eth0"})
    assert r.status_code == 200
    u = api.get(f"/api/subnets/{sid}/unclaimed").json()
    assert [x["ip"] for x in u] == ["192.168.1.10"]


def test_subnet_scan_interval(api):
    sid = subnet(api)
    s = api.get(f"/api/subnets/{sid}").json()
    assert s["scan_interval_minutes"] == 5
    sid2 = subnet(api, "10.5.0.0/24", scan_interval_minutes=15)
    assert api.get(f"/api/subnets/{sid2}").json()["scan_interval_minutes"] == 15
    assert api.post("/api/subnets", json={"cidr": "10.6.0.0/24", "name": "X", "scan_interval_minutes": 0}).status_code == 422
    r = api.put(f"/api/subnets/{sid}", json={"cidr": "192.168.1.0/24", "name": "LAN", "interface": "eth0", "scan_interval_minutes": 30})
    assert r.status_code == 200 and r.json()["scan_interval_minutes"] == 30
    assert len(api.get(f"/api/subnets/{sid}/runs").json()) == 0
