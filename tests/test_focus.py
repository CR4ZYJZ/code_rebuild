from .test_flow import Fixture,ROOT
from .test_insight import api


class Precision(Fixture):
    def test_suppress_common_verbs_without_losing_browse(self):
        idx=self.index("class Ledger:\n    def get_balance(self): return 1\n"+
                       "\n".join(f"def get_note_{i}(): return {i}" for i in range(35)))
        q="ledger 获取 balance"
        full=api(idx,"knowledge",query=q)
        precise=api(idx,"knowledge",query=q,selection="precise")
        self.assertGreater(full["total"],25)
        self.assertEqual(precise["total"],1)
        self.assertEqual(precise["hits"][0]["match"],"a.py::Ledger.get_balance")
        self.assertEqual(precise["candidates"],full["total"])
        self.assertEqual(api(idx,"knowledge",selection="precise")["total"],full["total"])
        self.assertFalse(api(idx,"knowledge",selection="precise",query="银河系观测")["hits"])

    def test_two_hop_support_and_inactive_branch(self):
        idx=self.index("def submit_order(): route()\ndef route(): reserve_stock()\n"
                       "def reserve_stock(): pass\ndef submit_draft():\n    return 1\n    reserve_stock()")
        data=api(idx,"knowledge",query="submit order stock",selection="precise")
        top=data["hits"][0]
        self.assertEqual(top["match"],"a.py::submit_order")
        self.assertEqual([e["line"] for e in top["support"]],[1,2])
        self.assertEqual(top["support"][-1]["target"],"a.py::reserve_stock")
        self.assertNotIn("a.py::submit_draft",[h["match"] for h in data["hits"]])

    def test_ticket_evidence_and_exact_identifiers(self):
        idx=self.index()
        entry=api(idx,"knowledge",query="工单审核流程",selection="precise")["hits"][0]
        self.assertEqual(entry["match"],ROOT)
        self.assertTrue(entry["terms"])
        self.assertEqual(api(idx,"knowledge",query="read_roles",selection="precise")["hits"][0]["match"],
                         "access.py::read_roles")
        with self.assertRaises(ValueError):
            api(idx,"knowledge",query="X",selection="random")

class Focus(Fixture):
    def test_direction_path_and_budget(self):
        idx=self.index()
        dst="actions.py::set_status"
        data=api(idx,"focus",focus=ROOT,target=dst,direction="in",depth=1,limit=3)
        self.assertEqual(len(data["nodes"]),3)
        self.assertEqual([e["line"] for e in data["path"]],[10,3])
        self.assertEqual(sum(e["highlight"] for e in data["edges"]),2)
        self.assertEqual(len(data["layout"]),3)
        upstream=api(idx,"focus",focus=dst,direction="in",depth=1)
        self.assertEqual(len(upstream["nodes"]),3)
        self.assertEqual(upstream["boundary"],2)
        self.assertEqual(len(api(idx,"focus",focus=dst,direction="out")["nodes"]),1)
        limited=api(idx,"focus",focus=ROOT,direction="out",limit=3)
        self.assertTrue(limited["bounded"])
        self.assertEqual(len(limited["nodes"]),3)
        with self.assertRaises(ValueError):
            api(idx,"focus",focus=ROOT,depth=4)
        with self.assertRaises(ValueError):
            api(idx,"focus",focus=ROOT,stamp="old")

    def test_cycles_do_not_break_layers_or_count_dead_edges(self):
        idx=self.index("def a(): b()\ndef b(): c()\ndef c():\n    b()\n    d()\ndef d():\n    return 42\n    a()")
        data=api(idx,"focus",focus="a.py::a",depth=3)
        self.assertEqual(data["layout"],[["a.py::a"],["a.py::b","a.py::c"],["a.py::d"]])
        self.assertEqual(data["cycles"],[["a.py::b","a.py::c"]])
        self.assertEqual(sum(e["count"] for e in data["edges"]),4)
        self.assertEqual(data,api(idx,"focus",focus="a.py::a",depth=3))
        top=api(idx,"panorama")
        self.assertEqual(top["layout"],[[top["modules"][0]["id"]]])
