import unittest
from benchmarks.scale_run import scores, DJANGO_HASH, permitted
from atlas.context import pack
from atlas.semantic import evidence_slice
from .test_flow import Fixture, ROOT


class Scale(Fixture):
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
