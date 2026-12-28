#!/usr/bin/env python3
"""Scheduled redos-agent auto-deployer.

Every DEPLOY_INTERVAL_SECONDS it reads RedOS devices and their latest
reports/heartbeats from Postgres, pings each device, and deploys the agent
with Ansible to pingable devices that either have no fresh heartbeat or report
a different agent version than redos-agent/VERSION.
"""
from __future__ import annotations

import fnmatch
import ipaddress
import json
import logging
import math
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

log = logging.getLogger("redos-controller")

HEARTBEAT_MAX_AGE = timedelta(seconds=90)
HEARTBEAT_MAX_AGE_SECONDS = 90
SSH_COMMON_ARGS = (
    "-o ConnectTimeout=5 -o ConnectionAttempts=1 "
    "-o GSSAPIAuthentication=no -o PreferredAuthentications=password,publickey"
)


@dataclass
class Config:
    database_url: str
    agent_token: str
    redos_ssh_password: str
    gateway_url: str
    redos_ssh_user: str = "root"
    gateway_host: str = ""
    gateway_host_ip: str = ""
    deploy_interval_seconds: float = 3600.0
    deploy_on_start: bool = True
    deploy_dry_run: bool = False
    deploy_only: frozenset[str] | None = None
    deploy_exclude: tuple[str, ...] = ()
    ping_timeout_seconds: float = 1.0
    deploy_forks: int = 20


def repo_root() -> Path:
    # Repo layout mirrors the container layout: /app/redos-controller/controller.py
    return Path(__file__).resolve().parents[1]


def read_desired_version(path: os.PathLike[str] | str | None = None) -> str:
    p = Path(path) if path is not None else repo_root() / "redos-agent" / "VERSION"
    version = p.read_text(encoding="utf-8").lstrip("\ufeff").strip()
    if not version:
        raise ValueError(f"{p} is empty")
    return version


def _parse_bool(value: str | None, default: bool, name: str) -> bool:
    if value is None or value.strip() == "":
        return default
    v = value.strip().lower()
    if v in ("1", "true", "yes", "on"):
        return True
    if v in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"invalid boolean for {name}: {value!r}")


def _parse_float(value: str | None, default: float, name: str) -> float:
    if value is None or value.strip() == "":
        return default
    try:
        parsed = float(value)
    except ValueError as exc:
        raise ValueError(f"invalid number for {name}: {value!r}") from exc
    if not math.isfinite(parsed) or parsed <= 0:
        raise ValueError(f"{name} must be a positive number")
    return parsed


def _parse_int(value: str | None, default: int, name: str) -> int:
    if value is None or value.strip() == "":
        return default
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"invalid integer for {name}: {value!r}") from exc
    if parsed <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return parsed


def normalize_hostname(value: str | None) -> str:
    return (value or "").strip().lower().rstrip(".")


def parse_deploy_only(value: str | None) -> frozenset[str] | None:
    if value is None or value.strip() == "":
        return None
    names = {normalize_hostname(part) for part in value.split(",")}
    names.discard("")
    return frozenset(names) if names else None


def parse_deploy_exclude(value: str | None) -> tuple[str, ...]:
    if value is None or value.strip() == "":
        return ()
    return tuple(part for part in value.replace(",", " ").split() if part)


def _matches_pattern(value: str, pattern: str) -> bool:
    if not value or not pattern:
        return False
    if "/" in pattern:
        try:
            network = ipaddress.IPv4Network(pattern, strict=False)
        except ValueError:
            return False
        try:
            return ipaddress.IPv4Address(value) in network
        except ValueError:
            return False
    if any(ch in pattern for ch in "*?["):
        return fnmatch.fnmatchcase(value.lower(), pattern.lower())
    return value.lower() == pattern.lower()


def is_excluded(device: Mapping[str, Any], patterns: Iterable[str]) -> bool:
    ip = (device.get("ip") or "").strip()
    dns_name = normalize_hostname(device.get("dns_name"))
    for raw in patterns:
        pattern = raw.strip()
        if pattern and (_matches_pattern(ip, pattern) or _matches_pattern(dns_name, pattern)):
            return True
    return False


