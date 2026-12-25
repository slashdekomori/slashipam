from datetime import datetime, timedelta, timezone

import pytest

import scanner

@pytest.fixture
def db(pg_url, monkeypatch):
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "base"))
    from app import db as base_db
    monkeypatch.setenv("MIGRATION_DATABASE_URL", pg_url)
    for k, v in {
        "WEB_DB_PASSWORD": "test-web",
        "SCANNER_DB_PASSWORD": "test-scanner",
        "GATEWAY_DB_PASSWORD": "test-gateway",
        "PINGER_DB_PASSWORD": "test-pinger",
        "CONTROLLER_DB_PASSWORD": "test-controller",
        "EXPORTER_DB_PASSWORD": "test-exporter",
    }.items():
        monkeypatch.setenv(k, v)
    base_db.migrate()
    c = scanner.connect()
    yield c
    c.close()


def add_subnet(c, cidr="192.168.1.0/24", interval=5, enabled=True, mode="l2", exclude="[]", interface="eth0"):
    row = c.execute("INSERT INTO subnets(cidr,name,interface,mode,exclude,scan_enabled,scan_interval_minutes) "
                    "VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                    (cidr, "LAN", interface, mode, exclude, bool(enabled), interval)).fetchone()
    return row["id"]


def test_is_due():
    now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    sub = {"scan_interval_minutes": 5}
    assert scanner.is_due(sub, None, now)
    assert not scanner.is_due(sub, "2026-01-01T11:57:00Z", now)
    assert scanner.is_due(sub, "2026-01-01T11:55:00Z", now)
    assert scanner.is_due({"scan_interval_minutes": 1}, "2026-01-01T11:58:00Z", now)
    assert scanner.is_due({"scan_interval_minutes": None}, "2026-01-01T11:54:59Z", now)  # default 5
    assert scanner.is_due(sub, "garbage", now)


def test_record_run_validation_and_dedupe(db):
    sid = add_subnet(db, exclude='["192.168.1.2"]')
    sub = dict(db.execute("SELECT * FROM subnets WHERE id=%s", (sid,)).fetchone())
    sub["exclude"] = ["192.168.1.2"]
    h = lambda ip, mac="AA-BB-CC-00-00-01", vendor="Acme": {"ip": ip, "mac": mac, "vendor": vendor}
    res = scanner.record_run(db, sub, "r1", scanner.now_ts(), 10, "",
                             [h("192.168.1.20"), h("192.168.1.2"), h("10.0.0.1"), h("192.168.1.0"), h("192.168.1.255")])
    assert res["status"] == "accepted" and res["host_count"] == 1 and res["ignored"] == 4
    s = db.execute("SELECT * FROM sightings").fetchall()
    assert len(s) == 1 and s[0]["mac"] == "aa:bb:cc:00:00:01"
    # MAC change replaces the old sighting for the IP
    scanner.record_run(db, sub, "r2", scanner.now_ts(), 10, "", [h("192.168.1.20", "aa:bb:cc:00:00:02", "New")])
    s = db.execute("SELECT * FROM sightings WHERE ip='192.168.1.20'").fetchall()
    assert len(s) == 1 and s[0]["mac"] == "aa:bb:cc:00:00:02" and s[0]["vendor"] == "New"
    # a failed run is recorded without touching sightings
    scanner.record_run(db, sub, "r3", scanner.now_ts(), 10, "boom", [])
    runs = db.execute("SELECT ok, error, host_count FROM runs ORDER BY started_at, ok").fetchall()
    assert sum(1 for r in runs if not r["ok"] and r["error"] == "boom") == 1


def test_record_run_routed_drops_mac(db):
    sid = add_subnet(db, cidr="10.1.0.0/24", mode="routed")
    sub = dict(db.execute("SELECT * FROM subnets WHERE id=%s", (sid,)).fetchone())
    sub["exclude"] = []
    scanner.record_run(db, sub, "r1", scanner.now_ts(), 10, "",
                       [{"ip": "10.1.0.5", "mac": "aa:bb:cc:dd:ee:ff", "vendor": "X"}])
    s = db.execute("SELECT mac, vendor FROM sightings").fetchone()
    assert s["mac"] == "" and s["vendor"] == ""


def test_record_run_rejects_suspiciously_empty(db):
    sid = add_subnet(db)
    sub = dict(db.execute("SELECT * FROM subnets WHERE id=%s", (sid,)).fetchone())
    sub["exclude"] = []
    first = scanner.record_run(db, sub, "r1", scanner.now_ts(), 10, "", [{"ip": "192.168.1.20", "mac": "", "vendor": ""}])
    assert first["status"] == "accepted"
    second = scanner.record_run(db, sub, "r2", scanner.now_ts(), 10, "", [])
    assert second["status"] == "rejected_empty"
    last = db.execute("SELECT ok, error, host_count FROM runs WHERE id='r2'").fetchone()
    assert not last["ok"] and "suspiciously empty" in last["error"] and last["host_count"] == 0


def test_scan_once_only_due_subnets(db, monkeypatch):
    due = add_subnet(db, "192.168.1.0/24", interval=5)
    not_due = add_subnet(db, "192.168.2.0/24", interval=5)
    disabled = add_subnet(db, "192.168.3.0/24", interval=1, enabled=False)
    old = datetime.now(timezone.utc) - timedelta(minutes=10)
    recent = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.execute("INSERT INTO runs(id,subnet_id,started_at,ok,host_count) VALUES('old',%s,%s,true,1)", (due, old))
    db.execute("INSERT INTO runs(id,subnet_id,started_at,ok,host_count) VALUES('recent',%s,%s,true,1)", (not_due, recent))
    scanned = []
    monkeypatch.setattr(scanner, "scan", lambda sub: scanned.append(sub["id"]) or [{"ip": "192.168.1.9", "mac": "", "vendor": ""}])
    scanner.scan_once()
    assert scanned == [due]
    runs = db.execute("SELECT subnet_id FROM runs WHERE id NOT IN ('old','recent')").fetchall()
    assert [r["subnet_id"] for r in runs] == [due]
    assert db.execute("SELECT COUNT(*) AS n FROM sightings WHERE ip='192.168.1.9'").fetchone()["n"] == 1


def test_scan_once_tolerates_unmigrated_db(pg_url):
    scanner.scan_once()  # no tables yet: should not raise
