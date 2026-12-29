import shutil
import tempfile
import unittest
from pathlib import Path

from atlas.index import Index

ENTRY = "review.py::review_ticket"
APPROVE = "actions.py::approve_ticket"
REJECT = "actions.py::reject_ticket"
SET = "actions.py::set_status"
NOTIFY = "actions.py::notify"
PERM = "access.py::check_permission"
EXAMPLE = Path(__file__).resolve().parents[1] / "examples/tickets"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name, "db")
        self.root = Path(tmp.name, "src")
        shutil.copytree(EXAMPLE, self.root)
        self.index = Index(self.root, self.cache)
        self.addCleanup(lambda: self.index.close())
        self.snap = self.index.refresh()["snapshot"]


class RegistryTests(Base):
    def test_sample_registration_and_revision_isolation(self):
        from atlas.registry import entries, revisions, declare
        self.assertEqual(entries(self.index)["total"], 8)
        self.assertEqual(entries(self.index, "审核权限")["items"][0]["id"], PERM)
        n = self.index.node(APPROVE)
        self.assertEqual(n["revision"], 1)
        self.assertEqual(revisions(self.index, APPROVE)[0]["source"], "tickets/1")
        self.index.refresh()
        self.assertEqual(len(revisions(self.index, APPROVE)), 1)
        with self.assertRaises(ValueError):
            declare(self.index, self.snap, APPROVE, 1, {"ticket":"User"})
        declare(self.index, self.snap, APPROVE, 1, {}, meaning="通过审批")
        self.assertEqual(self.index.node(APPROVE)["revision"], 2)
        with self.assertRaises(ValueError):
            declare(self.index, self.snap, APPROVE, 1, {}, meaning="stale")

    def test_manual_type_fill_invalidates_on_source_change(self):
        from atlas.registry import declare, revisions
        file = self.root / "extra.py"
        file.write_text("def deliver(x): return x\n",encoding="utf8")
        snapshot = self.index.refresh()["snapshot"]
        key = "extra.py::deliver"
        declare(self.index, snapshot, key, 1, {"x":"str"}, output="str")
        self.index.close()
        self.index = Index(self.root, self.cache)
        self.index.refresh()
        self.assertEqual(self.index.node(key)["contract"]["output"], "str")
        file.write_text("def deliver(x): return 0\n",encoding="utf8")
        self.index.refresh()
        self.assertEqual(self.index.node(key)["contract"]["output"], "int")
        self.assertIsNone(self.index.node(key)["contract"]["inputs"][0]["type"])
        self.assertEqual(len(revisions(self.index, key)), 3)

