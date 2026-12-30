"""Loopback-only standalone client. No project selector, execution hooks or Atlas dependencies."""
import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler,HTTPServer
import json
from pathlib import Path
import sqlite3
from .business import Studio
from .tree_lab import TreeLab
from . import quote_code

ASSETS={"/":("studio.html","text/html"),"/studio.js":("studio.js","text/javascript"),
        "/tree":("tree.html","text/html"),"/tree.js":("tree.js","text/javascript"),
        "/tree.css":("tree.css","text/css"),
        "/studio.css":("studio.css","text/css")}


class Handler(BaseHTTPRequestHandler):
    timeout=4

    def log_message(self,*_):
        pass

    def reply(self,status,body,mime="application/json"):
        if not isinstance(body,bytes):
            body=json.dumps(body,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type",mime+"; charset=utf-8")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Security-Policy","default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
        self.send_header("X-Content-Type-Options","nosniff")
        self.end_headers()
        self.wfile.write(body)

    @property
    def host(self):
        return f"127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        if self.headers.get("Host")!=self.host or self.path not in ASSETS:
            return self.reply(404,{})
        asset,mime=ASSETS[self.path]
        self.reply(200,Path(__file__).with_name(asset).read_bytes(),mime)

    def do_POST(self):
        if (self.headers.get("Host")!=self.host or self.headers.get("Origin")!="http://"+self.host
                or self.headers.get_content_type()!="application/json"):
            return self.reply(403,{})
        app=self.server.app
        methods={"/list":app.list,"/get":app.get,"/start":app.start,"/change":app.change}
        methods.update({"/python":lambda **kw:quote_code.export(app,**kw),
                        "/python/preview":lambda **kw:quote_code.preview(app,**kw),
                        "/python/apply":lambda **kw:quote_code.apply(app,**kw)})
        tree=self.server.tree
        methods.update({"/tree/preview":tree.preview,"/tree/launch":tree.launch,
                        "/tree/list":tree.listing,"/tree/get":tree.state,
                        "/tree/change":tree.change,"/tree/frame":tree.frame})
        try:
            n=int(self.headers.get("Content-Length",0))
            if not 0<n<=16384:
                raise ValueError
            args=json.loads(self.rfile.read(n))
            self.reply(200,methods[self.path](**args))
        except (KeyError,TypeError,ValueError,PermissionError,sqlite3.Error,RecursionError):
            self.reply(400,dict(error="请核对节点顺序、权限与实例版本，再刷新重试。"))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--port",type=int,default=8767)
    parser.add_argument("--database",type=Path,default=Path("quote.sqlite"))
    args=parser.parse_args()
    with (closing(Studio(args.database)) as app, closing(TreeLab(args.database)) as tree,
          HTTPServer(("127.0.0.1",args.port),Handler) as server):
        server.app=app
        server.tree=tree
        print("http://127.0.0.1:"+str(server.server_port),flush=True)
        server.serve_forever()
