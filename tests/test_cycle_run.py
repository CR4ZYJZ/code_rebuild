import tempfile
from pathlib import Path
import unittest

from benchmarks.scale_run import Quota


class CycleRun(unittest.TestCase):
    def test_quota_includes_all_three_runners(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            for name,n in (("scale-django-x",16),("lab-x",1),("cycle-x",3)):
                folder=root/name
                folder.mkdir()
                (folder/"raw.json").write_text('{"django_requests":'+str(n)+'}')
            self.assertFalse(Quota(root).reserve())

    def test_discovery_gate_does_not_supply_answers(self):
        from benchmarks.cycle_run import scope
        from benchmarks.node_run import specification
        spec=specification("django")
        found=dict(key=spec["key"],members=[dict(id=spec["key"])],truncated=False)
        coverage=scope("django",found)
        self.assertTrue(coverage["entry"])
        self.assertEqual(coverage["precision"],1)
        self.assertEqual(coverage["recall"],.25)
        self.assertFalse(coverage["exact"])
        found["members"]+=[dict(id=k) for k in spec["keys"] if k!=spec["key"]]
        self.assertTrue(scope("django",found)["exact"])
        found["truncated"]=True
        self.assertFalse(scope("django",found)["exact"])

    def test_unindexed_label_counts_as_miss(self):
        from benchmarks.cycle_run import study,scores
        from benchmarks.verify import sha
        import sysconfig
        labels=dict(files={"bisect.py":sha(Path(sysconfig.get_path("stdlib"))/"bisect.py")},
                    holdout=[["unindexed","bisect.py::not_there"]])
        with tempfile.TemporaryDirectory() as temporary:
            result=study(labels,Path(temporary)/"corpus")
            self.assertEqual(result["unindexed"],["bisect.py::not_there"])
            for rows in result["rank"].values():
                metrics=scores(labels["holdout"],rows)
                self.assertEqual((metrics["n"],metrics["top5"]),(1,0))
