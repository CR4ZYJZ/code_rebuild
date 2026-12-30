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
