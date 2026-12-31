from __future__ import annotations
import argparse,sys
from pathlib import Path
from .store import Store,InputError
from .web import Server

def main(argv=None):
    p=argparse.ArgumentParser(description="Appointment Desk: local single-resource calendar")
    p.add_argument("--db",type=Path,default=Path("data/appointments.db"))
    sub=p.add_subparsers(dest="cmd",required=True)
    sub.add_parser("init");sub.add_parser("demo")
    serve=sub.add_parser("serve");serve.add_argument("--port",type=int,default=8766)
    a=p.parse_args(argv)
    try:
        if a.cmd=="demo" and a.db.exists():raise InputError("Demo requires a new database path.")
        s=Store(a.db)
        if a.cmd=="demo":s.demo();print("Created five synthetic appointments and three services.")
        elif a.cmd=="init":print("Initialized",a.db)
        else:
            if not 1<=a.port<=65535:raise InputError("Invalid port.")
            with Server(s,a.port) as server:
                print(f"Open http://127.0.0.1:{a.port} — local only",flush=True)
                try:server.serve_forever()
                except KeyboardInterrupt:pass
        return 0
    except (InputError,OSError) as ex:print(ex,file=sys.stderr);return 2

if __name__=="__main__":raise SystemExit(main())
