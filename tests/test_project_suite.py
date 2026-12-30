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
