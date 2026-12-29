"""Single-user, loopback-only UI. Only the launcher can select a source root."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .search import search
from .compatibility import assess
from .impact import analyze

WEB = Path(__file__).with_name("web")
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/checks.js": ("checks.js", "text/javascript"),
          "/draft.js": ("draft.js", "text/javascript"), "/style.css": ("style.css", "text/css")}


def graph_evidence(index, **params):
    graph = index.graph(**params)
    for node in graph["nodes"]:
        fn = index.node(node["id"])
        pending = index.unresolved(fn)
        node.update(signature=fn["signature"], contract=fn["contract"], unresolved=pending[:30],
                    omitted=len(pending[30:]))
    return graph


def dispatch(index, path, args):
    routes = {
        "/api/status": lambda: index.stats,
        "/api/search": lambda **kw: search(index, **kw),
        "/api/graph": lambda **kw: graph_evidence(index, **kw),
        "/api/assess": lambda **kw: assess(index, **kw),
        "/api/impact": lambda **kw: analyze(index, **kw),
        "/api/detail": index.detail,
        "/api/review": index.review,
        "/api/history": index.history,
        "/api/refresh": index.refresh,
    }
    if not isinstance(args, dict):
        raise ValueError
    structures = {"/api/assess": {"bindings": dict, "order": int},
                  "/api/impact": {"moves": dict, "removed": list, "added": list}}
    for key, value in args.items():
        expected = structures.get(path, {}).get(key, int if key in ("depth", "limit", "k") else str)
        if type(value) is not expected:
            raise ValueError
    return routes[path](**args)


class Handler(BaseHTTPRequestHandler):
    timeout = 3

    def log_message(self, *_):
        pass

    def reply(self, status, data, mime="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src data:; object-src 'none'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(data)

    @property
    def host(self):
        return f"127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        if self.headers.get("Host") != self.host:
            return self.reply(403, {})
        if self.path not in ASSETS:
            return self.reply(404, {})
        file, mime = ASSETS[self.path]
        return self.reply(200, (WEB / file).read_bytes(), mime)

    def do_POST(self):
        if (self.headers.get("Host") != self.host or
                self.headers.get("Origin") != "http://" + self.host or
                self.headers.get_content_type() != "application/json"):
            return self.reply(403, {"error": "仅允许本机工作台访问"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= (262144 if self.path == "/api/impact" else 32768):
                raise ValueError
            data = dispatch(self.server.index, self.path, json.loads(self.rfile.read(length)))
        except KeyError:
            return self.reply(404, {"error": "找不到节点或操作，请更新索引"})
        except (TypeError, ValueError, RecursionError):
            return self.reply(400, {"error": "参数无效或证据已变化，请刷新后重试"})
        except Exception:
            return self.reply(500, {"error": "本地分析失败，请检查源目录和缓存权限"})
        return self.reply(200, data)


def create_server(index, port):
    server = HTTPServer(("127.0.0.1", port), Handler)
    server.index = index
    return server
