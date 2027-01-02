import json
import tempfile
import unittest
from http.client import HTTPConnection
from pathlib import Path

from atlas.index import Index
from atlas.workbench import create_server


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "fixture"
        root.mkdir()
        self.file = root / "app.py"
        self.code = "def run(): return 1\n"
        self.file.write_text(self.code, encoding="utf8")
        self.index = Index(root, Path(tmp.name, "cache"))
        self.addCleanup(self.index.close)
        self.index.refresh()
        self.server = create_server(self.index, 0)
        self.addCleanup(self.server.server_close)
        self.port = self.server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"

    def request(self, path, data=None, **headers):
        client = HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(client.close)
        options = {"Origin": self.origin, "Content-Type": "application/json", **headers}
        client.request("GET" if data is None else "POST", path, json.dumps(data), options)
        self.server.handle_request()
        response = client.getresponse()
        return response.status, response.read()

    def api(self, route, **kw):
        status, body = self.request("/api/" + route, kw)
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def test_consultation_http_requires_capability_for_enabled_window(self):
        self.index.allow_models=True
        with create_server(self.index,0) as active:
            self.server=active
            self.port=active.server_port
            self.origin=f"http://127.0.0.1:{self.port}"
            self.assertEqual(self.request("/api/advice_preview",{})[0],403)
            self.assertEqual(self.request("/api/advice_revoke",{},**{"X-Atlas-Window":"not-a-window"})[0],403)
            self.assertGreaterEqual(len(active.window),32)
            headers={"X-Atlas-Window":active.window}
            self.assertEqual(self.request("/api/advice_status",{},**headers)[0],200)
            self.assertEqual(self.request("/api/advice_grant",{},**headers)[0],400)
            self.assertEqual(self.request("/api/advice_send",{},Origin="https://example.org",**headers)[0],403)
            self.assertEqual(self.request("/api/runtime_info",{})[0],200)

    def test_local_only_and_read_only(self):
        self.assertEqual(self.request("/")[0], 200)
        self.assertEqual(self.request("/../app.py")[0], 404)
        self.assertEqual(self.request("/api/status", {}, Origin="https://example.org")[0], 403)
        self.assertEqual(self.request("/api/status", {}, Host="example.org")[0], 403)
        self.assertEqual(self.request("/api/graph", {"key": "bad", "depth": 999})[0], 400)
        self.assertEqual(self.request("/api/refresh", {"path": ".."})[0], 400)
        self.assertEqual(self.api("status")["nodes"], 1)
        key = self.api("search", query="run")[0]["id"]
        self.assertEqual(self.api("graph", key=key)["nodes"][0]["id"], key)
        detail = self.api("detail", key=key)
        self.api("review", key=key, stamp=detail["stamp"], state="question", note="check")
        self.assertEqual(self.api("detail", key=key)["review"]["note"], "check")
        self.assertEqual(self.file.read_text(encoding="utf8"), self.code)
        self.file.write_text("def run(): return 2\n", encoding="utf8")
        self.api("refresh")
        self.assertEqual(self.api("detail", key=key)["review"]["state"], "stale")

    def test_graph_carries_review_evidence_for_offline_drafts(self):
        self.file.write_text("def run(user):\n    return router(user)\n", encoding="utf8")
        self.api("refresh")
        n = self.api("graph", key="app.py::run")["nodes"][0]
        self.assertEqual(n["signature"], "run(user)")
        self.assertEqual(n["unresolved"][0]["expression"], "router")
        self.assertEqual(n["unresolved"][0]["line"], 2)
        self.assertNotIn("source", n)

    def test_bindings_and_impact_cannot_replace_the_indexed_graph(self):
        self.file.write_text("def run(x: int): return sink(x)\n"
                             "def step(x: int) -> str: return str(x)\n"
                             "def sink(x: int): pass\n", encoding="utf8")
        snapshot = self.api("refresh")["snapshot"]
        key = "app.py::run"
        target = "app.py::sink"
        via = "app.py::step"
        graph = self.api("graph", key=key)
        self.assertEqual(graph["nodes"][0]["contract"]["inputs"][0]["type"], "int")
        args = dict(snapshot=snapshot, source=key, target=target, via=via, order=1,
                    bindings={"target.x": "result"})
        self.assertEqual(self.api("assess", **args)["status"], "blocked")
        args["snapshot"] = "obsolete"
        self.assertEqual(self.request("/api/assess", args)[0], 400)
        impact = self.api("impact", snapshot=snapshot, removed=[[key, target, 1]],
                          added=[[key, via], [via, target]], moves={key: "entry"})
        self.assertEqual(len(impact["direct"]), 3)
        self.assertEqual(self.api("graph", key=key), graph)
        self.assertEqual(self.request("/api/impact", {"snapshot":snapshot,"moves":{"x": 1}})[0],400)

    def test_registry_and_version_endpoints(self):
        api = self.api
        stat = api("status")
        key = "app.py::run"
        ctx = dict(snapshot=stat["snapshot"], epoch=stat["epoch"])
        self.assertEqual(api("registry")["items"][0]["id"],key)
        state = dict(key=key,direction="out",depth=1,events=[dict(kind="move",key=key,module="new")])
        saved = api("save",**ctx,state=state,title="v1")
        self.assertEqual(api("open",version=saved["id"])["moves"][key], "new")
        self.assertIn("new",str(api("compare",first=0,second=saved["id"])))
        api("declare",key=key,revision=1,snapshot=ctx["snapshot"],inputs={},meaning="运行")
        self.assertTrue(api("versions")[0]["stale"])
        self.assertEqual(self.request("/api/open",{"version":saved["id"]})[0],400)
        self.assertEqual(len(api("revisions",key=key)),2)
