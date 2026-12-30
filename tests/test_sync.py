import json
from pathlib import Path

from atlas import sandbox, memory
from atlas.workbench import dispatch
from .test_flow import Fixture,ROOT


class GraphSync(Fixture):
    def setUp(self):
        super().setUp()
        self.idx = self.index()
        args = (ROOT,[n["id"] for n in self.idx.graph(ROOT)["nodes"]],"review")
        plan = sandbox.preview(self.idx,*args)
        self.job = sandbox.create(self.idx,*args,plan["stamp"])
        self.folder = Path(self.job["directory"])
        self.name = self.folder.name
        self.package = self.folder/"candidate/_atlas_review"

    def scan(self):
        return dispatch(self.idx,"/api/sync_scan",dict(job=self.name))

    def test_portable_node_manifest_and_reconstructed_graph(self):
        data = json.loads((self.package/"node.json").read_text(encoding="utf8"))
        self.assertEqual(data["format"],"feature/1")
        self.assertEqual(len(data["nodes"]),8)
        node = data["nodes"][ROOT]
        self.assertEqual(node["entry"],"review_ticket(ticket, reviewer, decision)")
        self.assertIn("check_permission",node["dependencies"])
        self.assertEqual(node["contract"]["output"],self.idx.node(ROOT)["contract"]["output"])
        scan = self.scan()
        self.assertFalse(scan["blocked"])
        self.assertEqual(scan["changed"],[])
        self.assertEqual(sum(bool(c["target"]) for n in scan["nodes"].values() for c in n["calls"]),8)
        self.assertEqual(scan["nodes"][ROOT]["uid"],node["uid"])
        self.assertEqual(scan["revision"],1)
        self.assertTrue((self.package/"__init__.py").exists())
        self.assertIn("_atlas_review/handler.py",self.job["mapping"][ROOT])

    def test_accept_changed_calls_then_graph_rename_carries_code(self):
        before = self.scan()
        impl = self.package/"handler.py"
        text = impl.read_text(encoding="utf8")
        impl.write_bytes(text.replace("_atlas_get_notify()(ticket)","pass").encode())
        delta = self.scan()
        self.assertTrue(delta["dirty"])
        self.assertIn("calls",delta["changed"][0]["fields"])
        self.assertNotIn("notify",[c["expression"] for c in delta["nodes"][ROOT]["calls"]])
        with self.assertRaises(ValueError):
            dispatch(self.idx,"/api/sync_accept",dict(job=self.name,stamp=before["stamp"]))
        with self.assertRaises(ValueError):
            dispatch(self.idx,"/api/sync_plan",dict(job=self.name,stamp=delta["stamp"],module="new"))
        accepted = dispatch(self.idx,"/api/sync_accept",dict(job=self.name,stamp=delta["stamp"]))
        self.assertEqual(accepted["revision"],2)
        args = dict(job=self.name,stamp=accepted["stamp"],module="changed")
        plan = dispatch(self.idx,"/api/sync_plan",args)
        self.assertIn("_atlas_changed",plan["diff"])
        child = dispatch(self.idx,"/api/sync_apply",dict(**args,preview=plan["stamp"]))
        next_scan = dispatch(self.idx,"/api/sync_scan",dict(job=child["job"]))
        self.assertEqual(next_scan["nodes"],delta["nodes"])
        self.assertEqual(child["parent"],dict(job=self.name,revision=2))
        self.assertNotEqual(child["job"],self.name)
        self.assertTrue(self.idx.matches_disk())
        self.assertIn("notify",[c["expression"] for c in self.idx.node(ROOT)["calls"]])

    def test_protected_files_signature_and_stale_are_blocked(self):
        helper = self.package/"handler.py"
        prior = helper.read_bytes()
        helper.write_bytes(prior.replace(b"readRoles_access(user)",b"readRoles_access(u)"))
        self.assertTrue(self.scan()["blocked"])
        helper.write_bytes(prior)
        args = dict(job=self.name,stamp=self.scan()["stamp"],module="changed")
        plan = dispatch(self.idx,"/api/sync_plan",args)
        helper.write_bytes(prior+b"\n# simultaneous change\n")
        with self.assertRaises(ValueError):
            dispatch(self.idx,"/api/sync_apply",dict(**args,preview=plan["stamp"]))
        (self.package/"node.json").write_bytes(b"{}")
        self.assertTrue(self.scan()["blocked"])
        with self.assertRaises(KeyError):
            dispatch(self.idx,"/api/sync_scan",dict(job="../other"))

    def test_freeze_blocks_subsequent_repack(self):
        args = dict(job=self.name,stamp=self.scan()["stamp"],module="changed")
        pending = memory.propose(self.idx,ROOT,"keep","freeze")
        memory.decide(self.idx,pending["id"],"confirm")
        with self.assertRaises(ValueError):
            dispatch(self.idx,"/api/sync_plan",args)

    def test_runtime_encoding_cannot_differ_from_graph(self):
        helper = self.package/"handler.py"
        helper.write_bytes(b"# coding: latin-1\n"+helper.read_bytes())
        self.assertTrue(self.scan()["blocked"])

    def test_manual_binding_cannot_shadow_recovered_global(self):
        helper = self.package/"handler.py"
        helper.write_bytes(helper.read_bytes().replace(b"        _atlas_get_notify()(ticket)",
                            b"        notify = 0\n        _atlas_get_notify()(ticket)"))
        self.assertTrue(self.scan()["blocked"])

    def test_broken_call_arguments_reported_and_block_sync(self):
        helper = self.package/"handler.py"
        helper.write_bytes(helper.read_bytes().replace(b"_atlas_get_notify()(ticket)",b"_atlas_get_notify()()"))
        scan = self.scan()
        self.assertIn("calls",scan["changed"][0]["fields"])
        self.assertTrue(scan["blocked"])
        with self.assertRaises(ValueError):
            dispatch(self.idx,"/api/sync_accept",dict(job=self.name,stamp=scan["stamp"]))
