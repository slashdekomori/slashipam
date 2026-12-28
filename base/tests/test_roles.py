import os

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo


def role_url(role, password):
    params = conninfo_to_dict(os.environ["DATABASE_URL"])
    return make_conninfo(**{**params, "user": role, "password": password})


def test_service_roles_are_limited(api):
    params = conninfo_to_dict(os.environ["DATABASE_URL"])
    dbname = params["dbname"]

    for role, password in [
        ("slashipam_web", "test-web"),
        ("slashipam_scanner", "test-scanner"),
        ("slashipam_gateway", "test-gateway"),
        ("slashipam_pinger", "test-pinger"),
        ("slashipam_controller", "test-controller"),
        ("slashipam_exporter", "test-exporter"),
    ]:
        c = psycopg.connect(role_url(role, password), autocommit=True)
        assert c.execute("SELECT current_database()").fetchone()[0] == dbname
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("CREATE TABLE should_not_exist_%s(x int)" % role)
        c.close()

    web = psycopg.connect(role_url("slashipam_web", "test-web"), autocommit=True)
    web.execute("INSERT INTO subnets(cidr,name) VALUES('10.9.0.0/24','x')")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        web.execute("INSERT INTO redos_devices VALUES('g','pc.lan',NULL)")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        web.execute("INSERT INTO runs(id,subnet_id,started_at,ok) VALUES('r',1,now(),true)")
    web.close()

    gateway = psycopg.connect(role_url("slashipam_gateway", "test-gateway"), autocommit=True)
    gateway.execute("INSERT INTO redos_heartbeats(machine_id,received_at) VALUES('m',now())")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        gateway.execute("INSERT INTO subnets(cidr,name) VALUES('10.8.0.0/24','x')")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        gateway.execute("UPDATE redos_reports SET note='x'")
    gateway.close()

    scanner = psycopg.connect(role_url("slashipam_scanner", "test-scanner"), autocommit=True)
    scanner.execute("SELECT count(*) FROM subnets").fetchone()
    scanner.execute("""INSERT INTO sightings(ip,mac,first_seen,last_seen)
        VALUES('10.9.0.5','',now(),now()) ON CONFLICT(ip,mac) DO UPDATE SET last_seen=excluded.last_seen""")
    scanner.execute("DELETE FROM sightings WHERE ip='10.9.0.5'")
    scanner.execute("INSERT INTO runs(id,subnet_id,started_at,ok) VALUES('scan-1',1,now(),true)")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        scanner.execute("DELETE FROM subnets WHERE id=1")
    scanner.close()

    pinger = psycopg.connect(role_url("slashipam_pinger", "test-pinger"), autocommit=True)
    pinger.execute("INSERT INTO redos_reachability(dns_name,last_checked_at) VALUES('pc.lan',now())")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        pinger.execute("INSERT INTO redos_devices VALUES('g','pc.lan',NULL)")
    pinger.close()

    controller = psycopg.connect(role_url("slashipam_controller", "test-controller"), autocommit=True)
    controller.execute("SELECT count(*) FROM redos_devices").fetchone()
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        controller.execute("INSERT INTO redos_reports(machine_id,received_at) VALUES('m',now())")
    controller.close()

    exporter = psycopg.connect(role_url("slashipam_exporter", "test-exporter"), autocommit=True)
    exporter.execute("INSERT INTO redos_devices VALUES('g','pc.lan',NULL)")
    exporter.execute("DELETE FROM redos_devices")
    exporter.execute("INSERT INTO redos_users(guid,account_name) VALUES('u','ivanov')")
    exporter.execute("DELETE FROM redos_users")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        exporter.execute("INSERT INTO redos_reports(machine_id,received_at) VALUES('m',now())")
    exporter.close()

    web = psycopg.connect(role_url("slashipam_web", "test-web"), autocommit=True)
    web.execute("SELECT count(*) FROM redos_users").fetchone()
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        web.execute("INSERT INTO redos_users(guid,account_name) VALUES('u2','petrov')")
    web.close()
