from pathlib import Path
from unittest.mock import patch
from .test_flow import Fixture,ROOT
from .test_insight import api


class Deep(Fixture):
    def test_cross_language_replay_rejects_snapshot_and_never_executes(self):
        idx=self.index("def plot_line(x): return x\ndef erase(x): return x")
        packet=dict(snapshot=idx.stats["snapshot"],questions=[
            dict(query="绘制折线图",rewrite="plot_line",scores={"a.py::plot_line":.73}),
            dict(query="量子天文台",rewrite="quantum observatory",scores={"a.py::plot_line":.23})],
            summaries={"a.py::plot_line":"draw a line"})
        with patch("atlas.providers.post",side_effect=AssertionError):
            def ask(q):
                return api(idx,"knowledge",query=q,selection="deep",packet=packet)
            hit=ask("绘制折线图")["hits"][0]
            self.assertEqual(hit["match"],"a.py::plot_line")
            self.assertEqual(hit["dense"],.73)
            self.assertFalse(ask("量子天文台")["hits"])
            self.assertEqual(ask("erase")["hits"][0]["match"],"a.py::erase")
            packet["questions"][0]["scores"]["a.py::plot_line"]=float("nan")
            with self.assertRaises(ValueError):
                ask("绘制折线图")
            packet["snapshot"]="stale"
            with self.assertRaises(ValueError):
                ask("erase")

    def test_budget_private_filter_cache_and_duplicates(self):
        from atlas import deep,providers
        idx=self.index('def plot_line(x):\n    """Create a drawing."""\n    return x+123456')
        with self.assertRaises(ValueError):
            deep.prepare(idx,["绘图"],[4])
        idx.online=True
        requests=[]
        def call(model,payload):
            requests.append(payload)
            if model==providers.CHAT:
                return {"choices":[{"message":{"content":'{"items":["plot_line"]}'}}]}
            return {"data":[dict(index=0,embedding=[.5]*providers.DIM)]}
        budget=[4]
        with patch("atlas.providers.post",side_effect=call):
            result=deep.prepare(idx,["绘图"],budget)
            self.assertEqual(result["questions"][0]["scores"],{"a.py::plot_line":1.})
            self.assertNotIn("123456",str(requests))
            self.assertEqual(budget,[0])
            again=deep.prepare(idx,["绘图"],budget)
            self.assertEqual(len(requests),4)
            self.assertEqual(result["questions"],again["questions"])
            with self.assertRaises(ValueError):
                deep.prepare(idx,["绘图","绘图"],budget)

class Repartition(Fixture):
    def test_move_preserves_accepted_changes_and_rejects_dirty_or_superseded_parent(self):
        from benchmarks.learning_run import review_group
        from benchmarks.panorama_run import assignments
        from benchmarks.hybrid_run import make
        from atlas import curation,sheets,sync
        idx=self.index()
        review_group(idx,"tickets",{})
        parts=assignments("tickets")
        old=make(idx,1,parts,"parent",{})
        job=old["job"]
        handler=Path(old["directory"])/"candidate"/old["mapping"][ROOT].split("::")[0]
        handler.write_bytes(handler.read_bytes().replace(b"return ticket",b"return (ticket)").replace(b"\n",b"\r\n"))
        rev=sync.accept(idx,job,sync.scan(idx,job)["stamp"])
        self.assertEqual(rev["revision"],2)
        before=handler.read_bytes()
        scope=dict(keys=sorted(parts),stamp=curation.read(idx)["stamp"])
        view=sheets.load(idx,**scope)
        view["drawing"]["parts"][ROOT]="decisions"
        sheets.save(idx,**scope,revision=1,drawing=view["drawing"])
        self.assertEqual(api(idx,"sheet",**scope)["parents"]["1"],job)
        args=dict(**scope,revision=2,group=1,parent=job,module="child")
        p=api(idx,"sheet_plan",**args)
        self.assertEqual(p["moves"],[ROOT])
        handler.write_bytes(before+b"\n")
        with self.assertRaises(ValueError):
            api(idx,"sheet_create",**args,preview=p["preview"])
        handler.write_bytes(before)
        out=api(idx,"sheet_create",**args,preview=p["preview"])
        self.assertEqual(out["parent"],{"job":job,"revision":2})
        copy=Path(out["directory"])/"candidate"/out["mapping"][ROOT].split("::")[0]
        self.assertIn(b"return (ticket)",copy.read_bytes())
        self.assertEqual(before,handler.read_bytes())
        self.assertFalse(sync.scan(idx,out["job"])["dirty"])
        with self.assertRaises(ValueError):
            api(idx,"sheet_create",**args,preview=p["preview"])


