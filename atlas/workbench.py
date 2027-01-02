"""Single-user, loopback-only UI. Only the launcher can select a source root."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import secrets

from .search import search
from . import panorama, knowledge, focus, branches, sheets, observations
from . import strata, investigation, relocate, runtime_info, advice
from .flow import diagram
from .regions import inspect_flow
from .equivalence import evaluate
from . import domains, memory, sandbox, sync, links, learning
from . import agent, exchange
from . import boundary,cycle,architecture,curation,insight,explorer,reasoning
from .semantic import ask
from .contracts import TICKETS
from .compatibility import assess
from .impact import analyze
from . import operations, registry, versions, units, context

WEB = Path(__file__).with_name("web")
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/index.html": ("index.html","text/html"), "/desktop.html": ("desktop.html","text/html"),
          "/desktop.css": ("desktop.css","text/css"), "/desktop.js": ("desktop.js","text/javascript"),
          "/transport.js": ("transport.js","text/javascript"), "/board.js": ("board.js","text/javascript"),
          "/settings.js": ("settings.js","text/javascript"),
          "/map.js": ("map.js", "text/javascript"), "/map.css": ("map.css", "text/css"),
          "/mind.js": ("mind.js", "text/javascript"), "/mind.css": ("mind.css", "text/css"),
          "/explorer.js": ("explorer.js", "text/javascript"), "/explorer.css": ("explorer.css", "text/css"),
          "/panorama.js": ("panorama.js", "text/javascript"), "/panorama.css": ("panorama.css", "text/css"),
          "/branchmap.js": ("branchmap.js","text/javascript"), "/sheets.js": ("sheets.js","text/javascript"),
          "/review.css": ("review.css","text/css"),
          "/checks.js": ("checks.js", "text/javascript"),
          "/flow.js": ("flow.js", "text/javascript"),
          "/workspace.js": ("workspace.js", "text/javascript"),
          "/engineering.js": ("engineering.js", "text/javascript"),
          "/engineering.css": ("engineering.css", "text/css"),
          "/flow.css": ("flow.css", "text/css"),
          "/library.js": ("library.js", "text/javascript"),
          "/draft.js": ("draft.js", "text/javascript"), "/style.css": ("style.css", "text/css")}


def graph_evidence(index, **params):
    graph = index.graph(**params)
    for node in graph["nodes"]:
        fn = index.node(node["id"])
        pending = index.unresolved(fn)
        node.update(signature=fn["signature"], revision=fn["revision"], contract=fn["contract"], unresolved=pending[:30],
                    omitted=len(pending[30:]))
    graph.update(epoch=index.stats["epoch"], templates=operations.templates(index))
    return graph


def desk(index,replay=False):
    from .snapshot import consistent
    @consistent
    def overview(index):
        report,graph,view,_=strata.context(index,replay)
        entries=graph.entries[:6]
        if not entries and graph.adj:
            entries=[dict(id=k,title=graph.nodes[k]["title"],size=1)
                     for k in sorted(graph.adj,key=graph.priority)[:6]]
        return dict(layers=report,entries=entries,project=index.stats["project"],
                    consultations=getattr(index,"allow_models",False) is True,private=index.private,
                    stats=dict(index.stats,warnings=index.stats["warnings"][:50]),
                    sample=graph.snapshot==TICKETS["snapshot"],active=sum(
                        g["kind"]=="manual" for g in view["groups"].values()))
    return overview(index)


# New features must explicitly opt in to private windows after a storage review.
PRIVATE_ROUTES=frozenset("/api/"+route for route in (
    "status","desk","runtime_info","advice_status","layers","investigate","citation",
    "questions","clear_questions","refresh"))


def dispatch(index, path, args):
    if index.private and path not in PRIVATE_ROUTES:
        raise ValueError("Private session is read-only")
    def compare_observations(raw,side="candidate",project="",run="primary"):
        report = json.loads(raw)
        if project:
            if not isinstance(report,dict) or project not in ("tickets","django"):
                raise ValueError
            report=report[project]
        if not isinstance(report,dict) or side not in ("candidate","removed"):
            raise ValueError
        if run=="rehearsal" and project=="tickets":
            report=report["rehearsal"]["attempts"][-1]["observations"]
        elif run!="primary":
            raise ValueError
        result = evaluate(report["cases"],report["baseline"],report[side])
        if not result["issues"] and "migration" in report:
            from .migration import coverage
            result["coverage"]=coverage(report["crossings"],report["baseline"]["rows"],report[side]["rows"])
        if not result["issues"]:
            result["display"] = {
                name:[json.dumps(r,ensure_ascii=False,indent=2) for r in report[name]["rows"]]
                for name in ("baseline",side)}
            result["inputs"] = [json.dumps(case[1:],ensure_ascii=False) for case in report["cases"]]
        return result

    def status():
        return dict(index.stats, online=bool(getattr(index, "online", False)
                                             and index.stats["snapshot"] == TICKETS["snapshot"]))

    def refresh():
        index.refresh()
        return status()

    routes = {
        "/api/desk": lambda replay=False: desk(index,replay),
        "/api/runtime_info": lambda: runtime_info.report(index),
        "/api/advice_status": lambda: advice.status(index),
        "/api/advice_preview": lambda **kw: advice.preview(index,**kw),
        "/api/advice_grant": lambda preview,budget,**kw: advice.authorize(index,preview,budget,**kw),
        "/api/advice_send": lambda preview,**kw: advice.send(index,preview,**kw),
        "/api/advice_revoke": lambda provider,grant: advice.revoke(index,provider,grant),
        "/api/layers": lambda **kw: strata.browse(index,**kw),
        "/api/investigate": lambda **kw: investigation.ask(index,**kw),
        "/api/citation": lambda **kw: investigation.source(index,**kw),
        "/api/questions": lambda replay=False: investigation.history(index,replay),
        "/api/clear_questions": lambda: investigation.clear(index),
        "/api/relocate_plan": lambda group,stamp,module,parts: relocate.package(index,group,stamp,module,parts),
        "/api/relocate_create": lambda group,stamp,module,parts,preview:
            relocate.package(index,group,stamp,module,parts,preview),
        "/api/knowledge": lambda **kw: knowledge.search(index,**kw),
        "/api/knowledge_card": lambda **kw: knowledge.detail(index,**kw),
        "/api/knowledge_enrich": lambda stamp: knowledge.enrich(index,stamp),
        "/api/branches": lambda **kw: branches.analyze(index,**kw),
        "/api/sheet": lambda **kw: sheets.load(index,**kw),
        "/api/save_sheet": lambda **kw: sheets.save(index,**kw),
        "/api/sheet_plan": lambda keys,stamp,revision,group,module,parent="": sheets.package(index,keys,stamp,revision,group,module,parent=parent),
        "/api/sheet_create": lambda keys,stamp,revision,group,module,preview,parent="": sheets.package(index,keys,stamp,revision,group,module,preview,parent),
        "/api/evolution": lambda **kw: observations.evolution(index,**kw),
        "/api/correlate": lambda **kw: observations.correlate(index,**kw),
        "/api/focus": lambda **kw: focus.around(index,**kw),
        "/api/panorama": lambda **kw: panorama.view(index, **kw),
        "/api/health": lambda **kw: panorama.health(index, **kw),
        "/api/diagnose": lambda **kw: panorama.decide(index, **kw),
        "/api/status": status,
        "/api/ask": lambda query: ask(index, query),
        "/api/search": lambda **kw: search(index, **kw),
        "/api/discover": lambda **kw: boundary.discover(index,**kw),
        "/api/explore": lambda **kw: explorer.explore(index, **kw),
        "/api/explain": lambda **kw: reasoning.explain(index, **kw),
        "/api/architecture": lambda **kw: architecture.view(index,**kw),
        "/api/curations": lambda **kw: curation.read(index,**kw),
        "/api/business_catalog": lambda **kw: insight.catalog(index,**kw),
        "/api/business_neighborhood": lambda key,stamp: insight.neighborhood(index,key,stamp),
        "/api/business_export": lambda stamp: insight.export(index,stamp),
        "/api/understand": lambda **kw: insight.understand(index,**kw),
        "/api/architecture_suggest": lambda stamp: insight.suggest(index,stamp),
        "/api/reviewed_plan": lambda group,stamp,module,parts=None: curation.package(index,group,stamp,module,parts=parts),
        "/api/reviewed_create": lambda group,stamp,module,preview,parts=None: curation.package(index,group,stamp,module,preview,parts),
        "/api/curation_preview": lambda **kw: curation.preview(index,**kw),
        "/api/curation_apply": lambda **kw: curation.apply(index,**kw),
        "/api/curation_template": lambda group,stamp: curation.template(index,group,stamp),
        "/api/architecture_detail": lambda **kw: architecture.detail(index,**kw),
        "/api/architecture_source": lambda key,stamp: architecture.source(index,key,stamp),
        "/api/architecture_export": lambda stamp: architecture.export(index,stamp),
        "/api/boundary_plan": lambda query,stamp,provider="local",limit=12: cycle.prepare(index,query,stamp,provider,limit),
        "/api/flow": lambda key: diagram(index, key),
        "/api/structured": lambda **kw: inspect_flow(index,**kw),
        "/api/domain": lambda **kw: domains.aggregate(index,**kw),
        "/api/memories": lambda **kw: memory.find(index,**kw),
        "/api/propose": lambda **kw: memory.propose(index,**kw),
        "/api/decide": lambda **kw: memory.decide(index,**kw),
        "/api/timeline": lambda **kw: memory.timeline(index,**kw),
        "/api/sandbox_preview": lambda **kw: sandbox.preview(index,**kw),
        "/api/sandbox_create": lambda **kw: sandbox.create(index,**kw),
        "/api/sync_jobs": lambda: sync.jobs(index),
        "/api/skills": lambda: learning.history(index),
        "/api/refactor": lambda key,goal,provider="local": agent.suggest(index,key,goal,provider),
        "/api/exchange": lambda key: exchange.catalog(index,key),
        "/api/share": lambda version,stamp: exchange.publish(index,version,stamp),
        "/api/adoption": lambda **kw: exchange.decide(index,**kw),
        "/api/skill_decide": lambda **kw: learning.decide(index,**kw),
        "/api/link_preview": lambda **kw: links.propose(index,**kw),
        "/api/link_apply": lambda **kw: links.apply(index,**kw),
        "/api/compare_observations": compare_observations,
        "/api/sync_scan": lambda job: sync.scan(index,job),
        "/api/sync_accept": lambda job,stamp: sync.accept(index,job,stamp),
        "/api/sync_plan": lambda **kw: sync.plan(index, **kw),
        "/api/sync_apply": lambda **kw: sync.apply(index, **kw),
        "/api/sandbox_draft": lambda **kw: sandbox.from_draft(index,**kw),
        "/api/browse": lambda **kw: units.browse(index,**kw),
        "/api/paths": lambda **kw: context.paths(index,**kw),
        "/api/route": lambda **kw: context.route(index,**kw),
        "/api/context": lambda **kw: context.pack(index,**kw),
        "/api/checkpoint": lambda **kw: context.save(index,**kw),
        "/api/checkpoints": lambda: context.history(index),
        "/api/resume": lambda **kw: context.resume(index,**kw),
        "/api/graph": lambda **kw: graph_evidence(index, **kw),
        "/api/assess": lambda **kw: assess(index, **kw),
        "/api/impact": lambda **kw: analyze(index, **kw),
        "/api/detail": index.detail,
        "/api/review": index.review,
        "/api/history": index.history,
        "/api/refresh": refresh,
        "/api/registry": lambda **kw: registry.entries(index,**kw),
        "/api/templates": lambda: operations.templates(index),
        "/api/register_adapter": lambda **kw: registry.register_adapter(index,**kw),
        "/api/revisions": lambda **kw: registry.revisions(index,**kw),
        "/api/declare": lambda **kw: registry.declare(index,**kw),
        "/api/plan": lambda **kw: operations.plan(index,**kw),
        "/api/replay": lambda **kw: versions.replay(index,**kw),
        "/api/save": lambda **kw: versions.save(index,**kw),
        "/api/open": lambda **kw: versions.open_version(index,**kw),
        "/api/versions": lambda: versions.history(index),
        "/api/compare": lambda **kw: versions.compare_versions(index,**kw),
    }
    if not isinstance(args, dict):
        raise ValueError
    structures = {"/api/registry": {"offset":int},
                  "/api/desk": {"replay":bool},
                  "/api/advice_preview": {"keys":list,"replay":bool},
                  "/api/advice_grant": {"keys":list,"replay":bool,"budget":int},
                  "/api/advice_send": {"keys":list,"replay":bool},
                  "/api/layers": {"offset":int,"replay":bool},
                  "/api/investigate": {"budget":int,"replay":bool},
                  "/api/citation": {"line":int,"replay":bool},
                  "/api/questions": {"replay":bool},
                  "/api/relocate_plan": {"parts":dict,"group":int},
                  "/api/relocate_create": {"parts":dict,"group":int},
                  "/api/panorama": {"expanded":dict,"offset":int},
                  "/api/focus": {"only":bool},
                  "/api/sheet": {"keys":list},
                  "/api/sheet_plan": {"keys":list,"revision":int,"group":int},
                  "/api/sheet_create": {"keys":list,"revision":int,"group":int},
                  "/api/correlate": {"rows":list},
                  "/api/save_sheet": {"keys":list,"revision":int,"drawing":dict},
                  "/api/health": {"offset":int},
                  "/api/diagnose": {"revision":int},
                  "/api/knowledge": {"offset":int,"packet":dict},
                  "/api/knowledge_card": {"offset":int},
                  "/api/architecture": {"offset":int},
                  "/api/explore": {"offset":int,"child_offset":int},
                  "/api/curations": {"offset":int},
                  "/api/business_catalog": {"offset":int},
                  "/api/understand": {"pinned":list},
                  "/api/reviewed_plan": {"group":int,"parts":dict},
                  "/api/reviewed_create": {"group":int,"parts":dict},
                  "/api/curation_preview": {"keys":list,"group":int},
                  "/api/curation_apply": {"keys":list,"group":int},
                  "/api/curation_template": {"group":int},
                  "/api/architecture_detail": {"offset":int},
                  "/api/memories": {"offset":int},
                  "/api/propose": {"parent":int},
                  "/api/decide": {"version":int},
                  "/api/timeline": {"version":int},
                  "/api/sandbox_preview": {"keys":list},
                  "/api/sandbox_create": {"keys":list},
                  "/api/link_preview": {"order":int},
                  "/api/link_apply": {"order":int},
                  "/api/skill_decide": {"version":int},
                  "/api/share": {"version":int},
                  "/api/adoption": {"version":int},
                  "/api/sandbox_draft": {"epoch":int,"state":dict},
                  "/api/browse": {"offset":int},
                  "/api/paths": {"choices":dict},
                  "/api/context": {"budget":int},
                  "/api/checkpoint": {"budget":int},
                  "/api/resume": {"version":int},
                  "/api/register_adapter": {"epoch":int},
                  "/api/declare": {"revision":int, "inputs":dict},
                  "/api/plan": {"order":int, "epoch":int, "adapter":dict, "bindings":dict},
                  "/api/replay": {"state":dict, "epoch":int},
                  "/api/save": {"state":dict, "parent":int, "epoch":int},
                  "/api/open": {"version":int},
                  "/api/compare": {"first":int,"second":int},
                  "/api/assess": {"bindings": dict, "order": int},
                  "/api/impact": {"moves": dict, "removed": list, "added": list}}
    for key, value in args.items():
        expected = structures.get(path, {}).get(key, int if key in ("depth", "limit", "k") else str)
        if type(value) is not expected:
            raise ValueError
    return routes[path](**args)


def maximum_body(path):
    if path in ("/api/impact","/api/replay","/api/save"):
        return 262144
    if path=="/api/knowledge":
        return 131072
    if path in ("/api/compare_observations","/api/correlate"):
        return 8388608
    return 32768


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
        if self.server.window and self.path.startswith("/api/advice_"):
            header=self.headers.get("X-Atlas-Window","")
            if not header.isascii() or not secrets.compare_digest(header,self.server.window):
                return self.reply(403,{"error":"请使用本次启动时终端显示的完整地址重新打开咨询窗口。"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= maximum_body(self.path):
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
    server.window=secrets.token_hex(24) if getattr(index,"allow_models",False) is True else ""
    return server
