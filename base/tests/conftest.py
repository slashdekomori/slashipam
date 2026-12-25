import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict, make_conninfo

ADMIN_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:5432/postgres")


@pytest.fixture
def api(monkeypatch):
    name = "test_" + uuid.uuid4().hex[:12]
    params = conninfo_to_dict(ADMIN_URL)
    admin = psycopg.connect(make_conninfo(**{**params, "dbname": "postgres"}), autocommit=True)
    admin.execute(f'CREATE DATABASE "{name}"')
    monkeypatch.setenv("DATABASE_URL", make_conninfo(**{**params, "dbname": name}))
    try:
        from app import db, main
        db.migrate()
        yield TestClient(main.app)
    finally:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        admin.close()
