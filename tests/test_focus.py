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
        path=api(idx,"focus",focus=ROOT,target=dst,only=True)
        self.assertEqual(len(path["nodes"]),3)
        self.assertEqual(path["edges"],[e for e in path["edges"] if e["highlight"]])
        with self.assertRaises(ValueError):
            api(idx,"focus",focus=ROOT,only=True)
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

    def test_compound_and_public_entry(self):
        idx=self.index("class EmailHelper:\n    def send_mail(self): pass\n"
                       "def send_mail(): pass\ndef is_email_valid(): return True")
        top=api(idx,"knowledge",query="发送邮件",selection="precise")["hits"][0]
        self.assertEqual(top["match"],"a.py::send_mail")
        self.assertIn("发送",top["terms"])


class Feedback(Fixture):
    def test_audit_revision_dependency_staleness_and_history(self):
        idx=self.index("def main(): a(); b(); c()\ndef a(): d()\ndef b(): pass\ndef c(): pass\ndef d(): return 1")
        src=self.base/"project"/"a.py"
        def screen():
            return api(idx,"health",kind="coupling")["items"][0]
        item=screen()
        args=dict(stamp=api(idx,"health")["stamp"],issue=item["id"],revision=0,
                  decision="accepted",reason="业务入口需要协调三个动作")
        api(idx,"diagnose",**args)
        with self.assertRaises(ValueError):
            api(idx,"diagnose",**args)
        self.assertEqual(screen()["state"],"accepted")
        from atlas.index import Index
        from contextlib import closing
        with closing(Index(idx.root,idx.cache)) as reopened:
            reopened.refresh()
            self.assertEqual(api(reopened,"health",kind="coupling")["items"][0]["state"],"accepted")
        src.write_text(src.read_text()+"\ndef extra(): pass")
        idx.refresh()
        self.assertEqual(screen()["state"],"accepted")
        src.write_text(src.read_text().replace("return 1","return 2"))
        idx.refresh()
        self.assertEqual(screen()["state"],"stale")
        with self.assertRaises(ValueError):
            api(idx,"diagnose",**dict(args,revision=1))
        api(idx,"diagnose",**dict(args,revision=1,stamp=api(idx,"health")["stamp"],decision="priority"))
        last=screen()
        self.assertEqual(last["state"],"priority")
        self.assertEqual([r["decision"] for r in last["history"]],["priority","accepted"])
        self.assertTrue(idx.matches_disk())


class Migration(Fixture):
    def test_dependency_first_and_cycle_batches(self):
        from atlas.migration import schedule
        rows=[dict(source_package=a,target_package=b) for a,b in [("a","b"),("b","c"),("c","b")]]
        self.assertEqual(schedule(["a","b","c"],rows),dict(stages=[["b","c"],["a"]],cycles=[["b","c"]]))

    def test_direct_calls_and_missing_coverage(self):
        from benchmarks.refactor_probe import observe,locations
        from atlas.migration import coverage
        def inner(): return 2
        def outer(): return inner()
        fns={"outer":outer,"inner":inner}
        row=observe(fns,outer,locations(fns),observe_direct=True)
        self.assertEqual(row["direct"],[["outer","inner"]])
        calls=[dict(source="outer",target="inner")]
        self.assertEqual(coverage(calls,[row],[row])["status"],"covered")
        self.assertEqual(coverage(calls,[row],[dict(row,direct=[])])["status"],"different")
        self.assertEqual(coverage(calls,[],[])["status"],"unobserved")

class Research(Fixture):
    def test_ranking_distinguishes_no_results_from_missed_targets(self):
        from benchmarks.focus_run import metrics
        def record(name,found):
            return {"expected":name,"all":{"total":len(found),"hits":[{"match":k} for k in found]}}
        rows=[record("a",["x","a"]),record("b",[]),record(None,[])]
        self.assertEqual(metrics(rows,"all"),dict(first=0,top5=1,positive=2,empty_correct=1,negative=1,cards=2))

    def test_invalid_focus_archive_does_not_pass(self):
        from benchmarks.focus_run import valid_focus
        idx=self.index()
        record=api(idx,"focus",focus=ROOT,target="actions.py::set_status")
        self.assertTrue(valid_focus(record))
        record["layout"][0].append(ROOT)
        self.assertFalse(valid_focus(record))

class Review(Fixture):
    def test_existing_forwarder_preserves_default_observations(self):
        from benchmarks.refactor_probe import observe,locations
        def sink(): return 7
        def via(): return sink()
        def entry(): return link()
        names={"entry":entry,"sink":sink}
        link=sink
        a=observe(names,entry,locations(names))
        link=via
        b=observe(names,entry,locations(names))
        self.assertEqual(a,b)

    def test_overlap_requires_renewal(self):
        idx=self.index("def foo(): bar()\ndef bar(): foo()\ndef baz(): foo()")
        report=api(idx,"health",kind="cycle")
        first=report["items"][0]
        api(idx,"diagnose",issue=first["id"],stamp=report["stamp"],revision=0,
            reason="已核对递归",decision="accepted")
        (self.base/"project"/"a.py").write_text("def foo(): bar()\ndef bar(): foo(); baz()\ndef baz(): foo()")
        idx.refresh()
        new=api(idx,"health",kind="cycle")["items"][0]
        self.assertEqual(new["state"],"stale")
        self.assertEqual(new["history"][0]["issue"],first["id"])

    def test_independent_focus_counts(self):
        from benchmarks.focus_run import valid_focus,focus_proof
        idx=self.index()
        data=api(idx,"focus",focus=ROOT,target="actions.py::set_status")
        proof=focus_proof(idx,data)
        self.assertTrue(valid_focus(data,proof))
        data["edges"][0]["count"]+=1
        self.assertFalse(valid_focus(data,proof))
        data["edges"][0]["count"]-=1
        data["boundary"]+=1
        self.assertFalse(valid_focus(data,proof))
        data["boundary"]-=1
        data["edges"]=[e for e in data["edges"] if e["highlight"]]
        self.assertFalse(valid_focus(data,proof))

    def test_compound_action_preserved(self):
        from atlas.precision import _topics
        self.assertIn("校验页码",_topics("分页器校验页码"))
