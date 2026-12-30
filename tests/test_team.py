from copy import deepcopy

from atlas import boundary,cycle,team
from .test_flow import Fixture


class Team(Fixture):
    def setUp(self):
        super().setUp()
        self.idx=self.index()
        self.view=boundary.discover(self.idx,"工单审核流程")
        self.offer=cycle.prepare(self.idx,self.view["query"],self.view["stamp"])
        self.cases=[["ok",1]]
        self.policy=lambda rows:rows==[["suite","ok"]]

    def observe(self,job):
        row=dict(case="ok",result=1,exception=None,trace=job["keys"],branches=["yes"],state={})
        base=dict(exit=0,api={k:dict(signature="()") for k in job["keys"]},unchanged=True,rows=[row])
        suite=dict(ok=True,exit=0,unchanged=True,ran=1,rows=[["suite","ok"]])
        return dict(cases=self.cases,baseline=base,candidate=deepcopy(base),
                    suites=dict(baseline=suite,candidate=deepcopy(suite)))

    def collaborate(self,inspect):
        return team.run(self.idx,self.view,self.offer,inspect,cases=self.cases,expected=self.policy)

    def test_roles_and_review_replay(self):
        self.assertEqual(self.offer["team"][0]["data"]["modules"],3)
        self.assertFalse((self.idx.cache/"sandboxes").exists())
        run=self.collaborate(self.observe)
        self.assertEqual([r["role"] for r in run["handoffs"]],["architecture","extraction","verification","review"])
        self.assertEqual(team.audit(self.view,run,self.cases,self.policy),"matched")
        for key in ("trace","handoff","scope","graph"):
            copy=deepcopy(run)
            if key=="trace":
                copy["attempts"][0]["observations"]["candidate"]["rows"][0]["state"]={"tamper":1}
            elif key=="handoff":
                copy["handoffs"][0]["data"]["modules"]=30
            elif key=="scope":
                copy["requested"].pop()
            else:
                copy["attempts"][0]["graph"]="stale"
            with self.assertRaises(ValueError):
                team.audit(self.view,copy,self.cases,self.policy)

    def test_modified_selection_never_runs(self):
        self.offer["team"][1]["data"]["keys"].pop()
        with self.assertRaises(ValueError):
            self.collaborate(lambda job:self.fail("handoff should be checked first"))

    def test_uncovered_functions_and_wrong_suite_never_pass(self):
        def short(job):
            r=self.observe(job)
            r["baseline"]["rows"][0]["trace"]=r["candidate"]["rows"][0]["trace"]=job["keys"][:1]
            return r
        self.assertEqual(self.collaborate(short)["status"],"unverified")
        self.policy=lambda rows:False
        self.assertEqual(self.collaborate(self.observe)["status"],"unverified")

    def test_baseline_drift_blocks_review(self):
        def edited(job):
            from pathlib import Path
            (Path(job["directory"])/"baseline/review.py").write_bytes(b"")
            return self.observe(job)
        with self.assertRaises(ValueError):
            self.collaborate(edited)
        self.assertTrue(self.idx.matches_disk())
