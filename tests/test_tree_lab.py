import tempfile
from pathlib import Path
import unittest
from examples.dispatch_demo.tree_lab import TreeLab


class Trees(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"tree.sqlite"
        self.app=self.open()

    def open(self):
        service=TreeLab(self.path)
        self.addCleanup(service.close)
        return service

    def test_edit_check_execute_recover_replay(self):
        data=[1,[2,[3]],4]
        draft=self.app.preview(data)
        run=self.app.launch(data,draft["stamp"],"0.1.0")
        self.assertEqual(run["status"],"ready")
        other=self.open()
        def advance(r,op="step",branch=""):
            return other.change(r["id"],r["stamp"],op,branch)
        paused=advance(run,"play")
        self.assertEqual(paused["status"],"paused")
        with self.assertRaises(ValueError):
            advance(run,"retry","0.1.0")
        current=advance(paused,"retry","0.1.0")
        done=advance(current,"play")
        self.assertEqual(done["output"],18)
        self.assertEqual(done["steps"]["0.1.0"]["attempt"],2)
        old=self.app.frame(run["id"],len(paused["events"]))
        self.assertEqual(old["steps"]["0.1.0"]["status"],"failed")
        self.assertNotIn("result",old["steps"]["0"])
        self.assertEqual(self.app.state(run["id"]),done)
        self.assertEqual(len(self.app.listing()),1)

    def test_invalid_edits_and_stale_draft(self):
        for value in ([],[[]],[1]*13,[True],[{"kind":"exec","value":2}],[[[[[[2]]]]]],[-10**12]):
            with self.assertRaises(ValueError):
                self.app.preview(value)
        with self.assertRaises(ValueError):
            self.app.launch([4],self.app.preview([3])["stamp"])
        self.assertFalse(self.app.listing())
