import base64, binascii, csv, hmac, io, ipaddress, json, os, re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
import psycopg
from pydantic import BaseModel, Field, field_validator, model_validator

from . import db


@asynccontextmanager
async def lifespan(_):
    yield


app = FastAPI(title="Minimal IPAM", version="0.1.0", lifespan=lifespan)

@app.middleware("http")
async def basic_auth(request: Request, call_next):
    expected_user = os.environ.get("SLASIPAM_USER", "")
    expected_password = os.environ.get("SLASIPAM_PASSWORD", "")
    if not expected_user or not expected_password:
        return Response("authentication is not configured", status_code=503, media_type="text/plain")
    header = request.headers.get("authorization", "")
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() == "basic" and encoded:
        try:
            decoded = base64.b64decode(encoded, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            decoded = ""
        user, sep, password = decoded.partition(":")
        if sep and hmac.compare_digest(user.encode(), expected_user.encode()) and hmac.compare_digest(password.encode(), expected_password.encode()):
            return await call_next(request)
    return Response(
        "authentication required",
        status_code=401,
        media_type="text/plain",
        headers={"WWW-Authenticate": 'Basic realm="slashipam", charset="UTF-8"'},
    )

# ---------- helpers ----------
def now(dt=None):
    return dt or datetime.now(timezone.utc)

def conn_dep():
    c = db.connect()
    try:
        yield c
    finally:
        c.close()

DB = Depends(conn_dep)

def err(code, msg):
    raise HTTPException(code, msg)

def norm_ip(s):
    try:
        return str(ipaddress.IPv4Address(s.strip()))
    except ValueError:
        err(422, f"Invalid IPv4 address: {s}")

def ipkey(ip):
    return int(ipaddress.IPv4Address(ip))

def norm_mac(m):
    return (m or "").strip().lower().replace("-", ":")

def subnet_dict(r):
    d = dict(r)
    d["exclude"] = json.loads(d["exclude"])
    d["scan_enabled"] = bool(d["scan_enabled"])
    return d

def get_subnet(c, sid):
    r = c.execute("SELECT * FROM subnets WHERE id=%s", (sid,)).fetchone()
    if not r:
        err(404, "Subnet not found")
    return subnet_dict(r)

def subnet_for_ip(c, ip):
    a = ipaddress.IPv4Address(ip)
    for r in c.execute("SELECT * FROM subnets"):
        if a in ipaddress.IPv4Network(r["cidr"]):
            return subnet_dict(r)
    return None

def check_claimable(sn, ip):
    a, net = ipaddress.IPv4Address(ip), ipaddress.IPv4Network(sn["cidr"])
    if net.prefixlen < 31 and a in (net.network_address, net.broadcast_address):
        err(422, f"{ip} is the network or broadcast address")

def prune_sightings_in(c, cidr, inside=True):
    net = ipaddress.IPv4Network(cidr)
    ips = [r["ip"] for r in c.execute("SELECT DISTINCT ip FROM sightings")
           if (ipaddress.IPv4Address(r["ip"]) in net) == inside]
    with c.cursor() as cur:
        cur.executemany("DELETE FROM sightings WHERE ip=%s", [(ip,) for ip in ips])

def host_count(net):
    return net.num_addresses - 2 if net.prefixlen < 31 else net.num_addresses

ADDR_SQL = """SELECT a.ip, a.subnet_id, a.device_id, a.notes, a.created_at, d.name AS device_name,
  (SELECT MAX(last_seen) FROM sightings s WHERE s.ip=a.ip) AS last_seen,
  (SELECT string_agg(mac, ',') FROM sightings s WHERE s.ip=a.ip AND s.mac<>'') AS macs
  FROM addresses a LEFT JOIN devices d ON d.id=a.device_id"""

def addr_rows(c, where="", args=()):
    rows = [dict(r) for r in c.execute(ADDR_SQL + where, args)]
    rows.sort(key=lambda r: ipkey(r["ip"]))
    return rows

def device_full(c, row):
    d = dict(row)
    d["addresses"] = addr_rows(c, " WHERE a.device_id=%s", (d["id"],))
    seen = [a["last_seen"] for a in d["addresses"] if a["last_seen"]]
    d["last_seen"] = max(seen) if seen else None
    return d

def like(q):
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

# ---------- models ----------
class SubnetIn(BaseModel):
    cidr: str
    name: str = Field(min_length=1)
    interface: str = ""
    mode: Literal["l2", "routed"] = "l2"
    exclude: list[str] = []
    scan_enabled: bool = True
    scan_interval_minutes: int = Field(default=5, ge=1)
    notes: str = ""

    @field_validator("cidr")
    @classmethod
    def _cidr(cls, v):
        try:
            return str(ipaddress.IPv4Network(v.strip(), strict=False))
        except ValueError:
            raise ValueError(f"Invalid IPv4 CIDR: {v}")

    @field_validator("exclude")
    @classmethod
    def _excl(cls, v):
        return sorted({str(ipaddress.IPv4Address(x.strip())) for x in v}, key=ipkey)


class DeviceIn(BaseModel):
    name: str = Field(min_length=1)
    notes: str = ""

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        v = v.strip()
        if not v:
            raise ValueError("Device name must not be blank")
        return v


class ClaimIn(BaseModel):
    ip: str
    device_id: Optional[int] = None
    new_device: Optional[DeviceIn] = None
    notes: str = ""

    @model_validator(mode="after")
    def _one(self):
        if self.device_id is not None and self.new_device is not None:
            raise ValueError("Give device_id or new_device, not both")
        return self


class AddressPatch(BaseModel):
    notes: Optional[str] = None
    device_id: Optional[int] = None  # send null to detach


# ---------- subnets ----------
def check_overlap(c, cidr, ignore=None):
    n = ipaddress.IPv4Network(cidr)
    for r in c.execute("SELECT id, cidr FROM subnets"):
        if r["id"] != ignore and n.overlaps(ipaddress.IPv4Network(r["cidr"])):
            err(409, f"Overlaps existing subnet {r['cidr']}")

def subnet_summary(c, s):
    net = ipaddress.IPv4Network(s["cidr"])
    s["size"] = host_count(net)
    s["claimed"] = c.execute("SELECT COUNT(*) AS n FROM addresses WHERE subnet_id=%s", (s["id"],)).fetchone()["n"]
    lr = c.execute("SELECT started_at, ok, error, host_count FROM runs WHERE subnet_id=%s ORDER BY started_at DESC LIMIT 1", (s["id"],)).fetchone()
    s["last_run"] = dict(lr) if lr else None
    return s

@app.get("/api/subnets")
def list_subnets(c=DB):
    subs = [subnet_summary(c, subnet_dict(r)) for r in c.execute("SELECT * FROM subnets")]
    return sorted(subs, key=lambda s: ipkey(s["cidr"].split("/")[0]))

@app.post("/api/subnets", status_code=201)
def create_subnet(b: SubnetIn, c=DB):
    check_overlap(c, b.cidr)
    with c.transaction():
        new_id = c.execute("INSERT INTO subnets(cidr,name,interface,mode,exclude,scan_enabled,scan_interval_minutes,notes) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                           (b.cidr, b.name, b.interface, b.mode, json.dumps(b.exclude), b.scan_enabled, b.scan_interval_minutes, b.notes)).fetchone()["id"]
    return subnet_summary(c, get_subnet(c, new_id))

@app.get("/api/subnets/{sid}")
def read_subnet(sid: int, c=DB):
    return subnet_summary(c, get_subnet(c, sid))

@app.put("/api/subnets/{sid}")
def update_subnet(sid: int, b: SubnetIn, c=DB):
    get_subnet(c, sid)
    check_overlap(c, b.cidr, ignore=sid)
    net = ipaddress.IPv4Network(b.cidr)
    for r in c.execute("SELECT ip FROM addresses WHERE subnet_id=%s", (sid,)):
        if ipaddress.IPv4Address(r["ip"]) not in net:
            err(409, f"Claimed address {r['ip']} would fall outside {b.cidr}")
    with c.transaction():
        c.execute("UPDATE subnets SET cidr=%s,name=%s,interface=%s,mode=%s,exclude=%s,scan_enabled=%s,scan_interval_minutes=%s,notes=%s WHERE id=%s",
                  (b.cidr, b.name, b.interface, b.mode, json.dumps(b.exclude), b.scan_enabled, b.scan_interval_minutes, b.notes, sid))
        prune_sightings_in(c, b.cidr, inside=False)
    return subnet_summary(c, get_subnet(c, sid))

@app.delete("/api/subnets/{sid}", status_code=204)
def delete_subnet(sid: int, c=DB):
    sn = get_subnet(c, sid)
    n = c.execute("SELECT COUNT(*) AS n FROM addresses WHERE subnet_id=%s", (sid,)).fetchone()["n"]
    if n:
        err(409, f"Subnet still has {n} claimed address(es). Release them first.")
    with c.transaction():
        c.execute("DELETE FROM subnets WHERE id=%s", (sid,))
        prune_sightings_in(c, sn["cidr"])
    return Response(status_code=204)

@app.get("/api/subnets/{sid}/addresses")
def subnet_addresses(sid: int, c=DB):
    get_subnet(c, sid)
    return addr_rows(c, " WHERE a.subnet_id=%s", (sid,))

@app.get("/api/subnets/{sid}/unclaimed")
def unclaimed(sid: int, c=DB):
    sn = get_subnet(c, sid)
    net, excl = ipaddress.IPv4Network(sn["cidr"]), set(sn["exclude"])
    claimed = {r["ip"] for r in c.execute("SELECT ip FROM addresses WHERE subnet_id=%s", (sid,))}
    latest = {}
    for r in c.execute("SELECT * FROM sightings ORDER BY last_seen, ip, mac"):
        latest[r["ip"]] = r
    out = []
    for r in latest.values():
        ip = r["ip"]
        if ip in claimed or ip in excl or ipaddress.IPv4Address(ip) not in net:
            continue
        d = dict(r)
        d["suggested_device"] = None
        if d["mac"]:
            s = c.execute("""SELECT dv.id, dv.name FROM sightings s JOIN addresses a ON a.ip=s.ip
                             JOIN devices dv ON dv.id=a.device_id WHERE s.mac=%s LIMIT 1""", (d["mac"],)).fetchone()
            if s:
                d["suggested_device"] = dict(s)
        out.append(d)
    out.sort(key=lambda d: (ipkey(d["ip"]), d["mac"]))
    return out

@app.get("/api/subnets/{sid}/free")
def free(sid: int, days: int = Query(30, ge=1), limit: int = Query(50, ge=1, le=1000), c=DB):
    sn = get_subnet(c, sid)
    net, excl = ipaddress.IPv4Network(sn["cidr"]), set(sn["exclude"])
    cutoff = now(datetime.now(timezone.utc) - timedelta(days=days))
    taken = {r["ip"] for r in c.execute("SELECT ip FROM addresses")}
    seen = {r["ip"]: r["max"] for r in c.execute("SELECT ip, MAX(last_seen) AS max FROM sightings GROUP BY ip")}
    recent = {ip for ip, last in seen.items() if last >= cutoff}
    ips = []
    for h in net.hosts():
        ip = str(h)
        if ip in excl or ip in taken or ip in recent:
            continue
        ips.append({"ip": ip, "last_seen": seen.get(ip)})
        if len(ips) >= limit:
            break
    return {"label": "probably free", "days": days, "ips": ips}

@app.get("/api/subnets/{sid}/runs")
def subnet_runs(sid: int, limit: int = Query(20, ge=1, le=200), c=DB):
    get_subnet(c, sid)
    return [dict(r) for r in c.execute("SELECT * FROM runs WHERE subnet_id=%s ORDER BY started_at DESC LIMIT %s", (sid, limit))]

# ---------- devices ----------
@app.get("/api/devices")
def list_devices(q: str = "", c=DB):
    if q.strip():
        p, pm = like(q.strip()), like(norm_mac(q))
        rows = c.execute("""SELECT * FROM devices d WHERE d.name ILIKE %(p)s ESCAPE '\' OR d.notes ILIKE %(p)s ESCAPE '\'
            OR EXISTS(SELECT 1 FROM addresses a WHERE a.device_id=d.id AND (a.ip ILIKE %(p)s ESCAPE '\' OR a.notes ILIKE %(p)s ESCAPE '\'
              OR EXISTS(SELECT 1 FROM sightings s WHERE s.ip=a.ip AND s.mac ILIKE %(pm)s ESCAPE '\'))) ORDER BY lower(d.name)""",
            {"p": p, "pm": pm}).fetchall()
    else:
        rows = c.execute("SELECT * FROM devices ORDER BY lower(name)").fetchall()
    return [device_full(c, r) for r in rows]

@app.post("/api/devices", status_code=201)
def create_device(b: DeviceIn, c=DB):
    with c.transaction():
        new_id = c.execute("INSERT INTO devices(name,notes) VALUES(%s,%s) RETURNING id", (b.name, b.notes)).fetchone()["id"]
    return device_full(c, c.execute("SELECT * FROM devices WHERE id=%s", (new_id,)).fetchone())

def get_device(c, did):
    r = c.execute("SELECT * FROM devices WHERE id=%s", (did,)).fetchone()
    if not r:
        err(404, "Device not found")
    return r

@app.get("/api/devices/{did}")
def read_device(did: int, c=DB):
    return device_full(c, get_device(c, did))

@app.put("/api/devices/{did}")
def update_device(did: int, b: DeviceIn, c=DB):
    get_device(c, did)
    with c.transaction():
        c.execute("UPDATE devices SET name=%s, notes=%s WHERE id=%s", (b.name, b.notes, did))
    return device_full(c, get_device(c, did))

@app.delete("/api/devices/{did}", status_code=204)
def delete_device(did: int, c=DB):
    get_device(c, did)
    n = c.execute("SELECT COUNT(*) AS n FROM addresses WHERE device_id=%s", (did,)).fetchone()["n"]
    if n:  # the one rule: blocked while it still has addresses
        err(409, f"Device still has {n} address(es). Move or release them first.")
    with c.transaction():
        c.execute("DELETE FROM devices WHERE id=%s", (did,))
    return Response(status_code=204)

# ---------- addresses ----------
@app.post("/api/addresses", status_code=201)
def claim(b: ClaimIn, c=DB):
    ip = norm_ip(b.ip)
    sn = subnet_for_ip(c, ip)
    if not sn:
        err(422, f"{ip} is not inside any subnet")
    check_claimable(sn, ip)
    if b.device_id is not None:
        get_device(c, b.device_id)
    try:
        with c.transaction():
            did = b.device_id
            if b.new_device:
                did = c.execute("INSERT INTO devices(name,notes) VALUES(%s,%s) RETURNING id",
                                (b.new_device.name, b.new_device.notes)).fetchone()["id"]
            c.execute("INSERT INTO addresses(ip,subnet_id,device_id,notes,created_at) VALUES(%s,%s,%s,%s,%s)",
                      (ip, sn["id"], did, b.notes, now()))
    except psycopg.errors.UniqueViolation:
        err(409, f"{ip} is already claimed")
    return addr_rows(c, " WHERE a.ip=%s", (ip,))[0]

@app.patch("/api/addresses/{ip}")
def patch_address(ip: str, b: AddressPatch, c=DB):
    ip = norm_ip(ip)
    if not c.execute("SELECT 1 FROM addresses WHERE ip=%s", (ip,)).fetchone():
        err(404, "Address not claimed")
    with c.transaction():
        if b.notes is not None:
            c.execute("UPDATE addresses SET notes=%s WHERE ip=%s", (b.notes, ip))
        if "device_id" in b.model_fields_set:
            if b.device_id is not None:
                get_device(c, b.device_id)
            c.execute("UPDATE addresses SET device_id=%s WHERE ip=%s", (b.device_id, ip))
    return addr_rows(c, " WHERE a.ip=%s", (ip,))[0]

@app.delete("/api/addresses/{ip}", status_code=204)
def release(ip: str, c=DB):
    ip = norm_ip(ip)
    cur = c.execute("DELETE FROM addresses WHERE ip=%s", (ip,))
    if not cur.rowcount:
        err(404, "Address not claimed")
    return Response(status_code=204)

# ---------- redos ----------
REDOS_ALIVE_WINDOW = timedelta(seconds=90)
REDOS_PING_TTL_DEFAULT = 180

def table_exists(c, name):
    return bool(c.execute("SELECT 1 FROM information_schema.tables WHERE table_schema=current_schema() AND table_name=%s",
                          (name,)).fetchone())

def norm_hostname(h):
    return (h or "").strip().lower().rstrip(".")

def redos_ping_ttl():
    try:
        return max(0, int(os.environ.get("REDOS_PING_TTL_SECONDS", REDOS_PING_TTL_DEFAULT)))
    except (TypeError, ValueError):
        return REDOS_PING_TTL_DEFAULT

def norm_os_version(v):
    v = v or ""
    m = re.search(r"\d+(?:\.\d+)*", v)
    return m.group(0) if m else v

def parse_disk_serials(value):
    if not value:
        return []
    try:
        data = json.loads(value)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    out = []
    for item in data:
        if isinstance(item, dict):
            name = str(item.get("name") or "").strip()
            serial = str(item.get("serial") or "").strip()
            if serial:
                out.append({"name": name, "serial": serial})
        elif isinstance(item, str) and item.strip():
            out.append({"name": "", "serial": item.strip()})
    return out

def norm_login(value):
    s = (value or "").strip()
    if "\\" in s:
        s = s.rsplit("\\", 1)[-1]
    if "@" in s:
        s = s.split("@", 1)[0]
    return s.strip().lower()

def parse_user_logins(value):
    if not value:
        return []
    try:
        data = json.loads(value)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    out, seen = [], set()
    for item in data:
        login = str(item.get("user") or item.get("login") or "").strip() if isinstance(item, dict) else str(item).strip()
        key = norm_login(login)
        if login and key not in seen:
            seen.add(key)
            out.append(login)
    return out

def parse_login_history(value):
    if not value:
        return []
    try:
        data = json.loads(value)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    out, seen, _ = [], set(), set()
    for item in data:
        if isinstance(item, dict):
            login = str(item.get("user") or item.get("login") or "").strip()
            at = str(item.get("at") or "").strip()
        else:
            login, at = str(item).strip(), ""
        key = norm_login(login)
        if login and key not in seen:
            seen.add(key)
            out.append({"login": login, "at": at})
    return out[:10]

@app.get("/api/redos")
def list_redos(c=DB):
    if not table_exists(c, "redos_devices"):
        return []
    devices = [dict(r) for r in c.execute("SELECT dns_name, ip FROM redos_devices ORDER BY lower(dns_name)")]

    user_names = {}
    if table_exists(c, "redos_users"):
        for u in c.execute("SELECT account_name, display_name, upn FROM redos_users"):
            display = (u["display_name"] or "").strip()
            if not display:
                continue
            for value in (u["account_name"], u["upn"]):
                key = norm_login(value)
                if key and key not in user_names:
                    user_names[key] = display

    def public_user(login, at=None):
        row = {"login": login, "name": user_names.get(norm_login(login), "")}
        if at is not None:
            row["at"] = at
        return row

    reports_by_host = {}
    if table_exists(c, "redos_reports"):
        for r in c.execute("SELECT DISTINCT ON (machine_id) * FROM redos_reports ORDER BY machine_id, id DESC"):
            host = norm_hostname(r["hostname"])
            if not host:
                continue
            prev = reports_by_host.get(host)
            if prev is None or r["id"] > prev["id"]:
                reports_by_host[host] = dict(r)

    last_heartbeat = {}
    if table_exists(c, "redos_heartbeats"):
        for r in c.execute("SELECT machine_id, MAX(received_at) AS last_hb FROM redos_heartbeats GROUP BY machine_id"):
            last_heartbeat[r["machine_id"]] = r["last_hb"]

    reachability = {}
    if table_exists(c, "redos_reachability"):
        for r in c.execute("SELECT dns_name, last_checked_at, last_ok_at FROM redos_reachability"):
            reachability[r["dns_name"]] = dict(r)

    machines_per_ip = {}
    for rep in reports_by_host.values():
        rip = (rep["ip"] or "").strip()
        if rip:
            machines_per_ip.setdefault(rip, set()).add(rep["machine_id"])

    nowdt = now()
    ping_ttl = timedelta(seconds=redos_ping_ttl())
    rank = {"alive": 0, "online": 1, "offline": 2}
    out = []
    for d in devices:
        rep = reports_by_host.get(norm_hostname(d["dns_name"]))
        machine_id = rep["machine_id"] if rep else None
        hb = last_heartbeat.get(machine_id) if machine_id else None
        alive = hb is not None and (nowdt - hb) <= REDOS_ALIVE_WINDOW
        reach = reachability.get(d["dns_name"])
        last_reachable = reach["last_ok_at"] if reach else None
        reachable = last_reachable is not None and (nowdt - last_reachable) <= ping_ttl
        status = "alive" if alive else ("online" if reachable else "offline")
        rip = (rep["ip"] or "").strip() if rep else ""
        conflict = bool(rep and rip and len(machines_per_ip.get(rip, set())) > 1)
        out.append({
            "dns_name": d["dns_name"],
            "ip": d["ip"],
            "hostname": rep["hostname"] if rep else "",
            "alive": alive,
            "online": reachable,
            "status": status,
            "last_heartbeat": hb,
            "last_reachable": last_reachable,
            "os_version": norm_os_version(rep["os_version"]) if rep else "",
            "agent_version": rep["agent_version"] if rep else "",
            "note": rep["note"] if rep else "",
            "motherboard_serial": (rep.get("motherboard_serial") or "") if rep else "",
            "disk_serials": parse_disk_serials(rep.get("disk_serials")) if rep else [],
            "klnagent_status": (rep.get("klnagent_status") or "") if rep else "",
            "kesl_version": (rep.get("kesl_version") or "") if rep else "",
            "current_users": [public_user(login) for login in parse_user_logins(rep.get("current_users"))] if rep else [],
            "last_users": [public_user(e["login"], e["at"]) for e in parse_login_history(rep.get("last_users"))] if rep else [],
            "machine_id": machine_id,
            "ip_conflict": conflict,
        })
    out.sort(key=lambda r: (rank[r["status"]], (r["dns_name"] or "").lower()))
    return out

# ---------- CSV ----------
@app.get("/api/export/addresses.csv", response_class=PlainTextResponse)
def export_csv(c=DB):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ip", "device", "device_notes", "notes", "subnet", "last_seen"])
    for a in addr_rows(c):
        dn = ""
        if a["device_id"]:
            dn = c.execute("SELECT notes FROM devices WHERE id=%s", (a["device_id"],)).fetchone()["notes"]
        sub = c.execute("SELECT cidr FROM subnets WHERE id=%s", (a["subnet_id"],)).fetchone()["cidr"]
        w.writerow([a["ip"], a["device_name"] or "", dn, a["notes"], sub, a["last_seen"].isoformat() if a["last_seen"] else ""])
    return PlainTextResponse(buf.getvalue(), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="addresses.csv"'})

@app.post("/api/import/addresses.csv")
async def import_csv(request: Request, c=DB):
    text = (await request.body()).decode("utf-8-sig")
    created, skipped, errors, cache = 0, 0, [], {}
    for line, row in enumerate(csv.DictReader(io.StringIO(text)), start=2):
        try:
            ip = norm_ip(row.get("ip", ""))
            sn = subnet_for_ip(c, ip)
            if not sn:
                raise ValueError("not inside any subnet")
            check_claimable(sn, ip)
            if c.execute("SELECT 1 FROM addresses WHERE ip=%s", (ip,)).fetchone():
                skipped += 1
                continue
            name = (row.get("device") or "").strip()
            did = None
            with c.transaction():
                if name:
                    did = cache.get(name.lower())
                    if did is None:
                        r = c.execute("SELECT id FROM devices WHERE lower(name)=%s", (name.lower(),)).fetchone()
                        did = r["id"] if r else c.execute("INSERT INTO devices(name,notes) VALUES(%s,%s) RETURNING id", (name, row.get("device_notes") or "")).fetchone()["id"]
                c.execute("INSERT INTO addresses(ip,subnet_id,device_id,notes,created_at) VALUES(%s,%s,%s,%s,%s)",
                          (ip, sn["id"], did, row.get("notes") or "", now()))
            if name:
                cache[name.lower()] = did
            created += 1
        except HTTPException as e:
            errors.append({"line": line, "error": e.detail})
        except (ValueError, psycopg.Error) as e:
            errors.append({"line": line, "error": str(e)})
    return {"created": created, "skipped": skipped, "errors": errors}

# ---------- web UI ----------
for _d in (os.environ.get("WEBUI_DIR", ""), Path(__file__).resolve().parents[2] / "webui", Path(__file__).resolve().parents[1] / "webui"):
    if _d and Path(_d).is_dir():
        app.mount("/", StaticFiles(directory=str(_d), html=True), name="ui")
        break
