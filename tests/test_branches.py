from contextlib import closing
from atlas.index import Index
from .test_flow import Fixture,ROOT
from .test_insight import api

DST="actions.py::set_status"


class Branches(Fixture):
    def test_same_destination_two_conditions_and_denial(self):
        idx=self.index()
        data=api(idx,"branches",key=ROOT)
        self.assertEqual(sorted(p["outcome"] for p in data["paths"]),["raise","return","return"])
        denied=next(p for p in data["paths"] if p["outcome"]=="raise")
        self.assertEqual([s["line"] for s in denied["steps"]],[8,16])
        self.assertFalse(any(e["target"]==DST for e in denied["calls"]))
        joined=api(idx,"branches",key=ROOT,target=DST)
        self.assertEqual([[e["line"] for e in p["chain"]] for p in joined["paths"]],[[10,3],[12,8]])
        self.assertEqual([p["conditions"][-1]["label"] for p in joined["paths"]],["成立","不成立"])
        self.assertEqual(len({p["id"] for p in joined["paths"]}),2)
        self.assertTrue(all(p["chain"][-1]["target"]==DST for p in joined["paths"]))
        with self.assertRaises(ValueError):
            api(idx,"branches",key=ROOT,stamp="stale")
        self.assertFalse(api(idx,"branches",key=DST,target=ROOT)["paths"])

    def test_exception_fallback_and_repeated_site(self):
        idx=self.index("def run(x):\n    try: check(x)\n    except ValueError: x=1\n    return end(x)\n"
                       "def check(x): return x\ndef end(x): return x")
        data=api(idx,"branches",key="a.py::run",target="a.py::end")
        self.assertEqual(len(data["paths"]),2)
        self.assertEqual({p["uncertain"] for p in data["paths"]},{True,False})
        fallback=next(p for p in data["paths"] if p["uncertain"])
        self.assertIn("捕获",[c["label"] for c in fallback["conditions"]])
        self.assertIn(3,[s["line"] for s in fallback["steps"]])

    def test_reuse_only_valid_segments_and_bounded_recursion(self):
        idx=self.index("def a(x): return b(x)\ndef b(x):\n    if x: return a(x)\n    return c()\ndef c(): pass")
        args=dict(key="a.py::a",target="a.py::c")
        a=api(idx,"branches",**args)
        self.assertTrue(a["bounded"])
        self.assertEqual(a["cache"]["built"],2)
        with closing(Index(idx.root,idx.cache)) as again:
            again.refresh()
            b=api(again,"branches",**args)
            self.assertEqual(a["paths"],b["paths"])
            self.assertEqual(b["cache"]["built"],0)
        src=self.base/"project"/"a.py"
        src.write_text(src.read_text().replace("if x:","if x>0:"))
        idx.refresh()
        c=api(idx,"branches",**args)
        self.assertEqual(c["cache"],{"built":1,"reused":1})
        self.assertNotEqual(c["paths"],a["paths"])
        with self.assertRaises(ValueError):
            api(idx,"branches",limit=1000,**args)

    def test_short_circuit_and_no_call_after_return(self):
        idx=self.index("def a(x):\n    return x and b()\n    c()\ndef b(): pass\ndef c(): pass")
        self.assertFalse(api(idx,"branches",key="a.py::a",target="a.py::c")["paths"])
        hit=api(idx,"branches",key="a.py::a",target="a.py::b")["paths"][0]
        self.assertTrue(hit["uncertain"] or hit["chain"][0]["condition"])

class Workspace(Fixture):
    def test_layout_is_a_draft_bound_to_current_nodes_and_revision(self):
        idx=self.index()
        view=api(idx,"focus",focus=ROOT)
        keys=[n["id"] for n in view["nodes"]]
        args=dict(keys=keys,stamp=view["stamp"])
        sheet=api(idx,"sheet",**args)
        self.assertEqual(sheet["revision"],0)
        drawing=dict(positions={k:[100+i*30,55] for i,k in enumerate(keys)},
                     groups=[dict(name="审核动作",keys=[keys[1],keys[2]])])
        saved=api(idx,"save_sheet",drawing=drawing,revision=0,**args)
        self.assertEqual(saved["revision"],1)
        self.assertEqual(api(idx,"sheet",**args)["drawing"],drawing)
        with self.assertRaises(ValueError):
            api(idx,"save_sheet",drawing=drawing,revision=0,**args)
        with self.assertRaises(ValueError):
            api(idx,"save_sheet",drawing=dict(drawing,groups=drawing["groups"]*2),revision=1,**args)
        with self.assertRaises(ValueError):
            api(idx,"sheet",keys=keys+["absent"],stamp=view["stamp"])
        self.assertTrue(idx.matches_disk())
        self.assertFalse(api(idx,"curations")["groups"])
        with closing(Index(idx.root,idx.cache)) as other:
            other.refresh()
            self.assertEqual(api(other,"sheet",keys=keys[::-1],stamp=view["stamp"])["drawing"],drawing)

    def test_cache_and_layout_expiration(self):
        idx=self.index("def go(): return 1")
        args=dict(query="go",selection="precise")
        a=api(idx,"knowledge",**args)
        self.assertFalse(a["cached"])
        self.assertTrue(api(idx,"knowledge",**args)["cached"])
        mod=api(idx,"panorama")["modules"][0]["id"]
        api(idx,"save_sheet",keys=[mod],stamp=a["stamp"],revision=0,drawing=dict(positions={mod:[3,4]},groups=[]))
        (self.base/"project"/"a.py").write_text("def go(): return 2")
        idx.refresh()
        b=api(idx,"knowledge",**args)
        self.assertFalse(b["cached"])
        renewed=api(idx,"sheet",keys=[mod],stamp=b["stamp"])
        self.assertTrue(renewed["stale"])
        self.assertIsNone(renewed["drawing"])
        with self.assertRaises(ValueError):
            api(idx,"sheet",keys=[mod],stamp=a["stamp"])

    def test_context_distinguishes_alternatives(self):
        idx=self.index()
        doc=api(idx,"context",key=ROOT,pin=DST,budget=3000)
        self.assertIn("候选路径",doc["text"])
        self.assertIn("L10",doc["text"])
        self.assertIn("L12",doc["text"])
        self.assertLessEqual(len(doc["text"]),3000)

class Archives(Fixture):
    def test_paths_bound_to_distinct_evidence(self):
        from benchmarks.branches_run import valid
        idx=self.index()
        jobs=[api(idx,"branches",key=ROOT,target=k) for k in ("",DST)]
        self.assertTrue(valid("tickets",*jobs))
        jobs[1]["paths"][1]["chain"][0]["line"]=10
        self.assertFalse(valid("tickets",*jobs))

    def test_blind_metrics_keep_misses_and_unknown(self):
        from benchmarks.pandas_run import score
        rows=[dict(expected="x",hits=["y","x"]),dict(expected="z",hits=[]),dict(expected=None,hits=[])]
        data=score(rows)
        self.assertEqual((data["first"],data["top5"],data["positive"],data["negative_ok"]),(0,1,2,1))

    def test_depth_boundary_never_claims_no_path(self):
        idx=self.index("def a(): b()\ndef b(): c()\ndef c(): d()\ndef d(): pass")
        data=api(idx,"branches",key="a.py::a",target="a.py::d",depth=1)
        self.assertEqual(data["paths"],[])
        self.assertTrue(data["bounded"])
