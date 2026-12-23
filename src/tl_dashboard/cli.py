"""Run a fixture-first governed dashboard and local reporting commands."""
from __future__ import annotations

import argparse
import sqlite3
import sys

from .core import (LIMIT, DashboardError, Gate, alert, csv_rows, list_alerts, projection,
                   publish, snapshot, view_set, wire, workspace)


def emit(obj,file=sys.stdout):
    print(wire(obj).decode("ascii"),file=file,flush=True)


def command_parser():
    p=argparse.ArgumentParser(description="Private loopback analytics and aggregate exports.")
    p.add_argument("--workspace",help="An existing mode-0700 workspace.")
    p.add_argument("--receipts",action="store_true",help="Write HAP-1 outcome receipts on stderr.")
    opts=p.add_subparsers(dest="op",required=True)
    opts.add_parser("register")
    mode=opts.add_parser("ingest",help="Replace the current revision with an approved CSV fixture on stdin.")
    mode.add_argument("--source",default="fixture-csv")
    mode.add_argument("--approve-ingest",action="store_true")
    opts.add_parser("report")
    opt=opts.add_parser("serve")
    opt.add_argument("--port",type=int,default=8080,help="Use 0 to request an ephemeral loopback port.")
    opt=opts.add_parser("view")
    opt.add_argument("--title",required=True)
    opt.add_argument("--metric",required=True)
    opt.add_argument("--category",default="all")
    opt.add_argument("--approve-view",action="store_true")
    opt=opts.add_parser("export")
    opt.add_argument("format",choices=("pdf","xlsx"))
    opt.add_argument("--approve-output",action="store_true")
    opt=opts.add_parser("alert")
    opt.add_argument("--threshold",type=int,required=True)
    opt.add_argument("--destination",default="local-sink")
    opt.add_argument("--approve-alert",action="store_true")
    opts.add_parser("alerts")
    return p


def main(argv=None):
    parser=command_parser()
    args=parser.parse_args(argv)
    if args.op!="register" and not args.workspace:
        parser.error("--workspace is required")
    try:
        gate=Gate((lambda item:emit(item,sys.stderr)) if args.receipts else None)
        if args.op=="register":
            emit(gate.register())
            return 0
        root=workspace(args.workspace)
        if args.op=="ingest":
            _,approval=gate.call("ingest",source=args.source,approved=args.approve_ingest)
            try:
                rows=csv_rows(sys.stdin.buffer.read(LIMIT+1))
            except DashboardError:
                gate.finish(approval,"FAILED","invalid_input")
                raise
            gate.finish(approval,"COMMITTED")
            decision,ticket=gate.call("evaluate",rows=rows,source=args.source,
                                      approved=args.approve_ingest,valid_calendar=True)
            ver=publish(root,gate,decision.get("report"),ticket)
            result={"status":"committed","revision":ver}
        elif args.op=="view":
            result=view_set(root,gate,args.title,args.metric,args.category,args.approve_view)
        elif args.op=="serve":
            from .web import serve
            if not 0<=args.port<=65535:
                raise DashboardError("invalid_port")
            _,ticket=gate.call("serve")
            def start(port):
                gate.finish(ticket,"COMMITTED")
                emit({"url":"http://127.0.0.1:"+str(port)})
            serve(root,args.port,start)
            return 0
        elif args.op=="report":
            _,ticket=gate.call("report")
            result=projection(snapshot(root))
            gate.finish(ticket,"COMMITTED")
        elif args.op=="export":
            from .exports import pdf,xlsx
            _,ticket=gate.call("export",approved=args.approve_output,format=args.format)
            record=projection(snapshot(root))
            output=(pdf if args.format=="pdf" else xlsx)(record)
            try:
                sys.stdout.buffer.write(output)
                sys.stdout.buffer.flush()
            except OSError:
                gate.finish(ticket,"UNKNOWN","stream_io_failed")
                raise
            gate.finish(ticket,"COMMITTED")
            return 0
        elif args.op=="alert":
            result=alert(root,gate,args.destination,args.threshold,args.approve_alert)
        else:
            _,ticket=gate.call("alerts")
            result=list_alerts(root)
            gate.finish(ticket,"COMMITTED")
        emit(result)
        return 0
    except (DashboardError,OSError,sqlite3.Error,ValueError,TypeError) as exc:
        reason=str(exc) if isinstance(exc,DashboardError) else "local_io_failed"
        print(f"Dashboard: {reason}.",file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__=="__main__":
    raise SystemExit(main())