class OperationTests(Base):
    def plan(self, action, target=APPROVE, source=ENTRY, order=2, **kw):
        from atlas.operations import plan
        return plan(self.index, self.snap, self.index.stats["epoch"], action, source, target, order, **kw)

    def test_replace_adapter_is_explicit_and_preserves_routing(self):
        self.assertEqual(self.plan("replace", replacement=SET)["status"], "blocked")
        adapter = dict(template="ticket.status", source="input.ticket", port="status")
        checked = self.plan("replace", replacement=SET, adapter=adapter)
        self.assertEqual(checked["status"], "review")
        site = checked["sites"][0]
        self.assertEqual(site["check"]["bindings"][1]["selected"], "adapter")
        self.assertEqual(site["adapter"]["output"], "str")
        self.assertIn("decision", site["condition"])
        self.assertIn("adapter", site["codes"])
        adapter["source"] = "input.reviewer"
        self.assertEqual(self.plan("replace", replacement=SET, adapter=adapter)["status"], "blocked")
        self.assertEqual(self.index.graph(ENTRY)["edges"][1]["target"], APPROVE)

    def test_control_return_write_and_semantic_checks(self):
        blocked = self.plan("remove", PERM, order=1)
        self.assertIn("required_output", blocked["sites"][0]["codes"])
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(self.plan("remove", NOTIFY, order=5)["status"], "blocked")
        self.assertEqual(self.plan("replace", PERM, order=1, replacement=NOTIFY)["status"], "blocked")
        self.assertEqual(self.plan("replace", replacement=REJECT)["status"], "review")

    def test_unplug_reconnect_forwards_verified_literal(self):
        r = self.plan("remove")
        self.assertEqual(r["status"], "review")
        self.assertEqual(r["sites"][0]["next"], SET)
        self.assertIn("approved", str(r["sites"][0]["check"]["choices"]))
        self.assertEqual(self.plan("remove", REJECT, order=3)["sites"][0]["next"], SET)

    def test_scope_is_per_site_and_all_callers_is_atomic(self):
        self.assertEqual(len(self.plan("remove", SET, APPROVE, 1)["sites"]), 1)
        both = self.plan("remove", SET, APPROVE, 1, scope="all")
        self.assertEqual({r["source"] for r in both["sites"]}, {APPROVE,REJECT})
        self.assertEqual(both["status"],"blocked")
        (self.root/"multi.py").write_text("def f(x): pass\ndef g(x: int): pass\n"
            "def a(): f(1); f('no')\ndef b(): f(2)\n", encoding="utf8")
        self.snap = self.index.refresh()["snapshot"]
        args = ("replace", "multi.py::f","multi.py::a",1)
        self.assertEqual(self.plan(*args, replacement="multi.py::g")["status"],"review")
        result = self.plan(*args, replacement="multi.py::g",scope="all")
        self.assertEqual(result["status"],"blocked")
        self.assertEqual(len(result["sites"]),3)
        self.assertEqual([x["status"] for x in result["sites"]],["review","blocked","review"])

