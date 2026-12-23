"""Native policy bridge and local SQLite aggregate storage."""
from __future__ import annotations

import csv
from contextlib import contextmanager
from datetime import date, datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import uuid

ROOT = Path(__file__).resolve().parent
DB = "dashboard.sqlite3"
LIMIT = 32768
OUTPUT = 16384
FIELDS = ["day","category","units","unit_cents"]
METRICS = ("orders","units","revenue_cents")
DEFAULT_VIEW={"title":"Fixture Sales","metric":"revenue_cents","category":"all"}
CAPS={"ingest":"read","evaluate":"write","view":"write","export":"write",
      "alert":"write","serve":"read","report":"read","alerts":"read"}


class DashboardError(Exception):
    pass


def wire(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def checksum(raw):
    return hashlib.sha256(raw).hexdigest()


def execute(args,payload=b""):
    try:
        return subprocess.run(args,input=payload,capture_output=True,timeout=30,check=False)
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise DashboardError("runtime_unavailable") from exc


class Gate:
    def __init__(self, emit=None):
        self.emit=emit
        self.bin=shutil.which("thirsty")
        self.policy=ROOT/"analytics.tarl"
        self.src=ROOT/"analytics.thirsty"
        if not self.bin:
            raise DashboardError("runtime_unavailable")
        version=execute([self.bin,"--version"])
        if version.returncode or version.stderr or version.stdout!=b"Thirsty-Lang 0.9.25\n":
            raise DashboardError("runtime_version_mismatch")
        self.adapter_hash=checksum(Path(__file__).read_bytes())
        self.policy_hash=checksum(self.policy.read_bytes())

    def resource(self,op):
        return {"ingest":"stdin:fixture-csv","evaluate":"workspace:aggregate",
                "view":"workspace:view","export":"stdout:report","alert":"workspace:local-sink",
                "report":"workspace:aggregate","alerts":"workspace:local-sink",
                "serve":"loopback:dashboard"}[op]

    def register(self):
        return {"schema":"HAP-1","adapter_id":"tl-dashboard","adapter_version":"0.1.0",
                "host_profile":"linux-local-fixture-dashboard","owner":"Thirsty's Projects LLC",
                "adapter_sha256":self.adapter_hash,
                "declared_capabilities":[
                    {"capability_id":"dashboard."+k,"resource_selector":self.resource(k),"action":v,
                     "input_schema_ref":"contracts/dashboard.md","output_schema_ref":"contracts/dashboard.md",
                     "max_bytes":LIMIT,"timeout_ms":30000,"effect_class":v} for k,v in CAPS.items()]}

    def call(self,op,**facts):
        raw=wire({"op":op,**facts})
        if len(raw)>=LIMIT:
            raise DashboardError("input_limit")
        r=execute([self.bin,"run","--authority","local-dashboard","--policy",str(self.policy),
                   "--max-steps","100000","--max-stdin-bytes",str(LIMIT),"--max-stdout-bytes",str(OUTPUT),
                   str(self.src)],raw+b"\n")
        try:
            if r.returncode or r.stderr:
                raise ValueError
            rv=json.loads(r.stdout)
            if type(rv) is not dict or rv["action"] not in {"deny",op} or not isinstance(rv["reason"],str):
                raise ValueError
            if rv["action"]==op and rv["reason"]!="approved":
                raise ValueError
        except (ValueError,KeyError,TypeError) as exc:
            raise DashboardError("invalid_guest_decision") from exc
        allows=rv["action"]!="deny"
        ticket={"schema":"HAP-1","request_id":uuid.uuid4().hex,"adapter_id":"tl-dashboard",
                "capability_id":"dashboard."+op,"action":CAPS[op],"canonical_resource":self.resource(op),
                "authority_ref":"explicit-local-effect" if facts.get("approved") else "local-session",
                "adapter_sha256":self.adapter_hash,"input_sha256":checksum(raw),"policy_sha256":self.policy_hash,
                "decided_at_utc":datetime.now(timezone.utc).isoformat(),"verdict":"ALLOW" if allows else "DENY",
                "reason_code":rv["reason"],"effect_state":"NOT_EXECUTED","audit_ref":None}
        if not allows:
            self.finish(ticket,"NOT_EXECUTED")
            raise DashboardError(rv["reason"])
        return rv,ticket

    def finish(self,ticket,outcome,reason=None,audit=None):
        if self.emit:
            self.emit({**ticket,"effect_state":outcome,"reason_code":reason or ticket["reason_code"],
                       "audit_ref":audit})


def csv_rows(data):
    if len(data)>LIMIT:
        raise DashboardError("input_limit")
    try:
        reader=csv.DictReader(io.StringIO(data.decode("utf-8"),newline=""),strict=True)
        if reader.fieldnames!=FIELDS:
            raise ValueError
        rows=[]
        for row in reader:
            if set(row)!=set(FIELDS) or len(rows)>=100:
                raise ValueError
            d=row["day"]
            if date.fromisoformat(d).isoformat()!=d:
                raise ValueError
            for key in ("units","unit_cents"):
                if not re.fullmatch(r"-?[0-9]{1,9}", row[key]):
                    raise ValueError
            rows.append({"day":d,"category":row["category"],"units":int(row["units"]),
                         "unit_cents":int(row["unit_cents"])})
        return rows
    except (ValueError,TypeError,csv.Error,OverflowError) as exc:
        raise DashboardError("invalid_fixture_csv") from exc


def validate_metric(metric):
    return (type(metric) is dict and set(metric)==set(METRICS)
            and all(type(v) is int and 0<=v<=1_000_000_000_000 for v in metric.values()))


def verify_report(report):
    if (type(report) is not dict or report.keys()!={"schema","total","days","categories","segments"}
            or report["schema"]!="TL-DASH-AGG-1" or not validate_metric(report["total"])):
        raise DashboardError("invalid_aggregate")
    def bucket(values,max_groups,key_check):
        return (type(values) is dict and len(values)<=max_groups
                and all(key_check(k) and validate_metric(m) for k,m in values.items()))
    day_check=lambda k: re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",k) is not None
    cat_check=lambda k: k in {"books","coffee","tools"}
    if not bucket(report["days"],31,day_check) or not bucket(report["categories"],3,cat_check):
        raise DashboardError("invalid_aggregate")
    if (type(report["segments"]) is not dict or report["segments"].keys()!=report["categories"].keys()
            or not all(bucket(b,31,day_check) for b in report["segments"].values())):
        raise DashboardError("invalid_aggregate")
    return report


def workspace(which):
    path=Path(which).absolute()
    try:
        if path.resolve(strict=True)!=path:
            raise DashboardError("unsafe_workspace")
        st=path.lstat()
    except OSError as exc:
        raise DashboardError("workspace_missing") from exc
    if st.st_uid!=os.getuid() or not stat.S_ISDIR(st.st_mode) or st.st_mode & 0o077:
        raise DashboardError("workspace_must_be_private")
    return path


def verify_db_file(path,missing=False):
    try:
        st=path.lstat()
    except FileNotFoundError:
        if missing:
            return False
        raise
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_nlink!=1 or st.st_mode & 0o022:
        raise DashboardError("unsafe_database")
    return True


@contextmanager
def connect(root,write=False):
    path=root/DB
    existing=verify_db_file(path,missing=write)
    if not existing:
        try:
            fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
            os.close(fd)
        except FileExistsError:
            verify_db_file(path)
    for suffix in ("-journal","-shm","-wal"):
        verify_db_file(root/(DB+suffix),missing=True)
    db=sqlite3.connect(path.as_uri()+("?mode=rw" if write else "?mode=ro"),
                        uri=True,isolation_level=None,timeout=2)
    try:
        if write:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS snapshots(id INTEGER PRIMARY KEY, version INTEGER NOT NULL, aggregate TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY, view TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS alerts(version INTEGER NOT NULL, threshold INTEGER NOT NULL, amount INTEGER NOT NULL, category TEXT NOT NULL, PRIMARY KEY(version,threshold,category))")
            db.execute("CREATE TABLE IF NOT EXISTS audit(id TEXT PRIMARY KEY, action TEXT NOT NULL, version INTEGER)")
        else:
            db.execute("BEGIN")
        yield db
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    finally:
        db.close()


def journal(db,ticket,version=None):
    db.execute("INSERT INTO audit VALUES(?,?,?)",(ticket["request_id"],ticket["capability_id"],version))


def snapshot(root):
    try:
        with connect(root) as db:
            data=db.execute("SELECT version,aggregate FROM snapshots WHERE id=1").fetchone()
            view=db.execute("SELECT view FROM settings WHERE id=1").fetchone()
    except FileNotFoundError:
        return {"status":"empty","revision":0,"view":DEFAULT_VIEW,"aggregate":None}
    except (sqlite3.Error,OSError,DashboardError) as exc:
        raise DashboardError("store_unavailable") from exc
    if data is None:
        return {"status":"empty","revision":0,"view":json.loads(view[0]) if view else DEFAULT_VIEW,"aggregate":None}
    return {"status":"ready","revision":data[0],"view":json.loads(view[0]) if view else DEFAULT_VIEW,
            "aggregate":verify_report(json.loads(data[1]))}


def publish(root,gate,report,ticket):
    report=verify_report(report)
    try:
        with connect(root,write=True) as db:
            row=db.execute("SELECT version FROM snapshots WHERE id=1").fetchone()
            ver=(row[0]+1) if row else 1
            db.execute("INSERT INTO snapshots VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET version=excluded.version,aggregate=excluded.aggregate",
                       (ver,wire(report).decode()))
            journal(db,ticket,ver)
    except (sqlite3.Error,OSError,DashboardError) as exc:
        gate.finish(ticket,"FAILED","snapshot_rolled_back")
        raise DashboardError("snapshot_rolled_back") from exc
    gate.finish(ticket,"COMMITTED",audit=ticket["request_id"])
    return ver


def view_set(root,gate,title,metric,category,approved):
    safe_title=bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .,:_()-]{0,59}",title.strip()))
    answer,ticket=gate.call("view",title=title,metric=metric,category=category,
                           approved=approved,safe_title=safe_title)
    saved={"title":answer["title"],"metric":metric,"category":category}
    try:
        with connect(root,write=True) as db:
            db.execute("INSERT INTO settings VALUES(1,?) ON CONFLICT(id) DO UPDATE SET view=excluded.view",
                       (wire(saved).decode(),))
            journal(db,ticket)
    except (sqlite3.Error,OSError,DashboardError) as exc:
        gate.finish(ticket,"FAILED","view_rolled_back")
        raise DashboardError("view_rolled_back") from exc
    gate.finish(ticket,"COMMITTED",audit=ticket["request_id"])
    return saved


def projection(snap):
    report=snap["aggregate"]
    if report is None:
        raise DashboardError("no_fixture")
    view=snap["view"]
    cat=view["category"]
    total=report["total"] if cat=="all" else report["categories"].get(cat,dict.fromkeys(METRICS,0))
    daily=report["days"] if cat=="all" else report["segments"].get(cat,{})
    groups=report["categories"] if cat=="all" else {cat:total}
    return {"total":total,"daily":daily,"groups":groups,"view":view,"revision":snap["revision"]}


def alert(root,gate,destination,threshold,approved):
    # Authorize first without inspecting a dataset on denied calls.
    gate.call("alert",destination=destination,threshold=threshold,approved=approved,total=0)
    snap=snapshot(root)
    report=projection(snap)
    amount=report["total"]["revenue_cents"]
    d,ticket=gate.call("alert",destination=destination,threshold=threshold,approved=approved,total=amount)
    if not d["fire"]:
        gate.finish(ticket,"NOT_EXECUTED","threshold_not_reached")
        return {"status":"below_threshold","amount":amount}
    try:
        with connect(root,write=True) as db:
            current=db.execute("SELECT version FROM snapshots WHERE id=1").fetchone()
            settings=db.execute("SELECT view FROM settings WHERE id=1").fetchone()
            current_view=json.loads(settings[0]) if settings else DEFAULT_VIEW
            if current is None or current[0]!=snap["revision"] or current_view!=snap["view"]:
                raise DashboardError("stale_snapshot")
            cur=db.execute("INSERT OR IGNORE INTO alerts VALUES(?,?,?,?)",(current[0],threshold,amount,current_view["category"]))
            if cur.rowcount:
                journal(db,ticket,current[0])
    except (sqlite3.Error,OSError,DashboardError) as exc:
        gate.finish(ticket,"FAILED","alert_rolled_back")
        raise DashboardError("alert_rolled_back") from exc
    gate.finish(ticket,"COMMITTED" if cur.rowcount else "NOT_EXECUTED",
                "approved" if cur.rowcount else "duplicate",
                audit=ticket["request_id"] if cur.rowcount else None)
    return {"status":"recorded" if cur.rowcount else "duplicate","amount":amount}


def list_alerts(root):
    try:
        with connect(root) as db:
            return [{"revision":r,"threshold":t,"amount":a,"category":c} for r,t,a,c in
                    db.execute("SELECT version,threshold,amount,category FROM alerts ORDER BY version,threshold,category LIMIT 100")]
    except FileNotFoundError:
        return []
