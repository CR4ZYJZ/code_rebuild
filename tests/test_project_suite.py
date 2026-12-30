import unittest
from benchmarks.engineering_run import suite_result, compare_suites


class SuiteTests(unittest.TestCase):
    def test_no_equivalence_from_equal_failures_or_empty_suites(self):
        for rows in ([],[["a","failed"]],[["a","skipped"]],[["a","ok"],["a","ok"]]):
            self.assertFalse(suite_result(rows)["passed"])
        good=[["a","ok"],["b","skipped"]]
        self.assertTrue(compare_suites([good,good,good]))
        self.assertFalse(compare_suites([good,good,good[:1]]))
        self.assertFalse(compare_suites([good,good,good[::-1]]))
        self.assertFalse(compare_suites([good,good]))

    def test_partial_or_different_suite_cannot_count_as_complete(self):
        from benchmarks.engineering_run import expected_suite
        self.assertFalse(expected_suite("tickets",[[str(i),"ok"] for i in range(6)]))
        self.assertFalse(expected_suite("django",[["fake","ok"]]+[[str(i),"skipped"] for i in range(61)]))

    def test_recovery_requires_fault_retry_and_unchanged_siblings(self):
        from benchmarks.engineering_run import recovered
        from examples.dispatch_demo.fanout import demonstrate
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from copy import deepcopy
        with TemporaryDirectory() as tmp:
            sample=demonstrate(Path(tmp)/"sample.sqlite")
        self.assertTrue(recovered(sample))
        for field in ("event","missing","sibling","cause","plan"):
            bad=deepcopy(sample)
            if field=="event":
                bad["final"]["events"]=[e for e in bad["final"]["events"] if e["event"]!="retry"]
            elif field=="missing":
                del bad["final"]["steps"]["0.1.0"]
            elif field=="sibling":
                bad["final"]["steps"]["0.2"]["result"]+=1
            elif field=="cause":
                bad["paused"]["steps"]["0.1.0"]["status"]="done"
            else:
                bad["final"]["plan"]["steps"].pop("0.1")
            self.assertFalse(recovered(bad))
