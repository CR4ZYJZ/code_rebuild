import unittest
from benchmarks.verify import ROOT,load


class ExplorerRun(unittest.TestCase):
    def test_regression_scores_are_not_blind_or_reused(self):
        from benchmarks.explorer_run import score_pair
        study=load(ROOT/"evidence/learning-20261231T020037Z/raw.json")["click"]
        actual=score_pair(study,study["rank"],load(ROOT/"benchmarks/holdout_click.json"))
        self.assertEqual(actual["prior"]["top1"],2)
        self.assertEqual(actual["current"]["top5"],7)
        with self.assertRaises(ValueError):
            score_pair(study,study["rank"][:-1],load(ROOT/"benchmarks/holdout_click.json"))

    def test_reject_claim_without_evidence(self):
        from benchmarks.explorer_run import check_paths
        e=dict(source="a",target="b",line=3,order=0)
        item=dict(key="a",edges=[e],paths=[dict(target="b",sites=[e])],facts=[],hints=[])
        self.assertTrue(check_paths(item,{"a":[1,4],"b":[5,7]},[e]))
        self.assertFalse(check_paths(item,{"a":[1,2],"b":[5,7]},[e]))
        self.assertFalse(check_paths(item,{"a":[1,4],"b":[5,7]},[]))

    def test_refuse_transcript_drift(self):
        from copy import deepcopy
        from atlas.registry import fingerprint
        from benchmarks.explorer_run import check_paths
        e=dict(source="a",target="b",line=3,order=0,condition="ok",uncertain=False)
        rows=[dict(id="a",line=2,kind="condition",text="if ok:")]
        item=dict(key="a",edges=[e],paths=[dict(target="b",sites=[dict(e)])],facts=rows,hints=[])
        proof=fingerprint([rows,[]])
        for field in ("condition","text","missing"):
            data=deepcopy(item)
            if field=="condition":
                data["paths"][0]["sites"][0]["condition"]="False"
            elif field=="text":
                data["facts"][0]["text"]="different"
            else:
                data["facts"]=[]
            self.assertFalse(check_paths(data,{"a":[1,4],"b":[5,7]},[e],proof))
