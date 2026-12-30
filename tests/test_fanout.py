from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from examples.dispatch_demo.fanout import Fanout


class FanoutTests(unittest.TestCase):
    def setUp(self):
        directory=TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.file=Path(directory.name)/"branches.sqlite"
        self.flow=Fanout(self.file)
        self.addCleanup(self.flow.close)

    def test_nested_routes_resume_and_join(self):
        f=self.flow
        key=f.start([1,[2,3],4],fail_once=["0.1.0"])
        result=f.run(key)
        self.assertEqual(result["status"],"paused")
        self.assertEqual(result["steps"]["0.1.0"]["status"],"failed")
        self.assertEqual(result["steps"]["0.2"]["result"],8)
        with closing(Fanout(self.file)) as new:
            with self.assertRaises(PermissionError):
                new.retry(key,"0.1.0","viewer")
            with self.assertRaises(ValueError):
                new.retry(key,"0.2","operator")
            new.retry(key,"0.1.0","operator")
            done=new.run(key)
            self.assertEqual(done["plan"],result["plan"])
            self.assertEqual(done["output"],18)
            self.assertEqual(done["steps"]["0.1.0"]["attempt"],2)
            self.assertEqual(done["steps"]["0.2"]["attempt"],1)
            self.assertEqual(done["steps"]["0.1"]["inputs"],[4,4])
            self.assertEqual(done["steps"]["0"]["inputs"],[2,8,8])
            self.assertEqual(new.run(key),done)

    def test_limits_single_zero_and_typed(self):
        f=self.flow
        self.assertEqual(f.run(f.start(3))["output"],4)
        self.assertEqual(f.run(f.start([]))["output"],0)
        self.assertEqual(f.run(f.start({"kind":"double","value":3}))["output"],6)
        for data,limits in (([1,2],{"width":1}),([[1]],{"depth":1}),([1,2],{"nodes":2}),
                            (True,{}),({"kind":"exec","value":2},{}),(2,{"workers":0})):
            with self.assertRaises(ValueError):
                f.start(data,limits)

    def test_stop_after_wave_only_resumes_pending_steps(self):
        f=self.flow
        key=f.start([1,2,3,4],{"workers":2})
        first=f.advance(key)
        self.assertEqual(sum(n["status"]=="done" for n in first["steps"].values()),2)
        with closing(Fanout(self.file)) as new:
            final=new.run(key)
            self.assertEqual(final["output"],18)
            self.assertTrue(all(n["attempt"]==1 for n in final["steps"].values()))

    def test_single_pass_fault_list(self):
        key=self.flow.start([2,4],fail_once=iter(["0.1"]))
        self.assertEqual(self.flow.run(key)["status"],"paused")
