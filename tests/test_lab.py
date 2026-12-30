import unittest
from benchmarks.lab_run import scores, verify_transfer, validate_selection


class Research(unittest.TestCase):
    def test_misses_and_duplicate_ranks(self):
        labels=[["a","a"],["b","b"],["c","c"]]
        rows=[dict(query=q,ids=ids,ns=20) for q,ids in zip("abc",[["a"],["a","b"],[]])]
        self.assertEqual(scores(labels,rows),dict(n=3,top1=1,top5=2,mrr5=0.5))
        with self.assertRaises(ValueError):
            scores(labels,rows[:-1])
        rows[1]["ids"]=["a","a","b"]
        with self.assertRaises(ValueError):
            scores(labels,rows)

    def test_no_unbound_transfer(self):
        rows=[dict(used=600,budget=800,transfers=v,private=False) for v in ([],[1],[])]
        self.assertTrue(verify_transfer(rows,1))
        rows[2]["transfers"]=[1]
        self.assertFalse(verify_transfer(rows,1))

    def test_django_limit(self):
        from benchmarks.node_run import specification
        spec=specification("django")
        self.assertTrue(validate_selection("django",spec["keys"]))
        self.assertFalse(validate_selection("django",spec["keys"]+["private.py::secret"]))

    def test_partial_selection_is_not_a_complete_extraction(self):
        self.assertFalse(validate_selection("django",["django/core/paginator.py::Paginator.get_page"]))

    def test_quota_recovers_both_families(self):
        from pathlib import Path
        import tempfile
        from benchmarks.scale_run import Quota
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder)
            for name,used in (("scale-django-a",16),("lab-a",3)):
                (base/name).mkdir()
                (base/name/"raw.json").write_text('{"django_requests":'+str(used)+'}')
            quota=Quota(base)
            self.assertTrue(quota.reserve())
            self.assertFalse(quota.reserve())
