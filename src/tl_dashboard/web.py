"""Read-only loopback HTTP bridge. No live external network calls."""
from http.server import BaseHTTPRequestHandler, HTTPServer

from .core import ROOT, DashboardError, wire, snapshot, projection


class LocalServer(HTTPServer):
    def get_request(self):
        sock,addr=super().get_request()
        sock.settimeout(2)
        return sock,addr


class Handler(BaseHTTPRequestHandler):
    routes={"/":("index.html","text/html; charset=utf-8"),
            "/view.js":("view.js","application/javascript; charset=utf-8"),
            "/view.css":("view.css","text/css; charset=utf-8")}

    def log_message(self,*_):
        pass

    def response(self,status,payload,mime):
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(payload)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        if self.command!="HEAD":
            self.wfile.write(payload)

    def json(self,status,body):
        self.response(status,wire(body), "application/json; charset=utf-8")

    def validate_origin(self):
        expected=f"127.0.0.1:{self.server.server_port}"
        hosts=self.headers.get_all("Host",[])
        values=self.headers.get_all("Origin",[])
        return hosts==[expected] and (not values or values==["http://"+expected])

    def do_GET(self):
        if not self.validate_origin():
            self.json(403,{"status":"denied"})
            return
        if self.path=="/api/view":
            try:
                record=snapshot(self.server.workspace)
                if record["status"]=="empty":
                    self.json(200,{"status":"empty","revision":0,"view":record["view"]})
                else:
                    self.json(200,{"status":"ready",**projection(record)})
            except (DashboardError,OSError,ValueError,KeyError,TypeError):
                self.json(503,{"status":"unavailable"})
            return
        spec=self.routes.get(self.path)
        if spec is None:
            self.json(404,{"status":"not_found"})
            return
        file,mime=spec
        self.response(200,(ROOT/"static"/file).read_bytes(),mime)

    do_HEAD=do_GET

    def do_POST(self):
        self.json(405,{"status":"read_only"})


def serve(root,port,started):
    with LocalServer(("127.0.0.1",port),Handler) as server:
        server.workspace=root
        started(server.server_port)
        server.serve_forever(poll_interval=0.25)
