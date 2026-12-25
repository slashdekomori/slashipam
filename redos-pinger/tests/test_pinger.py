import contextlib
import logging
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pinger  # noqa: E402


class FakeCursor:
    def __init__(self, rows=None, rowcount=0):
        self._rows = list(rows or [])
        self.rowcount = rowcount

    def fetchall(self):
        return list(self._rows)


class _CursorProxy:
    def __init__(self, conn):
        self.conn = conn

    def executemany(self, sql, rows):
        return self.conn.executemany(sql, rows)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeUndefinedTable(Exception):
    sqlstate = "42P01"


class FakeConn:
    def __init__(self, devices, delete_rowcount=0, missing_devices=False):
        self.devices = devices
        self.delete_rowcount = delete_rowcount
        self.missing_devices = missing_devices
        self.executed = []
        self.executemany_calls = []
        self.transaction_entered = 0
        self.closed = False
        self.autocommit = False

    def execute(self, sql, params=None):
        self.executed.append((sql, params))
        if sql == pinger.CREATE_TABLE_SQL:
            return FakeCursor()
        if sql == pinger.SELECT_DEVICES_SQL:
            if self.missing_devices:
                raise FakeUndefinedTable('relation "redos_devices" does not exist')
            return FakeCursor(self.devices)
        if sql == pinger.DELETE_STALE_SQL:
            return FakeCursor(rowcount=self.delete_rowcount)
        return FakeCursor()

    def executemany(self, sql, rows):
        rows = list(rows)
        self.executemany_calls.append((sql, rows))
        return FakeCursor(rowcount=len(rows))

    def cursor(self):
        return _CursorProxy(self)

    @contextlib.contextmanager
    def transaction(self):
        self.transaction_entered += 1
        yield

    def close(self):
        self.closed = True


def make_config(**overrides):
    values = {
        "database_url": "postgresql://user:pass@db/redos",
        "interval_seconds": 60.0,
        "timeout_seconds": 1.0,
        "concurrency": 4,
    }
    values.update(overrides)
    return pinger.Config(**values)


def test_load_config_defaults_and_overrides():
    cfg = pinger.load_config({"DATABASE_URL": " postgresql://db/redos "})
    assert cfg.database_url == "postgresql://db/redos"
    assert cfg.interval_seconds == 60.0
    assert cfg.timeout_seconds == 1.0
    assert cfg.concurrency == 64

    cfg = pinger.load_config({
        "DATABASE_URL": "postgresql://db/redos",
        "PING_INTERVAL_SECONDS": "15",
        "PING_TIMEOUT_SECONDS": "2.5",
        "PING_CONCURRENCY": "8",
    })
    assert cfg.interval_seconds == 15.0
    assert cfg.timeout_seconds == 2.5
    assert cfg.concurrency == 8


def test_load_config_requires_database_url():
    with pytest.raises(ValueError):
        pinger.load_config({})
    with pytest.raises(ValueError):
        pinger.load_config({"DATABASE_URL": "   "})


@pytest.mark.parametrize("env", [
    {"DATABASE_URL": "x", "PING_INTERVAL_SECONDS": "0"},
    {"DATABASE_URL": "x", "PING_TIMEOUT_SECONDS": "-1"},
    {"DATABASE_URL": "x", "PING_TIMEOUT_SECONDS": "abc"},
    {"DATABASE_URL": "x", "PING_CONCURRENCY": "0"},
    {"DATABASE_URL": "x", "PING_CONCURRENCY": "2.5"},
])
def test_load_config_rejects_invalid_values(env):
    with pytest.raises(ValueError):
        pinger.load_config(env)


def test_ping_command_uses_ceil_timeout():
    assert pinger.ping_command("10.0.0.1", 1) == [
        "ping", "-n", "-c", "1", "-W", "1", "10.0.0.1",
    ]
    assert pinger.ping_command("10.0.0.2", 1.1) == [
        "ping", "-n", "-c", "1", "-W", "2", "10.0.0.2",
    ]
    assert pinger.ping_command("10.0.0.3", 0.2) == [
        "ping", "-n", "-c", "1", "-W", "1", "10.0.0.3",
    ]


