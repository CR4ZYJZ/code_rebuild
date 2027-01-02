from unittest.mock import patch

from atlas import strata
from atlas.index import Index
from .test_flow import Fixture,ROOT
from .test_insight import api


class SemanticLayers(Fixture):
    def test_whole_project_two_facets_and_source_evidence(self):
        i=self.index()
        result=strata.prepare(i)
        self.assertEqual(result["counts"],dict(project=1,module=3,file=3,business=1,function=8))
        self.assertEqual(result["built"],16)
        self.assertEqual(result["documents"],8)
        self.assertEqual(result["reused"],0)
        self.assertEqual(result["model"],0)
        modules=strata.browse(i,limit=2)
        self.assertEqual((modules["total"],len(modules["items"])),(3,2))
        self.assertEqual(modules["current"]["internal"],8)
        self.assertTrue(modules["current"]["topics"])
        self.assertEqual(len(strata.browse(i,offset=2,limit=2)["items"]),1)
        business=strata.browse(i,facet="business")["items"][0]
        self.assertEqual(business["entry"],ROOT)
        self.assertEqual(business["size"],8)
        file=strata.browse(i,key=ROOT,stamp=result["stamp"])
        self.assertEqual([x["kind"] for x in file["trail"]],["project","module","file","function"])
        self.assertEqual(file["current"]["business"],business["id"])
        self.assertIn("L10",file["current"]["summary"])
        self.assertEqual(file["current"]["outgoing"],5)
        self.assertEqual(file["current"]["line"],6)
        for row in file["trail"]:
            self.assertIn(ROOT,[m["id"] for m in strata.browse(i,key=row["id"],query="review_ticket")["items"]])
        self.assertEqual(strata.browse(i,key=business["id"])["total"],8)
        self.assertEqual(strata.browse(i,key=file["trail"][1]["id"])["items"][0]["label"],"review.py")
        self.assertEqual(strata.browse(i,query="工单审核流程")["items"][0]["id"],ROOT)
        self.assertEqual(strata.browse(i,query="不存在的词条")["total"],0)
        for args in [dict(key="gone"),dict(facet="all"),dict(limit=1000),dict(offset=-1),dict(stamp="old")]:
            with self.assertRaises((ValueError,KeyError)):
                strata.browse(i,**args)

    def test_restart_local_changes_removal_and_rebinding(self):
        i=self.index("from b import cost\ndef run(): return cost()\n")
        b=i.root/"b.py"
        b.write_text("def cost(): return 10\n",encoding="utf8")
        (i.root/"c.py").write_text("def alone(): return 0\n",encoding="utf8")
        i.refresh()
        before=strata.prepare(i)
        j=Index(i.root,i.cache)
        self.addCleanup(j.close)
        j.refresh()
        hot=strata.prepare(j)
        self.assertEqual((hot["built"],hot["reused"],hot["documents"]),(0,before["built"],0))
        b.write_text("def cost(): return 21\n",encoding="utf8")
        j.refresh()
        changed=strata.prepare(j)
        self.assertEqual(changed["rebuilt"]["function"],2)
        self.assertEqual(changed["rebuilt"]["module"],2)
        self.assertEqual(changed["documents"],1)
        self.assertGreater(changed["reused"],0)
        with self.assertRaises(ValueError):
            strata.browse(j,stamp=before["stamp"])
        b.unlink()
        j.refresh()
        gone=strata.prepare(j)
        self.assertGreaterEqual(gone["deleted"],3)
        self.assertEqual(strata.browse(j,key="a.py::run")["current"]["outgoing"],0)
        self.assertEqual(strata.browse(j,query="cost")["total"],1)
        with self.assertRaises(KeyError):
            strata.browse(j,key="b.py::cost")

    def test_reviewed_group_separate_from_inferred_and_packet(self):
        i=self.index()
        first=strata.prepare(i)
        args=dict(stamp=first["review"],action="assign",label="结案外联",entry="actions.py::notify",
                  keys=["actions.py::notify"],reason="独立校正")
        proof=api(i,"curation_preview",**args)
        api(i,"curation_apply",**args,preview=proof["preview"])
        updated=strata.prepare(i)
        self.assertNotEqual(first["stamp"],updated["stamp"])
        self.assertEqual(updated["counts"]["business"],2)
        item=strata.browse(i,query=args["label"])["items"][0]
        self.assertEqual((item["id"],item["basis"]),(args["entry"],"manual"))
        self.assertEqual(strata.browse(i,key=item["business"])["current"]["label"],args["label"])

    def test_verified_offline_packet_only_for_exact_snapshot(self):
        i=self.index()
        with patch("atlas.providers.Session",side_effect=AssertionError):
            details=strata.prepare(i,replay=True)
            self.assertGreater(details["model"],0)
            self.assertGreater(details["questions"],0)
            key="actions.py::approve_ticket"
            card=strata.browse(i,key=key,replay=True)["current"]
            self.assertEqual(card["model"],"通过工单并写入数据")
            self.assertFalse(strata.browse(i,key=ROOT,replay=True)["current"]["model"])
            self.assertEqual(strata.prepare(i)["model"],0)
            self.assertFalse(strata.browse(i,key=key)["current"]["model"])
            with patch.object(strata,"ARCHIVE",self.base):
                self.assertEqual(strata.prepare(i,replay=True)["archive"],"missing")
                (self.base/"tickets.json").write_text("{}",encoding="utf8")
                self.assertEqual(strata.prepare(i,replay=True)["archive"],"damaged")
        other=self.index("def review_ticket(): return False")
        self.assertEqual(strata.prepare(other,replay=True)["model"],0)
        with self.assertRaises(ValueError):
            strata.prepare(other,replay="yes")

    def test_empty_syntax_error_and_cache_revision(self):
        i=self.index("# no definitions")
        self.assertEqual(strata.prepare(i)["counts"]["function"],0)
        (i.root/"broken.py").write_text("def ",encoding="utf8")
        i.refresh()
        a=strata.prepare(i)
        self.assertEqual(a["counts"]["file"],2)
        self.assertEqual(a["warnings"],1)
        self.assertEqual(strata.browse(i,facet="business")["items"],[])
        with patch.object(strata,"VERSION","next"):
            b=strata.prepare(i)
            self.assertEqual(b["reused"],0)
            self.assertNotEqual(b["stamp"],a["stamp"])

    def test_constant_dependency_invalidates_only_dependent_and_direct_caller(self):
        i=self.index("RATE=2\ndef fee(n): return n*RATE\ndef pay(n): return fee(n)\ndef unrelated(): pass\n")
        strata.prepare(i)
        path=i.root/"a.py"
        path.write_text(path.read_text().replace("RATE=2","RATE=3"))
        i.refresh()
        self.assertEqual(strata.prepare(i)["rebuilt"]["function"],2)