def load_config(env: Mapping[str, str] | None = None) -> Config:
    env = os.environ if env is None else env

    def required(name: str) -> str:
        value = env.get(name, "")
        if value.strip() == "":
            raise ValueError(f"{name} is required")
        return value

    database_url = required("DATABASE_URL").strip()
    gateway_url = required("GATEWAY_URL").strip()
    agent_token = required("AGENT_TOKEN")
    ssh_password = required("REDOS_SSH_PASSWORD")

    ssh_user = env.get("REDOS_SSH_USER", "").strip() or "root"

    return Config(
        database_url=database_url,
        agent_token=agent_token,
        redos_ssh_password=ssh_password,
        gateway_url=gateway_url,
        redos_ssh_user=ssh_user,
        gateway_host=env.get("GATEWAY_HOST", "").strip(),
        gateway_host_ip=env.get("GATEWAY_HOST_IP", "").strip(),
        deploy_interval_seconds=_parse_float(
            env.get("DEPLOY_INTERVAL_SECONDS"), 3600.0, "DEPLOY_INTERVAL_SECONDS"
        ),
        deploy_on_start=_parse_bool(
            env.get("DEPLOY_ON_START"), True, "DEPLOY_ON_START"
        ),
        deploy_dry_run=_parse_bool(
            env.get("DEPLOY_DRY_RUN"), False, "DEPLOY_DRY_RUN"
        ),
        deploy_only=parse_deploy_only(env.get("DEPLOY_ONLY")),
        deploy_exclude=parse_deploy_exclude(env.get("DEPLOY_EXCLUDE")),
        ping_timeout_seconds=_parse_float(
            env.get("PING_TIMEOUT_SECONDS"), 1.0, "PING_TIMEOUT_SECONDS"
        ),
        deploy_forks=_parse_int(env.get("DEPLOY_FORKS"), 20, "DEPLOY_FORKS"),
    )


# ---------- database ----------
def _connect(database_url: str):
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(
        database_url, row_factory=dict_row, connect_timeout=10
    )


def _table_exists(conn, name: str) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_schema=current_schema() AND table_name=%s",
            (name,),
        ).fetchone()
    )


def load_devices(conn) -> list[dict[str, Any]]:
    if not _table_exists(conn, "redos_devices"):
        return []
    rows = conn.execute(
        "SELECT dns_name, COALESCE(ip, '') AS ip "
        "FROM redos_devices ORDER BY lower(dns_name)"
    ).fetchall()
    return [dict(r) for r in rows]


def load_reports(conn) -> dict[str, dict[str, Any]]:
    """Latest report per normalized hostname, matching the API rule."""
    if not _table_exists(conn, "redos_reports"):
        return {}
    reports: dict[str, dict[str, Any]] = {}
    rows = conn.execute(
        "SELECT DISTINCT ON (machine_id) id, machine_id, hostname, agent_version "
        "FROM redos_reports ORDER BY machine_id, id DESC"
    ).fetchall()
    for row in rows:
        host = normalize_hostname(row["hostname"])
        if not host:
            continue
        prev = reports.get(host)
        if prev is None or row["id"] > prev["id"]:
            reports[host] = dict(row)
    return reports


def load_heartbeats(conn) -> dict[str, datetime]:
    if not _table_exists(conn, "redos_heartbeats"):
        return {}
    rows = conn.execute(
        "SELECT machine_id, MAX(received_at) AS last_hb "
        "FROM redos_heartbeats GROUP BY machine_id"
    ).fetchall()
    return {r["machine_id"]: r["last_hb"] for r in rows if r["machine_id"]}


# ---------- decision ----------
def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def is_alive(
    last_heartbeat: datetime | None,
    now: datetime,
    max_age: timedelta = HEARTBEAT_MAX_AGE,
) -> bool:
    hb = _aware(last_heartbeat)
    if hb is None:
        return False
    current = _aware(now)
    assert current is not None
    return (current - hb) <= max_age


