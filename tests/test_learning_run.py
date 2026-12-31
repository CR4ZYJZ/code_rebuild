import unittest
from copy import deepcopy
from benchmarks.verify import ROOT,load


class Study(unittest.TestCase):
    def test_rank_recomputed_and_missing_counted(self):
        from benchmarks.learning_run import score_rank,CLICK
        spec=load(CLICK)
        data=dict(ids=[],rank=[],entries=[],snapshot="sample",files={"a.py":"fixture"})
        from atlas.registry import fingerprint
        data["snapshot"]=fingerprint(data["files"])
        for query,target in spec["questions"]:
            row=dict(query=query,ids=[],ns=1)
            data["rank"].append(row)
            data["entries"].append(row)
        self.assertEqual(score_rank(data,spec)["missing"],12)
        data["rank"][0]["ids"]=[spec["questions"][0][1]]
        with self.assertRaises(ValueError):
            score_rank(data,spec)

    def test_reject_changed_call_counts(self):
        from benchmarks.learning_run import verify_partition
        before=dict(functions=2,calls=5)
        raw=dict(groups=[dict(id="g",keys=["a","b"],internal=5)],edges=[])
        verify_partition(before,raw,["a","b"])
        for changed in (dict(internal=4),dict(keys=["a","a"])):
            copy=deepcopy(raw)
            copy["groups"][0].update(changed)
            with self.assertRaises(ValueError):
                verify_partition(before,copy,["a","b"])
