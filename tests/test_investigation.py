from unittest.mock import patch

from atlas import investigation as agent, strata
from atlas.index import Index
from .test_flow import Fixture,ROOT
from .test_insight import api


class Investigation(Fixture):
    def test_ticket_plan_decides_branches_evidence_and_alternatives(self):
        i=self.index()
        r=agent.ask(i,"工单审核流程")
        self.assertEqual(r["key"],ROOT)
        self.assertEqual(r["intent"],"flow")
        self.assertEqual(r["direction"],"out")
        self.assertEqual(len(r["edges"]),8)
        self.assertEqual(len(r["nodes"]),8)
        self.assertEqual(r["verified"],8)
        self.assertIn("ticket.status",r["writes"])
        self.assertIn("PermissionError",r["raises"])
        self.assertGreater(r["unresolved"],0)
        self.assertTrue(r["risks"])
        self.assertTrue(r["steps"][-1]["detail"])
        self.assertEqual(r["branches"][0]["line"],10)
        self.assertIn("approve",r["branches"][0]["condition"])
        for node in r["nodes"]:
            self.assertEqual(i.node(node["id"])["line"],node["line"])
            self.assertTrue(node["business"])
        self.assertGreater(len(r["candidates"]),1)
        self.assertTrue(r["candidates"][0]["why"])
        self.assertEqual(agent.ask(i,"银河星际轨道探测")["status"],"no_match")
        self.assertEqual(agent.ask(i,ROOT)["key"],ROOT)

    def test_route_and_reverse_impact_never_invent_links(self):
        i=self.index()
        r=agent.ask(i,"review_ticket → read_roles")
        self.assertEqual(r["intent"],"path")
        self.assertEqual([e["line"] for e in r["path"]],[8,3])
        self.assertEqual(r["target"],"access.py::read_roles")
        self.assertEqual(agent.ask(i,"从 review_ticket 到 read_roles")["path"],r["path"])
        reverse=agent.ask(i,"read_roles -> review_ticket")
        self.assertEqual(reverse["status"],"no_path")
        self.assertEqual(reverse["path"],[])
        missing=agent.ask(i,"review_ticket → meteorometer")
        self.assertEqual(missing["status"],"no_match")
        self.assertEqual(missing["edges"],[])
        incoming=agent.ask(i,"谁调用了 read_roles")
        self.assertEqual(incoming["direction"],"in")
        self.assertEqual({e["source"] for e in incoming["edges"]},{ROOT,"access.py::check_permission"})
        self.assertEqual(incoming["nodes"][0]["id"],"access.py::read_roles")
        result=agent.ask(i,key="actions.py::notify",direction="both")
        self.assertEqual(len(result["nodes"]),2)

    def test_recursive_dead_edges_budgets_and_explicit_scope(self):
        i=self.index("def loop():\n recur()\n if False: nope()\n return loop()\n"
                     "def recur(): return loop()\ndef nope(): pass\n")
        r=agent.ask(i,key="a.py::loop")
        self.assertEqual(len(r["nodes"]),2)
        self.assertEqual(len(r["edges"]),3)
        self.assertTrue(r["cycles"])
        self.assertEqual(agent.ask(i,"loop → nope")["status"],"no_path")
        self.assertIn("nodes",agent.ask(i,key="a.py::loop",budget=1)["limits"])
        self.assertIn("depth",agent.ask(i,key="a.py::loop",depth=1)["limits"])
        scope=strata.browse(i,key="a.py::nope")["current"]["business"]
        self.assertEqual(agent.ask(i,"loop",scope=scope)["status"],"no_match")
        for args in [dict(),dict(key="bad"),dict(depth=10),dict(direction="guess"),dict(budget=True),
                     dict(query="x"*201),dict(target="bad"),dict(scope="bad"),dict(query="go -> ")]:
            with self.assertRaises((ValueError,KeyError)):
                agent.ask(i,**args)

    def test_offline_replay_is_explicit_and_does_not_promote_a_subtask(self):
        i=self.index()
        with patch("atlas.providers.Session",side_effect=AssertionError):
            result=agent.ask(i,"工单审核流程",replay=True)
            self.assertEqual(result["key"],ROOT)
            self.assertEqual(result["rewrite"],"workflow_approve")
            self.assertTrue(any(c["dense"] is not None for c in result["candidates"]))
            self.assertFalse(agent.ask(i,"工单审核流程")["rewrite"])
            self.assertFalse(agent.ask(i,"自定义名",replay=True)["rewrite"])

    def test_stale_cache_is_not_used_across_source_or_review_changes(self):
        i=self.index("def pay_tax(): return 100\n")
        first=agent.ask(i,"pay_tax")
        self.assertFalse(first["cached"])
        j=Index(i.root,i.cache)
        self.addCleanup(j.close)
        j.refresh()
        self.assertTrue(agent.ask(j,"pay_tax")["cached"])
        self.assertEqual(len(agent.history(j)),1)
        args=dict(stamp=strata.prepare(j)["review"],action="assign",label="代缴税款",
                  entry=first["key"],keys=[first["key"]],reason="核验")
        proof=api(j,"curation_preview",**args)
        api(j,"curation_apply",**args,preview=proof["preview"])
        self.assertEqual(agent.ask(j,"代缴税款")["key"],first["key"])
        self.assertFalse(agent.ask(j,"pay_tax")["cached"])
        (i.root/"a.py").write_text("def vat(): return 20\n",encoding="utf8")
        j.refresh()
        self.assertEqual(agent.history(j),[])
        self.assertEqual(agent.ask(j,"pay_tax")["status"],"no_match")
        with self.assertRaises(ValueError):
            agent.ask(j,"vat",stamp=first["stamp"])
        with self.assertRaises(ValueError):
            agent.ask(i,"pay_tax")
        agent.clear(j)
        self.assertEqual(agent.history(j),[])

    def test_open_source_at_call_and_pagination(self):
        i=self.index()
        src=agent.source(i,ROOT,line=10,limit=5)
        self.assertEqual(len(src["lines"]),5)
        self.assertIn("approve_ticket",next(r["text"] for r in src["lines"] if r["line"]==10))
        self.assertTrue(any(e["line"]==10 for e in src["edges"]))
        self.assertTrue(any(r["expression"]=="PermissionError" for r in src["unresolved"]))
        self.assertTrue(src["more"])
        with self.assertRaises(ValueError):
            agent.source(i,ROOT,line=999)
        with self.assertRaises(KeyError):
            agent.source(i,"../file.py")

    def test_literal_guards_preserve_sites_without_traversing_dead_calls(self):
        from atlas.flow import diagram
        i=self.index("def run(x):\n if 0:\n  if x: off()\n else: live()\n return off() if False else live()\n"
                     "def live(): pass\ndef off(): pass\n")
        self.assertEqual([c["order"] for c in i.node("a.py::run")["calls"] if c.get("inactive")],[1,3])
        self.assertNotIn("a.py::off",diagram(i,"a.py::run")["functions"])
        self.assertEqual([e["order"] for e in agent.ask(i,key="a.py::run")["edges"]],[2,4])

    def test_scope_filter_is_applied_before_global_candidate_limit(self):
        i=self.index("\n".join(f"class C{j}:\n def pay_order(self): pass" for j in range(165)))
        (i.root/"z.py").write_text("class Z:\n def pay_order(self): pass\n")
        i.refresh()
        scope=strata.browse(i,key="z.py::Z.pay_order")["current"]["module"]
        self.assertEqual(agent.ask(i,"pay order",scope=scope)["key"],"z.py::Z.pay_order")

    def test_unknown_target_must_not_conflate_different_methods(self):
        i=self.index("class A:\n def run(self): pass\nclass B:\n def run(self): pass")
        r=agent.ask(i,"run")
        self.assertEqual(r["status"],"review")
        self.assertEqual({c["id"] for c in r["candidates"]},{"a.py::A.run","a.py::B.run"})
        self.assertTrue(any("备选" in s for s in r["risks"]))

    def test_decorated_overload_uses_actual_body_keeps_stub_locations_and_blocks_move(self):
        from atlas import sandbox
        i=self.index("from typing import overload\n"
                     "@overload\ndef parse(x: bytes) -> bytes: ...\n"
                     "@overload\ndef parse(x: str) -> str: ...\n"
                     "@document('text')\ndef parse(x): return clean(x)\n"
                     "def clean(x): return x\ndef use(x): return parse(x)\n")
        key="a.py::parse"
        answer=agent.ask(i,"parse")
        self.assertEqual(answer["key"],key)
        self.assertEqual(answer["nodes"][0]["line"],7)
        self.assertEqual([e["line"] for e in answer["edges"]],[7])
        self.assertEqual(len(agent.ask(i,"use → clean")["path"]),2)
        self.assertTrue(any("装饰器" in r for r in answer["risks"]))
        citation=agent.source(i,key)
        self.assertEqual([o["line"] for o in citation["contract"]["overloads"]],[3,5])
        self.assertIn("document",citation["lines"][0]["text"])
        self.assertTrue(citation["contract"]["decorated"])
        self.assertTrue(sandbox.preview(i,key,[key],"guarded")["blocked"])

    def test_unimplemented_overloads_or_rebound_symbols_are_not_collapsed(self):
        from atlas.parser import extract
        decl="from typing import overload\n@overload\ndef f(x: int): ...\n@overload\ndef f(x: str): ...\n"
        for suffix in ["@overload\ndef f(x): ...","@log\ndef f(x): ...","def f(x): ...",
                       "def f(x): return x\noverload = shadow","@typing.overload\ndef f(x): pass"]:
            self.assertEqual(len(extract("m.py",decl+suffix)),3)

    def test_source_citation_uses_physical_python_line_breaks(self):
        i=self.index('def start():\n    """a\u2028b\fmore"""\n    return end()\n\ndef end(): return 0\n')
        report=agent.ask(i,key="a.py::start")
        site=report["edges"][0]
        source=agent.source(i,site["source"],line=site["line"])
        self.assertEqual(len(source["lines"]),3)
        self.assertEqual(source["lines"][-1],{"line":3,"text":"    return end()"})