def decide_deployments(
    devices: Iterable[Mapping[str, Any]],
    reports_by_host: Mapping[str, Mapping[str, Any]],
    heartbeats_by_machine: Mapping[str, datetime | None],
    pingable: Mapping[str, bool] | Iterable[str],
    desired_version: str,
    now: datetime,
) -> list[dict[str, str]]:
    """Return pingable devices that need a deploy, with a reason."""
    normalized_reports = {
        normalize_hostname(host): rep for host, rep in reports_by_host.items()
    }
    pingable_map = pingable if isinstance(pingable, Mapping) else None
    pingable_set = frozenset(pingable) if pingable_map is None else None

    candidates: list[dict[str, str]] = []
    for device in devices:
        dns_name = (device.get("dns_name") or "").strip()
        if not dns_name:
            continue

        if pingable_map is not None:
            if not pingable_map.get(dns_name):
                continue
        elif dns_name not in pingable_set:  # type: ignore[operator]
            continue

        report = normalized_reports.get(normalize_hostname(dns_name))
        machine_id = (report.get("machine_id") or "") if report else ""
        last_hb = heartbeats_by_machine.get(machine_id) if machine_id else None
        alive = is_alive(last_hb, now)
        version = (report.get("agent_version") or "").strip() if report else ""

        if alive and version == desired_version:
            continue

        if not alive:
            reason = "missing/stale heartbeat"
        else:
            reason = f"outdated version {version or 'unknown'} -> {desired_version}"

        candidates.append(
            {
                "dns_name": dns_name,
                "ip": (device.get("ip") or "").strip(),
                "reason": reason,
                "machine_id": machine_id,
                "agent_version": version,
            }
        )
    return candidates


# ---------- pinging ----------
def ping_host(ip: str, timeout_seconds: float) -> bool:
    wait = max(1, math.ceil(float(timeout_seconds)))
    cmd = ["ping", "-n", "-c", "1", "-W", str(wait), ip]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=wait + 2,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    return proc.returncode == 0


def ping_devices(
    devices: Iterable[Mapping[str, Any]], timeout_seconds: float
) -> dict[str, bool]:
    results: dict[str, bool] = {}
    targets: list[tuple[str, str]] = []
    for device in devices:
        dns_name = (device.get("dns_name") or "").strip()
        if not dns_name:
            continue
        ip = (device.get("ip") or "").strip()
        if not ip:
            results[dns_name] = False
            continue
        targets.append((dns_name, ip))

    if not targets:
        return results

    workers = min(64, len(targets))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = {
            executor.submit(ping_host, ip, timeout_seconds): dns_name
            for dns_name, ip in targets
        }
        for future in as_completed(futures):
            dns_name = futures[future]
            try:
                results[dns_name] = bool(future.result())
            except Exception:
                results[dns_name] = False
    return results


# ---------- ansible ----------
def build_extra_vars(cfg: Config) -> dict[str, str]:
    return {
        "ansible_user": cfg.redos_ssh_user,
        "ansible_password": cfg.redos_ssh_password,
        "gateway_url": cfg.gateway_url,
        "gateway_host": cfg.gateway_host,
        "gateway_host_ip": cfg.gateway_host_ip,
        "agent_token": cfg.agent_token,
        "ansible_ssh_common_args": SSH_COMMON_ARGS,
    }


def _redact(text: str, cfg: Config) -> str:
    for secret in (cfg.agent_token, cfg.redos_ssh_password):
        if secret:
            text = text.replace(secret, "***")
    return text


def run_ansible(cfg: Config, hostnames: list[str]) -> int:
    ansible_dir = repo_root() / "ansible"
    inventory = str(ansible_dir / "inventory.py")
    playbook = str(ansible_dir / "deploy-agent.yml")

    fd, vars_path = tempfile.mkstemp(prefix="redos-controller-vars-", suffix=".json")
    try:
        os.chmod(vars_path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(build_extra_vars(cfg), f)

        cmd = [
            "ansible-playbook",
            "-i",
            inventory,
            playbook,
            "--forks",
            str(cfg.deploy_forks),
            "--limit",
            ",".join(hostnames),
            "-e",
            f"@{vars_path}",
        ]
        env = os.environ.copy()
        env["ANSIBLE_HOST_KEY_CHECKING"] = "False"
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, env=env, check=False
            )
        except OSError as exc:
            log.error("ansible-playbook could not start: %s", exc)
            return 1

        if proc.returncode != 0:
            output = "\n".join(
                part for part in (proc.stdout, proc.stderr) if part
            ).strip()
            tail = _redact(output[-2000:], cfg)
            log.error(
                "ansible-playbook failed (rc=%s) for %d host(s):\n%s",
                proc.returncode,
                len(hostnames),
                tail,
            )
        else:
            log.info(
                "ansible-playbook succeeded for %d host(s)", len(hostnames)
            )
        return proc.returncode
    finally:
        try:
            os.unlink(vars_path)
        except OSError:
            pass


