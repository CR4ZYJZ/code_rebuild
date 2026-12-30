import json
import tempfile
import unittest
from pathlib import Path

from atlas.flow import diagram
from atlas.index import Index
from atlas.workbench import dispatch

SAMPLE = Path(__file__).resolve().parents[1] / "examples/tickets"
ROOT = "review.py::review_ticket"


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def index(self, text=None):
        src = SAMPLE
        if text:
            src = self.base/"project"
            src.mkdir()
            (src/"a.py").write_text(text, encoding="utf8")
        idx = Index(src, self.base/"cache")
        self.addCleanup(idx.close)
        idx.refresh()
        return idx


class Flows(Fixture):
    def test_ticket_graph_has_join_and_separate_exception_exit(self):
        idx = self.index()
        result = dispatch(idx, "/api/flow", {"key": ROOT})
        self.assertEqual(len(result["functions"]), 8)
        fn = result["functions"][ROOT]
        steps = fn["steps"]
        self.assertEqual([s["line"] for s in steps], [8,9,10,12,13,14,16,17])
        self.assertEqual([s["next"] for s in steps], [[1,6],[2,3],[4],[4],[5],[7],[],[]])
        self.assertEqual(steps[1]["text"], "decision == 'approve'")
        self.assertEqual(steps[6]["kind"], "raise")
        self.assertEqual(steps[0]["calls"][0]["target"], "access.py::check_permission")
        self.assertEqual(steps[-1]["kind"], "return")
        self.assertEqual(result["snapshot"], idx.stats["snapshot"])
        self.assertFalse(result["truncated"])
        check = result["functions"]["access.py::check_permission"]
        self.assertEqual(check["steps"][0]["calls"][0]["target"], "access.py::read_roles")
        groups = [g["members"] for g in result["groups"]]
        self.assertIn({"actions.py::reject_ticket", "actions.py::approve_ticket", "actions.py::set_status"},
                      list(map(set, groups)))
        self.assertEqual(sorted(sum(groups, [])), sorted(result["functions"]))

    def test_recursion_inline_calls_and_indeterminate_blocks(self):
        idx = self.index("def f(x):\n if not x: return 1\n for i in x: g(i)\n return f(g(x))\n"
                         "def g(x): return 2\n")
        result = diagram(idx, "a.py::f")
        self.assertEqual(len(result["functions"]), 2)
        steps = result["functions"]["a.py::f"]["steps"]
        self.assertEqual(steps[0]["next"], [1,2])
        self.assertEqual(steps[2]["kind"], "opaque")
        self.assertEqual(steps[2]["calls"], [])
        self.assertEqual([s["target"] for s in steps[3]["calls"]], ["a.py::g","a.py::f"])
        self.assertEqual(steps[1]["next"], [])

    def test_implicit_exit_and_unreachable_code(self):
        idx = self.index("def f(x):\n if x: raise ValueError()\n"
                         "def g(z):\n if z: return 1\n else: return 2\n f(0)\n")
        self.assertEqual(diagram(idx, "a.py::f")["functions"]["a.py::f"]["steps"][0]["next"], [1,None])
        fn = diagram(idx, "a.py::g")["functions"]["a.py::g"]
        self.assertEqual(len(fn["steps"]), 3)
        self.assertNotIn("f(0)", json.dumps(fn))

    def test_context_has_bounds_and_no_edges_invented(self):
        idx = self.index("def f():\n" + " missing()\n"*200)
        result = diagram(idx, "a.py::f")
        self.assertTrue(result["truncated"])
        steps = result["functions"]["a.py::f"]["steps"]
        self.assertIsNone(steps[0]["calls"][0]["target"])
        self.assertLessEqual(len(steps), 100)
        self.assertEqual(steps[-1]["kind"], "limit")
