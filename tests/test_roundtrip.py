from pathlib import Path
from unittest.mock import patch
from .test_flow import Fixture,ROOT
from .test_insight import api


class Hybrid(Fixture):
    def test_function_name_and_body_description_retrieved_separately(self):
        idx=self.index("def normalized(x):\n    return x.drop_duplicates()\n"
                       "def remove(x): return x\ndef to_csv(x): return x\ndef read_csv(path): return path")
        def ask(q):
            return api(idx,"knowledge",query=q,selection="hybrid")
        with patch("atlas.providers.post",side_effect=AssertionError):
            hit=ask("删除重复行")["hits"][0]
            self.assertEqual(hit["match"],"a.py::normalized")
            self.assertIn("drop_duplicates",hit["description"])
            self.assertIn(2,hit["lines"])
            self.assertEqual(ask("读取 CSV 文件")["hits"][0]["match"],"a.py::read_csv")
            self.assertEqual(ask("read_csv")["hits"][0]["match"],"a.py::read_csv")
            self.assertFalse(ask("量子天文台")["hits"])

    def test_graph_witness_and_incremental_rebuild(self):
        idx=self.index("def read(): return helper()\ndef helper(): return parse_html()\ndef parse_html(): return 1")
        def lookup():
            return api(idx,"knowledge",query="读取 HTML",selection="hybrid")
        first=lookup()
        self.assertEqual(first["documents"],3)
        self.assertTrue(lookup()["cached"])
        row=next(h for h in first["hits"] if h["match"]=="a.py::read")
        self.assertEqual([s["line"] for s in row["support"]],[1,2])
        p=idx.root/"a.py"
        p.write_text(p.read_text().replace("helper(): return parse_html()","helper(): return 42"))
        idx.refresh()
        second=lookup()
        self.assertFalse(second["cached"])
        self.assertEqual(second["documents"],1)
        self.assertFalse(any(h["support"] for h in second["hits"]))

    def test_public_ticket_and_manual_label(self):
        from benchmarks.learning_run import review_group,ALIASES
        idx=self.index()
        hit=api(idx,"knowledge",query="工单审核流程",selection="hybrid")["hits"][0]
        self.assertEqual(hit["match"],ROOT)
        review_group(idx,"tickets",{})
        hit=api(idx,"knowledge",query=ALIASES["tickets"],selection="hybrid")["hits"][0]
        self.assertEqual(hit["kind"],"manual")
        self.assertEqual(hit["match"],ROOT)


class Editor(Fixture):
    def test_approved_drawing_produces_readable_isolated_packages(self):
        from benchmarks.learning_run import review_group
        from benchmarks.panorama_run import assignments
        idx=self.index()
        parts=assignments("tickets")
        keys=list(parts)
        drawing=dict(positions={k:[10,i*90] for i,k in enumerate(keys)},groups=[],parts=parts)
        args=dict(keys=keys,stamp=api(idx,"curations")["stamp"])
        api(idx,"save_sheet",**args,revision=0,drawing=drawing)
        plan=dict(keys=keys,stamp=args["stamp"],revision=1,group=1,module="test_review")
        with self.assertRaises(ValueError):
            api(idx,"sheet_plan",**plan)
        review_group(idx,"tickets",{})
        args["stamp"]=plan["stamp"]=api(idx,"curations")["stamp"]
        self.assertEqual(api(idx,"sheet",**args)["approved"][0]["id"],1)
        first=api(idx,"sheet_plan",**plan)
        self.assertTrue(first["diff"])
        self.assertEqual(first["parts"],parts)
        api(idx,"save_sheet",**args,revision=1,drawing=drawing)
        plan["revision"]=2
        with self.assertRaises(ValueError):
            api(idx,"sheet_create",**plan,preview=first["preview"])
        create=api(idx,"sheet_create",**plan,preview=api(idx,"sheet_plan",**plan)["preview"])
        self.assertEqual(api(idx,"sheet",**args)["job"],create["job"])
        job=dict(job=create["job"])
        scan=api(idx,"sync_scan",**job)
        self.assertFalse(scan["dirty"] or scan["blocked"])
        self.assertEqual(scan["parts"],parts)
        handler=Path(create["directory"])/"candidate"/scan["mapping"][ROOT].split("::")[0]
        txt=handler.read_text(encoding="utf8")
        self.assertIn("return ticket",txt)
        handler.write_text(txt.replace("return ticket","return 1 # ticket"),encoding="utf8")
        self.assertTrue(api(idx,"sync_scan",**job)["blocked"])
        self.assertTrue(idx.matches_disk())
        api(idx,"save_sheet",**args,revision=2,drawing=drawing)
        self.assertFalse(api(idx,"sheet",**args)["job"])

    def test_evolution_reuses_snapshots_and_detects_edges(self):
        idx=self.index("def a(): return b()\ndef b(): return 2")
        first=api(idx,"evolution")
        self.assertEqual(first["count"],2)
        self.assertFalse(first["previous"])
        (idx.root/"a.py").write_text("def a(): return c()\ndef c(): return 3")
        idx.refresh()
        data=api(idx,"evolution")
        self.assertEqual(data["previous"],first["snapshot"])
        self.assertEqual(data["added"]["items"],["a.py::c"])
        self.assertEqual(data["removed"]["items"],["a.py::b"])
        self.assertEqual(data["changed"]["items"],["a.py::a"])
        self.assertEqual(data["edges_in"]["total"],1)
        self.assertEqual(data["edges_out"]["total"],1)
        self.assertEqual(data,api(idx,"evolution"))

    def test_correlate_observed_cases_rejects_drift(self):
        idx=self.index()
        rows=[dict(trace=[ROOT,"actions.py::approve_ticket", "actions.py::set_status"],
                   branches=[ROOT+"@1.If",ROOT+"@1.body0.If",ROOT+"@1.body0.body0.Expr",
                             "actions.py::approve_ticket@1.Expr"],
                   direct=[[ROOT,"actions.py::approve_ticket"],["actions.py::approve_ticket","actions.py::set_status"]],sites=[10,3])]
        args=dict(key=ROOT,target="actions.py::set_status",snapshot=idx.stats["snapshot"],rows=rows)
        result=api(idx,"correlate",**args)
        self.assertEqual([p["cases"] for p in result["paths"]],[[1],[]])
        rows[0]["direct"]=[]
        rows[0]["sites"]=[]
        self.assertEqual(api(idx,"correlate",**args)["unmatched"],[1])
        args["snapshot"]="other"
        with self.assertRaises(ValueError):
            api(idx,"correlate",**args)

