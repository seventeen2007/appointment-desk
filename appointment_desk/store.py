"""Transactional appointment store. All times are local wall-clock times."""
from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from datetime import datetime, date, timedelta
from pathlib import Path

class InputError(ValueError): pass
class Conflict(InputError): pass
class Missing(InputError): pass

def clean(v,label,limit=100,required=True):
    if not isinstance(v,str): raise InputError(f"{label} must be text.")
    v=v.strip()
    if (required and not v) or len(v)>limit or any(ord(c)<32 for c in v):
        raise InputError(f"{label}: enter {'1–' if required else 'up to '}{limit} characters.")
    return v

def day_value(v):
    try:
        d=date.fromisoformat(v)
        if str(d)!=v or not 1900<=d.year<=2100:raise ValueError
        return d
    except (TypeError,ValueError):raise InputError("Choose a valid date (YYYY-MM-DD).") from None

def time_value(v):
    try:
        t=datetime.strptime(v,"%H:%M")
        if t.strftime("%H:%M")!=v:raise ValueError
        if t.minute%5:raise ValueError
        return t.hour*60+t.minute
    except (TypeError,ValueError):raise InputError("Choose a valid time in five-minute increments.") from None

def int_value(v,lo,hi,label):
    try:
        if isinstance(v,bool) or not str(v).isdigit():raise ValueError
        i=int(v)
        if not lo<=i<=hi:raise ValueError
        return i
    except (TypeError,ValueError):raise InputError(f"{label} must be {lo}–{hi}.") from None

def clock(m):return f"{m//60:02}:{m%60:02}"

