from .test_insight import api
from .test_flow import Fixture, ROOT


class Explorer(Fixture):
    def test_cross_scope_hierarchy_and_calls(self):
        idx=self.index()
        project=api(idx,"explore")
        self.assertEqual(sum(n["size"] for n in project["children"]),8)
        focus=api(idx,"explore",key=ROOT,stamp=project["stamp"])
        module,feature,node=focus["trail"]
        self.assertEqual(node["id"],ROOT)
        self.assertIn(feature["id"],[r["id"] for r in api(idx,"explore",key=module["id"])["children"]])
        self.assertEqual(api(idx,"explore",key=feature["id"])["children"][0]["id"],ROOT)
        self.assertEqual(focus["outgoing"]["total"],5)
        self.assertEqual(focus["incoming"]["total"],0)
        approve=next(v for v in focus["outgoing"]["items"] if v["node"]["name"]=="approve_ticket")
        self.assertEqual(approve["sample"]["line"],10)
        self.assertIn("approve",approve["sample"]["condition"])
        self.assertEqual(focus["group"]["size"],8)
        self.assertTrue(focus["source"]["lines"][10-focus["source"]["start"]].strip().startswith("approve_ticket"))
        self.assertIn("PermissionError",focus["source"]["raises"])
        with self.assertRaises(ValueError):
            api(idx,"explore",key=ROOT,stamp="old")

    def test_cycles_multi_sites_and_paging(self):
        idx=self.index("def a():\n b(); b(); c(); a()\ndef b(): a()\ndef c(): pass")
        key="a.py::a"
        first=api(idx,"explore",key=key,limit=1)
        self.assertEqual(first["outgoing"]["total"],2)
        self.assertEqual(first["internal"],1)
        self.assertEqual(first["outgoing"]["items"][0]["count"],2)
        self.assertTrue(first["trail"][-1]["cycle"])
        self.assertEqual(first["incoming"]["items"][0]["node"]["name"],"b")
        self.assertEqual(api(idx,"explore",key=key,offset=1,limit=1)["outgoing"]["items"][0]["node"]["name"],"c")
        with self.assertRaises(ValueError):
            api(idx,"explore",key=key,limit=900)
        self.assertEqual(api(idx,"explore",key=key,child_offset=0)["children"],[])
