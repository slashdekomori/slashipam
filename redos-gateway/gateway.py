"""RedOS gateway: receives agent heartbeats and reports and stores them in PostgreSQL."""
import hmac
import json
import os
from datetime import datetime, timezone

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request
from psycopg.rows import dict_row

MAX_BODY = 64 * 1024
LIMITS = {
    "machine_id": 128,
    "hostname": 253,
    "ip": 64,
    "mac": 64,
    "os_version": 128,
    "agent_version": 64,
    "note": 4096,
    "motherboard_serial": 128,
    "disk_serials": 2048,
    "klnagent_status": 32,
    "kesl_version": 64,
    "current_users": 1024,
    "last_users": 4096,
    "pending_updates": 16,
    "security_updates": 16,
    "updates_status": 32,
    "updates_checked_at": 64,
    "last_pkg_change_at": 64,
    "kernels": 4096,
}
REPORT_FIELDS = (
    "hostname", "ip", "mac", "os_version", "agent_version", "note",
    "motherboard_serial", "disk_serials", "klnagent_status", "kesl_version",
    "current_users", "last_users",
    "pending_updates", "security_updates", "updates_status", "updates_checked_at",
    "last_pkg_change_at", "kernels",
)

def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, connect_timeout=10, autocommit=True)


app = FastAPI(title="RedOS gateway", version="0.1.0")


def check_auth(request: Request):
    expected = os.environ.get("AGENT_TOKEN", "")
    if not expected:
        raise HTTPException(503, "AGENT_TOKEN is not configured")
    header = request.headers.get("authorization", "")
    token = header[7:].strip() if header[:7].lower() == "bearer " else ""
    if not token or not hmac.compare_digest(token, expected):
        raise HTTPException(401, "invalid agent token")


async def read_payload(request: Request) -> dict:
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise HTTPException(413, "payload too large")
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "invalid JSON")
    return data if isinstance(data, dict) else {}


def clean(value) -> str:
    if value is None:
        return ""
    s = value if isinstance(value, str) else str(value)
    return s.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")


def field(data: dict, name: str) -> str:
    s = clean(data.get(name))
    return s[:LIMITS[name]]


def source_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "")[:64]


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.post("/heartbeat")
async def heartbeat(request: Request, _=Depends(check_auth)):
    data = await read_payload(request)
    src = source_ip(request)
    machine_id = field(data, "machine_id") or src
    now = datetime.now(timezone.utc)
    c = connect()
    try:
        with c.transaction():
            c.execute("INSERT INTO redos_heartbeats(machine_id,source_ip,received_at) VALUES(%s,%s,%s)",
                      (machine_id, src, now))
            c.execute("""DELETE FROM redos_heartbeats WHERE machine_id=%s AND id NOT IN
                (SELECT id FROM redos_heartbeats WHERE machine_id=%s ORDER BY id DESC LIMIT 3)""",
                      (machine_id, machine_id))
    finally:
        c.close()
    return {"status": "ok", "machine_id": machine_id}


@app.post("/report")
async def report(request: Request, _=Depends(check_auth)):
    data = await read_payload(request)
    src = source_ip(request)
    machine_id = field(data, "machine_id") or src
    values = [field(data, name) for name in REPORT_FIELDS]
    now = datetime.now(timezone.utc)
    logged = False
    columns = ",".join(REPORT_FIELDS)
    placeholders = ",".join(["%s"] * len(REPORT_FIELDS))
    c = connect()
    try:
        with c.transaction():
            prev = c.execute(
                f"SELECT {columns} FROM redos_reports "
                "WHERE machine_id=%s ORDER BY id DESC LIMIT 1", (machine_id,)).fetchone()
            if not prev or tuple(prev[name] for name in REPORT_FIELDS) != tuple(values):
                c.execute(
                    f"INSERT INTO redos_reports(machine_id,received_at,{columns}) "
                    f"VALUES(%s,%s,{placeholders})", (machine_id, now, *values))
                logged = True
    finally:
        c.close()
    return {"status": "ok", "machine_id": machine_id, "logged": logged}
