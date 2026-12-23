import csv, io, ipaddress, json, os, sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, Optional
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator

from . import db


@asynccontextmanager
async def lifespan(_):
    db.migrate()
    yield


app = FastAPI(title="Minimal IPAM", version="0.1.0", lifespan=lifespan)

# ---------- helpers ----------
def now(dt=None):
    return (dt or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")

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
    r = c.execute("SELECT * FROM subnets WHERE id=?", (sid,)).fetchone()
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
    ips = [r[0] for r in c.execute("SELECT DISTINCT ip FROM sightings")
           if (ipaddress.IPv4Address(r[0]) in net) == inside]
    c.executemany("DELETE FROM sightings WHERE ip=?", [(ip,) for ip in ips])

def host_count(net):
    return net.num_addresses - 2 if net.prefixlen < 31 else net.num_addresses

ADDR_SQL = """SELECT a.ip, a.subnet_id, a.device_id, a.notes, a.created_at, d.name AS device_name,
  (SELECT MAX(last_seen) FROM sightings s WHERE s.ip=a.ip) AS last_seen,
  (SELECT group_concat(mac) FROM sightings s WHERE s.ip=a.ip AND s.mac<>'') AS macs
  FROM addresses a LEFT JOIN devices d ON d.id=a.device_id"""

def addr_rows(c, where="", args=()):
    rows = [dict(r) for r in c.execute(ADDR_SQL + where, args)]
    rows.sort(key=lambda r: ipkey(r["ip"]))
    return rows

def device_full(c, row):
    d = dict(row)
    d["addresses"] = addr_rows(c, " WHERE a.device_id=?", (d["id"],))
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


class HostIn(BaseModel):
    ip: str
    mac: str = ""
    vendor: str = ""


class RunIn(BaseModel):
    id: UUID
    subnet_id: int
    started_at: str
    duration_ms: int = 0
    ok: bool
    error: str = ""
    hosts: list[HostIn] = []


# ---------- subnets ----------
def check_overlap(c, cidr, ignore=None):
    n = ipaddress.IPv4Network(cidr)
    for r in c.execute("SELECT id, cidr FROM subnets"):
        if r["id"] != ignore and n.overlaps(ipaddress.IPv4Network(r["cidr"])):
            err(409, f"Overlaps existing subnet {r['cidr']}")

def subnet_summary(c, s):
    net = ipaddress.IPv4Network(s["cidr"])
    s["size"] = host_count(net)
    s["claimed"] = c.execute("SELECT COUNT(*) FROM addresses WHERE subnet_id=?", (s["id"],)).fetchone()[0]
    lr = c.execute("SELECT started_at, ok, error, host_count FROM runs WHERE subnet_id=? ORDER BY started_at DESC LIMIT 1", (s["id"],)).fetchone()
    s["last_run"] = dict(lr) if lr else None
    return s

@app.get("/api/subnets")
def list_subnets(c=DB):
    subs = [subnet_summary(c, subnet_dict(r)) for r in c.execute("SELECT * FROM subnets")]
    return sorted(subs, key=lambda s: ipkey(s["cidr"].split("/")[0]))

@app.post("/api/subnets", status_code=201)
def create_subnet(b: SubnetIn, c=DB):
    check_overlap(c, b.cidr)
    with c:
        cur = c.execute("INSERT INTO subnets(cidr,name,interface,mode,exclude,scan_enabled,notes) VALUES(?,?,?,?,?,?,?)",
                        (b.cidr, b.name, b.interface, b.mode, json.dumps(b.exclude), int(b.scan_enabled), b.notes))
    return subnet_summary(c, get_subnet(c, cur.lastrowid))

@app.get("/api/subnets/{sid}")
def read_subnet(sid: int, c=DB):
    return subnet_summary(c, get_subnet(c, sid))

@app.put("/api/subnets/{sid}")
def update_subnet(sid: int, b: SubnetIn, c=DB):
    get_subnet(c, sid)
    check_overlap(c, b.cidr, ignore=sid)
    net = ipaddress.IPv4Network(b.cidr)
    for r in c.execute("SELECT ip FROM addresses WHERE subnet_id=?", (sid,)):
        if ipaddress.IPv4Address(r["ip"]) not in net:
            err(409, f"Claimed address {r['ip']} would fall outside {b.cidr}")
    with c:
        c.execute("UPDATE subnets SET cidr=?,name=?,interface=?,mode=?,exclude=?,scan_enabled=?,notes=? WHERE id=?",
                  (b.cidr, b.name, b.interface, b.mode, json.dumps(b.exclude), int(b.scan_enabled), b.notes, sid))
        prune_sightings_in(c, b.cidr, inside=False)
    return subnet_summary(c, get_subnet(c, sid))

@app.delete("/api/subnets/{sid}", status_code=204)
def delete_subnet(sid: int, c=DB):
    sn = get_subnet(c, sid)
    n = c.execute("SELECT COUNT(*) FROM addresses WHERE subnet_id=?", (sid,)).fetchone()[0]
    if n:
        err(409, f"Subnet still has {n} claimed address(es). Release them first.")
    with c:
        c.execute("DELETE FROM subnets WHERE id=?", (sid,))
        prune_sightings_in(c, sn["cidr"])
    return Response(status_code=204)

@app.get("/api/subnets/{sid}/addresses")
def subnet_addresses(sid: int, c=DB):
    get_subnet(c, sid)
    return addr_rows(c, " WHERE a.subnet_id=?", (sid,))

@app.get("/api/subnets/{sid}/unclaimed")
def unclaimed(sid: int, c=DB):
    sn = get_subnet(c, sid)
    net, excl = ipaddress.IPv4Network(sn["cidr"]), set(sn["exclude"])
    claimed = {r[0] for r in c.execute("SELECT ip FROM addresses WHERE subnet_id=?", (sid,))}
    latest = {}
    for r in c.execute("SELECT * FROM sightings ORDER BY last_seen, rowid"):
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
                             JOIN devices dv ON dv.id=a.device_id WHERE s.mac=? LIMIT 1""", (d["mac"],)).fetchone()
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
    taken = {r[0] for r in c.execute("SELECT ip FROM addresses")}
    seen = {r[0]: r[1] for r in c.execute("SELECT ip, MAX(last_seen) FROM sightings GROUP BY ip")}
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
    return [dict(r) for r in c.execute("SELECT * FROM runs WHERE subnet_id=? ORDER BY started_at DESC LIMIT ?", (sid, limit))]

# ---------- devices ----------
@app.get("/api/devices")
def list_devices(q: str = "", c=DB):
    if q.strip():
        p, pm = like(q.strip()), like(norm_mac(q))
        rows = c.execute("""SELECT * FROM devices d WHERE d.name LIKE :p ESCAPE '\\' OR d.notes LIKE :p ESCAPE '\\'
            OR EXISTS(SELECT 1 FROM addresses a WHERE a.device_id=d.id AND (a.ip LIKE :p ESCAPE '\\' OR a.notes LIKE :p ESCAPE '\\'
              OR EXISTS(SELECT 1 FROM sightings s WHERE s.ip=a.ip AND s.mac LIKE :pm ESCAPE '\\'))) ORDER BY d.name COLLATE NOCASE""",
            {"p": p, "pm": pm}).fetchall()
    else:
        rows = c.execute("SELECT * FROM devices ORDER BY name COLLATE NOCASE").fetchall()
    return [device_full(c, r) for r in rows]

@app.post("/api/devices", status_code=201)
def create_device(b: DeviceIn, c=DB):
    with c:
        cur = c.execute("INSERT INTO devices(name,notes) VALUES(?,?)", (b.name, b.notes))
    return device_full(c, c.execute("SELECT * FROM devices WHERE id=?", (cur.lastrowid,)).fetchone())

def get_device(c, did):
    r = c.execute("SELECT * FROM devices WHERE id=?", (did,)).fetchone()
    if not r:
        err(404, "Device not found")
    return r

@app.get("/api/devices/{did}")
def read_device(did: int, c=DB):
    return device_full(c, get_device(c, did))

@app.put("/api/devices/{did}")
def update_device(did: int, b: DeviceIn, c=DB):
    get_device(c, did)
    with c:
        c.execute("UPDATE devices SET name=?, notes=? WHERE id=?", (b.name, b.notes, did))
    return device_full(c, get_device(c, did))

@app.delete("/api/devices/{did}", status_code=204)
def delete_device(did: int, c=DB):
    get_device(c, did)
    n = c.execute("SELECT COUNT(*) FROM addresses WHERE device_id=?", (did,)).fetchone()[0]
    if n:  # the one rule: blocked while it still has addresses
        err(409, f"Device still has {n} address(es). Move or release them first.")
    with c:
        c.execute("DELETE FROM devices WHERE id=?", (did,))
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
        with c:
            did = b.device_id
            if b.new_device:
                did = c.execute("INSERT INTO devices(name,notes) VALUES(?,?)", (b.new_device.name, b.new_device.notes)).lastrowid
            c.execute("INSERT INTO addresses(ip,subnet_id,device_id,notes,created_at) VALUES(?,?,?,?,?)",
                      (ip, sn["id"], did, b.notes, now()))
    except sqlite3.IntegrityError:
        err(409, f"{ip} is already claimed")
    return addr_rows(c, " WHERE a.ip=?", (ip,))[0]

@app.patch("/api/addresses/{ip}")
def patch_address(ip: str, b: AddressPatch, c=DB):
    ip = norm_ip(ip)
    if not c.execute("SELECT 1 FROM addresses WHERE ip=?", (ip,)).fetchone():
        err(404, "Address not claimed")
    with c:
        if b.notes is not None:
            c.execute("UPDATE addresses SET notes=? WHERE ip=?", (b.notes, ip))
        if "device_id" in b.model_fields_set:
            if b.device_id is not None:
                get_device(c, b.device_id)
            c.execute("UPDATE addresses SET device_id=? WHERE ip=?", (b.device_id, ip))
    return addr_rows(c, " WHERE a.ip=?", (ip,))[0]

@app.delete("/api/addresses/{ip}", status_code=204)
def release(ip: str, c=DB):
    ip = norm_ip(ip)
    with c:
        cur = c.execute("DELETE FROM addresses WHERE ip=?", (ip,))
    if not cur.rowcount:
        err(404, "Address not claimed")
    return Response(status_code=204)

# ---------- scanner ----------
def scanner_auth(authorization: str = Header(default="")):
    tok = os.environ.get("SCANNER_TOKEN", "")
    if not tok:
        err(401, "Scanner token not configured")
    if authorization != f"Bearer {tok}":
        err(401, "Bad or missing scanner token")

@app.get("/api/scanner/config", dependencies=[Depends(scanner_auth)])
def scanner_config(c=DB):
    return {"subnets": [{k: s[k] for k in ("id", "cidr", "interface", "mode", "exclude")}
                        for s in map(subnet_dict, c.execute("SELECT * FROM subnets WHERE scan_enabled=1"))]}

@app.post("/api/scanner/runs", status_code=201, dependencies=[Depends(scanner_auth)])
def ingest(b: RunIn, response: Response, c=DB):
    rid = str(b.id)
    sn = get_subnet(c, b.subnet_id)
    if c.execute("SELECT 1 FROM runs WHERE id=?", (rid,)).fetchone():
        response.status_code = 200
        return {"status": "replayed"}

    def record(ok, error, count):
        c.execute("INSERT INTO runs(id,subnet_id,started_at,duration_ms,ok,error,host_count) VALUES(?,?,?,?,?,?,?)",
                  (rid, b.subnet_id, b.started_at, b.duration_ms, int(ok), error, count))

    try:
        with c:
            if not b.ok:
                record(False, b.error or "scan failed", 0)
                return {"status": "recorded_failed", "host_count": 0, "ignored": 0}
            net, excl, routed = ipaddress.IPv4Network(sn["cidr"]), set(sn["exclude"]), sn["mode"] == "routed"
            keep, ignored = {}, 0
            for h in b.hosts:
                try:
                    a = ipaddress.IPv4Address(h.ip.strip())
                except ValueError:
                    ignored += 1
                    continue
                ip = str(a)
                if a not in net or ip in excl or (net.prefixlen < 31 and a in (net.network_address, net.broadcast_address)):
                    ignored += 1
                    continue
                keep[ip] = ("" if routed else norm_mac(h.mac), "" if routed else h.vendor.strip())
            if not keep:
                cutoff = now(datetime.now(timezone.utc) - timedelta(days=7))
                prev = c.execute("SELECT host_count FROM runs WHERE subnet_id=? AND ok=1 AND host_count>0 AND started_at>=? ORDER BY started_at DESC LIMIT 1",
                                 (b.subnet_id, cutoff)).fetchone()
                if prev:
                    record(False, f"suspiciously empty: 0 hosts, previous run saw {prev[0]}", 0)
                    return {"status": "rejected_empty", "host_count": 0, "ignored": ignored}
            t = now()
            for ip, (mac, vendor) in keep.items():
                c.execute("DELETE FROM sightings WHERE ip=? AND mac<>?", (ip, mac))
                c.execute("""INSERT INTO sightings(ip,mac,vendor,first_seen,last_seen) VALUES(?,?,?,?,?)
                    ON CONFLICT(ip,mac) DO UPDATE SET last_seen=excluded.last_seen,
                    vendor=CASE WHEN excluded.vendor<>'' THEN excluded.vendor ELSE sightings.vendor END""", (ip, mac, vendor, t, t))
            record(True, "", len(keep))
            return {"status": "accepted", "host_count": len(keep), "ignored": ignored}
    except sqlite3.IntegrityError:  # concurrent replay of the same run id
        response.status_code = 200
        return {"status": "replayed"}

# ---------- CSV ----------
@app.get("/api/export/addresses.csv", response_class=PlainTextResponse)
def export_csv(c=DB):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ip", "device", "device_notes", "notes", "subnet", "last_seen"])
    for a in addr_rows(c):
        dn = ""
        if a["device_id"]:
            dn = c.execute("SELECT notes FROM devices WHERE id=?", (a["device_id"],)).fetchone()[0]
        sub = c.execute("SELECT cidr FROM subnets WHERE id=?", (a["subnet_id"],)).fetchone()[0]
        w.writerow([a["ip"], a["device_name"] or "", dn, a["notes"], sub, a["last_seen"] or ""])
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
            if c.execute("SELECT 1 FROM addresses WHERE ip=?", (ip,)).fetchone():
                skipped += 1
                continue
            name = (row.get("device") or "").strip()
            did = None
            if name:
                did = cache.get(name.lower())
                if did is None:
                    r = c.execute("SELECT id FROM devices WHERE lower(name)=?", (name.lower(),)).fetchone()
                    did = r[0] if r else c.execute("INSERT INTO devices(name,notes) VALUES(?,?)", (name, row.get("device_notes") or "")).lastrowid
                    cache[name.lower()] = did
            c.execute("INSERT INTO addresses(ip,subnet_id,device_id,notes,created_at) VALUES(?,?,?,?,?)",
                      (ip, sn["id"], did, row.get("notes") or "", now()))
            c.commit()
            created += 1
        except HTTPException as e:
            c.rollback(); errors.append({"line": line, "error": e.detail})
        except (ValueError, sqlite3.Error) as e:
            c.rollback(); errors.append({"line": line, "error": str(e)})
    return {"created": created, "skipped": skipped, "errors": errors}

# ---------- web UI ----------
for _d in (os.environ.get("WEBUI_DIR", ""), Path(__file__).resolve().parents[2] / "webui", Path(__file__).resolve().parents[1] / "webui"):
    if _d and Path(_d).is_dir():
        app.mount("/", StaticFiles(directory=str(_d), html=True), name="ui")
        break