# ---------- cycle ----------
def run_cycle(
    cfg: Config, desired_version: str, now: datetime | None = None
) -> dict[str, Any]:
    current = _aware(now) if now is not None else datetime.now(timezone.utc)
    assert current is not None

    with _connect(cfg.database_url) as conn:
        devices = load_devices(conn)
        reports = load_reports(conn)
        heartbeats = load_heartbeats(conn)

    candidates_for_deploy = devices
    if cfg.deploy_only is not None:
        candidates_for_deploy = [
            d
            for d in devices
            if normalize_hostname(d.get("dns_name")) in cfg.deploy_only
        ]
    selected = []
    excluded_count = 0
    for d in candidates_for_deploy:
        if is_excluded(d, cfg.deploy_exclude):
            excluded_count += 1
        else:
            selected.append(d)

    pingable = ping_devices(selected, cfg.ping_timeout_seconds)
    pingable_count = sum(1 for value in pingable.values() if value)
    candidates = decide_deployments(
        selected, reports, heartbeats, pingable, desired_version, current
    )
    up_to_date_count = pingable_count - len(candidates)

    summary = {
        "devices": len(devices),
        "selected": len(selected),
        "excluded": excluded_count,
        "pingable": pingable_count,
        "not_pingable": len(selected) - pingable_count,
        "up_to_date": up_to_date_count,
        "candidates": len(candidates),
        "dry_run": cfg.deploy_dry_run,
    }

    if candidates:
        hostnames = [c["dns_name"] for c in candidates]
        details = ", ".join(
            f"{c['dns_name']} ({c['reason']})" for c in candidates
        )
        log.info("deploy candidates (%d): %s", len(candidates), details)
        if cfg.deploy_dry_run:
            log.info("dry run enabled; not invoking ansible for %d host(s)", len(hostnames))
            summary["result"] = "dry-run"
            summary["exit_code"] = None
        else:
            rc = run_ansible(cfg, hostnames)
            summary["exit_code"] = rc
            summary["result"] = "ok" if rc == 0 else "failed"
    else:
        summary["result"] = "no-candidates"
        summary["exit_code"] = None

    log.info(
        "cycle summary: devices=%(devices)d selected=%(selected)d "
        "excluded=%(excluded)d pingable=%(pingable)d not_pingable=%(not_pingable)d "
        "up_to_date=%(up_to_date)d candidates=%(candidates)d "
        "dry_run=%(dry_run)s result=%(result)s" % summary
    )
    return summary


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        cfg = load_config()
        desired_version = read_desired_version()
    except Exception as exc:
        log.error("configuration error: %s", exc)
        return 2

    log.info(
        "starting: interval=%ss on_start=%s dry_run=%s forks=%d "
        "desired_version=%s deploy_only=%s deploy_exclude=%s",
        cfg.deploy_interval_seconds,
        cfg.deploy_on_start,
        cfg.deploy_dry_run,
        cfg.deploy_forks,
        desired_version,
        ",".join(sorted(cfg.deploy_only)) if cfg.deploy_only else "all",
        ",".join(cfg.deploy_exclude) if cfg.deploy_exclude else "none",
    )

    first_iteration = True
    try:
        while True:
            if not first_iteration or not cfg.deploy_on_start:
                log.info(
                    "sleeping %.0f seconds", cfg.deploy_interval_seconds
                )
                time.sleep(cfg.deploy_interval_seconds)
            first_iteration = False
            try:
                run_cycle(cfg, desired_version)
            except Exception:
                log.exception("cycle failed")
    except KeyboardInterrupt:
        log.info("stopping")
        return 0


if __name__ == "__main__":
    sys.exit(main())
