import os

import psycopg
import pytest
from psycopg.rows import dict_row


def rows(url, sql, args=()):
    c = psycopg.connect(url, row_factory=dict_row, autocommit=True)
    try:
        return c.execute(sql, args).fetchall()
    finally:
        c.close()


def test_unset_token_rejects_everything(api, auth, monkeypatch):
    monkeypatch.delenv("AGENT_TOKEN", raising=False)
    assert api.post("/heartbeat", json={"machine_id": "m"}, headers=auth).status_code == 503
    assert api.post("/report", json={"machine_id": "m"}, headers=auth).status_code == 503


def test_missing_or_wrong_token_is_401(api):
    assert api.post("/heartbeat", json={"machine_id": "m"}).status_code == 401
    assert api.post("/heartbeat", json={"machine_id": "m"}, headers={"Authorization": "Bearer nope"}).status_code == 401
    assert api.post("/report", json={"machine_id": "m"}).status_code == 401
    assert api.get("/healthz").status_code == 200


def test_heartbeat_keeps_last_three(api, auth, gateway_url):
    for _ in range(5):
        r = api.post("/heartbeat", json={"machine_id": "m1"}, headers=auth)
        assert r.status_code == 200
    hb = rows(gateway_url, "SELECT machine_id, source_ip FROM redos_heartbeats ORDER BY id")
    assert len(hb) == 3 and all(r["machine_id"] == "m1" for r in hb)
    # another machine does not evict m1
    api.post("/heartbeat", json={"machine_id": "m2"}, headers=auth)
    assert len(rows(gateway_url, "SELECT * FROM redos_heartbeats WHERE machine_id='m1'")) == 3
    assert len(rows(gateway_url, "SELECT * FROM redos_heartbeats WHERE machine_id='m2'")) == 1


def test_heartbeat_without_machine_id_uses_source_ip(api, auth, gateway_url):
    r = api.post("/heartbeat", json={}, headers={**auth, "X-Forwarded-For": "10.0.0.5, 172.18.0.2"})
    assert r.status_code == 200 and r.json()["machine_id"] == "10.0.0.5"
    hb = rows(gateway_url, "SELECT machine_id, source_ip FROM redos_heartbeats")
    assert hb == [{"machine_id": "10.0.0.5", "source_ip": "10.0.0.5"}]


def test_report_partial_payload_drops_unknown_and_truncates(api, auth, gateway_url):
    body = {"machine_id": "m1", "hostname": "h" * 400, "note": "hello", "extra": "drop me", "ip": None}
    r = api.post("/report", json=body, headers=auth)
    assert r.status_code == 200 and r.json()["logged"] is True
    rep = rows(gateway_url, "SELECT * FROM redos_reports")[0]
    assert len(rep["hostname"]) == 253
    assert rep["note"] == "hello" and rep["ip"] == "" and rep["mac"] == ""
    assert "extra" not in rep


def test_report_logs_only_on_change(api, auth, gateway_url):
    body = {"machine_id": "m1", "hostname": "pc1.lan", "ip": "10.0.0.1", "agent_version": "1.0"}
    assert api.post("/report", json=body, headers=auth).json()["logged"] is True
    assert api.post("/report", json=body, headers=auth).json()["logged"] is False
    assert len(rows(gateway_url, "SELECT * FROM redos_reports")) == 1
    changed = {**body, "agent_version": "1.1"}
    assert api.post("/report", json=changed, headers=auth).json()["logged"] is True
    reps = rows(gateway_url, "SELECT agent_version FROM redos_reports ORDER BY id")
    assert [r["agent_version"] for r in reps] == ["1.0", "1.1"]


def test_report_without_machine_id_uses_source_ip(api, auth, gateway_url):
    r = api.post("/report", json={"hostname": "pc.lan"}, headers={**auth, "X-Forwarded-For": "10.0.0.9"})
    assert r.json()["machine_id"] == "10.0.0.9"
    assert rows(gateway_url, "SELECT machine_id FROM redos_reports")[0]["machine_id"] == "10.0.0.9"


def test_oversized_body_is_rejected(api, auth):
    body = '{"machine_id":"m","note":"' + "x" * (70 * 1024) + '"}'
    r = api.post("/report", content=body, headers={**auth, "Content-Type": "application/json"})
    assert r.status_code == 413


def test_invalid_json_is_rejected_but_non_object_is_stored_under_source_ip(api, auth):
    r = api.post("/heartbeat", content="not json", headers={**auth, "Content-Type": "application/json"})
    assert r.status_code == 400
    r = api.post("/heartbeat", content="[]", headers={**auth, "Content-Type": "application/json",
                                                       "X-Forwarded-For": "10.0.0.7"})
    assert r.status_code == 200 and r.json()["machine_id"] == "10.0.0.7"


def test_report_stores_new_hardware_and_software_fields(api, auth, gateway_url):
    body = {
        "machine_id": "m1", "hostname": "pc1.lan",
        "motherboard_serial": "BR80H8011500709",
        "disk_serials": '[{"name":"sda","serial":"A127"}]',
        "klnagent_status": "active",
        "kesl_version": "12.2.0-2412",
    }
    assert api.post("/report", json=body, headers=auth).json()["logged"] is True
    rep = rows(gateway_url, "SELECT * FROM redos_reports")[0]
    assert rep["motherboard_serial"] == "BR80H8011500709"
    assert rep["disk_serials"] == '[{"name":"sda","serial":"A127"}]'
    assert rep["klnagent_status"] == "active"
    assert rep["kesl_version"] == "12.2.0-2412"
    # unchanged report is not logged; a changed field is
    assert api.post("/report", json=body, headers=auth).json()["logged"] is False
    changed = {**body, "kesl_version": "12.3.0-1000"}
    assert api.post("/report", json=changed, headers=auth).json()["logged"] is True
    assert [r["kesl_version"] for r in rows(gateway_url, "SELECT kesl_version FROM redos_reports ORDER BY id")] == [
        "12.2.0-2412", "12.3.0-1000"]


def test_ensure_schema_migrates_old_reports_table(gateway_url):
    import psycopg
    import gateway
    c = psycopg.connect(gateway_url, autocommit=True)
    with c.cursor() as cur:
        cur.execute("DROP TABLE redos_reports")
        cur.execute("""CREATE TABLE redos_reports(
          id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
          machine_id TEXT NOT NULL, received_at TIMESTAMPTZ NOT NULL,
          hostname TEXT NOT NULL DEFAULT '', ip TEXT NOT NULL DEFAULT '',
          mac TEXT NOT NULL DEFAULT '', os_version TEXT NOT NULL DEFAULT '',
          agent_version TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '')""")
    gateway.ensure_schema(c)
    cols = {r[0] for r in c.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name='redos_reports'").fetchall()}
    assert {"motherboard_serial", "disk_serials", "klnagent_status", "kesl_version"} <= cols
    c.close()
