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

    def test_scores_only_comparable_call_sites(self):
        from benchmarks.verify import site_score
        from benchmarks.run import comparable
        self.assertFalse(comparable("json", {"__init__.py": "wrong"}))
        rows = [dict(expected="a", found=["a"], status="matched"),
                dict(expected="b", found=[], status="miss"),
                dict(expected="c", found=[], status="truncated"),
                dict(expected="d", found=[], status="source_mismatch")]
        self.assertEqual(site_score(rows), dict(checked=2, matched=1, extra_targets=0,
                                               unverified={"truncated": 1, "source_mismatch": 1}))

    def test_contract_scorer_rejects_missing_and_detects_wrong_status(self):
        from benchmarks.contract_run import evaluate
        rows = [{"name": "trial", "result": {"status": "review", "codes": ["write"]}}]
        spec = {"cases": [["trial", 0, "notify", {}, "blocked", ["type"]]], "impacts": []}
        self.assertEqual(evaluate(spec, rows, [])["failures"], ["trial"])
        with self.assertRaises(ValueError):
            evaluate(spec, [], [])

    def test_impact_runs_keep_snapshot_and_latency(self):
        from benchmarks.contract_run import summarize
        spec = dict(cases=[], impacts=[dict(name="move", codes=[])], nodes={}, calls=[], snapshot="abc")
        result = dict(snapshot="abc", codes=[], upstream=[], downstream=[])
        row = dict(name="move", result=result, ns=10)
        data = dict(matrix=[], bindings=[], impacts=[row])
        self.assertEqual(summarize(spec, data)["failures"], [])
        for snapshot, ns in [("other", 10), ("abc", -1), ("abc", None)]:
            row["ns"] = ns
            result["snapshot"] = snapshot
            with self.subTest(snapshot=snapshot, ns=ns), self.assertRaises(ValueError):
                summarize(spec, data)

    def test_registry_scoring_detects_a_missing_proof_or_different_query(self):
        from benchmarks.registry_run import score
        spec = dict(search=[["find", "keyword", "a", 8]], trace=[], operations=[])
        data = dict(search=[dict(request=["find","keyword"], ns=8, result=[dict(id="a", evidence=[])])],
                    trace=[], operations=[])
        self.assertEqual(score(spec,data)["failures"],["search:find"])
        data["search"][0]["request"][0] = "changed"
        with self.assertRaises(ValueError):
            score(spec,data)
