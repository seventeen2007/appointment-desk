from __future__ import annotations
from datetime import date,timedelta
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs,urlencode
from pathlib import Path
import csv,io,secrets
from .store import Store,InputError,Conflict,Missing,clock,day_value

def e(x):return escape(str(x),quote=True)
def qs(**kwargs):return urlencode(kwargs)
def hidden(k,v):return f'<input type="hidden" name="{e(k)}" value="{e(v)}">'
def field(label,name,value="",kind="text",extra=""):return f'<label>{e(label)}<input type="{kind}" name="{name}" value="{e(value)}" {extra}></label>'
def button(text,cls="primary"):return f'<button class="{cls}" type="submit">{e(text)}</button>'
def status_badge(s):return f'<span class="badge {e(s)}">{e(s.replace("-"," ").title())}</span>'
def link(path,text,cls=""):return f'<a class="{e(cls)}" href="{e(path)}">{e(text)}</a>'

class Server(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,store,port=8766):
        self.store=store;self.csrf=secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1",port),Handler)

class Handler(BaseHTTPRequestHandler):
    server_version="AppointmentDesk";sys_version=""
    def log_message(self,*a):pass
    @property
    def local_origin(self):return f"http://127.0.0.1:{self.server.server_port}"
    def safe_request(self,mutating=False):
        if self.headers.get("Host")!=f"127.0.0.1:{self.server.server_port}":return False
        origin=self.headers.get("Origin")
        if origin is not None and origin!=self.local_origin:return False
        if mutating and self.headers.get("Sec-Fetch-Site")=="cross-site":return False
        return True
    def respond(self,body,code=200,mime="text/html; charset=utf-8",headers=None):
        if isinstance(body,str):body=body.encode("utf-8")
        self.send_response(code);self.send_header("Content-Type",mime);self.send_header("Content-Length",str(len(body)))
        for k,v in {"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","Referrer-Policy":"same-origin",
             "X-Frame-Options":"DENY","Content-Security-Policy":"default-src 'none'; style-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"}.items():self.send_header(k,v)
        for k,v in (headers or {}).items():self.send_header(k,v)
        self.end_headers();self.wfile.write(body)
    def redirect(self,path):
        self.respond("",303,headers={"Location":path})
    def layout(self,title,content):
        nav=f'{link("/","Schedule")} {link("/new","New appointment")} {link("/services","Services")}'
        return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{e(title)} | Appointment Desk</title><link rel="stylesheet" href="/style.css"></head><body><header><div class="brand"><div class="mark">A</div><div><strong>Appointment Desk</strong><small>Local operations planner</small></div></div><nav>{nav}</nav><span class="local">● LOCAL ONLY</span></header><main>{content}</main><footer>Appointment Desk · One resource calendar · Local SQLite · No external messages</footer></body></html>"""
    def form(self,path,content):
        return f'<form action="{e(path)}" method="post">{hidden("csrf",self.server.csrf)}{content}</form>'
    def fail(self,msg,code=400):
        return self.respond(self.layout("Request not completed",f'<section class="panel"><div class="eyebrow">REQUEST NOT COMPLETED</div><h1>{e(HTTPStatus(code).phrase)}</h1><p>{e(msg)}</p>{link("/","Back to schedule","outline")}</section>'),code)
    def params(self,query):
        values=parse_qs(query,keep_blank_values=True,max_num_fields=20)
        if any(len(x)!=1 for x in values.values()):raise InputError("Duplicate parameters.")
        return {k:v[0] for k,v in values.items()}
    def do_GET(self):
        if not self.safe_request():return self.fail("Only the local dashboard is allowed.",403)
        try:
            u=urlsplit(self.path);p=self.params(u.query);s=self.server.store
            if u.path=="/style.css":
                return self.respond(Path(__file__).with_name("style.css").read_text(),mime="text/css; charset=utf-8")
            if u.path=="/":return self.respond(self.layout("Schedule",self.dashboard(p)))
            if u.path=="/new":return self.respond(self.layout("New appointment",self.new(p)))
            if u.path=="/services":return self.respond(self.layout("Services",self.services()))
            if u.path=="/appointment":
                a=s.get(p.get("id",""));return self.respond(self.layout("Appointment",self.detail(a)))
            if u.path=="/export":
                rows=s.appointments(p.get("day",""),p.get("q",""),p.get("status",""))
                if len(rows)>1000:raise InputError("Export exceeds 1,000 rows; choose a date or filter.")
                out=io.StringIO(newline="");w=csv.writer(out);w.writerow(("id","day","start","end","service","client","status"))
                def safe(v):
                    v=str(v);return "'"+v if v.lstrip().startswith(("=","+","-","@")) else v
                for a in rows:w.writerow([safe(x) for x in (a["id"],a["day"],clock(a["start_min"]),clock(a["end_min"]),a["service"],a["client"],a["status"])])
                return self.respond(out.getvalue(),mime="text/csv; charset=utf-8",headers={"Content-Disposition":'attachment; filename="appointments.csv"'})
            return self.fail("Page not found.",404)
        except Missing as ex:return self.fail(str(ex),404)
        except (InputError,ValueError) as ex:return self.fail(str(ex),400)
    def do_POST(self):
        if not self.safe_request(True):return self.fail("Cross-site requests are not permitted.",403)
        try:
            if self.headers.get("Transfer-Encoding") or self.headers.get_content_type()!="application/x-www-form-urlencoded":return self.fail("Use the dashboard form.",415)
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=16384:return self.fail("Invalid request size.",413)
            p=self.params(self.rfile.read(n).decode("utf-8"))
            if not secrets.compare_digest(p.get("csrf",""),self.server.csrf):return self.fail("Invalid form token. Reload the dashboard.",403)
            s=self.server.store;path=urlsplit(self.path).path
            if path=="/create":
                i=s.create(p.get("client"),p.get("service"),p.get("day"),p.get("start"),p.get("contact",""),p.get("notes",""))
                return self.redirect("/appointment?"+qs(id=i))
            if path=="/reschedule":
                s.reschedule(p.get("id"),p.get("version"),p.get("day"),p.get("start"));return self.redirect("/appointment?"+qs(id=p["id"]))
            if path=="/status":
                s.status(p.get("id"),p.get("version"),p.get("status"));return self.redirect("/appointment?"+qs(id=p["id"]))
            if path=="/service":
                s.add_service(p.get("name"),p.get("duration"));return self.redirect("/services")
            if path=="/archive":
                s.archive_service(p.get("id"));return self.redirect("/services")
            return self.fail("Page not found.",404)
        except Missing as ex:return self.fail(str(ex),404)
        except Conflict as ex:return self.fail(str(ex),409)
        except (InputError,ValueError,UnicodeError,TypeError) as ex:return self.fail(str(ex),400)
    def dashboard(self,p):
        s=self.server.store;day=p.get("day",str(date.today()));query=p.get("q","");st=p.get("status","")
        rows=s.appointments(day,query,st);d=day_value(day) if day else date.today();counts,busy=s.summary(str(d))
        cards=''.join(f'<div class="metric"><span>{e(k.replace("-"," ").title())}</span><strong>{v}</strong></div>' for k,v in counts.items())
        fill=min(100,round(busy*100/540))
        options=''.join(f'<option value="{v}" {"selected" if st==v else ""}>{v.replace("-"," ").title() or "All statuses"}</option>' for v in ("","booked","completed","cancelled","no-show"))
        rowhtml=''.join(f'<tr><td><strong>{e(a["day"])}</strong><small>{clock(a["start_min"])} – {clock(a["end_min"])}</small></td><td><strong>{e(a["client"])}</strong><small>{e(a["service"])}</small></td><td>{status_badge(a["status"])}</td><td>{link("/appointment?"+qs(id=a["id"]),"Open","outline")}</td></tr>' for a in rows[:1000])
        if not rowhtml:rowhtml='<tr><td colspan="4" class="empty">No appointments match these filters.</td></tr>'
        next_day=str(d+timedelta(days=1));prev_day=str(d-timedelta(days=1))
        return f'''<div class="hero"><div><div class="eyebrow">OPERATIONS / DAILY PLANNER</div><h1>Schedule</h1><p>Plan bookings, protect your calendar, and track outcomes.</p></div>{link("/new?"+qs(day=d),"＋ New appointment","primary")}</div>
         <section class="panel daybar"><div><h2>{e(d.strftime("%A, %d %B %Y"))}</h2><p>{busy} / 540 booked minutes · {fill}% calendar usage</p><progress max="540" value="{busy}">{fill}%</progress></div><div>{link("/?"+qs(day=prev_day),"← Previous","outline")} {link("/?"+qs(day=str(date.today())),"Today","outline")} {link("/?"+qs(day=next_day),"Next →","outline")}</div></section>
         <div class="metrics">{cards}</div><section class="panel"><div class="sectionhead"><h2>Appointments {e("· all dates" if not day else "")}</h2>{link("/export?"+qs(day=day,q=query,status=st),"Export CSV","outline")}</div>
         <form class="filters" method="get" action="/">{field("Date","day",day,"date")}{field("Search client or service","q",query,extra='maxlength="100"')}<label>Status<select name="status">{options}</select></label>{button("Apply","outline")}</form>
         <div class="tablewrap"><table><thead><tr><th>Time</th><th>Client / service</th><th>Status</th><th>Action</th></tr></thead><tbody>{rowhtml}</tbody></table></div>
         <p class="muted">{len(rows[:1000])} shown {"· narrow filters to see remaining results" if len(rows)>1000 else ""} · one shared calendar · 9 am–6 pm</p></section>'''
    def new(self,p):
        s=self.server.store;day=str(day_value(p.get("day",str(date.today()))));services=[x for x in s.services() if x["active"]]
        if not services:return f'<h1>New appointment</h1><section class="panel">Add an active service first. {link("/services","Manage services","primary")}</section>'
        selected=p.get("service",str(services[0]["id"]));slots=s.availability(day,selected)
        opts=''.join(f'<option value="{a["id"]}" {"selected" if str(a["id"])==selected else ""}>{e(a["name"])} · {a["duration"]} min</option>' for a in services)
        slotopts=''.join(f'<option>{e(t)}</option>' for t in slots)
        queryform=f'<form class="filters" method="get" action="/new">{field("Date","day",day,"date","required")}<label>Service<select name="service">{opts}</select></label>{button("Check availability","outline")}</form>'
        if slots:
            book=self.form("/create",hidden("day",day)+hidden("service",selected)+f'<div class="fields">{field("Client name","client",extra="required maxlength=100")}{field("Contact (optional)","contact",extra="maxlength=120")}<label>Available start<select name="start">{slotopts}</select></label>{field("Notes (optional)","notes",extra="maxlength=400")}</div>{button("Book appointment")}')
        else:book='<p class="empty">No time available. Choose another date or service.</p>'
        return f'<div class="hero"><div><div class="eyebrow">CALENDAR / BOOKING</div><h1>New appointment</h1><p>Choose a service and available time before confirming.</p></div></div><section class="panel"><h2>1 · Check availability</h2>{queryform}<p class="muted">{len(slots)} start times available · 5-minute increments · slots rechecked when saved</p></section><section class="panel"><h2>2 · Appointment details</h2>{book}</section>'
    def detail(self,a):
        aid=a["id"];ver=hidden("id",aid)+hidden("version",a["version"])
        hist="".join(f'<li><strong>{e(r["action"].title())}</strong> {e(r["detail"])} <small>{e(r["created_at"])} UTC</small></li>' for r in self.server.store.history(aid))
        actions=""
        if a["status"]=="booked":
            res=self.form("/reschedule",ver+f'<div class="fields">{field("Date","day",a["day"],"date","required")}{field("Start","start",clock(a["start_min"]),"time","required step=300 min=09:00 max=17:55")}</div>'+button("Reschedule"))
            st=self.form("/status",ver+'<label>Outcome<select name="status"><option value="completed">Completed</option><option value="no-show">No-show</option><option value="cancelled">Cancelled (releases slot)</option></select></label>'+button("Confirm outcome","outline"))
            actions=f'<div class="split"><section class="panel"><h2>Reschedule</h2>{res}</section><section class="panel"><h2>Close appointment</h2>{st}<p class="muted">Outcome is final in this version.</p></section></div>'
        return f'<div class="hero"><div><div class="eyebrow">APPOINTMENT #{aid}</div><h1>{e(a["client"])}</h1><p>{e(a["service"])}</p></div>{status_badge(a["status"])}</div><section class="panel"><div class="fields"><div><small>Date</small><h3>{e(a["day"])}</h3></div><div><small>Time</small><h3>{clock(a["start_min"])} – {clock(a["end_min"])}</h3></div><div><small>Contact</small><h3>{e(a["contact"] or "—")}</h3></div></div><p>{e(a["notes"] or "No notes.")}</p></section>{actions}<section class="panel"><h2>Activity history</h2><ul class="timeline">{hist}</ul></section>{link("/?"+qs(day=a["day"]),"← Back to schedule","outline")}'
    def services(self):
        rows=''.join(f'<div class="service"><div><strong>{e(s["name"])}</strong><p>{s["duration"]} minutes · {"Active" if s["active"] else "Archived"}</p></div>{self.form("/archive",hidden("id",s["id"])+button("Archive","outline")) if s["active"] else ""}</div>' for s in self.server.store.services())
        create=self.form("/service",f'<div class="fields">{field("Service name","name",extra="required maxlength=80")}{field("Duration in minutes","duration","30","number","required min=5 max=480 step=5")}</div>{button("Add service")}')
        return f'<div class="hero"><div><div class="eyebrow">SETTINGS / SERVICE LIBRARY</div><h1>Services</h1><p>Define durations used to calculate protected booking slots.</p></div></div><section class="panel"><h2>Service library</h2>{rows or "<p>No services yet.</p>"}<p class="muted">Archiving prevents new bookings but preserves existing appointments.</p></section><section class="panel"><h2>Add service</h2>{create}</section>'
