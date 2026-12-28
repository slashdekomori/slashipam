import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict, make_conninfo

ADMIN_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:5432/postgres")


ROLE_PASSWORDS = {
    "WEB_DB_PASSWORD": "test-web",
    "SCANNER_DB_PASSWORD": "test-scanner",
    "GATEWAY_DB_PASSWORD": "test-gateway",
    "PINGER_DB_PASSWORD": "test-pinger",
    "CONTROLLER_DB_PASSWORD": "test-controller",
    "EXPORTER_DB_PASSWORD": "test-exporter",
}


@pytest.fixture
def api(monkeypatch):
    name = "test_" + uuid.uuid4().hex[:12]
    params = conninfo_to_dict(ADMIN_URL)
    admin = psycopg.connect(make_conninfo(**{**params, "dbname": "postgres"}), autocommit=True)
    admin.execute(f'CREATE DATABASE "{name}"')
    url = make_conninfo(**{**params, "dbname": name})
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("MIGRATION_DATABASE_URL", url)
    monkeypatch.setenv("SLASIPAM_USER", "test")
    monkeypatch.setenv("SLASIPAM_PASSWORD", "test-pass")
    for k, v in ROLE_PASSWORDS.items():
        monkeypatch.setenv(k, v)
    try:
        from app import db, main
        db.migrate()
        client = TestClient(main.app)
        r = client.post("/login", data={"username": "test", "password": "test-pass"}, follow_redirects=False)
        assert r.status_code == 303
        yield client
    finally:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        admin.close()
