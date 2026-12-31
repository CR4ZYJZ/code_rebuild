from .test_flow import Fixture, ROOT
from .test_insight import api


class Reasoning(Fixture):
    def test_question_links_to_real_branch_and_write(self):
        idx=self.index()
        view=api(idx,"explain",query="工单审核流程")
        self.assertEqual(view["key"],ROOT)
        self.assertEqual(len(view["edges"]),8)
        self.assertEqual({e["source"] for e in view["edges"] if e["target"].endswith("::set_status")},
                         {"actions.py::approve_ticket","actions.py::reject_ticket"})
        self.assertEqual(view["paths"][0]["sites"][0]["source"],ROOT)
        self.assertTrue(any(p["target"].endswith("::set_status") and len(p["sites"])==2 for p in view["paths"]))
        self.assertTrue(any(r["kind"]=="raise" and r["line"]==16 for r in view["facts"]))
        self.assertTrue(any(r["kind"]=="condition" and "decision" in r["text"] for r in view["facts"]))
        self.assertTrue(any(r["kind"]=="write" and "status" in r["text"] for r in view["facts"]))
        self.assertIsNone(api(idx,"explain",query="月球采矿")["key"])
        self.assertEqual(api(idx,"explain",query="驳回工单后如何更新状态")["key"],"actions.py::reject_ticket")
        with self.assertRaises(ValueError):
            api(idx,"explain",query="工单审核",stamp="wrong")

    def test_callback_is_hint_not_verified_edge(self):
        idx=self.index("class Context:\n def invoke(self, callback, *args):\n  return callback(*args)\n"
                       "class Worker:\n def invoke(self, args): return args\n")
        data=api(idx,"explain",query="通过上下文调用回调函数")
        self.assertEqual(data["key"],"a.py::Context.invoke")
        self.assertEqual(data["paths"],[])
        self.assertEqual([(e["line"],e["kind"]) for e in data["hints"]],[(3,"parameter")])
        self.assertEqual(idx.stats["edges"],0)

    def test_except_and_decorator_evidence_dont_leak_nested_scopes(self):
        idx=self.index("@api.route('/get')\ndef route(page):\n def other(): raise OSError()\n"
                       " try: return parse(page)\n except IndexError: return 1\n")
        data=api(idx,"explain",key="a.py::route")
        self.assertTrue(any(e["line"]==1 and e["kind"]=="decorator" for e in data["hints"]))
        self.assertTrue(any(e["line"]==5 and e["kind"]=="except" for e in data["facts"]))
        self.assertFalse(any(e["line"]==3 for e in data["facts"]))
        self.assertFalse(data["paths"])

    def test_guards_and_dead_calls(self):
        idx=self.index("def a(ok):\n if not ok: return\n b()\n return\n c()\ndef b(): pass\ndef c(): pass")
        data=api(idx,"explain",key="a.py::a")
        self.assertEqual([p["target"] for p in data["paths"]],["a.py::b"])
        self.assertEqual(len(data["edges"]),1)
        self.assertIn("not (not ok)",data["paths"][0]["sites"][0]["condition"])

    def test_short_circuit_and_unreachable(self):
        idx=self.index("def a(ok): return ok and b()\ndef b(): return 1\n"
                       "def c(): return False and b()\ndef d(): return; b()\n"
                       "def e(ok): return ok or b()")
        def flow(name):
            return api(idx,"explain",key="a.py::"+name)
        self.assertEqual(flow("a")["edges"][0]["condition"],"ok")
        self.assertEqual(flow("e")["edges"][0]["condition"],"not (ok)")
        self.assertEqual(flow("c")["edges"],[])
        self.assertEqual(api(idx,"explore",key="a.py::b")["incoming"]["total"],2)
        self.assertEqual(api(idx,"explore",key="a.py::d")["outgoing"]["total"],0)
