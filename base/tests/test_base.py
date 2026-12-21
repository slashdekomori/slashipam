import uuid
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("IPAM_DB", str(tmp_path / "t.db"))
    monkeypatch.delenv("SCANNER_TOKEN", raising=False)
    from app import db, main
    db.migrate()
    return TestClient(main.app)


def subnet(api, cidr="192.168.1.0/24", **kw):
    r = api.post("/api/subnets", json={"cidr": cidr, "name": "LAN", "interface": "eth0", **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def run(api, sid, hosts, ok=True, rid=None, error=""):
    return api.post("/api/scanner/runs", json={"id": rid or str(uuid.uuid4()), "subnet_id": sid,
                    "started_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "duration_ms": 10, "ok": ok, "error": error, "hosts": hosts})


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


def test_ingest_safety_rules(api):
    sid = subnet(api, exclude=["192.168.1.2"])
    h = lambda ip, mac="AA-BB-CC-00-00-01": {"ip": ip, "mac": mac, "vendor": "Acme"}
    r = run(api, sid, [h("192.168.1.20"), h("192.168.1.2"), h("10.0.0.1"), h("192.168.1.0"), h("192.168.1.255")]).json()
    assert r["host_count"] == 1 and r["ignored"] == 4
    assert api.get(f"/api/subnets/{sid}/unclaimed").json()[0]["mac"] == "aa:bb:cc:00:00:01"
    rid = str(uuid.uuid4())
    assert run(api, sid, [h("192.168.1.21")], rid=rid).status_code == 201
    assert run(api, sid, [h("192.168.1.22")], rid=rid).json()["status"] == "replayed"
    run(api, sid, [h("192.168.1.30")], ok=False, error="boom")
    run(api, sid, [])  # suspiciously empty
    ips = {u["ip"] for u in api.get(f"/api/subnets/{sid}/unclaimed").json()}
    assert ips == {"192.168.1.20", "192.168.1.21"}
    statuses = [x["ok"] for x in api.get(f"/api/subnets/{sid}/runs").json()]
    assert statuses.count(0) == 2


def test_routed_drops_mac(api):
    sid = subnet(api, "10.1.0.0/24", mode="routed")
    run(api, sid, [{"ip": "10.1.0.5", "mac": "aa:bb:cc:dd:ee:ff", "vendor": "X"}])
    u = api.get(f"/api/subnets/{sid}/unclaimed").json()
    assert u[0]["mac"] == "" and u[0]["vendor"] == ""


def test_unclaimed_hint_same_mac_and_search(api):
    sid = subnet(api)
    run(api, sid, [{"ip": "192.168.1.10", "mac": "aa:aa:aa:aa:aa:01"}, {"ip": "192.168.1.11", "mac": "aa:aa:aa:aa:aa:01"}])
    api.post("/api/addresses", json={"ip": "192.168.1.10", "new_device": {"name": "Server", "notes": "rack 2"}})
    u = api.get(f"/api/subnets/{sid}/unclaimed").json()
    assert [x["ip"] for x in u] == ["192.168.1.11"] and u[0]["suggested_device"]["name"] == "Server"
    for q in ("Server", "rack", "192.168.1.10", "AA-AA-AA-AA-AA-01"):
        assert len(api.get("/api/devices", params={"q": q}).json()) == 1, q
    assert api.get("/api/devices", params={"q": "nothing"}).json() == []


def test_free_suggestion(api):
    sid = subnet(api, "192.168.1.0/29", exclude=["192.168.1.1"])
    api.post("/api/addresses", json={"ip": "192.168.1.2"})
    run(api, sid, [{"ip": "192.168.1.3", "mac": "aa:aa:aa:aa:aa:03"}])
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


def test_scanner_token(api, monkeypatch):
    monkeypatch.setenv("SCANNER_TOKEN", "s3cret")
    assert api.get("/api/scanner/config").status_code == 401
    assert api.get("/api/scanner/config", headers={"Authorization": "Bearer s3cret"}).status_code == 200
