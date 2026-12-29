import unittest
from benchmarks.measure import score


class MetricsTests(unittest.TestCase):
    def test_retrieval_and_abstention_have_separate_denominators(self):
        data = [
            {"expected": "a", "related": ["b", "c"], "ids": ["x", "a", "b"]},
            {"expected": "d", "related": [], "ids": []},
            {"expected": None, "related": [], "ids": ["z"]},
            {"expected": None, "related": [], "ids": []},
        ]
        metrics = score(data)
        self.assertEqual(metrics["hits"], 1)
        self.assertEqual(metrics["positive"], 2)
        self.assertEqual(metrics["reciprocal_rank"], 0.25)
        self.assertEqual(metrics["related_hits"], 1)
        self.assertEqual(metrics["related_total"], 2)
        self.assertEqual(metrics["false_answers"], 1)
        self.assertEqual(metrics["negative"], 2)

    def test_verifier_rejects_corrupt_or_incomplete_data(self):
        import tempfile
        from pathlib import Path
        from benchmarks.verify import seal, check_files
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            (path / "test.json").write_bytes(b"test")
            seal(path)
            check_files(path)
            (path / "test.json").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                check_files(path)
            (path / "test.json").unlink()
            with self.assertRaises(ValueError):
                check_files(path)
