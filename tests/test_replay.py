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
        handler.write_bytes(handler.read_bytes().replace(b"return ticket",b"return (ticket)"))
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
        self.assertEqual(out["impact"]["items"][0]["graph"],"previous")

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
