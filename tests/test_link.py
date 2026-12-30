from pathlib import Path

from atlas import sandbox, sync, memory
from atlas.workbench import dispatch
from .test_flow import Fixture,ROOT


class Link(Fixture):
    def setUp(self):
        super().setUp()
        self.idx=self.index()
        args=(ROOT,[n["id"] for n in self.idx.graph(ROOT)["nodes"]],"tickets")
        self.job=sandbox.create(self.idx,*args,sandbox.preview(self.idx,*args)["stamp"])
        self.parent=sync.scan(self.idx,self.job["job"])
        self.params=dict(job=self.job["job"],stamp=self.parent["stamp"],source=ROOT,order=2,action="insert")

    def operate(self,params):
        preview=dispatch(self.idx,"/api/link_preview",params)
        return dispatch(self.idx,"/api/link_apply",dict(**params,preview=preview["stamp"]))

    def test_call_site_only_and_exact_remove(self):
        before=self.job
        added=self.operate(self.params)
        self.assertNotEqual(added["job"],before["job"])
        self.assertNotEqual(before["hashes"]["candidate"],added["hashes"]["candidate"])
        state=sync.scan(self.idx,added["job"])
        self.assertFalse(state["blocked"])
        self.assertEqual(state["nodes"],self.parent["nodes"])
        edge,=state["links"]
        self.assertEqual(edge["target"],"actions.py::approve_ticket")
        self.assertEqual(edge["arguments"][0]["text"],"ticket")
        self.assertIn("approve",edge["condition"])
        content=(Path(added["directory"])/"candidate/_atlas_tickets/handler.py").read_text(encoding="utf8")
        self.assertIn(edge["name"]+"(_atlas_get_approve_ticket(), ticket)",content)
        self.assertIn("_atlas_get_reject_ticket()(ticket)",content)
        removed=self.operate(dict(self.params,job=added["job"],stamp=state["stamp"],action="remove"))
        self.assertEqual(before["hashes"],removed["hashes"])
        self.assertTrue(self.idx.matches_disk())

    def test_guard_malformed_or_stale(self):
        for changes in (dict(order=999),dict(order=6),dict(action="remove"),dict(action="execute"),
                        dict(stamp="old"),dict(order=True)):
            with self.assertRaises(ValueError):
                self.operate(dict(self.params,**changes))
        preview=dispatch(self.idx,"/api/link_preview",self.params)
        item=memory.propose(self.idx,ROOT,"保留","freeze")
        memory.decide(self.idx,item["id"],"confirm")
        with self.assertRaises(ValueError):
            dispatch(self.idx,"/api/link_apply",dict(self.params,preview=preview["stamp"]))

    def test_composition_and_tamper(self):
        first=self.operate(self.params)
        state=sync.scan(self.idx,first["job"])
        params=dict(self.params,job=first["job"],stamp=state["stamp"])
        with self.assertRaises(ValueError):
            self.operate(params)
        second=self.operate(dict(params,order=3))
        self.assertEqual(len(sync.scan(self.idx,second["job"])["links"]),2)
        path=Path(first["directory"])/"candidate/_atlas_tickets/handler.py"
        path.write_bytes(path.read_bytes()+b"# manual change")
        self.assertTrue(sync.scan(self.idx,first["job"])["blocked"])

    def test_learning_is_reviewed_and_reversible(self):
        from atlas.context import pack
        self.operate(self.params)
        all_skills=lambda:dispatch(self.idx,"/api/skills",{})
        first,=all_skills()
        self.assertTrue(first["tested"])
        self.assertEqual(first["state"],"pending")
        self.assertFalse(pack(self.idx,ROOT)["skills"])
        def decide(item,action):
            return dispatch(self.idx,"/api/skill_decide",dict(version=item["id"],stamp=item["stamp"],action=action))
        decide(first,"enable")
        self.assertEqual(pack(self.idx,ROOT)["skills"],[first["id"]])
        with self.assertRaises(ValueError):
            decide(first,"enable")
        self.operate(dict(self.params,order=3))
        second,active=all_skills()
        self.assertEqual(second["revision"],2)
        self.assertEqual(len(second["checks"]),2)
        self.assertEqual(pack(self.idx,ROOT)["skills"],[first["id"]])
        decide(second,"enable")
        self.assertEqual(pack(self.idx,ROOT)["skills"],[second["id"]])
        decide(all_skills()[1],"restore")
        self.assertEqual(pack(self.idx,ROOT)["skills"],[first["id"]])
        decide(all_skills()[1],"withdraw")
        self.assertFalse(pack(self.idx,ROOT)["skills"])

    def test_stale_or_corrupted_proof_cannot_publish(self):
        job=self.operate(self.params)
        item,=dispatch(self.idx,"/api/skills",{})
        path=Path(job["directory"])/"candidate/_atlas_tickets/handler.py"
        path.write_bytes(b"")
        with self.assertRaises(ValueError):
            dispatch(self.idx,"/api/skill_decide",dict(version=item["id"],stamp=item["stamp"],action="enable"))

    def test_choosing_removed_report_compares_its_own_observations(self):
        import json
        record=dict(api={"f":{"signature":"f(x)"}},rows=[
            dict(case="a",result=3,state={},trace=["f"],branches=["1"],exception=None)
        ],exit=0,unchanged=True)
        removed=dict(record,rows=[dict(record["rows"][0],result=4)])
        raw=json.dumps(dict(cases=[["a",3]],baseline=record,candidate=record,removed=removed))
        self.assertEqual(dispatch(self.idx,"/api/compare_observations",dict(raw=raw))["status"],"matched")
        result=dispatch(self.idx,"/api/compare_observations",dict(raw=raw,side="removed"))
        self.assertEqual(result["status"],"different")
        self.assertIn('"result": 4',result["display"]["removed"][0])

    def test_never_inherit_rejected_or_withdrawn_checks(self):
        from atlas import learning
        self.operate(self.params)
        previous,=learning.history(self.idx)
        learning.decide(self.idx,previous["id"],previous["stamp"],"reject")
        self.operate(dict(self.params,order=3))
        new=learning.history(self.idx)[0]
        self.assertEqual([x["order"] for x in new["checks"]],[3])
        learning.decide(self.idx,new["id"],new["stamp"],"enable")
        enabled=learning.history(self.idx)[0]
        learning.decide(self.idx,enabled["id"],enabled["stamp"],"withdraw")
        self.operate(self.params)
        self.assertEqual([x["order"] for x in learning.history(self.idx)[0]["checks"]],[2])

    def test_enabled_playbooks_remain_withdrawable(self):
        from atlas import learning
        self.operate(self.params)
        item,=learning.history(self.idx)
        learning.decide(self.idx,item["id"],item["stamp"],"enable")
        with self.idx.db:
            self.idx.db.executemany("""INSERT INTO engineering.recipes(node,revision,snapshot,epoch,body,status)
                SELECT node,?,snapshot,epoch,body,'pending' FROM engineering.recipes WHERE id=?""",
                ((i,item["id"]) for i in range(2,103)))
        enabled,=[s for s in learning.history(self.idx) if s["state"]=="enabled"]
        learning.decide(self.idx,enabled["id"],enabled["stamp"],"withdraw")

    def test_manual_cr_only_line_endings(self):
        path=Path(self.job["directory"])/"candidate/_atlas_tickets/handler.py"
        path.write_bytes(path.read_bytes().replace(b"\n",b"\r"))
        state=sync.scan(self.idx,self.job["job"])
        accepted=sync.accept(self.idx,self.job["job"],state["stamp"])
        job=self.operate(dict(self.params,stamp=accepted["stamp"]))
        self.assertEqual(len(job["links"]),1)
