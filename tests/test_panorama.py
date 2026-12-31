from .test_flow import Fixture, ROOT
from .test_insight import api


class Panorama(Fixture):
    def test_mixed_depth_is_an_exact_partition(self):
        idx = self.index()
        top = api(idx,"panorama")
        self.assertEqual(len(top["modules"]),3)
        self.assertEqual(top["calls"],8)
        opened = dict.fromkeys([m["id"] for m in top["modules"]],0)
        partial = api(idx,"panorama",expanded=opened,stamp=top["stamp"])
        self.assertEqual(len(partial["modules"]),3)
        self.assertTrue(all(m["children"] for m in partial["modules"]))
        start = next(c for m in partial["modules"] for c in m["children"] if c["leader"]==ROOT)
        opened[start["id"]]=0
        data = api(idx,"panorama",expanded=opened)
        self.assertIn(ROOT, data["leaves"])
        self.assertEqual(sum(n["size"] for n in data["leaves"].values()),8)
        self.assertEqual(data["internal"]+sum(e["count"] for e in data["edges"]),8)
        self.assertTrue(any(e["source"]==ROOT and e["count"]==2 for e in data["edges"]))
        with self.assertRaises(ValueError):
            api(idx,"panorama",stamp="changed")
        with self.assertRaises(ValueError):
            api(idx,"panorama",expanded={ROOT:0})

    def test_route_uses_real_function_chain(self):
        idx=self.index()
        data=api(idx,"panorama",focus=ROOT,target="actions.py::set_status")
        self.assertEqual([e["line"] for e in data["path"]],[10,3])
        self.assertEqual(sum(e["highlight"] for e in data["edges"]),2)
        self.assertTrue(all(e["source"] in data["leaves"] for e in data["path"]))
        self.assertFalse(api(idx,"panorama",focus="actions.py::set_status",target=ROOT)["found"])
        self.assertEqual(api(idx,"panorama",focus=ROOT,target=ROOT)["path"],[])

    def test_folded_page_keeps_unseen_members(self):
        idx=self.index("\n".join(f"def f{i}(): return f{(i+1)%29}()" for i in range(29)))
        module=api(idx,"panorama")["modules"][0]["id"]
        for page in (0,8,16,24):
            data=api(idx,"panorama",expanded={module:page})
            self.assertEqual(sum(n["size"] for n in data["leaves"].values()),29)
            self.assertEqual(data["internal"]+sum(e["count"] for e in data["edges"]),29)
            self.assertTrue(data["modules"][0]["hidden"])
            self.assertLessEqual(len(data["modules"][0]["children"]),8)

    def test_advice_is_read_only_and_grounded(self):
        idx=self.index("def a(x): b(); c(); d()\ndef b(): a(0)\ndef c(): return 1 + 2\ndef d(): return 1 + 2")
        before=idx.stats["snapshot"]
        report=api(idx,"health")
        by_kind={v["kind"]:v for v in report["items"]}
        self.assertTrue({"cycle","coupling","duplicate"}<=set(by_kind))
        self.assertEqual(set(by_kind["duplicate"]["keys"]),{"a.py::c","a.py::d"})
        self.assertTrue(all(row["id"] and row["line"] for a in report["items"] for row in a["evidence"]))
        self.assertTrue(idx.matches_disk())
        self.assertEqual(idx.stats["snapshot"],before)
        self.assertFalse(api(idx,"curations")["groups"])