def test_parse_ping_result_only_accepts_exit_zero():
    assert pinger.parse_ping_result(0, "64 bytes from 10.0.0.1") is True
    assert pinger.parse_ping_result(1, "100% packet loss") is False
    assert pinger.parse_ping_result(2, "") is False


def test_ping_ip_handles_success_failure_timeout_and_os_error():
    seen = []

    def runner(cmd, **kwargs):
        seen.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, 0, "64 bytes from", "")

    assert pinger.ping_ip("10.0.0.1", 1, runner=runner) is True
    assert seen[0][0] == ["ping", "-n", "-c", "1", "-W", "1", "10.0.0.1"]
    assert seen[0][1]["capture_output"] is True
    assert seen[0][1]["timeout"] == 2.0

    def fail_runner(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, "", "unreachable")

    assert pinger.ping_ip("10.0.0.1", 1, runner=fail_runner) is False

    def timeout_runner(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 1))

    assert pinger.ping_ip("10.0.0.1", 1, runner=timeout_runner) is False

    def os_error_runner(cmd, **kwargs):
        raise FileNotFoundError("ping missing")

    assert pinger.ping_ip("10.0.0.1", 1, runner=os_error_runner) is False


def test_clean_devices_filters_invalid_and_duplicate_rows():
    devices = pinger.clean_devices([
        ("pc1.lan", " 10.0.0.1 "),
        ("pc2.lan", "2001:db8::1"),
        ("pc3.lan", "not-an-ip"),
        ("pc1.lan", "10.0.0.9"),
        ("pc4.lan", ""),
        ("", "10.0.0.4"),
    ])
    assert devices == [{"dns_name": "pc1.lan", "ip": "10.0.0.1"}]


def test_ping_all_collects_results_concurrently_and_swallows_errors():
    devices = [
        {"dns_name": "pc1.lan", "ip": "10.0.0.1"},
        {"dns_name": "pc2.lan", "ip": "10.0.0.2"},
        {"dns_name": "pc3.lan", "ip": "10.0.0.3"},
    ]
    calls = []

    def fake_ping(ip, timeout):
        calls.append((ip, timeout))
        if ip == "10.0.0.2":
            return True
        if ip == "10.0.0.3":
            raise RuntimeError("boom")
        return False

    assert pinger.ping_all(devices, 1.5, 2, ping_fn=fake_ping) == {
        "pc1.lan": False,
        "pc2.lan": True,
        "pc3.lan": False,
    }
    assert sorted(calls) == sorted([
        ("10.0.0.1", 1.5),
        ("10.0.0.2", 1.5),
        ("10.0.0.3", 1.5),
    ])
    assert pinger.ping_all([], 1.0, 4) == {}


def test_build_upsert_rows_sets_last_ok_only_on_success():
    checked = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)
    devices = [
        {"dns_name": "pc1.lan", "ip": "10.0.0.1"},
        {"dns_name": "pc2.lan", "ip": "10.0.0.2"},
    ]
    rows = pinger.build_upsert_rows(devices, {"pc1.lan": True, "pc2.lan": False}, checked)
    assert rows == [
        ("pc1.lan", "10.0.0.1", checked, checked),
        ("pc2.lan", "10.0.0.2", checked, None),
    ]


def test_upsert_sql_preserves_previous_last_ok_on_failure():
    assert "COALESCE(EXCLUDED.last_ok_at, redos_reachability.last_ok_at)" in pinger.UPSERT_SQL
    assert "last_checked_at = EXCLUDED.last_checked_at" in pinger.UPSERT_SQL
    assert "ON CONFLICT (dns_name) DO UPDATE" in pinger.UPSERT_SQL
    assert "NOT EXISTS" in pinger.DELETE_STALE_SQL
    assert "redos_devices" in pinger.DELETE_STALE_SQL


