from atlas.workbench import dispatch
from atlas.search import search
from .test_flow import Fixture,ROOT


class Boundary(Fixture):
    def test_bilingual(self):
        idx=self.index("def average_cost(): return 5\ndef paid(): return average_cost()\n")
        hits=search(idx,"求平均费用","bilingual")
        self.assertEqual(hits[0]["name"],"average_cost")
        self.assertIn("average"," ".join(hits[0]["reasons"]))
        self.assertEqual(search(idx,"paid 平均费用","bilingual")[0]["name"],"paid")
        self.assertFalse(search(idx,"未匹配的火山群","bilingual"))

    def test_ticket(self):
        idx=self.index()
        args=dict(query="工单审核流程")
        result=dispatch(idx,"/api/discover",args)
        self.assertEqual(result["key"],ROOT)
        self.assertEqual(len(result["edges"]),8)
        self.assertEqual(len({r["id"] for r in result["members"]}),8)
        self.assertTrue(all(r["reason"] and r["line"] for r in result["members"]))
        self.assertEqual(result,dispatch(idx,"/api/discover",args))
        small=dispatch(idx,"/api/discover",dict(args,limit=2))
        self.assertEqual(len(small["members"]),2)
        self.assertTrue(small["truncated"] and small["outside"])

    def test_reused_dependency_is_external_cycles_terminate(self):
        idx=self.index("def confirm_order(): submit(); shared(); unknown()\n"
                       "def submit(): confirm_order()\ndef shared(): return 2\n"
                       "def elsewhere(): shared()\ndef confirm_order_extra(): return 9\n")
        r=dispatch(idx,"/api/discover",dict(query="confirm_order"))
        self.assertEqual({m["id"] for m in r["members"]},{"a.py::confirm_order","a.py::submit"})
        self.assertEqual(r["outside"][0]["target"],"a.py::shared")
        self.assertEqual(r["unresolved"][0]["symbol"],"unknown")
        self.assertFalse(dispatch(idx,"/api/discover",dict(query="不存在的火山"))["members"])
        with self.assertRaises(ValueError):
            dispatch(idx,"/api/discover",dict(query="confirm_order",limit=50))

    def test_question_uses_cross_language(self):
        idx=self.index("def average_cost(): return 7")
        self.assertEqual(dispatch(idx,"/api/ask",dict(query="平均费用"))["hits"][0]["name"],"average_cost")

    def test_proposal_bound_to_snapshot(self):
        idx=self.index()
        args=dict(query="工单审核流程")
        view=dispatch(idx,"/api/discover",args)
        with self.assertRaises(ValueError):
            dispatch(idx,"/api/boundary_plan",dict(args,stamp="wrong"))
        proposal=dispatch(idx,"/api/boundary_plan",dict(args,stamp=view["stamp"]))
        self.assertEqual(len(proposal["plan"]["keys"]),8)
        self.assertFalse((idx.cache/"sandboxes").exists())

    def test_failure_creates_a_fresh_smaller_copy(self):
        from atlas import cycle
        idx=self.index()
        view=dispatch(idx,"/api/discover",dict(query="工单审核流程"))
        proposal=cycle.prepare(idx,view["query"],view["stamp"])
        copies=[]
        def inspect(job):
            copies.append(job["job"])
            return self.observe(1 if len(copies)>1 else 0)
        result=cycle.run(idx,view,proposal,inspect)
        self.assertEqual(result["status"],"partial")
        self.assertEqual(len(set(copies)),2)
        self.assertTrue(set(result["attempts"][1]["keys"])<set(result["attempts"][0]["keys"]))
        self.assertEqual(result["attempts"][0]["comparison"]["differences"][0]["fields"],["result"])
        self.assertTrue(idx.matches_disk())

    def observe(self,value):
        row=dict(case="case",result=1,exception=None,trace=[ROOT],branches=["yes"],state={})
        base=dict(exit=0,api={ROOT:dict(signature="()")},unchanged=True,rows=[row])
        suite=dict(ok=True,exit=0,unchanged=True,ran=1,rows=[["test","ok"]])
        return dict(cases=[["case",1]],baseline=base,candidate=dict(base,rows=[dict(row,result=value)]),
                    suites=dict(baseline=suite,candidate=suite))

    def test_unverified_never_passes_or_loops(self):
        from atlas import cycle
        idx=self.index()
        view=dispatch(idx,"/api/discover",dict(query="工单审核流程"))
        proposal=cycle.prepare(idx,view["query"],view["stamp"])
        bad=self.observe(1)
        bad["candidate"]["unchanged"]=False
        result=cycle.run(idx,view,proposal,lambda _:bad)
        self.assertEqual(result["status"],"unverified")
        self.assertEqual(len(result["attempts"]),1)

    def test_entry_cannot_be_dropped(self):
        from atlas import cycle,memory
        idx=self.index()
        lock=memory.propose(idx,ROOT,"保留入口","freeze")
        memory.decide(idx,lock["id"],"confirm")
        view=dispatch(idx,"/api/discover",dict(query="工单审核流程"))
        proposal=cycle.prepare(idx,view["query"],view["stamp"])
        result=cycle.run(idx,view,proposal,lambda _:self.fail("must not execute"))
        self.assertEqual(result["status"],"blocked")

    def test_modifier_should_not_redirect_action(self):
        idx=self.index("class Catalog:\n    def get_page(self): return self.lookup()\n"
                       "    def get_long_page_range(self): return self.lookup()\n"
                       "    def lookup(self): return 1\n")
        result=dispatch(idx,"/api/discover",dict(query="获取页面时超出范围怎么办"))
        self.assertEqual(result["key"],"a.py::Catalog.get_page")
