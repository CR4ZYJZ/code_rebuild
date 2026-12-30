from unittest.mock import patch
from .test_flow import Fixture, ROOT
from atlas.context import pack, save, resume, history, paths, route
from atlas.index import Index
from atlas.providers import Session, DIM
from atlas.registry import declare
from atlas.workbench import dispatch


class ContextTests(Fixture):
    def test_dead_calls_removed_and_early_exit_guard_retained(self):
        idx = self.index("def g(): pass\ndef dead():\n return 0\n g()\ndef live(ok):\n if not ok: return\n g()\n"
                         "def uncertain(xs):\n for x in xs: g()\n")
        self.assertFalse(route(idx,"a.py::dead","a.py::g")["found"])
        guard = route(idx,"a.py::live","a.py::g")["edges"][0]["condition"]
        self.assertIn("not (not ok)",guard)
        self.assertTrue(route(idx,"a.py::uncertain","a.py::g")["edges"][0]["uncertain"])

    def test_external_changes_invalidate_recovery_without_manual_refresh(self):
        idx = self.index("def f(): return 1")
        key = "a.py::f"
        old = pack(idx,key)
        saved = save(idx,key,"baseline",old["stamp"])
        (idx.root/"a.py").write_bytes(b"def f(): return 42")
        self.assertTrue(resume(idx,saved["id"])["stale"])
        with self.assertRaises(ValueError):
            save(idx,key,"outdated",old["stamp"])

    def test_other_window_refresh_cannot_relabel_new_paths(self):
        idx = self.index("def f(): return 1")
        other = Index(idx.root,self.base/"cache")
        self.addCleanup(other.close)
        (idx.root/"a.py").write_bytes(b"def f(): raise Exception()")
        other.refresh()
        for endpoint,params in [("paths",dict(key="a.py::f")),("browse",{}),
                                ("graph",dict(key="a.py::f")),("flow",dict(key="a.py::f"))]:
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                dispatch(idx,"/api/"+endpoint,params)

    def test_branch_filters_and_trace(self):
        idx = self.index()
        rows = paths(idx, ROOT)
        self.assertEqual([p["lines"] for p in rows["paths"]],
                         [[8,9,10,13,14,17],[8,9,12,13,14,17],[8,16]])
        self.assertEqual(paths(idx,ROOT,outcome="raise")["paths"][0]["lines"], [8,16])
        self.assertEqual(paths(idx,ROOT,choices={"8":True,"9":False})["paths"][0]["lines"],
                         [8,9,12,13,14,17])
        self.assertTrue(paths(idx,ROOT,limit=1)["truncated"])
        self.assertEqual(paths(idx,ROOT,choices={"9":True})["paths"][0]["lines"],[8,9,10,13,14,17])
        self.assertEqual(len(paths(idx,ROOT,choices={"9":True})["paths"]),1)
        links = route(idx,ROOT,"access.py::read_roles")["edges"]
        self.assertEqual([e["line"] for e in links],[8,3])
        self.assertIn("not",route(idx,ROOT,"actions.py::reject_ticket")["edges"][0]["condition"])
        self.assertFalse(route(idx,"actions.py::notify",ROOT)["found"])
        with self.assertRaises(ValueError):
            paths(idx, ROOT, choices={"7":False})

    def test_budget_restore_and_invalidation(self):
        idx = self.index()
        pin = "access.py::read_roles"
        plan = pack(idx,ROOT,budget=500,pin=pin)
        self.assertLessEqual(len(plan["text"]),500)
        self.assertTrue(plan["omitted"])
        self.assertEqual([n["id"] for n in plan["items"]][:3],
                         [ROOT,"access.py::check_permission",pin])
        self.assertIn("read_roles",plan["text"])
        version = save(idx,ROOT,"权限追踪",plan["stamp"],pin=pin,budget=500,note="验证团队条件")
        reopened = Index(idx.root,self.base/"cache")
        self.addCleanup(reopened.close)
        reopened.refresh()
        self.assertEqual(len(history(reopened)),1)
        restored = resume(reopened,version["id"])
        self.assertEqual(restored["context"],plan)
        self.assertFalse(restored["stale"])
        declare(reopened,idx.stats["snapshot"],pin,1,{},meaning="角色依据")
        self.assertTrue(resume(reopened,version["id"])["stale"])
        with self.assertRaises(ValueError):
            save(reopened,ROOT,"旧任务",plan["stamp"],budget=500,pin=pin)

    def test_removed_root_is_not_replayed_or_shared(self):
        idx = self.index("def f(): return 1")
        key = "a.py::f"
        v = save(idx,key,"test",pack(idx,key)["stamp"])
        (idx.root/"a.py").write_bytes(b"def g(): return 2\n")
        idx.refresh()
        result = resume(idx,v["id"])
        self.assertTrue(result["stale"])
        self.assertIsNone(result["context"])
        other = self.index()
        self.assertEqual(history(other),[])

    def test_limits_and_boundaries(self):
        idx = self.index("def f(x):\n for y in x: g(y)\n return 1\n")
        self.assertTrue(paths(idx,"a.py::f")["paths"][0]["uncertain"])
        with self.assertRaises(ValueError):
            dispatch(idx,"/api/context",{"key":"a.py::f","budget":False})
        with self.assertRaises(ValueError):
            pack(idx,"a.py::f",budget=2)

    def test_vectors_per_text_and_request_ceiling(self):
        idx = self.index()
        idx.online = True
        session = Session(idx, allowance=[2])
        def fake(model, payload):
            return dict(data=[dict(index=i,embedding=[float(len(s))]*DIM)
                              for i,s in enumerate(payload["input"])])
        with patch("atlas.providers.post",side_effect=fake) as post:
            session.embed("documents",["one","two"])
            second = session.embed("documents",["two","four"])
            self.assertEqual(post.call_args.args[1]["input"],["four"])
            self.assertEqual([v[0] for v in second],[3,4])
            self.assertEqual(session.embed("documents",["four","two"]),list(reversed(second)))
            self.assertIsNone(session.embed("query",["more"]))
            self.assertEqual(post.call_count,2)
            self.assertEqual(session.records[-1]["state"],"budget")