def test_run_cycle_upserts_results_and_removes_stale_rows(caplog):
    now = datetime(2026, 12, 25, 12, 30, tzinfo=timezone.utc)
    conn = FakeConn(
        devices=[
            ("pc1.lan", "10.0.0.1"),
            ("pc2.lan", "10.0.0.2"),
            ("bad.lan", "not-an-ip"),
        ],
        delete_rowcount=3,
    )
    pinged = []

    def fake_ping(ip, timeout):
        pinged.append(ip)
        return ip == "10.0.0.1"

    caplog.set_level(logging.INFO, logger="redos-pinger")
    stats = pinger.run_cycle(
        make_config(),
        connect_fn=lambda url: conn,
        now_fn=lambda: now,
        ping_fn=fake_ping,
    )

    assert stats == {
        "missing_table": False,
        "devices": 2,
        "ok": 1,
        "failed": 1,
        "skipped": 1,
        "removed": 3,
    }
    assert pinged == ["10.0.0.1", "10.0.0.2"]
    create_sqls = [sql for sql, _ in conn.executed if sql == pinger.CREATE_TABLE_SQL]
    assert len(create_sqls) == 1
    assert conn.transaction_entered == 1
    assert len(conn.executemany_calls) == 1
    assert conn.executemany_calls[0] == (
        pinger.UPSERT_SQL,
        [
            ("pc1.lan", "10.0.0.1", now, now),
            ("pc2.lan", "10.0.0.2", now, None),
        ],
    )
    assert any(sql == pinger.DELETE_STALE_SQL for sql, _ in conn.executed)
    assert conn.closed is True

    info_records = [r for r in caplog.records if r.levelno == logging.INFO]
    assert len(info_records) == 1
    message = info_records[0].getMessage()
    assert "devices=2" in message
    assert "ok=1" in message
    assert "failed=1" in message
    assert "stale_removed=3" in message
    assert not any("ping failed" in r.getMessage() for r in info_records)


def test_run_cycle_missing_devices_table_is_graceful(caplog):
    conn = FakeConn(devices=[], missing_devices=True)
    caplog.set_level(logging.WARNING, logger="redos-pinger")

    stats = pinger.run_cycle(make_config(), connect_fn=lambda url: conn)

    assert stats["missing_table"] is True
    assert stats["devices"] == 0
    assert conn.executemany_calls == []
    assert any(sql == pinger.CREATE_TABLE_SQL for sql, _ in conn.executed)
    assert not any(sql == pinger.DELETE_STALE_SQL for sql, _ in conn.executed)
    assert any("redos_devices table missing" in r.getMessage() for r in caplog.records)
    assert conn.closed is True


def test_run_cycle_no_devices_still_cleans_stale_rows():
    now = datetime(2026, 12, 25, 12, 30, tzinfo=timezone.utc)
    conn = FakeConn(devices=[], delete_rowcount=2)
    stats = pinger.run_cycle(
        make_config(),
        connect_fn=lambda url: conn,
        now_fn=lambda: now,
    )
    assert stats == {
        "missing_table": False,
        "devices": 0,
        "ok": 0,
        "failed": 0,
        "skipped": 0,
        "removed": 2,
    }
    assert conn.executemany_calls == []
    assert any(sql == pinger.DELETE_STALE_SQL for sql, _ in conn.executed)


def test_run_forever_logs_errors_and_continues(caplog):
    class StopLoop(Exception):
        pass

    calls = []
    sleeps = []

    def cycle(cfg):
        calls.append(cfg)
        raise RuntimeError("db down")

    def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) >= 2:
            raise StopLoop()

    caplog.set_level(logging.ERROR, logger="redos-pinger")
    cfg = make_config(interval_seconds=60.0)
    with pytest.raises(StopLoop):
        pinger.run_forever(
            cfg,
            cycle_fn=cycle,
            sleep_fn=sleep,
            monotonic_fn=lambda: 100.0,
        )

    assert len(calls) == 2
    assert sleeps == [60.0, 60.0]
    assert any("cycle failed" in r.getMessage() for r in caplog.records)
