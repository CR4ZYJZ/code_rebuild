import tempfile
import unittest
from pathlib import Path

from atlas.index import Index


class ProjectTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "src"
        self.root.mkdir()
        self.index = Index(self.root, Path(temp.name) / "cache")
        self.addCleanup(self.index.close)

    def put(self, name, code):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(code, encoding="utf8")
        return path

    def test_read_only_and_exact_call_site(self):
        self.put("pkg/__init__.py", "")
        self.put("pkg/core.py", "def save(): pass\n")
        self.put("other.py", "def save(): pass\n")
        self.put("pkg/app.py", "raise RuntimeError('must not execute')\n"
                 "from .core import save as write\n"
                 "def review(ok):\n    if ok:\n        write()\n    else:\n        unknown.save()\n")
        self.assertEqual(self.index.refresh()["parsed"], 4)
        source = "pkg/app.py::review"
        graph = self.index.graph(source)
        self.assertEqual([e["target"] for e in graph["edges"]], ["pkg/core.py::save"])
        self.assertEqual(graph["edges"][0]["line"], 5)
        self.assertEqual(graph["edges"][0]["condition"], "ok")
        self.assertEqual(self.index.detail(source)["unresolved"][0]["expression"], "unknown.save")
        self.assertEqual(len(list(self.root.rglob("*"))), 5)

    def test_incremental_and_reviews_follow_evidence(self):
        self.put("a.py", "from b import f\ndef run(): return f()\n")
        key = "a.py::run"
        self.index.refresh()
        first = self.index.detail(key)
        self.index.review(key, "verified", "checked alias", first["stamp"])
        self.assertEqual(self.index.refresh()["parsed"], 0)
        self.assertEqual(self.index.detail(key)["review"]["state"], "verified")
        other = self.put("b.py", "def f(): return 2\n")
        stats = self.index.refresh()
        self.assertEqual((stats["parsed"], stats["reused"], stats["edges"]), (1, 1, 1))
        self.assertEqual(self.index.detail(key)["review"]["state"], "stale")
        with self.assertRaises(ValueError):
            self.index.review(key, "verified", "obsolete", first["stamp"])
        other.unlink()
        self.assertEqual(self.index.refresh()["removed"], 1)
        self.assertEqual(self.index.graph(key)["edges"], [])

    def test_cycle_backtrace_branch_and_bad_file(self):
        self.put("bad.py", "def !")
        self.put("loop.py", "class Flow:\n    def a(self): self.b()\n"
                 "    def b(self): self.a()\n")
        stats = self.index.refresh()
        self.assertEqual(stats["warnings"][0]["path"], "bad.py")
        a = "loop.py::Flow.a"
        self.assertEqual(len(self.index.graph(a, "both", 8)["edges"]), 2)
        self.assertEqual(self.index.graph(a, "in", 1)["edges"][0]["source"], "loop.py::Flow.b")
        self.assertTrue(self.index.graph(a, limit=1)["truncated"])
        self.assertEqual(self.index.refresh()["warnings"], stats["warnings"])

    def test_cache_cannot_be_in_target(self):
        with self.assertRaises(ValueError):
            Index(self.root, self.root / "badcache")

    def test_blind_search_and_call_chain(self):
        from atlas.search import search
        self.put("tickets.py", "def review_ticket(): check_permission()\n"
                 "def check_permission(): read_roles()\ndef read_roles(): pass\n")
        self.index.refresh()
        self.assertEqual(search(self.index, "工单审核流程")[0]["id"], "tickets.py::review_ticket")
        self.assertEqual(search(self.index, "readRoles")[0]["id"], "tickets.py::read_roles")
        self.assertEqual(search(self.index, "火星地表温度"), [])
        self.assertEqual(search(self.index, "工单审核流程", "keyword"), [])
        graph_hits = search(self.index, "review_ticket", "graph")
        self.assertIn("tickets.py::check_permission", [n["id"] for n in graph_hits])


    def test_shadowing_and_exact_short_name(self):
        from atlas.search import search
        self.put("lib.py", "def a(): return 1\n")
        self.put("app.py", "from lib import a\n"
                 "def f(a): return a()\n"
                 "def g():\n    a = lambda: 2\n    return a()\n"
                 "def h(): return a()\n")
        self.assertEqual(self.index.refresh()["edges"], 1)
        self.assertEqual(search(self.index, "a")[0]["id"], "lib.py::a")

    def test_alias_path_and_repeated_call_sites(self):
        self.put("a.py", "def store(): pass\n")
        self.put("b.py", "import a as db\nasync def record():\n    db.store()\n    db.store()\n")
        self.index.refresh()
        edges = self.index.graph("b.py::record", "both")["edges"]
        self.assertEqual([e["line"] for e in edges], [3, 4])
        self.assertEqual([e["order"] for e in edges], [1, 2])

    def test_review_audit_survives_deleted_functions(self):
        target = self.put("a.py", "def run(): pass\n")
        key = "a.py::run"
        self.index.refresh()
        stamp = self.index.detail(key)["stamp"]
        self.index.review(key, "question", "first", stamp)
        self.index.review(key, "verified", "second", stamp)
        target.rename(self.root / "b.py")
        self.index.refresh()
        self.assertEqual(self.index.detail("b.py::run")["review"]["state"], "pending")
        history = self.index.history()
        self.assertEqual([r["note"] for r in history], ["second", "first"])
        self.assertEqual(history[0]["id"], key)
        self.assertEqual(history[0]["stamp"], stamp)
        self.assertEqual(history[0]["state"], "verified")

    def test_bounded_fanout(self):
        self.put("hub.py", "def run():\n" + "    run()\n" * 410)
        self.index.refresh()
        graph = self.index.graph("hub.py::run")
        self.assertTrue(graph["truncated"])
        self.assertEqual(len(graph["edges"]), 300)
        self.assertIn("edges", graph["limits"])

    def test_static_lexical_scope_overrides_import_and_preserves_unknowns(self):
        self.put("lib.py", "def f(): pass\n")
        self.put("app.py", "from lib import f\ndef f(): pass\n"
                 "def run(): f()\n"
                 "def wrapper(f):\n    def inner(): f()\n    inner()\n"
                 "def other():\n    if flag: f()\n    f = callback\n")
        self.index.refresh()
        linked = self.index.graph("app.py::run")["edges"]
        self.assertEqual([e["target"] for e in linked], ["app.py::f"])
        inner = "app.py::wrapper.<locals>.inner"
        self.assertEqual([e["target"] for e in self.index.graph("app.py::wrapper")["edges"]], [inner])
        self.assertEqual(self.index.detail(inner)["unresolved"][0]["expression"], "f")
        self.assertEqual(self.index.graph("app.py::other")["edges"], [])

    def test_source_uses_python_physical_line_boundaries(self):
        self.put("source.py", "# header\f\ndef go():\n    return check()\n")
        self.index.refresh()
        fn = self.index.detail("source.py::go")
        self.assertEqual(fn["source"], "def go():\n    return check()")
        self.assertEqual(fn["calls"][0]["line"], 3)

    def test_parser_change_invalidates_cache_without_losing_history(self):
        from unittest.mock import patch
        self.put("code.py", "def run(): pass\n")
        self.index.refresh()
        key = "code.py::run"
        self.index.review(key, "verified", "ok", self.index.detail(key)["stamp"])
        with patch("atlas.index.PARSER_FINGERPRINT", "a different interpreter or parser", create=True):
            self.assertEqual(self.index.refresh()["parsed"], 1)
            self.assertEqual(self.index.refresh()["parsed"], 0)
            self.assertEqual(self.index.history()[0]["note"], "ok")
