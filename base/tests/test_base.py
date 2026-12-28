from datetime import datetime, timedelta, timezone
import pytest


def subnet(api, cidr="192.168.1.0/24", **kw):
    r = api.post("/api/subnets", json={"cidr": cidr, "name": "LAN", "interface": "eth0", **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def seed_run(api, sid, hosts, ok=True, error=""):
    """Insert a run + sightings directly into the shared DB (base only reads them)."""
    from app import db
    ts = datetime.now(timezone.utc)
    c = db.connect()
    with c.transaction():
        if ok:
            for h in hosts:
                c.execute("""INSERT INTO sightings(ip,mac,vendor,first_seen,last_seen) VALUES(%s,%s,%s,%s,%s)
                    ON CONFLICT(ip,mac) DO UPDATE SET last_seen=excluded.last_seen""",
                          (h["ip"], h.get("mac", "").lower(), h.get("vendor", ""), ts, ts))
        c.execute("INSERT INTO runs(id,subnet_id,started_at,duration_ms,ok,error,host_count) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                  (f"seed-{ts.isoformat()}-{sid}", sid, ts, 10, ok, error, len(hosts) if ok else 0))
    c.close()


def test_login_form_and_session_auth(api, monkeypatch):
    from app import main
    from fastapi.testclient import TestClient
    unauth = TestClient(main.app)
    assert unauth.get("/api/subnets").status_code == 401
    r = unauth.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    page = unauth.get("/login")
    assert page.status_code == 200
    assert 'autocomplete="username"' in page.text and 'autocomplete="current-password"' in page.text
    assert unauth.post("/login", data={"username": "test", "password": "wrong"}, follow_redirects=False).status_code == 401
    good = TestClient(main.app)
    r = good.post("/login", data={"username": "test", "password": "test-pass"}, follow_redirects=False)
    assert r.status_code == 303 and "httponly" in r.headers["set-cookie"].lower()
    assert good.get("/api/subnets").status_code == 200
    assert api.get("/api/subnets").status_code == 200
    assert good.post("/logout", follow_redirects=False).status_code == 303
    assert good.get("/api/subnets").status_code == 401
    monkeypatch.delenv("SLASIPAM_PASSWORD", raising=False)
    assert unauth.get("/api/subnets").status_code == 503


def test_redos_empty_when_table_missing(api):
    from app import db
    c = db.connect()
    c.execute("DROP TABLE redos_devices")
    c.close()
    assert api.get("/api/redos").json() == []


def test_redos_lists_devices_without_guid(api):
    from app import db
    c = db.connect()
    with c.transaction():
        with c.cursor() as cur:
            cur.executemany("INSERT INTO redos_devices VALUES(%s,%s,%s)", [
                ("g1", "pc-02.hospital.lan", "192.168.1.12"),
                ("g2", "pc-01.hospital.lan", None),
            ])
    c.close()
    r = api.get("/api/redos")
    assert r.status_code == 200
    rows = r.json()
    assert [(x["dns_name"], x["ip"]) for x in rows] == [
        ("pc-01.hospital.lan", None),
        ("pc-02.hospital.lan", "192.168.1.12"),
    ]
    assert all(
        x["online"] is False and x["alive"] is False and x["status"] == "offline"
        and x["hostname"] == "" and x["last_heartbeat"] is None and x["last_reachable"] is None
        for x in rows
    )


def seed_redos(devices, reports, heartbeats, reachability=None):
    from app import db
    c = db.connect()
    with c.transaction():
        for g, dns, ip in devices:
            c.execute("INSERT INTO redos_devices VALUES(%s,%s,%s)", (g, dns, ip))
        for r in reports:
            c.execute("""INSERT INTO redos_reports(machine_id,received_at,hostname,ip,mac,os_version,agent_version,note,
                motherboard_serial,disk_serials,klnagent_status,kesl_version,current_users,last_users,
                pending_updates,security_updates,updates_status,updates_checked_at,last_pkg_change_at,kernels)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                      (r["machine_id"], r["received_at"], r["hostname"], r.get("ip", ""), r.get("mac", ""),
                       r.get("os_version", ""), r.get("agent_version", ""), r.get("note", ""),
                       r.get("motherboard_serial", ""), r.get("disk_serials", ""),
                       r.get("klnagent_status", ""), r.get("kesl_version", ""),
                       r.get("current_users", "[]"), r.get("last_users", "[]"),
                       r.get("pending_updates", ""), r.get("security_updates", ""),
                       r.get("updates_status", ""), r.get("updates_checked_at", ""),
                       r.get("last_pkg_change_at", ""), r.get("kernels", "[]")))
        for m, ts in heartbeats:
            c.execute("INSERT INTO redos_heartbeats(machine_id,source_ip,received_at) VALUES(%s,%s,%s)", (m, "", ts))
        if reachability is not None:
            for r in reachability:
                c.execute("""INSERT INTO redos_reachability(dns_name,ip,last_checked_at,last_ok_at)
                    VALUES(%s,%s,%s,%s)""",
                          (r["dns_name"], r.get("ip", ""), r["last_checked_at"], r.get("last_ok_at")))
    c.close()


def test_redos_join_alive_status_and_latest_report(api):
    nowdt = datetime.now(timezone.utc)
    seed_redos(
        [("g1", "pc1.lan", "10.0.0.1"), ("g2", "pc2.lan", "10.0.0.2"), ("g3", "pc3.lan", None)],
        [
            {"machine_id": "m1", "received_at": nowdt, "hostname": "pc1.lan", "ip": "10.0.0.1",
             "os_version": "RedOS 7.3", "agent_version": "0.1.0", "note": "old"},
            {"machine_id": "m1", "received_at": nowdt, "hostname": "PC1.LAN.", "ip": "10.0.0.1",
             "os_version": "RedOS 8.0", "agent_version": "0.1.0", "note": "new"},
            {"machine_id": "m2", "received_at": nowdt, "hostname": "pc2.lan", "ip": "10.0.0.2",
             "agent_version": "0.1.0"},
        ],
        [("m1", nowdt - timedelta(seconds=10)), ("m2", nowdt - timedelta(seconds=200))],
    )
    rows = api.get("/api/redos").json()
    assert [r["dns_name"] for r in rows] == ["pc1.lan", "pc2.lan", "pc3.lan"]
    p1, p2, p3 = rows
    assert p1["alive"] is True and p1["online"] is False and p1["status"] == "alive"
    assert p1["os_version"] == "8.0" and p1["note"] == "new"
    assert p1["last_heartbeat"] is not None and p1["machine_id"] == "m1"
    assert p2["alive"] is False and p2["online"] is False and p2["status"] == "offline"
    assert p2["hostname"] == "pc2.lan" and p2["last_heartbeat"] is not None
    assert p3["alive"] is False and p3["online"] is False and p3["status"] == "offline"
    assert p3["hostname"] == "" and p3["last_heartbeat"] is None


def test_redos_online_from_ping_and_last_reachable(api):
    nowdt = datetime.now(timezone.utc)
    ok_at = nowdt - timedelta(seconds=30)
    seed_redos(
        [("g1", "pc1.lan", "10.0.0.1"), ("g2", "pc2.lan", "10.0.0.2")],
        [],
        [],
        reachability=[
            {"dns_name": "pc1.lan", "last_checked_at": nowdt, "last_ok_at": ok_at},
            {"dns_name": "pc2.lan", "last_checked_at": nowdt, "last_ok_at": None},
        ],
    )
    rows = api.get("/api/redos").json()
    assert [r["dns_name"] for r in rows] == ["pc1.lan", "pc2.lan"]
    p1, p2 = rows
    assert p1["alive"] is False and p1["online"] is True and p1["status"] == "online"
    assert datetime.fromisoformat(p1["last_reachable"]) == ok_at
    assert p2["alive"] is False and p2["online"] is False and p2["status"] == "offline"
    assert p2["last_reachable"] is None


def test_redos_alive_takes_priority_over_ping(api):
    nowdt = datetime.now(timezone.utc)
    seed_redos(
        [("g1", "pc1.lan", "10.0.0.1")],
        [{"machine_id": "m1", "received_at": nowdt, "hostname": "pc1.lan", "ip": "10.0.0.1"}],
        [("m1", nowdt - timedelta(seconds=10))],
        reachability=[{"dns_name": "pc1.lan", "last_checked_at": nowdt, "last_ok_at": nowdt - timedelta(seconds=10)}],
    )
    p1 = api.get("/api/redos").json()[0]
    assert p1["alive"] is True and p1["online"] is True and p1["status"] == "alive"


def test_redos_stale_ping_outside_ttl(api, monkeypatch):
    nowdt = datetime.now(timezone.utc)
    seed_redos(
        [("g1", "pc1.lan", "10.0.0.1"), ("g2", "pc2.lan", "10.0.0.2")],
        [],
        [],
        reachability=[
            {"dns_name": "pc1.lan", "last_checked_at": nowdt, "last_ok_at": nowdt - timedelta(seconds=100)},
            {"dns_name": "pc2.lan", "last_checked_at": nowdt, "last_ok_at": nowdt - timedelta(seconds=200)},
        ],
    )
    # Default TTL 180s: 100s is fresh, 200s is stale.
    by_name = {r["dns_name"]: r for r in api.get("/api/redos").json()}
    assert by_name["pc1.lan"]["online"] is True and by_name["pc1.lan"]["status"] == "online"
    assert by_name["pc2.lan"]["online"] is False and by_name["pc2.lan"]["status"] == "offline"
    assert by_name["pc2.lan"]["last_reachable"] is not None  # stale value preserved
    # Custom TTL makes the 100s ping stale too.
    monkeypatch.setenv("REDOS_PING_TTL_SECONDS", "60")
    by_name = {r["dns_name"]: r for r in api.get("/api/redos").json()}
    assert by_name["pc1.lan"]["online"] is False and by_name["pc1.lan"]["status"] == "offline"


def test_redos_status_ordering_alive_online_offline(api):
    nowdt = datetime.now(timezone.utc)
    seed_redos(
        [("g1", "z-offline.lan", "10.0.0.4"), ("g2", "b-online.lan", "10.0.0.2"),
         ("g3", "a-offline.lan", "10.0.0.1"), ("g4", "y-alive.lan", "10.0.0.3")],
        [
            {"machine_id": "m1", "received_at": nowdt, "hostname": "y-alive.lan", "ip": "10.0.0.3"},
            {"machine_id": "m2", "received_at": nowdt, "hostname": "b-online.lan", "ip": "10.0.0.2"},
        ],
        [("m1", nowdt - timedelta(seconds=10))],
        reachability=[
            {"dns_name": "b-online.lan", "last_checked_at": nowdt, "last_ok_at": nowdt - timedelta(seconds=30)},
            {"dns_name": "a-offline.lan", "last_checked_at": nowdt, "last_ok_at": None},
            {"dns_name": "z-offline.lan", "last_checked_at": nowdt, "last_ok_at": None},
        ],
    )
    rows = api.get("/api/redos").json()
    assert [r["dns_name"] for r in rows] == [
        "y-alive.lan", "b-online.lan", "a-offline.lan", "z-offline.lan"
    ]
    assert [r["status"] for r in rows] == ["alive", "online", "offline", "offline"]


def test_redos_os_version_normalized(api):
    nowdt = datetime.now(timezone.utc)
    seed_redos(
        [("g1", "pc1.lan", "10.0.0.1"), ("g2", "pc2.lan", "10.0.0.2"), ("g3", "pc3.lan", "10.0.0.3")],
        [
            {"machine_id": "m1", "received_at": nowdt, "hostname": "pc1.lan",
             "os_version": "RED OS MUROM (7.3)"},
            {"machine_id": "m2", "received_at": nowdt, "hostname": "pc2.lan",
             "os_version": "7.3.1 release"},
            {"machine_id": "m3", "received_at": nowdt, "hostname": "pc3.lan",
             "os_version": "unknown"},
        ],
        [],
    )
    by_name = {r["dns_name"]: r for r in api.get("/api/redos").json()}
    assert by_name["pc1.lan"]["os_version"] == "7.3"
    assert by_name["pc2.lan"]["os_version"] == "7.3.1"
    assert by_name["pc3.lan"]["os_version"] == "unknown"


def test_redos_search_is_frontend_only(api):
    seed_redos(
        [("g1", "pc1.lan", "10.0.0.1"), ("g2", "pc2.lan", "10.0.0.2")],
        [],
        [],
    )
    rows = api.get("/api/redos", params={"q": "pc1"}).json()
    assert [r["dns_name"] for r in rows] == ["pc1.lan", "pc2.lan"]


def test_redos_flags_shared_reported_ip(api):
    nowdt = datetime.now(timezone.utc)
    seed_redos(
        [("g1", "pc1.lan", "10.0.0.5"), ("g2", "pc2.lan", "192.168.1.1"), ("g3", "pc3.lan", "10.0.0.6")],
        [
            {"machine_id": "m1", "received_at": nowdt, "hostname": "pc1.lan", "ip": "10.0.0.5"},
            {"machine_id": "m2", "received_at": nowdt, "hostname": "pc2.lan", "ip": "10.0.0.5"},
            {"machine_id": "m3", "received_at": nowdt, "hostname": "pc3.lan", "ip": "10.0.0.6"},
        ],
        [],
    )
    by_name = {r["dns_name"]: r for r in api.get("/api/redos").json()}
    assert by_name["pc1.lan"]["ip_conflict"] is True
    assert by_name["pc2.lan"]["ip_conflict"] is True
    assert by_name["pc3.lan"]["ip_conflict"] is False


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


def test_redos_hardware_and_agent_fields(api):
    nowdt = datetime.now(timezone.utc)
    seed_redos(
        [("g1", "pc1.lan", "10.0.0.1")],
        [{
            "machine_id": "m1", "received_at": nowdt, "hostname": "pc1.lan", "ip": "10.0.0.1",
            "motherboard_serial": "BR80H8011500709",
            "disk_serials": '[{"name":"sda","serial":"A127"},{"name":"sdb","serial":"E0D5"}]',
            "klnagent_status": "active", "kesl_version": "12.2.0-2412",
        }],
        [],
    )
    row = api.get("/api/redos").json()[0]
    assert row["motherboard_serial"] == "BR80H8011500709"
    assert row["disk_serials"] == [
        {"name": "sda", "serial": "A127"},
        {"name": "sdb", "serial": "E0D5"},
    ]
    assert row["klnagent_status"] == "active"
    assert row["kesl_version"] == "12.2.0-2412"


def test_redos_users_are_resolved_to_display_names(api):
    from app import db
    nowdt = datetime.now(timezone.utc)
    c = db.connect()
    with c.transaction():
        c.execute("""INSERT INTO redos_users(guid,account_name,display_name,upn) VALUES
            ('u1','ivanov','Иванов Иван','ivanov@170.zdrav48.lo'),
            ('u2','слепокуров','Слепокуров Александр Михайлович','слепокуров@170.zdrav48.lo')""")
    c.close()
    seed_redos(
        [("g1", "pc1.lan", "10.0.0.1")],
        [{
            "machine_id": "m1", "received_at": nowdt, "hostname": "pc1.lan", "ip": "10.0.0.1",
            "current_users": '["170\\\\ivanov","слепокуров"]',
            "last_users": '[{"user":"слепокуров","at":"2026-12-28T06:32:44+00:00"},'
                          '{"user":"unknown","at":"2026-12-27T10:00:00+00:00"}]',
        }],
        [],
    )
    row = api.get("/api/redos").json()[0]
    assert row["current_users"] == [
        {"login": "170\\ivanov", "name": "Иванов Иван"},
        {"login": "слепокуров", "name": "Слепокуров Александр Михайлович"},
    ]
    assert row["last_users"] == [
        {"login": "слепокуров", "name": "Слепокуров Александр Михайлович",
         "at": "2026-12-28T06:32:44+00:00"},
        {"login": "unknown", "name": "", "at": "2026-12-27T10:00:00+00:00"},
    ]


def test_redos_update_and_kernel_fields(api):
    nowdt = datetime.now(timezone.utc)
    seed_redos(
        [("g1", "pc1.lan", "10.0.0.1")],
        [{
            "machine_id": "m1", "received_at": nowdt, "hostname": "pc1.lan", "ip": "10.0.0.1",
            "pending_updates": "12", "security_updates": "3", "updates_status": "ok",
            "updates_checked_at": "2026-12-28T09:00:00Z",
            "last_pkg_change_at": "2023-05-01T10:00:00Z",
            "kernels": '[{"name":"kernel-core","version":"4.18.0-513.el8.x86_64"}]',
        }],
        [],
    )
    row = api.get("/api/redos").json()[0]
    assert row["pending_updates"] == 12 and row["security_updates"] == 3
    assert row["updates_status"] == "ok" and row["updates_checked_at"] == "2026-12-28T09:00:00Z"
    assert row["last_pkg_change_at"] == "2023-05-01T10:00:00Z"
    assert row["kernels"] == [{"name": "kernel-core", "version": "4.18.0-513.el8.x86_64"}]


def test_redos_unknown_update_status_stays_null(api):
    nowdt = datetime.now(timezone.utc)
    seed_redos(
        [("g1", "pc1.lan", "10.0.0.1")],
        [{"machine_id": "m1", "received_at": nowdt, "hostname": "pc1.lan", "ip": "10.0.0.1",
          "updates_status": "error"}],
        [],
    )
    row = api.get("/api/redos").json()[0]
    assert row["updates_status"] == "error"
    assert row["pending_updates"] is None and row["security_updates"] is None
    assert row["kernels"] == []


def test_redos_old_schema_defaults_new_fields(api):
    from app import db
    c = db.connect()
    with c.transaction():
        c.execute("DROP TABLE redos_reports")
        c.execute("""CREATE TABLE redos_reports(
          id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
          machine_id TEXT NOT NULL, received_at TIMESTAMPTZ NOT NULL,
          hostname TEXT NOT NULL DEFAULT '', ip TEXT NOT NULL DEFAULT '',
          mac TEXT NOT NULL DEFAULT '', os_version TEXT NOT NULL DEFAULT '',
          agent_version TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '')""")
        c.execute("INSERT INTO redos_devices VALUES('g1','pc1.lan','10.0.0.1')")
        c.execute("""INSERT INTO redos_reports(machine_id,received_at,hostname,ip)
            VALUES('m1',%s,'pc1.lan','10.0.0.1')""", (nowdt := datetime.now(timezone.utc),))
    c.close()
    row = api.get("/api/redos").json()[0]
    assert row["motherboard_serial"] == "" and row["disk_serials"] == []
    assert row["klnagent_status"] == "" and row["kesl_version"] == ""
    assert row["current_users"] == [] and row["last_users"] == []
    assert row["pending_updates"] is None and row["security_updates"] is None
    assert row["updates_status"] == "" and row["updates_checked_at"] == ""
    assert row["last_pkg_change_at"] == "" and row["kernels"] == []
