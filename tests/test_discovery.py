import tempfile
import unittest
from pathlib import Path

from atlas.index import Index
from atlas.search import search


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name, "source")
        root.mkdir()
        self.file = root / "flow.py"
        self.file.write_text("def entry(x): return middle(x)\n"
                             "def middle(x): return worker(x)\n"
                             "def worker(x):\n    x['outbox'].append('dispatch_ready')\n"
                             "    x['team'] = 'internal'\n", encoding="utf8")
        self.index = Index(root, root.parent / "cache")
        self.addCleanup(self.index.close)
        self.index.refresh()

    def test_body_hits_have_physical_locations_and_invalidate(self):
        for query, line in [("outbox", 4), ("dispatch_ready", 4), ("团队", 5)]:
            hit = search(self.index, query)[0]
            self.assertEqual(hit["name"], "worker")
            self.assertIn(line, hit["evidence"])
        self.file.write_text("def worker(x): pass\n", encoding="utf8")
        self.index.refresh()
        self.assertFalse(search(self.index, "outbox"))

    def test_graph_reasoning_explains_forward_and_reverse_routes(self):
        reverse = {n["name"]: n for n in search(self.index, "发件箱", "graph")}
        self.assertEqual(reverse["entry"]["trace"]["lines"], [1, 2])
        self.assertEqual(reverse["entry"]["trace"]["direction"], "in")
        self.assertEqual(reverse["entry"]["trace"]["evidence"], [4])
        forward = {n["name"]: n for n in search(self.index, "entry", "graph")}
        self.assertEqual(forward["worker"]["trace"]["direction"], "out")
        self.assertEqual(forward["worker"]["trace"]["path"],
                         ["flow.py::entry", "flow.py::middle", "flow.py::worker"])

    def test_nested_body_and_comment_do_not_leak_into_parent(self):
        self.file.write_text("def outer():\n    # outbox\n    def inner(): return 'outbox'\n", encoding="utf8")
        self.index.refresh()
        self.assertEqual([n["name"] for n in search(self.index, "outbox", "keyword")], ["inner"])
