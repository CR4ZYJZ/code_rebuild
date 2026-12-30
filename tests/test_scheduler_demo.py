from pathlib import Path
import tempfile
import unittest

from examples.dispatch_demo.engine import Engine


class Demo(unittest.TestCase):
    def test_registry_rejects_different_kind_and_port(self):
        from examples.dispatch_demo.engine import validate
        s = self.engine.get(self.engine.start(1))
        for change in ({"kind":"approval"},{"out":"str"},{"in":"str"},{"temporary":True}):
            nodes = s["flow"]["nodes"].copy()
            nodes["finish"] = dict(nodes["finish"],**change)
            with self.assertRaises(ValueError):
                validate(s["route"],nodes)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"demo.sqlite"
        self.engine = self.open()

    def open(self):
        e = Engine(self.path)
        self.addCleanup(e.close)
        return e

    def test_instance_only_human_and_restart(self):
        e = self.engine
        a,b = e.start(3),e.start(3)
        e.step(a)
        e.insert(a,"double","log","operator")
        e.insert(a,"log","human","operator")
        self.assertEqual(e.run(a)["status"],"waiting")
        self.assertEqual(e.run(b)["value"],7)
        self.assertNotIn("log",e.get(b)["route"])
        resumed = self.open()
        with self.assertRaises(PermissionError):
            resumed.decide(a,True,"viewer")
        resumed.decide(a,True,"reviewer")
        with self.assertRaises(ValueError):
            e.decide(a,True,"reviewer")
        self.assertEqual(resumed.run(a)["value"],7)
        self.assertEqual([r["node"] for r in e.audit(a) if r["event"]=="completed"],
                         ["double","log","finish"])
        self.assertIn("approved",[r["event"] for r in e.audit(a)])
        self.assertIn("logged",[r["event"] for r in e.audit(a)])

    def test_failure_retry_limits_and_explicit_retry(self):
        a = self.engine.start(8,failures=2)
        state = self.engine.run(a)
        self.assertEqual(state["status"],"failed")
        new = self.open()
        self.assertEqual(new.get(a)["value"],16)
        new.retry(a,"operator")
        self.assertEqual(new.run(a)["value"],17)
        events = new.audit(a)
        tries = [r for r in events if r["event"]=="attempt" and r["node"]=="finish"]
        self.assertEqual([r["attempt"] for r in tries],[1,2,3])
        self.assertEqual(len(set(r["key"] for r in tries)),1)

    def test_remove_reject_and_forbid_editing_history(self):
        a = self.engine.start(1)
        with self.assertRaises(PermissionError):
            self.engine.insert(a,"double","human","viewer")
        with self.assertRaises(ValueError):
            self.engine.insert(a,"double","unregistered","operator")
        self.engine.insert(a,"double","log","operator")
        self.engine.remove(a,"log","operator")
        self.engine.insert(a,"double","human","operator")
        self.engine.run(a)
        with self.assertRaises(ValueError):
            self.engine.remove(a,"human","operator")
        self.engine.decide(a,False,"reviewer")
        self.assertEqual(self.engine.run(a)["status"],"rejected")
        self.assertNotIn("finish",[r["node"] for r in self.engine.audit(a) if r["event"]=="completed"])
        self.assertIn("removed",[r["event"] for r in self.engine.audit(a)])