class EvidenceChecks(Fixture):
    def test_chinese_source_spans_are_kept_even_when_translation_exists(self):
        idx=self.index('def f():\n    """删除重复行"""\n    pass\ndef g():\n    """架构词汇获奖通知"""\n    pass')
        for query,key in [("删除重复行","f"),("火星人获奖","g")]:
            result=api(idx,"knowledge",query=query,selection="hybrid")
            self.assertIn("a.py::"+key,[h["match"] for h in result["hits"]])

    def test_shifted_lines_do_not_create_structural_changes(self):
        idx=self.index("def a(): return b()\ndef b(): return 2")
        api(idx,"evolution")
        path=idx.root/"a.py"
        path.write_text("\n"+path.read_text())
        idx.refresh()
        data=api(idx,"evolution")
        for field in ("changed","edges_in","edges_out"):
            self.assertEqual(data[field]["total"],0)

    def test_even_a_complete_call_pair_must_be_observed_in_trace(self):
        idx=self.index()
        a="actions.py::approve_ticket"
        b="actions.py::set_status"
        row=dict(trace=[ROOT,a],branches=[ROOT+"@1.If",ROOT+"@1.body0.If",ROOT+"@1.body0.body0.Expr",a+"@1.Expr"],
                 direct=[[ROOT,a],[a,b]])
        result=api(idx,"correlate",key=ROOT,target=b,snapshot=idx.stats["snapshot"],rows=[row])
        self.assertEqual(result["unmatched"],[1])

    def test_wrong_call_line_is_not_a_match(self):
        idx=self.index("def a(flag):\n    cb=b\n    flag and b()\n    cb()\ndef b(): pass")
        row=dict(trace=["a.py::a","a.py::b"],branches=["a.py::a@0.Assign","a.py::a@1.Expr","a.py::a@2.Expr"],
                 direct=[["a.py::a","a.py::b"]],sites=[4])
        args=dict(key="a.py::a",target="a.py::b",snapshot=idx.stats["snapshot"],rows=[row])
        self.assertEqual(api(idx,"correlate",**args)["unmatched"],[1])
        del row["sites"]
        self.assertEqual(api(idx,"correlate",**args)["ambiguous"],[1])

    def test_translations_cover_one_concept_once(self):
        from atlas.hybrid import topics
        coords=topics("分页获取指定页面，页码超出范围时怎么办")
        self.assertEqual(sum("page" in options for options in coords.values()),1)
        self.assertTrue(any("页码" in options and "页面" in options for options in coords.values()))
        self.assertNotIn("单审",topics("工单审核流程"))
        self.assertNotIn("范围",coords["超出范围"])
        self.assertIn("超出范围",coords["超出范围"])
