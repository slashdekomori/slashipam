import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict, make_conninfo

ADMIN_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:5432/postgres")


@pytest.fixture
def gateway_url(monkeypatch):
    name = "test_" + uuid.uuid4().hex[:12]
    params = conninfo_to_dict(ADMIN_URL)
    admin = psycopg.connect(make_conninfo(**{**params, "dbname": "postgres"}), autocommit=True)
    admin.execute(f'CREATE DATABASE "{name}"')
    url = make_conninfo(**{**params, "dbname": name})
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("AGENT_TOKEN", "test-token")
    try:
        from psycopg.rows import dict_row
        import gateway
        c = psycopg.connect(url, row_factory=dict_row, autocommit=True)
        gateway.ensure_schema(c)
        c.close()
        yield url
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
