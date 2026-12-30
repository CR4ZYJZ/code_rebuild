import tempfile
import unittest
from pathlib import Path
from examples.dispatch_demo.business import Studio


class Business(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"quote.sqlite"
        self.app=self.open()

    def open(self):
        app=Studio(self.path)
        self.addCleanup(app.close)
        return app

    def move(self,state,op="step",actor="operator",**kw):
        return self.app.change(state["id"],state["revision"],op,actor,**kw)

    def test_active_changes_and_publish(self):
        first=self.app.start([10000,20000],1)
        other=self.app.start([10000,20000],1)
        edited=self.move(first,"insert",after="sum",node="coupon")
        with self.assertRaises(ValueError):
            self.move(first,"remove",after="coupon")
        edited=self.move(edited,"replace",after="shipping",node="express")
        edited=self.move(edited,"remove",after="review")
        self.assertEqual(edited["route"],["sum","coupon","express","quote"])
        self.assertNotIn("coupon",self.app.get(other["id"])["route"])
        with self.assertRaises(PermissionError):
            self.move(edited,"publish")
        self.move(edited,"publish","publisher")
        self.assertEqual(self.open().start([10000],0)["route"],edited["route"])
        done=self.app.run(edited["id"])
        self.assertEqual(done["value"],10000+18000-1000+1800)
        self.assertEqual(done["status"],"completed")
        self.assertEqual(self.app.run(other["id"])["status"],"waiting")

    def test_branch_failure_recovery_and_review(self):
        state=self.app.start([10000,20000,3000],1,fault=1)
        paused=self.app.run(state["id"])
        self.assertEqual(paused["status"],"failed")
        self.assertEqual(paused["lines"][2]["result"],3000)
        self.app=self.open()
        self.move(paused,"retry")
        waiting=self.app.run(state["id"])
        self.assertEqual([line["attempt"] for line in waiting["lines"]],[1,2,1])
        with self.assertRaises(PermissionError):
            self.move(waiting,"approve","operator")
        self.move(waiting,"approve","reviewer")
        done=self.app.run(state["id"])
        self.assertEqual(done["value"],31800)
        self.assertEqual(done["events"][-1]["node"],"quote")
        self.assertTrue(all(e["actor"] for e in done["events"]))

    def test_registry_bounds_and_frozen_steps(self):
        for amounts,member in (([],0),([True],0),([1],2),([1]*9,0)):
            with self.assertRaises(ValueError):
                self.app.start(amounts,member)
        state=self.app.start([500],0)
        for op,after,node in (("insert","sum","exec"),("insert","sum","express"),
                              ("replace","shipping","coupon"),("remove","quote","")):
            with self.assertRaises(ValueError):
                self.move(state,op,after=after,node=node)
        state=self.move(self.move(state))
        with self.assertRaises(ValueError):
            self.move(state,"remove",after="sum")
        with self.assertRaises(ValueError):
            self.move(state,"insert",after="quote",node="log")

    def test_insert_before_terminal(self):
        s=self.move(self.app.start([112]),"insert",after="review",node="log")
        self.assertEqual(s["route"][-2:],[ "log","quote"])

    def test_approval_seals_amount(self):
        s=self.move(self.app.start([10000]),"remove",after="shipping")
        waiting=self.app.run(s["id"])
        approved=self.move(waiting,"approve","reviewer")
        for node in ("coupon","express"):
            with self.assertRaises(ValueError):
                self.move(approved,"insert",after="review",node=node)
        logged=self.move(approved,"insert",after="review",node="log")
        self.assertEqual(self.app.run(logged["id"])["value"],10000)
