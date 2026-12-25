import os
import sys
import uuid
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict, make_conninfo

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "base"))
from app import db as base_db  # noqa: E402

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
def gateway_url(monkeypatch):
    name = "test_" + uuid.uuid4().hex[:12]
    params = conninfo_to_dict(ADMIN_URL)
    admin = psycopg.connect(make_conninfo(**{**params, "dbname": "postgres"}), autocommit=True)
    admin.execute(f'CREATE DATABASE "{name}"')
    admin_url = make_conninfo(**{**params, "dbname": name})
    monkeypatch.setenv("MIGRATION_DATABASE_URL", admin_url)
    for k, v in ROLE_PASSWORDS.items():
        monkeypatch.setenv(k, v)
    try:
        base_db.migrate()
        gateway_url = make_conninfo(**{
            **params, "dbname": name, "user": "slashipam_gateway",
            "password": ROLE_PASSWORDS["GATEWAY_DB_PASSWORD"],
        })
        monkeypatch.setenv("DATABASE_URL", gateway_url)
        monkeypatch.setenv("AGENT_TOKEN", "test-token")
        yield admin_url
    finally:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        admin.close()


@pytest.fixture
def api(gateway_url):
    import gateway
    return TestClient(gateway.app)


@pytest.fixture
def auth():
    return {"Authorization": "Bearer test-token"}
