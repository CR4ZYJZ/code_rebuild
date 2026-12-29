import shutil
import tempfile
import unittest
from pathlib import Path

from atlas.index import Index

SAMPLE = Path(__file__).resolve().parents[1] / "examples/tickets"
ENTRY = "review.py::review_ticket"
CHECK = "access.py::check_permission"
NOTIFY = "actions.py::notify"
APPROVE = "actions.py::approve_ticket"
STATUS = "actions.py::set_status"


class Contracts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "src"
        shutil.copytree(SAMPLE, self.root)
        self.index = Index(self.root, Path(temp.name) / "cache")
        self.addCleanup(self.index.close)
        self.snapshot = self.index.refresh()["snapshot"]

    def fixture(self, text):
        (self.root / "f.py").write_text(text, encoding="utf8")
        self.snapshot = self.index.refresh()["snapshot"]

    def test_sample_overlay_is_versioned_and_scoped_to_exact_snapshot(self):
        n = self.index.detail(ENTRY)
        c = n["contract"]
        self.assertEqual(c["schema"], 1)
        self.assertEqual([p["type"] for p in c["inputs"]], ["Ticket", "User", "str"])
        self.assertEqual(c["raises"], ["PermissionError"])
        self.assertIn("ticket.outbox", self.index.node(NOTIFY)["contract"]["writes"])
        self.assertEqual(self.index.node(CHECK)["contract"]["output"], "bool")
        self.assertEqual(n["calls"][0]["arguments"][0]["text"], "reviewer")
        self.index.review(ENTRY, "verified", "original", n["stamp"])
        self.fixture("def extra(): pass\n")
        self.assertEqual(self.index.detail(ENTRY)["review"]["state"], "stale")
        self.assertIsNone(self.index.node(ENTRY)["contract"]["inputs"][0]["type"])

    def test_annotations_defaults_and_dynamic_evidence_are_never_evaluated(self):
        self.fixture("raise RuntimeError()\n"
                     "async def f(x: int, /, y: str = danger(), *args, ok: bool, **kw) -> str:\n"
                     "    x['status'] = y\n    callback(*args, flag=ok, **kw)\n    return y\n")
        n = self.index.node("f.py::f")
        c = n["contract"]
        self.assertEqual(c["mode"], "async")
        self.assertEqual([p["kind"] for p in c["inputs"]],
                         ["positional_only", "normal", "varargs", "keyword_only", "kwargs"])
        self.assertEqual(c["inputs"][1]["default"], "danger()")
        self.assertTrue(c["inputs"][3]["required"])
        self.assertFalse(c["inputs"][1]["required"])
        self.assertEqual(c["output"], "str")
        self.assertIn("x['status']", c["writes"])
        self.assertTrue(n["calls"][0]["arguments"][2]["spread"])

    def check(self, via, bindings=None, target=APPROVE, source=ENTRY, order=2):
        from atlas.compatibility import assess
        return assess(self.index, self.snapshot, source, target, order, via, bindings or {})

    def test_keeps_original_data_and_condition_when_inserting_notification(self):
        result = self.check(NOTIFY)
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["bindings"][0]["selected"], "input.ticket")
        self.assertEqual(result["bindings"][1]["selected"], "arg.0")
        self.assertIn("decision", result["condition"])
        self.assertIn("duplicate", result["codes"])
        self.assertIn("write", result["codes"])
        self.assertEqual(result["line"], 10)
        self.assertEqual(self.index.graph(ENTRY)["edges"][1]["target"], APPROVE)

    def test_absent_type_and_none_are_distinct(self):
        result = self.check(NOTIFY, {"target.ticket": "result"})
        self.assertEqual(result["status"], "blocked")
        self.assertIn("type", result["codes"])
        result = self.check(STATUS)
        self.assertEqual(result["status"], "blocked")
        self.assertIn("missing", result["codes"])
        self.assertEqual(self.check(STATUS, {"via.status": "input.decision"})["status"], "review")
        result = self.check(CHECK, {"via.user": "input.ticket"})
        self.assertEqual(result["status"], "blocked")
        self.assertIn("type", result["codes"])

    def test_output_matching_keywords_and_result_override(self):
        self.fixture("def caller(v: int): return sink(value=v)\n"
                     "def step(v: int, *, flag: bool = False) -> int: return v\n"
                     "def sink(*, value: int): pass\n")
        r = self.check("f.py::step", {"target.value": "result"}, "f.py::sink", "f.py::caller", 1)
        self.assertEqual(r["bindings"][1]["status"], "default")
        self.assertEqual(r["bindings"][2]["selected"], "result")
        self.assertEqual(r["bindings"][2]["status"], "match")
        self.assertNotIn("type", r["codes"])
        with self.assertRaises(ValueError):
            self.check(NOTIFY, {"via.ticket": "result"})

    def test_unknown_dynamic_inputs_not_promoted_and_snapshot_required(self):
        original = self.snapshot
        self.fixture("def caller(*args): return sink(*args)\n"
                     "def step(): return fetch()\n"
                     "def sink(value: int): pass\n")
        r = self.check("f.py::step", {}, "f.py::sink", "f.py::caller", 1)
        self.assertEqual(r["status"], "review")
        self.assertIn("spread", r["codes"])
        self.snapshot = original
        with self.assertRaises(ValueError):
            self.check(NOTIFY)

    def test_validates_specific_site_and_options(self):
        for bindings in ({"via.unknown": "arg.0"}, {"target.ticket": "eval(1)"}):
            with self.assertRaises(ValueError):
                self.check(NOTIFY, bindings)
        with self.assertRaises(ValueError):
            self.check(NOTIFY, order=3)
        with self.assertRaises(ValueError):
            self.check(APPROVE)

    def test_impact_follows_paths_beyond_view_and_marks_moves(self):
        from atlas.impact import analyze
        result = analyze(self.index, self.snapshot, moves={APPROVE: "audit"})
        self.assertIn(ENTRY, [n["id"] for n in result["upstream"]])
        self.assertIn(STATUS, [n["id"] for n in result["downstream"]])
        self.assertIn("audit", result["modules"])
        self.assertIn("ticket.status", result["writes"])
        self.assertEqual(result["upstream"][0]["path"], [ENTRY, APPROVE])
        self.assertFalse(result["truncated"])

    def test_remove_guard_and_add_cycle(self):
        from atlas.impact import analyze
        result = analyze(self.index, self.snapshot, removed=[[ENTRY, CHECK, 1]], added=[[STATUS, ENTRY]])
        self.assertIn("cycle", result["codes"])
        self.assertIn("remove", result["codes"])
        self.assertEqual(result["removed"][0]["line"], 8)
        self.assertIn("access.py::read_roles", [n["id"] for n in result["downstream"]])
        with self.assertRaises(ValueError):
            analyze(self.index, self.snapshot, removed=[[ENTRY, CHECK, 4]])

    def test_impact_is_bounded_for_large_fanout_and_cycles(self):
        from atlas.impact import analyze
        self.fixture("def run():\n" + "".join(f"    f{i}()\n" for i in range(150)) +
                     "".join(f"def f{i}(): run()\n" for i in range(150)))
        result = analyze(self.index, self.snapshot, moves={"f.py::run": "new"})
        self.assertTrue(result["truncated"])
        self.assertLessEqual(len(result["downstream"]), 100)
        self.assertNotIn("f.py::run", [n["id"] for n in result["upstream"]])

    def test_positional_only_and_variadic_keywords_are_separate(self):
        self.fixture("def caller(): sink(1, x='extra')\n"
                     "def sink(x: int, /, **rest): pass\n")
        r = self.check("", {}, "f.py::sink", "f.py::caller", 1)
        self.assertEqual(r["bindings"][0]["selected"], "arg.0")
        self.assertEqual(r["status"], "review")
        self.assertIn("variadic", r["codes"])

    def test_invalid_argument_shapes_never_pass(self):
        self.fixture("def caller():\n    sink(x=1)\n    sink(1, extra=2)\n    normal(1,x=2)\n"
                     "def sink(x: int, /): pass\ndef normal(x: int): pass\n")
        for order, fn in enumerate(["sink", "sink", "normal"], 1):
            with self.subTest(order=order):
                r = self.check("", {}, "f.py::"+fn, "f.py::caller", order)
                self.assertEqual(r["status"], "blocked")
                self.assertIn("shape", r["codes"])

    def test_reassignment_invalidates_type_propagation(self):
        self.fixture("def caller(x: int):\n    x = str(x)\n    sink(x)\n"
                     "def step(x: str): pass\ndef sink(x: str): pass\n")
        r = self.check("f.py::step", {}, "f.py::sink", "f.py::caller", 2)
        self.assertEqual(r["status"], "review")
        for binding in r["bindings"]:
            self.assertEqual(binding["selected"], "arg.0")
            self.assertIsNone(binding["actual"])

    def test_class_and_static_methods_have_different_receiver_rules(self):
        self.fixture("class Service:\n"
                     "    @classmethod\n    def sink(cls, x: int): pass\n"
                     "    @staticmethod\n    def direct(self: int): pass\n"
                     "    def run(self, x: int):\n        Service.sink(x)\n        self.direct(x)\n")
        for order, fn, name in ((1, "sink", "x"), (2, "direct", "self")):
            with self.subTest(fn=fn):
                r = self.check("", {}, "f.py::Service."+fn, "f.py::Service.run", order)
                self.assertEqual([b["port"] for b in r["bindings"]], ["target."+name])
                self.assertEqual(r["bindings"][0]["status"], "match")
