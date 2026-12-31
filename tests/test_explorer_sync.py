from pathlib import Path
from atlas import curation, context, sync
from .test_flow import Fixture, ROOT
from .test_insight import api


class Guided(Fixture):
    def setUp(self):
        super().setUp()
        self.idx = self.index()
        self.keys = [n["id"] for n in self.idx.graph(ROOT)["nodes"]]
        self.review("assign", label="工单处理中心", keys=self.keys, entry=ROOT)

    def review(self, action, **values):
        p = curation.preview(self.idx, stamp=curation.read(self.idx)["stamp"],
                             action=action, reason="核对分支", **values)
        return curation.apply(self.idx, preview=p["preview"], **p["input"])

    def test_memory_and_explicit_refactor(self):
        pack = context.pack(self.idx, ROOT, budget=400)
        self.assertIn("工单处理中心",pack["text"])
        self.assertEqual(pack["reviews"],[1])
        self.assertLessEqual(len(pack["text"]),400)
        self.assertIn(ROOT,pack["text"])
        saved = context.save(self.idx,ROOT,"test",pack["stamp"],budget=400)
        view = api(self.idx,"refactor",key=ROOT,provider="reviewed",goal="按校正提取")
        self.assertEqual(set(view["plan"]["keys"]),set(self.keys))
        self.assertEqual(api(self.idx,"refactor",key=ROOT,goal="local")["plan"]["keys"],[ROOT])
        self.review("retire",group=1)
        self.assertTrue(context.resume(self.idx,saved["id"])["stale"])
        self.assertEqual(context.pack(self.idx,ROOT)["reviews"],[])
        with self.assertRaises(ValueError):
            api(self.idx,"reviewed_create",**view["review"],preview=view["plan"]["stamp"])
        with self.assertRaises(ValueError):
            api(self.idx,"refactor",key=ROOT,provider="reviewed",goal="按校正提取")

    def test_dependency_change_pauses_memory(self):
        idx = self.index("def parent(): return child()\ndef child(): return 1")
        self.idx = idx
        self.review("assign", label="节点", keys=["a.py::parent"], entry="a.py::parent")
        self.assertEqual(context.pack(idx,"a.py::parent")["reviews"],[1])
        (idx.root/"a.py").write_bytes(b"def parent(): return child()\ndef child(): return 2")
        idx.refresh()
        self.assertEqual(context.pack(idx,"a.py::parent")["reviews"],[])

    def test_ordered_copy_preserves_accepted_bodies_and_paths(self):
        args = dict(group=1,stamp=curation.read(self.idx)["stamp"],module="first")
        preview = api(self.idx,"reviewed_plan",**args)
        job = api(self.idx,"reviewed_create",**args,preview=preview["stamp"])
        handler = Path(job["directory"])/"candidate/_atlas_first/handler.py"
        handler.write_bytes(handler.read_bytes().replace(b"return ",b"return  ",1))
        start = sync.scan(self.idx,job["job"])
        old = sync.accept(self.idx,job["job"],start["stamp"])
        args = dict(job=job["job"],stamp=old["stamp"],module="second",layout="flow")
        plan = api(self.idx,"sync_plan",**args)
        self.assertFalse(plan["blocked"])
        self.assertEqual(plan["arrangement"][0],ROOT)
        with self.assertRaises(ValueError):
            api(self.idx,"sync_apply",**dict(args,layout="keep"),preview=plan["stamp"])
        child = api(self.idx,"sync_apply",**args,preview=plan["stamp"])
        after = sync.scan(self.idx,child["job"])
        self.assertEqual(after["boundary"],old["boundary"])
        self.assertEqual(min(after["nodes"],key=lambda k: after["nodes"][k]["line"]),ROOT)
        for key, item in after["nodes"].items():
            self.assertEqual(item["source"],old["nodes"][key]["source"])
        self.assertTrue(self.idx.matches_disk())
        self.assertFalse(sync.scan(self.idx,job["job"])["dirty"])
