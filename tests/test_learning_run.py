import unittest
from copy import deepcopy
from benchmarks.verify import ROOT,load


class Study(unittest.TestCase):
    def test_ignore_bytecode_in_original_source_validation(self):
        from benchmarks.learning_run import source_hash
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"a.py").write_bytes(b"pass")
            before=source_hash(root)
            (root/"__pycache__").mkdir()
            (root/"__pycache__/a.pyc").write_bytes(b"bytes")
            self.assertEqual(before,source_hash(root))
            (root/"a.py").write_bytes(b"new")
            self.assertNotEqual(before,source_hash(root))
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

    def test_model_proof_cannot_cite_definition(self):
        from benchmarks.learning_run import model_metrics
        from benchmarks.lab_run import PROJECTS
        from atlas.parser import extract
        expected=[dict(id=n["id"],line=n["control"]["steps"][0]["line"])
                  for p in sorted((ROOT/"examples/tickets").glob("*.py"))
                  for n in extract(p.name,p.read_text(encoding="utf8"))]
        sample=dict(snapshot=PROJECTS["tickets"],after=PROJECTS["tickets"],
                    records=[dict(stage="architecture",model="deepseek-flash",state="live")],
                    groups=[expected])
        self.assertEqual(model_metrics(sample)["citations"],8)
        expected[0]["line"]=1
        with self.assertRaises(ValueError):
            model_metrics(sample)