SCHEMA="""
CREATE TABLE IF NOT EXISTS services(
 id INTEGER PRIMARY KEY,name TEXT NOT NULL UNIQUE,duration INTEGER NOT NULL CHECK(duration BETWEEN 5 AND 480 AND duration%5=0),active INTEGER NOT NULL DEFAULT 1 CHECK(active IN(0,1))
);
CREATE TABLE IF NOT EXISTS appointments(
 id INTEGER PRIMARY KEY,client TEXT NOT NULL,contact TEXT NOT NULL DEFAULT '',service_id INTEGER NOT NULL REFERENCES services(id),
 day TEXT NOT NULL,start_min INTEGER NOT NULL,end_min INTEGER NOT NULL,
 status TEXT NOT NULL DEFAULT 'booked' CHECK(status IN('booked','completed','cancelled','no-show')),
 notes TEXT NOT NULL DEFAULT '',version INTEGER NOT NULL DEFAULT 1,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 CHECK(start_min>=540 AND end_min<=1080 AND end_min>start_min)
);
CREATE INDEX IF NOT EXISTS slot_lookup ON appointments(day,start_min,end_min,status);
CREATE TABLE IF NOT EXISTS audit(
 id INTEGER PRIMARY KEY,appointment_id INTEGER NOT NULL REFERENCES appointments(id),
 action TEXT NOT NULL,detail TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

class Store:
    def __init__(self,path):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.tx() as c:c.executescript(SCHEMA)
    def connect(self):
        c=sqlite3.connect(self.path,timeout=8,isolation_level=None)
        c.row_factory=sqlite3.Row;c.execute("PRAGMA foreign_keys=ON");c.execute("PRAGMA busy_timeout=8000")
        return c
    @contextmanager
    def tx(self,write=False):
        c=self.connect()
        try:
            c.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield c
            if c.in_transaction:c.commit()
        except BaseException:
            if c.in_transaction:c.rollback()
            raise
        finally:c.close()
    def services(self):
        with self.tx() as c:return [dict(x) for x in c.execute("SELECT * FROM services ORDER BY active DESC,name")]
    def add_service(self,name,duration):
        name=clean(name,"Service",80);duration=int_value(duration,5,480,"Duration")
        if duration%5:raise InputError("Duration must be divisible by five.")
        with self.tx(True) as c:
            try:return c.execute("INSERT INTO services(name,duration) VALUES (?,?)",(name,duration)).lastrowid
            except sqlite3.IntegrityError:raise Conflict("A service with that name already exists.") from None
    def archive_service(self,i):
        i=int_value(i,1,2**63-1,"Service")
        with self.tx(True) as c:
            if c.execute("UPDATE services SET active=0 WHERE id=?",(i,)).rowcount!=1:raise Missing("Service not found.")
    def _service(self,c,i):
        s=c.execute("SELECT * FROM services WHERE id=? AND active=1",(i,)).fetchone()
        if not s:raise InputError("Choose an active service.")
        return s
    def _slot(self,c,day,start,end,skip=0):
        if start<540 or end>1080:raise InputError("Appointments must fit between 09:00 and 18:00.")
        hit=c.execute("""SELECT id FROM appointments WHERE day=? AND status<>'cancelled' AND id<>?
                         AND start_min<? AND end_min>? LIMIT 1""",(day,skip,end,start)).fetchone()
        if hit:raise Conflict("That time overlaps another appointment; choose another slot.")
    def _audit(self,c,i,action,detail):
        c.execute("INSERT INTO audit(appointment_id,action,detail) VALUES (?,?,?)",(i,action,detail))
    def create(self,client,service,day,start,contact="",notes=""):
        client=clean(client,"Client name");contact=clean(contact,"Contact",120,False);notes=clean(notes,"Notes",400,False)
        day=str(day_value(day));start=time_value(start);service=int_value(service,1,2**63-1,"Service")
        with self.tx(True) as c:
            s=self._service(c,service);end=start+s["duration"];self._slot(c,day,start,end)
            i=c.execute("INSERT INTO appointments(client,contact,service_id,day,start_min,end_min,notes) VALUES(?,?,?,?,?,?,?)",
                        (client,contact,service,day,start,end,notes)).lastrowid
            self._audit(c,i,"created",f"{day} {clock(start)}–{clock(end)}");return i
    def _row(self,c,i):
        a=c.execute("SELECT a.*,s.name service FROM appointments a JOIN services s ON s.id=a.service_id WHERE a.id=?",(i,)).fetchone()
        if not a:raise Missing("Appointment not found.")
        return a
    def get(self,i):
        i=int_value(i,1,2**63-1,"Appointment")
        with self.tx() as c:return dict(self._row(c,i))
    def _check_version(self,a,version):
        if int_value(version,1,2**63-1,"Version")!=a["version"]:raise Conflict("Appointment changed. Reload and try again.")
    def reschedule(self,i,version,day,start):
        i=int_value(i,1,2**63-1,"Appointment");day=str(day_value(day));start=time_value(start)
        with self.tx(True) as c:
            a=self._row(c,i);self._check_version(a,version)
            if a["status"]!="booked":raise Conflict("Only booked appointments can be rescheduled.")
            end=start+a["end_min"]-a["start_min"];self._slot(c,day,start,end,i)
            c.execute("UPDATE appointments SET day=?,start_min=?,end_min=?,version=version+1 WHERE id=?",(day,start,end,i))
            self._audit(c,i,"rescheduled",f'{a["day"]} {clock(a["start_min"])} → {day} {clock(start)}')
    def status(self,i,version,status):
        i=int_value(i,1,2**63-1,"Appointment")
        if status not in ("completed","cancelled","no-show"):raise InputError("Invalid status.")
        with self.tx(True) as c:
            a=self._row(c,i);self._check_version(a,version)
            if a["status"]!="booked":raise Conflict("Only booked appointments can change status.")
            c.execute("UPDATE appointments SET status=?,version=version+1 WHERE id=?",(status,i))
            self._audit(c,i,status,"Status changed from booked")
    def appointments(self,day="",query="",status=""):
        if day:day=str(day_value(day))
        query=clean(query,"Search",100,False)
        if status and status not in ("booked","completed","cancelled","no-show"):raise InputError("Invalid status filter.")
        where=[];args=[]
        if day:where.append("a.day=?");args.append(day)
        if query:
            where.append("(instr(lower(a.client),lower(?))>0 OR instr(lower(s.name),lower(?))>0)");args.extend((query,query))
        if status:where.append("a.status=?");args.append(status)
        sql="SELECT a.*,s.name service FROM appointments a JOIN services s ON s.id=a.service_id"
        if where:sql+=" WHERE "+" AND ".join(where)
        sql+=" ORDER BY a.day,a.start_min,a.id LIMIT 1001"
        with self.tx() as c:return [dict(x) for x in c.execute(sql,args)]
    def summary(self,day):
        day=str(day_value(day));counts={s:0 for s in ("booked","completed","cancelled","no-show")}
        with self.tx() as c:
            for r in c.execute("SELECT status,count(*) n FROM appointments WHERE day=? GROUP BY status",(day,)):counts[r["status"]]=r["n"]
            busy=c.execute("SELECT coalesce(sum(end_min-start_min),0) FROM appointments WHERE day=? AND status<>'cancelled'",(day,)).fetchone()[0]
        return counts,busy
    def availability(self,day,service):
        day=str(day_value(day));service=int_value(service,1,2**63-1,"Service")
        with self.tx() as c:
            s=self._service(c,service)
            slots=list(c.execute("SELECT start_min,end_min FROM appointments WHERE day=? AND status<>'cancelled'",(day,)))
            return [clock(i) for i in range(540,1081-s["duration"],5) if not any(i<r["end_min"] and i+s["duration"]>r["start_min"] for r in slots)]
    def history(self,i):
        i=int_value(i,1,2**63-1,"Appointment")
        with self.tx() as c:
            self._row(c,i);return [dict(x) for x in c.execute("SELECT * FROM audit WHERE appointment_id=? ORDER BY id DESC",(i,))]
    def demo(self):
        # Fresh database only; no real contact information.
        if self.services() or self.appointments():raise Conflict("Demo requires an empty database.")
        base=date.today();day=str(base);tomorrow=str(base+timedelta(days=1))
        a=self.add_service("Initial consultation",45);b=self.add_service("Follow-up session",30);d=self.add_service("Workshop planning",60)
        i=self.create("Ari (demo)",a,day,"09:00","ari@example.invalid","Synthetic example");self.status(i,1,"completed")
        self.create("Mira (demo)",b,day,"10:00","mira@example.invalid")
        self.create("Dimas (demo)",d,day,"11:30","","Bring sample brief")
        i=self.create("Lina (demo)",a,day,"14:00");self.status(i,1,"cancelled")
        self.create("Raka (demo)",b,tomorrow,"09:30")
