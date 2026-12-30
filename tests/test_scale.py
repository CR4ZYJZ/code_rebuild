import unittest
from benchmarks.scale_run import scores, DJANGO_HASH, permitted
from atlas.context import pack
from atlas.semantic import evidence_slice
from .test_flow import Fixture, ROOT


class Scale(Fixture):
    def test_serialized_evidence_and_duplicate_edges_are_bounded(self):
        from atlas.providers import encode
        idx = self.index("def f():\n"+" g()\n"*700+"def g(): pass\n")
        _,data = evidence_slice(idx,pack(idx,"a.py::f",budget=4800))
        self.assertLessEqual(len(encode(data).decode()),4800)
        self.assertLessEqual(len(data["calls"]),1)

    def test_reservations_survive_restarts_and_count_failed_requests(self):
        from benchmarks.scale_run import Quota
        quota = Quota(self.base)
        for _ in range(19):
            self.assertTrue(quota.reserve())
        self.assertTrue(Quota(self.base).reserve())
        self.assertFalse(quota.reserve())

    def test_source_scope_and_query_fence(self):
        self.assertTrue(permitted(DJANGO_HASH,"send_mail 通过什么方式获取连接？"))
        self.assertFalse(permitted("other","send_mail 通过什么方式获取连接？"))
        self.assertFalse(permitted(DJANGO_HASH,"unapproved"))
        idx = self.index()
        nodes, payload = evidence_slice(idx,pack(idx,ROOT,budget=1500))
        self.assertLessEqual(len(nodes),6)
        self.assertEqual(set(nodes),set(payload["code"]))
        for a,b in payload["calls"]:
            self.assertIn(a,nodes)
            self.assertIn(b,nodes)

    def test_missing_cases_are_not_counted(self):
        with self.assertRaises(ValueError):
            scores("tickets",{})
