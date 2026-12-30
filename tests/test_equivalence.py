import unittest

from atlas.equivalence import evaluate


class Comparison(unittest.TestCase):
    def setUp(self):
        self.cases = [["case",True]]
        self.sample = dict(case="case",result=True,state={"value":1},trace=["x"],exception=None,branches=["if.yes"])
        self.report = dict(rows=[self.sample],api={"x":{"signature":"x()"}},exit=0,unchanged=True)

    def test_same_or_field_differences(self):
        def run(**fields):
            other = dict(self.report,rows=[dict(self.sample,**fields)])
            return evaluate(self.cases,self.report,other)
        self.assertEqual(run()["status"],"matched")
        for field,value in (("result",1),("state",{"value":True}),("trace",["x","x"]),
                            ("exception",{"type":"KeyError"}),("branches",["if.no"])):
            with self.subTest(field=field):
                r=run(**{field:value})
                self.assertEqual(r["status"],"different")
                self.assertIn(field,r["differences"][0]["fields"])

    def test_missing_duplicate_unknown_or_failed_probe_is_inconclusive(self):
        for change in ({"rows":[]},{"rows":[self.sample]*2},{"api":{}},{"exit":1},{"unchanged":False},
                       {"rows":[dict(self.sample,trace=[])]},{"rows":[dict(self.sample,case="other")]}):
            report = evaluate(self.cases,self.report,dict(self.report,**change))
            self.assertEqual(report["status"],"unverified")

    def test_same_wrong_baseline_and_interface_drift_fail(self):
        self.assertEqual(evaluate([["case",False]],self.report,self.report)["status"],"different")
        self.assertEqual(evaluate(self.cases,self.report,dict(self.report,api={"x":{"signature":"x(a)"}}))["status"],
                         "different")

    def test_missing_observations_are_not_evidence(self):
        for data in (dict(self.report,api={"x":{}}),dict(self.report,rows=[dict(self.sample,trace=[None])]),
                     dict(self.report,rows=[dict(self.sample,branches=[None])]),
                     dict(self.report,rows=[dict(self.sample,trace=["unknown"])])):
            self.assertEqual(evaluate(self.cases,data,data)["status"],"unverified")

    def test_statement_trace_distinguishes_same_result(self):
        from benchmarks.refactor_probe import locations, observe
        def split(flag):
            if flag:
                return 3
            return 3
        functions = {"test":split}
        first = observe(functions,lambda:split(True),locations(functions))
        second = observe(functions,lambda:split(False),locations(functions))
        self.assertNotEqual(first["branches"],second["branches"])
        self.assertEqual(first["trace"],second["trace"])
        self.assertEqual(first["result"],second["result"])

    def test_generated_boundary_cases(self):
        from benchmarks.node_run import specification
        for project in ("tickets","django"):
            cases = specification(project)["cases"]
            self.assertEqual(len(cases),len({c[0] for c in cases}))
            self.assertGreater(len(cases),20)
        self.assertTrue(any(c[2]==0 and c[1]=="page" for c in cases))
