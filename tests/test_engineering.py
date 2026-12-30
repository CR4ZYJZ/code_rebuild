from atlas.context import pack
from atlas.domains import aggregate
from atlas import memory
from atlas.index import Index
from .test_flow import Fixture,ROOT


class Engineering(Fixture):
    def test_module_constant_change_expires_memory_but_keeps_guard(self):
        idx = self.index("RATE=1\ndef f(): return RATE\n")
        key = "a.py::f"
        first = memory.propose(idx,key,"返回 1",kind="freeze")
        memory.decide(idx,first["id"],"confirm")
        pending = memory.propose(idx,key,"旧候选")
        (idx.root/"a.py").write_bytes(b"RATE=2\ndef f(): return RATE\n")
        idx.refresh()
        self.assertFalse(pack(idx,key)["memory"])
        self.assertTrue(memory.frozen(idx,[key]))
        with self.assertRaises(ValueError):
            memory.decide(idx,pending["id"],"confirm")

    def test_domain_distinguishes_calls_from_suggested_siblings(self):
        idx = self.index()
        data = aggregate(idx,ROOT)
        self.assertEqual({m["path"] for m in data["modules"]},{"review.py","actions.py","access.py"})
        by_id = {item["id"]:item for m in data["modules"] for item in m["members"]}
        self.assertEqual(by_id["access.py::read_roles"]["level"],2)
        self.assertTrue(any(link["line"]==8 for link in data["links"]))
        self.assertTrue(by_id["actions.py::notify"]["reasons"])
        self.assertTrue(any("actions.py::set_status" in group["members"] and ROOT in group["members"]
                            for group in data["bundles"] if "ticket.status" in group["label"]))
        self.assertEqual(data["entry"],ROOT)
        self.assertTrue(aggregate(idx,ROOT,limit=2)["truncated"])

    def test_unlinked_concept_is_only_a_suggestion(self):
        idx = self.index("def ship_invoice(): return 'invoiceNumber'\n")
        (idx.root/"other.py").write_bytes(b"def format_invoice(): return 'invoiceNumber'\n")
        idx.refresh()
        rows = aggregate(idx,"a.py::ship_invoice")
        self.assertFalse(rows["links"])
        self.assertIn("other.py::format_invoice",[item["id"] for item in rows["suggestions"]])

    def test_history_search_and_revoke(self):
        idx = self.index()
        key = "actions.py::notify"
        draft = memory.propose(idx,key,"通知只写入发件箱",kind="constraint")
        self.assertNotIn("通知只写入发件箱",pack(idx,ROOT)["text"])
        accepted = memory.decide(idx,draft["id"],"confirm")
        self.assertIn("通知只写入发件箱",pack(idx,ROOT)["text"])
        self.assertEqual(memory.find(idx,query="发件箱")[0]["id"],accepted["id"])
        reopened = Index(idx.root,self.base/"cache")
        self.addCleanup(reopened.close)
        reopened.refresh()
        self.assertIn("通知只写入发件箱",pack(reopened,ROOT)["text"])
        with self.assertRaises(ValueError):
            memory.decide(idx,draft["id"],"confirm")
        memory.decide(idx,accepted["id"],"archive")
        self.assertNotIn("通知只写入发件箱",pack(reopened,ROOT)["text"])
        self.assertEqual(len(memory.timeline(idx,draft["id"])),3)

    def test_unconfirmed_revision_cannot_remove_protection_or_leak(self):
        idx = self.index()
        record = memory.propose(idx,ROOT,"禁止迁移审核入口",kind="freeze")
        active = memory.decide(idx,record["id"],"confirm")
        revised = memory.propose(idx,ROOT,"保留兼容入口",kind="decision",parent=active["id"])
        self.assertTrue(memory.frozen(idx,[ROOT]))
        self.assertEqual(len(memory.find(idx)),2)
        memory.decide(idx,revised["id"],"confirm")
        self.assertFalse(memory.frozen(idx,[ROOT]))
        self.assertNotIn("禁止迁移审核入口",pack(idx,ROOT)["text"])
        other = self.index("def f(): pass")
        self.assertEqual(memory.find(other),[])

    def test_stale_and_budget(self):
        idx = self.index("def f(): return 1")
        key = "a.py::f"
        item = memory.propose(idx,key,"约束"*380,kind="constraint")
        memory.decide(idx,item["id"],"confirm")
        ctx = pack(idx,key,budget=400)
        self.assertLessEqual(ctx["used"],400)
        self.assertTrue(ctx["memory_omitted"])
        (idx.root/"a.py").write_bytes(b"def f(): return 2")
        idx.refresh()
        self.assertTrue(memory.find(idx)[0]["stale"])
        self.assertNotIn("约束",pack(idx,key)["text"])
