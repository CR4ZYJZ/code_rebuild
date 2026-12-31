import json
from pathlib import Path
from atlas import sync,curation
from .test_flow import Fixture,ROOT
from .test_insight import api


class Parts(Fixture):
    def setUp(self):
        super().setUp()
        self.idx=self.index()
        keys=[r["id"] for r in self.idx.graph(ROOT)["nodes"]]
        p=curation.preview(self.idx,stamp=curation.read(self.idx)["stamp"],label="工单处理",
                           keys=keys,entry=ROOT,action="assign",reason="分成三组")
        book=curation.apply(self.idx,**p["input"],preview=p["preview"])
        self.args=dict(group=1,stamp=book["stamp"],module="work",
                       parts={k:k.split(".")[0] for k in keys})

    def test_split_isolated_roundtrip(self):
        p=api(self.idx,"reviewed_plan",**self.args)
        self.assertFalse(p["blocked"])
        self.assertEqual(len(p["crossings"]),5)
        job=api(self.idx,"reviewed_create",preview=p["stamp"],**self.args)
        root=Path(job["directory"])/"candidate"
        self.assertEqual(len(list(root.rglob("node.json"))),3)
        entry=root/"_atlas_work__review"
        self.assertEqual(json.loads((entry/"node.json").read_text(encoding="utf8"))["part"],"review")
        self.assertIn("_atlas_work__review.handler",(root/"review.py").read_text(encoding="utf8"))
        path=entry/"handler.py"
        path.write_bytes(path.read_bytes().replace(b"return ",b"return  ",1))
        scan=sync.scan(self.idx,job["job"])
        self.assertTrue(scan["dirty"])
        self.assertFalse(scan["blocked"])
        saved=sync.accept(self.idx,job["job"],scan["stamp"])
        args=(self.idx,job["job"],saved["stamp"],"repacked")
        plan=sync.plan(*args,layout="flow")
        output=sync.apply(*args,plan["stamp"],layout="flow")
        self.assertEqual(output["parts"],self.args["parts"])
        self.assertEqual(path.read_bytes(),(Path(output["directory"])/"candidate/_atlas_repacked__review/handler.py").read_bytes())
        self.assertEqual(len(sync.scan(self.idx,output["job"])["boundary"]["internal"]),8)
        self.assertTrue(self.idx.matches_disk())

    def test_layout_is_bound_to_preview_and_complete(self):
        p=api(self.idx,"reviewed_plan",**self.args)
        parts=self.args["parts"]
        for invalid in ({}, {**parts,ROOT:"../outside"},{**parts,"unknown":"x"},dict.fromkeys(parts,"only")):
            with self.assertRaises(ValueError):
                api(self.idx,"reviewed_plan",**dict(self.args,parts=invalid))
        with self.assertRaises(ValueError):
            api(self.idx,"reviewed_create",preview=p["stamp"],**dict(self.args,parts={**parts,ROOT:"other"}))
        self.assertEqual(sync.jobs(self.idx),[])

    def test_same_logical_name_different_source_packages(self):
        idx=self.index("from pkg.b import helper\ndef run(): return helper()")
        (idx.root/"pkg").mkdir()
        (idx.root/"pkg/__init__.py").write_bytes(b"")
        (idx.root/"pkg/b.py").write_bytes(b"def helper(): return calc()\ndef calc(): return 1")
        idx.refresh()
        value={"a.py::run":"work","pkg/b.py::helper":"work","pkg/b.py::calc":"utils"}
        p=curation.preview(idx,stamp=curation.read(idx)["stamp"],label="计算",keys=list(value),
                          entry="a.py::run",action="assign",reason="跨源目录")
        approved=curation.apply(idx,**p["input"],preview=p["preview"])
        plan=api(idx,"reviewed_plan",group=1,stamp=approved["stamp"],module="calc",parts=value)
        self.assertFalse(plan["blocked"])
        self.assertEqual(len(plan["crossings"]),2)
        self.assertEqual(len(plan["packages"]),3)

    def test_dead_call_is_not_counted_as_a_crossing(self):
        idx=self.index("def a():\n return b()\n c()\ndef b(): return 1\ndef c(): return 2")
        layout={"a.py::a":"one","a.py::b":"two","a.py::c":"two"}
        p=curation.preview(idx,stamp=curation.read(idx)["stamp"],label="结果",keys=list(layout),
                          entry="a.py::a",action="assign",reason="核对路径")
        approved=curation.apply(idx,**p["input"],preview=p["preview"])
        plan=api(idx,"reviewed_plan",group=1,stamp=approved["stamp"],module="result",parts=layout)
        self.assertEqual([e["target"] for e in plan["crossings"]],["a.py::b"])
