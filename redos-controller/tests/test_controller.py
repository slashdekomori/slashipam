import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import controller  # noqa: E402

NOW = datetime(2026, 12, 25, 12, 0, 0, tzinfo=timezone.utc)
DESIRED = "0.2.0"


def device(dns="pc1.lan", ip="10.0.0.1"):
    return {"dns_name": dns, "ip": ip}


def test_pingable_without_heartbeat_is_candidate():
    candidates = controller.decide_deployments(
        [device()],
        reports_by_host={},
        heartbeats_by_machine={},
        pingable={"pc1.lan": True},
        desired_version=DESIRED,
        now=NOW,
    )
    assert [c["dns_name"] for c in candidates] == ["pc1.lan"]
    assert candidates[0]["reason"] == "missing/stale heartbeat"


def test_alive_up_to_date_is_skipped():
    candidates = controller.decide_deployments(
        [device()],
        reports_by_host={
            "pc1.lan": {"machine_id": "m1", "agent_version": DESIRED}
        },
        heartbeats_by_machine={"m1": NOW - timedelta(seconds=30)},
        pingable={"pc1.lan": True},
        desired_version=DESIRED,
        now=NOW,
    )
    assert candidates == []


def test_alive_outdated_is_candidate():
    candidates = controller.decide_deployments(
        [device()],
        reports_by_host={
            "pc1.lan": {"machine_id": "m1", "agent_version": "0.1.0"}
        },
        heartbeats_by_machine={"m1": NOW - timedelta(seconds=30)},
        pingable={"pc1.lan": True},
        desired_version=DESIRED,
        now=NOW,
    )
    assert len(candidates) == 1
    assert candidates[0]["dns_name"] == "pc1.lan"
    assert candidates[0]["reason"] == "outdated version 0.1.0 -> 0.2.0"


def test_stale_heartbeat_is_candidate():
    candidates = controller.decide_deployments(
        [device()],
        reports_by_host={
            "pc1.lan": {"machine_id": "m1", "agent_version": DESIRED}
        },
        heartbeats_by_machine={"m1": NOW - timedelta(seconds=91)},
        pingable={"pc1.lan": True},
        desired_version=DESIRED,
        now=NOW,
    )
    assert len(candidates) == 1
    assert candidates[0]["reason"] == "missing/stale heartbeat"


def test_non_pingable_is_skipped():
    candidates = controller.decide_deployments(
        [device(), device("pc2.lan", "10.0.0.2")],
        reports_by_host={
            "pc2.lan": {"machine_id": "m2", "agent_version": "0.1.0"}
        },
        heartbeats_by_machine={"m2": NOW - timedelta(seconds=10)},
        pingable={"pc1.lan": False, "pc2.lan": True},
        desired_version=DESIRED,
        now=NOW,
    )
    assert [c["dns_name"] for c in candidates] == ["pc2.lan"]


def test_hostname_matching_is_normalized():
    candidates = controller.decide_deployments(
        [device("PC1.LAN.")],
        reports_by_host={
            "pc1.lan": {"machine_id": "m1", "agent_version": DESIRED}
        },
        heartbeats_by_machine={"m1": NOW - timedelta(seconds=10)},
        pingable={"PC1.LAN.": True},
        desired_version=DESIRED,
        now=NOW,
    )
    assert candidates == []


def test_read_desired_version_from_file(tmp_path):
    p = tmp_path / "VERSION"
    p.write_text("  1.2.3 \n", encoding="utf-8")
    assert controller.read_desired_version(p) == "1.2.3"


def test_read_desired_version_repo_file():
    expected = (ROOT.parent / "redos-agent" / "VERSION").read_text(encoding="utf-8").strip()
    assert controller.read_desired_version() == expected


def test_read_desired_version_rejects_empty_and_missing(tmp_path):
    empty = tmp_path / "EMPTY"
    empty.write_text("\n", encoding="utf-8")
    with pytest.raises(ValueError):
        controller.read_desired_version(empty)
    with pytest.raises(FileNotFoundError):
        controller.read_desired_version(tmp_path / "missing")


def test_parse_deploy_only():
    assert controller.parse_deploy_only(None) is None
    assert controller.parse_deploy_only("") is None
    assert controller.parse_deploy_only("PC1.lan, pc2.lan.") == frozenset(
        {"pc1.lan", "pc2.lan"}
    )


def test_parse_deploy_exclude():
    assert controller.parse_deploy_exclude(None) == ()
    assert controller.parse_deploy_exclude("  ") == ()
    assert controller.parse_deploy_exclude("10.210.10.*, 10.150.170.0/24 pc.bad.lan") == (
        "10.210.10.*", "10.150.170.0/24", "pc.bad.lan"
    )


def test_is_excluded_matches_wildcards_cidr_exact_and_hostnames():
    patterns = ("10.210.10.*", "10.150.170.0/24", "pc-special.lan")
    assert controller.is_excluded({"dns_name": "a.lan", "ip": "10.210.10.170"}, patterns)
    assert controller.is_excluded({"dns_name": "b.lan", "ip": "10.150.170.12"}, patterns)
    assert controller.is_excluded({"dns_name": "PC-SPECIAL.LAN.", "ip": "10.0.0.9"}, patterns)
    assert not controller.is_excluded({"dns_name": "c.lan", "ip": "10.148.170.12"}, patterns)
    assert not controller.is_excluded({"dns_name": "10.150.171.1", "ip": ""}, patterns)


def test_load_config_reads_deploy_exclude():
    env = {
        "DATABASE_URL": "postgresql://x/y",
        "GATEWAY_URL": "https://gw",
        "AGENT_TOKEN": "tok",
        "REDOS_SSH_PASSWORD": "pw",
        "DEPLOY_EXCLUDE": "10.210.10.*,10.150.170.*",
    }
    cfg = controller.load_config(env)
    assert cfg.deploy_exclude == ("10.210.10.*", "10.150.170.*")
