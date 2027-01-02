from unittest.mock import patch
from .test_flow import Fixture,ROOT
from atlas.workbench import dispatch


def api(idx,route,**params):
    return dispatch(idx,"/api/"+route,params)


class Insight(Fixture):
    def test_alternative_entries_retain_rank_and_reasons(self):
        idx=self.index("class Cart:\n def update(self): pass\nclass Ledger:\n def update(self): pass")
        data=api(idx,"understand",query="更新")
        first,second=data["candidates"]
        self.assertEqual(first["id"],data["key"])
        self.assertTrue(all(e["reasons"] and e["line"] for e in (first,second)))
        other=api(idx,"understand",key=second["id"],stamp=data["stamp"])
        self.assertEqual(other["key"],second["id"])
        self.assertEqual(api(idx,"curations")["groups"],[])

    def test_ticket_activity_slices_and_calls(self):
        idx=self.index()
        area=api(idx,"understand",query="工单审核流程")
        self.assertEqual(area["key"],ROOT)
        self.assertEqual(len(area["functions"]),8)
        self.assertEqual(len(area["edges"]),8)
        self.assertIn("ticket.history",area["writes"])
        self.assertTrue(any(e["condition"] and e["line"]==10 for e in area["edges"]))
        self.assertTrue(any("PermissionError" in n["raises"] for n in area["functions"]))
        outcome=next(g for g in area["suggestions"] if g["kind"]=="converge")
        self.assertEqual(set(outcome["keys"]),{"actions.py::"+n for n in ("approve_ticket","reject_ticket","set_status")})
        self.assertIn("ticket.status",outcome["why"])
        self.assertTrue(any(set(g["keys"])=={"access.py::check_permission","access.py::read_roles"}
                            for g in area["suggestions"]))

    def test_inferred_decorators_do_not_invent_calls(self):
        idx=self.index("@api.route('/pay')\ndef pay(): pass\n@staticmethod\ndef noop(): pass")
        result=api(idx,"business_catalog",mode="implicit")
        self.assertEqual(result["total"],1)
        self.assertEqual(result["groups"][0]["entry"],"a.py::pay")
        self.assertEqual(result["groups"][0]["line"],1)
        self.assertEqual(idx.stats["edges"],0)
        self.assertIsNone(api(idx,"understand",query="火山在哪里")["key"])

    def test_inactive_sites_cannot_supply_neighbors_or_callers(self):
        idx=self.index("""def run():
    if False:
        save()
    save()

def save():
    if False:
        run()
""")
        book=api(idx,"business_catalog")
        args=dict(action="assign",label="保存",entry="a.py::save",keys=["a.py::save"],
                  reason="检查保存动作",stamp=book["stamp"])
        preview=api(idx,"curation_preview",**args)
        api(idx,"curation_apply",**args,preview=preview["preview"])
        stamp=api(idx,"business_catalog")["stamp"]
        focus=api(idx,"business_neighborhood",key="a.py::run",stamp=stamp)
        self.assertEqual([(e["count"],e["sample"]["line"],e["cycle"]) for e in focus["edges"]],[(1,4,False)])
        # A caller seen only in a literal dead branch must not imply an inbound dependency.
        save=api(idx,"understand",key="a.py::save",stamp=stamp)
        self.assertEqual(save["functions"][0]["callers"],["a.py::run"])
        extra=self.base/"project"/"unused.py"
        extra.write_bytes(b"from a import save\ndef ignore():\n    if False: save()\n")
        idx.refresh()
        save=api(idx,"understand",key="a.py::save")
        self.assertEqual(save["functions"][0]["callers"],["a.py::run"])

    def test_overlay_preserves_original_and_edge_counts(self):
        idx=self.index()
        book=api(idx,"business_catalog")
        original=api(idx,"architecture_export",stamp=book["map"])
        args=dict(action="assign",label="通知服务",entry="actions.py::notify",
            keys=["actions.py::notify"],reason="分离职责",stamp=book["stamp"])
        proposal=api(idx,"curation_preview",**args)
        api(idx,"curation_apply",**args,preview=proposal["preview"])
        current=api(idx,"business_catalog")
        self.assertEqual(current["total"],2)
        self.assertEqual(current["groups"][0]["size"],1)
        self.assertEqual(current["groups"][0]["label"],args["label"])
        self.assertEqual(sum(g["size"] for g in current["groups"]),8)
        self.assertEqual(current["crossing"],1)
        focus=api(idx,"business_neighborhood",key=ROOT,stamp=current["stamp"])
        self.assertEqual(len(focus["nodes"]),2)
        self.assertEqual(focus["edges"][0]["count"],1)
        self.assertEqual(focus["edges"][0]["sample"]["line"],14)
        self.assertEqual(focus["edges"][0]["target"],"manual-1")
        self.assertEqual(current["internal"],7)
        self.assertEqual(original,api(idx,"architecture_export",stamp=book["map"]))
        with self.assertRaises(ValueError):
            api(idx,"understand",stamp=book["stamp"],key=ROOT)

    def test_model_is_optional_scoped_and_cannot_edit(self):
        idx=self.index()
        book=api(idx,"business_catalog")
        args=dict(stamp=book["stamp"])
        with self.assertRaises(ValueError):
            api(idx,"architecture_suggest",**args)
        idx.online=True
        def fake(session,stage,prompt,data,check):
            self.assertNotIn("label",data)
            return check({k:dict(group="审核候选",summary="建议",entities=["工单"],
                                line=data["allowed_citation_lines"][k][0]) for k in data["code"]})
        with patch("atlas.providers.Session.chat",fake):
            result=api(idx,"architecture_suggest",**args)
        self.assertEqual(len(result["suggestions"][0]["keys"]),8)
        for claim in result["suggestions"][0]["claims"]:
            self.assertGreater(claim["line"],idx.node(claim["id"])["line"])
        with patch("atlas.providers.post",return_value={"choices":[{"message":{"content":"{}"}}]}):
            self.assertEqual(api(idx,"architecture_suggest",**args)["suggestions"],[])
        self.assertEqual(api(idx,"curations")["groups"],[])
        other=self.index("def unknown(): pass")
        other.online=True
        with self.assertRaises(ValueError):
            api(other,"architecture_suggest",stamp=api(other,"business_catalog")["stamp"])
