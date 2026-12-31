import json
from pathlib import Path
from atlas.index import Index
from atlas.workbench import dispatch
from .test_flow import Fixture,ROOT


def call(index,endpoint="architecture",**args):
    return dispatch(index,"/api/"+endpoint,args)


class Architecture(Fixture):
    def project(self,files):
        src=self.base/"app"
        for path,body in files.items():
            file=src/path
            file.parent.mkdir(exist_ok=True,parents=True)
            file.write_text(body,encoding="utf8")
        idx=Index(src,self.base/"cache")
        self.addCleanup(idx.close)
        idx.refresh()
        return idx

    def test_entire_ticket_graph_has_entry_and_drilldown(self):
        idx=self.index()
        view=call(idx)
        self.assertEqual(view["level"],"module")
        self.assertEqual(view["stats"]["functions"],8)
        self.assertEqual(view["stats"]["calls"],8)
        self.assertEqual(view["stats"]["files"],3)
        self.assertEqual(view["stats"]["unresolved"],3)
        self.assertEqual(view["entries"][0]["id"],ROOT)
        self.assertEqual(view["entries"][0]["size"],8)
        self.assertEqual(sum(e["count"] for e in view["edges"]),5)
        route=call(idx,scope=ROOT,mode="flow",stamp=view["stamp"])
        self.assertEqual(len(route["nodes"]),8)
        self.assertEqual(sum(e["count"] for e in route["edges"]),8)
        review=next(m for m in view["nodes"] if m["name"]=="review.py")
        detail=call(idx,"architecture_detail",key=review["id"],stamp=view["stamp"])
        self.assertIn(10,[e["line"] for e in detail["sites"]])
        self.assertEqual(detail["leader"],ROOT)
        features=call(idx,scope=review["id"])
        self.assertEqual(features["level"],"feature")
        functions=call(idx,scope=features["nodes"][0]["id"])
        self.assertEqual(functions["nodes"][0]["id"],ROOT)
        self.assertEqual(functions["nodes"][0]["line"],6)
        self.assertTrue(idx.matches_disk())

    def test_cycles_disconnected_multiple_sites_and_empty_files(self):
        idx=self.project({"svc/a.py":"from svc.b import b\ndef a(): b(); b()\n",
            "svc/b.py":"from svc.a import a\ndef b(): a()\ndef island(): pass\n",
            "svc/s.py":"def repeat(): repeat()\n","svc/__init__.py":""})
        view=call(idx)
        book=call(idx,"architecture_export",stamp=view["stamp"])
        self.assertEqual(book["stats"]["files"],4)
        self.assertEqual(len(book["functions"]),4)
        self.assertEqual(len(book["calls"]),4)
        self.assertEqual(len(book["cycles"]),2)
        self.assertEqual(book["stats"]["isolated"],1)
        self.assertTrue(any(e["count"]==2 and e["cycle"] for e in view["edges"]))
        self.assertEqual(len(book["module_cycles"]),1)
        self.assertEqual(len({k for group in book["features"] for k in group["members"]}),4)
        self.assertEqual(len(book["entries"]),2)
        self.assertNotIn(str(idx.root),json.dumps(book))
        self.assertNotIn("def island",json.dumps(book))
        self.assertEqual(book,call(idx,"architecture_export",stamp=view["stamp"]))

    def test_index_changes_expire_cache_and_old_navigation(self):
        idx=self.index("def f(): return 2")
        first=call(idx)
        self.assertEqual(call(idx,"architecture_source",key="a.py::f",stamp=first["stamp"])["line"],1)
        (idx.root/"a.py").write_text("def f(): return g()\ndef g(): return 1")
        idx.refresh()
        new=call(idx)
        self.assertEqual(new["stats"]["functions"],2)
        self.assertNotEqual(first["stamp"],new["stamp"])
        with self.assertRaises(ValueError):
            call(idx,"architecture_source",key="a.py::f",stamp=first["stamp"])
        with self.assertRaises(ValueError):
            call(idx,"architecture_export",stamp=first["stamp"])
        with self.assertRaises(ValueError):
            call(idx,"architecture_detail",key=new["nodes"][0]["id"],stamp=first["stamp"])

    def test_deep_chain_and_page_bounded(self):
        source="".join(f"def task{i}(): return task{i+1}()\n" for i in range(1050))+"def task1050(): return 0"
        idx=self.index(source)
        root=call(idx,mode="flow",scope="a.py::task0",limit=3)
        self.assertTrue(root["truncated"])
        self.assertEqual(len(root["nodes"]),3)
        self.assertEqual(root["stats"]["functions"],1051)
        self.assertTrue(root["entries"][0]["bounded"])
        with self.assertRaises(ValueError):
            call(idx,limit=500)

    def test_nested_packages_filter_and_empty(self):
        idx=self.project({"pkg/alpha/orders.py":"def purchase(): pass",
                          "pkg/beta/pay.py":"def capture(): pass","pkg/data.py":""})
        view=call(idx,query="purchase")
        self.assertEqual(len(view["nodes"]),1)
        self.assertEqual(view["nodes"][0]["name"],"pkg/alpha")
        self.assertEqual(call(idx,query="absent")["nodes"],[])
        self.assertEqual(call(self.index("# no functions"))["stats"]["functions"],0)

    def test_entry_paging_and_member_search(self):
        idx=self.index("def save(): pass\n"+"".join(f"def root{i}(): save()\n" for i in range(28)))
        view=call(idx,mode="entries",offset=20,limit=8)
        self.assertEqual(len(view["nodes"]),8)
        self.assertEqual(view["total"],28)
        self.assertEqual(call(idx,mode="entries",query="root19")["total"],1)
        self.assertEqual(call(idx,mode="shared")["total"],1)

    def test_business_ownership_crosses_files_and_keeps_shared_tail_separate(self):
        idx=self.index()
        business=call(idx,mode="business")
        unit,=business["nodes"]
        self.assertEqual(unit["size"],8)
        self.assertEqual(unit["files"],3)
        self.assertEqual(unit["leader"],ROOT)
        self.assertEqual(unit["name"],"工单审核流程")
        self.assertEqual(len(call(idx,mode="business",scope=unit["id"])["nodes"]),8)
        idx=self.index("def order(): save()\ndef cancel(): save()\ndef save(): log()\ndef log(): save()\ndef loose(): pass")
        overview=call(idx,mode="business")
        book=call(idx,"architecture_export",stamp=overview["stamp"])
        ids=[k for unit in book["business"] for k in unit["members"]]
        self.assertEqual(len(set(ids)),len(ids))
        self.assertEqual(len(ids),5)
        shared={k for unit in book["business"] if unit["basis"]=="shared" for k in unit["members"]}
        self.assertEqual(shared,{"a.py::save","a.py::log"})
        self.assertEqual(overview["stats"]["shared_business_functions"],2)
        self.assertTrue(any(n["basis"]=="isolated" for n in overview["nodes"]))

    def test_evidence_follows_syntactic_order(self):
        idx=self.index()
        view=call(idx)
        row=call(idx,"architecture_detail",key=ROOT,stamp=view["stamp"])
        self.assertEqual([s["order"] for s in row["sites"]],sorted(s["order"] for s in row["sites"]))

    def test_shared_provenance_is_distinct_from_multiple_callers(self):
        idx=self.index("def send(): save()\ndef cancel(): save()\ndef save(): log()\ndef log(): save()\ndef lone(): pass")
        stamp=call(idx)["stamp"]
        def why(k):
            return call(idx,"architecture_detail",key="a.py::"+k,stamp=stamp)["ownership"]
        self.assertEqual(why("log")["basis"],"shared")
        roots=why("log")["examples"]
        self.assertEqual({p["entry"] for p in roots},{"a.py::send","a.py::cancel"})
        for path in roots:
            self.assertEqual(path["hops"],2)
            self.assertEqual(path["sites"][-1]["target"],"a.py::log")
        self.assertEqual(why("lone")["examples"],[])
        for g in call(idx,mode="business")["nodes"]:
            if not g["entry"]:
                detail=call(idx,mode="business",scope=g["id"])
                self.assertTrue(all(n["depth"] is None for n in detail["nodes"]))
                self.assertFalse(g["leader"])
        idx=self.index()
        stamp=call(idx)["stamp"]
        row=call(idx,"architecture_detail",key="actions.py::set_status",stamp=stamp)
        self.assertEqual(row["incoming"],2)
        self.assertEqual(row["ownership"]["basis"],"entry")
        self.assertEqual(row["ownership"]["examples"][0]["entry"],ROOT)