class Observed(Fixture):
    def test_timeline_limits_and_removed_callers(self):
        idx=self.index("def a(): return b()\ndef b(): return c()\ndef c(): return 0")
        api(idx,"evolution")
        for i in range(1,10):
            (idx.root/"a.py").write_text("def a(): return b()\ndef b(): return c()\ndef c(): return "+str(i))
            idx.refresh()
            out=api(idx,"evolution")
        self.assertEqual(len(out["timeline"]),8)
        self.assertEqual(out["impact"]["items"][1]["path"],["a.py::a","a.py::b","a.py::c"])
        self.assertEqual(out,api(idx,"evolution"))
        (idx.root/"a.py").write_text("def a(): return b()\ndef b(): return c()")
        idx.refresh()
        out=api(idx,"evolution")
        self.assertIn("a.py::b",out["redirected"]["items"])
        self.assertEqual(out["impact"]["items"][0]["path"],["a.py::a","a.py::b"])

    def test_capture_coverage_without_values_or_tracer_loss(self):
        import sys
        from atlas.capture import recording
        idx=self.index("def a(x):\n    if x:\n        return b()\n    raise ValueError(x)\ndef b():\n    return 0")
        path=idx.root/"a.py"
        scope={}
        exec(compile(path.read_bytes(),str(path),"exec"),scope)
        with recording(idx,"a.py::a",["a.py::a","a.py::b"]) as data:
            scope["a"]("private")
            with self.assertRaises(ValueError):
                scope["a"](None)
        rows=data["rows"]
        self.assertEqual([r["raised"] for r in rows],[False,True])
        self.assertEqual(rows[0]["sites"],[3])
        self.assertNotIn("private",str(data))
        self.assertIsNone(sys.gettrace())
        result=api(idx,"correlate",key="a.py::a",snapshot=data["snapshot"],rows=rows)
        self.assertEqual(result["coverage"],dict(hit=2,enumerated=2,bounded=False))


class ReviewCases(Fixture):
    def test_explicit_source_title_outranks_narrow_translated_action(self):
        idx=self.index()
        q="工单审核流程"
        packet=dict(snapshot=idx.stats["snapshot"],questions=[
            dict(query=q,rewrite="workflow_approve",scores={"actions.py::approve_ticket":.96})],summaries={})
        hit=api(idx,"knowledge",query=q,selection="deep",packet=packet)["hits"][0]
        self.assertEqual(hit["match"],ROOT)
        self.assertIn("源码文档标题完全一致",hit["why"])

    def test_alias_only_retarget_reaches_upstream_callers(self):
        idx=self.index("from b import f as dep\ndef run(): return dep()\ndef top(): return run()")
        for name in ("b","c"):
            (idx.root/(name+".py")).write_text("def f(): return 0")
        idx.refresh()
        api(idx,"evolution")
        f=idx.root/"a.py"
        f.write_text(f.read_text().replace("from b","from c"))
        idx.refresh()
        data=api(idx,"evolution")
        self.assertEqual(data["redirected"]["items"],["a.py::run"])
        self.assertIn(["a.py::top","a.py::run"],[x["path"] for x in data["impact"]["items"]])

    def test_identity_decorator_records_one_case(self):
        from atlas.capture import recording
        idx=self.index("def passfn(fn): return fn\n@passfn\ndef a(): return 1")
        f=idx.root/"a.py"
        funcs={}
        exec(compile(f.read_bytes(),str(f),"exec"),funcs)
        with recording(idx,"a.py::a",["a.py::a"]) as report:
            funcs["a"]()
        self.assertEqual(len(report["rows"]),1)

    def test_missing_translation_preserves_local_ranking(self):
        idx=self.index()
        q="工单审核流程"
        packet=dict(snapshot=idx.stats["snapshot"],questions=[dict(query=q,rewrite=q,scores={})],summaries={})
        hit=api(idx,"knowledge",query=q,selection="deep",packet=packet)["hits"][0]
        self.assertEqual(hit["match"],ROOT)
        packet["questions"][0]["rewrite"]="  "
        with self.assertRaises(ValueError):
            api(idx,"knowledge",query=q,selection="deep",packet=packet)

    def test_previous_code_object_in_new_source_tree_does_not_match(self):
        from atlas.capture import recording
        idx=self.index("def f(x): return x+1")
        f=idx.root/"a.py"
        funcs={}
        exec(compile(f.read_bytes(),str(f),"exec"),funcs)
        f.write_text("def f(x): return x+100")
        idx.refresh()
        with recording(idx,"a.py::f",["a.py::f"]) as report:
            funcs["f"](4)
        self.assertFalse(report["rows"])
        self.assertEqual(report["dropped"],1)
