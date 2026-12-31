from pathlib import Path
import json
from atlas import curation,sync
from .test_flow import Fixture,ROOT
from .test_insight import api


class ReviewedSync(Fixture):
    def setUp(self):
        super().setUp()
        self.idx=self.index()
        plan=curation.preview(self.idx,stamp=curation.read(self.idx)["stamp"],action="assign",reason="复核通过",
            label="工单复审",keys=[n["id"] for n in self.idx.graph(ROOT)["nodes"]],entry=ROOT)
        self.saved=curation.apply(self.idx,**plan["input"],preview=plan["preview"])
        self.args=dict(group=1,stamp=self.saved["stamp"],module="workflow")

    def create(self):
        preview=api(self.idx,"reviewed_plan",**self.args)
        return api(self.idx,"reviewed_create",**self.args,preview=preview["stamp"])

    def test_reviewed_package_roundtrip(self):
        job=self.create()
        folder=Path(job["directory"])/"candidate/_atlas_workflow"
        self.assertEqual(json.loads((folder/"node.json").read_text(encoding="utf8"))["business"]["label"],"工单复审")
        first=sync.scan(self.idx,job["job"])
        self.assertEqual(first["business"]["entry"],ROOT)
        self.assertEqual(len(first["boundary"]["internal"]),8)
        code=folder/"handler.py"
        code.write_bytes(code.read_bytes().replace(b"return ",b"return  ",1))
        delta=sync.scan(self.idx,job["job"])
        self.assertTrue(delta["dirty"])
        self.assertFalse(delta["blocked"])
        accepted=sync.accept(self.idx,job["job"],delta["stamp"])
        args=(self.idx,job["job"],accepted["stamp"],"vnext")
        plan=sync.plan(*args)
        child=sync.apply(*args,plan["stamp"])
        self.assertEqual(sync.scan(self.idx,child["job"])["business"],first["business"])
        self.assertEqual(code.read_bytes(),(Path(child["directory"])/"candidate/_atlas_vnext/handler.py").read_bytes())

    def test_behavioral_change_and_retired_boundary_block(self):
        job=self.create()
        code=Path(job["directory"])/"candidate/_atlas_workflow/handler.py"
        before=code.read_bytes()
        code.write_bytes(before.replace(b"_atlas_get_notify()(ticket)",b"pass"))
        delta=sync.scan(self.idx,job["job"])
        self.assertTrue(delta["blocked"])
        self.assertEqual(len(delta["boundary"]["internal"]),7)
        with self.assertRaises(ValueError):
            sync.accept(self.idx,job["job"],delta["stamp"])
        code.write_bytes(before)
        plan=curation.preview(self.idx,stamp=self.saved["stamp"],action="retire",reason="撤销",group=1)
        curation.apply(self.idx,**plan["input"],preview=plan["preview"])
        self.assertTrue(sync.scan(self.idx,job["job"])["blocked"])
        with self.assertRaises(ValueError):
            self.create()
        self.assertTrue(self.idx.matches_disk())