class VersionTests(Base):
    def setUp(self):
        super().setUp()
        self.state = dict(key=ENTRY, direction="out", depth=1, events=[
            dict(kind="move", key=APPROVE, module="audit"),
            dict(kind="plan", action="remove", source=ENTRY, target=APPROVE, order=2)])
        self.epoch = self.index.stats["epoch"]

    def test_branch_reopen_diff_and_stale_read_only(self):
        from atlas.versions import save, open_version, history, compare_versions
        from atlas.registry import declare
        first = save(self.index,self.snap,self.epoch,self.state,"initial")
        first_id = first["id"]
        self.state["events"].append(dict(kind="move", key=REJECT,module="rejects"))
        second = save(self.index,self.snap,self.epoch,self.state,"next",first_id)
        self.index.close()
        self.index = Index(self.root,self.cache)
        self.index.refresh()
        self.assertEqual(len(open_version(self.index, first_id)["events"]),2)
        self.assertIn("rejects",str(compare_versions(self.index,first_id,second["id"])["added"]))
        branch = save(self.index,self.snap,self.epoch,self.state,"branch",first_id)
        self.assertEqual(branch["parent"],first_id)
        self.assertEqual(len(history(self.index)),3)
        declare(self.index,self.snap,APPROVE,1,{},meaning="核验后通过")
        self.assertTrue(history(self.index)[0]["stale"])
        with self.assertRaises(ValueError):
            open_version(self.index,first_id)
        with self.assertRaises(ValueError):
            save(self.index,self.snap,self.epoch,self.state,"stale")

    def test_replay_rechecks_operations_instead_of_trusting_frontend(self):
        from atlas.versions import save, history
        self.state["events"] = [dict(kind="plan", action="remove", source=ENTRY, target=PERM, order=1)]
        with self.assertRaises(ValueError):
            save(self.index,self.snap,self.epoch,self.state,"bad")
        self.state["events"] = [dict(kind="drop", index=0)]
        with self.assertRaises(ValueError):
            save(self.index,self.snap,self.epoch,self.state,"bypass")
        self.assertEqual(history(self.index),[])

    def test_offscreen_site_expands_only_draft_and_restores_adapter(self):
        from atlas.versions import replay, save, open_version
        state = dict(key=ENTRY, direction="out", depth=1, events=[
            dict(kind="plan",action="replace",source=ENTRY,target=APPROVE,order=2,
                 replacement=SET,adapter=dict(template="ticket.status",source="input.ticket",port="status"))])
        v = save(self.index, self.snap, self.epoch, state, "adapter")
        result = open_version(self.index, v["id"])
        self.assertEqual(result["edges"][1]["adapter"]["output"],"str")
        self.assertEqual(result["extra"][0]["id"], SET)
        self.assertEqual(len(self.index.graph(ENTRY,depth=1)["nodes"]),6)
        state["events"].append(state["events"][0])
        with self.assertRaises(ValueError):
            replay(self.index,self.snap,self.epoch,state)

    def test_all_sites_are_included_even_when_outside_the_visible_graph(self):
        from atlas.versions import replay
        (self.root/"multi.py").write_text("def one(x): pass\ndef two(x): pass\n"
            "def caller(): one(1)\ndef other(): one(3)\n", encoding="utf8")
        snap = self.index.refresh()
        state = dict(key="multi.py::caller", direction="out", depth=1, events=[
            dict(kind="plan",action="replace",source="multi.py::caller",target="multi.py::one",order=1,
                 replacement="multi.py::two",scope="all")])
        r = replay(self.index,snap["snapshot"],snap["epoch"],state)
        self.assertEqual(len(r["baseline"]),1)
        self.assertEqual([x["target"] for x in r["edges"]],["multi.py::two"]*2)

    def test_derived_links_cannot_be_dropped_to_bypass_required_effects(self):
        from atlas.versions import replay
        for first in [dict(kind="plan",action="remove",source=ENTRY,target=APPROVE,order=2),
                      dict(kind="insert",index=1,via=NOTIFY,bindings={})]:
            state=dict(key=ENTRY,direction="out",depth=1,events=[first,dict(kind="drop",index=1)])
            with self.subTest(first=first),self.assertRaises(ValueError):
                replay(self.index,self.snap,self.epoch,state)

    def test_swapping_adapters_between_call_sites_must_change_diff(self):
        from atlas.versions import save, compare_versions
        def version(a,b):
            events=[dict(kind="plan",action="replace",source=ENTRY,target=target,order=i,replacement=SET,
                         adapter=dict(template=template,source="input.ticket",port="status"))
                    for i,target,template in ((2,APPROVE,a),(3,REJECT,b))]
            return save(self.index,self.snap,self.epoch,dict(key=ENTRY,depth=1,direction="out",events=events),a)["id"]
        delta = compare_versions(self.index,version("ticket.team","ticket.status"),version("ticket.status","ticket.team"))
        self.assertEqual(len(delta["added"]),2)
        self.assertIn("L10",str(delta["added"]))

class AdapterTests(Base):
    def test_static_adapter_registration_is_scoped_immutable_and_validated(self):
        from atlas.registry import register_adapter
        from atlas.operations import templates, plan
        epoch = self.index.stats["epoch"]
        register_adapter(self.index,self.snap,epoch,"Ticket","priority","str")
        current = self.index.stats["epoch"]
        self.assertGreater(current,epoch)
        args = dict(action="replace",source=ENTRY,target=APPROVE,order=2,replacement=SET,
                    adapter=dict(template="Ticket.priority", source="input.ticket",port="status"))
        with self.assertRaises(ValueError):
            plan(self.index,self.snap,epoch,**args)
        result = plan(self.index,self.snap,current,**args)
        self.assertEqual(result["status"],"review")
        self.assertEqual(result["sites"][0]["adapter"]["origin"],"manual")
        for name in ["priority", "__dict__", "code()", "team"]:
            with self.assertRaises(ValueError):
                register_adapter(self.index,self.snap,current,"Ticket",name,"str")
        self.index.refresh()
        self.assertEqual(self.index.stats["epoch"],current)
        (self.root/"other.py").write_text("def other(): pass\n",encoding="utf8")
        self.index.refresh()
        self.assertFalse(templates(self.index))
