from contextlib import closing
from atlas.index import Index
from atlas.search import search
from atlas.workbench import dispatch
from .test_flow import Fixture,ROOT


class Calibration(Fixture):
    def read(self,idx):
        return dispatch(idx,"/api/curations",{})

    def plan(self,idx,label,keys,**params):
        options=dict(action="assign",stamp=self.read(idx)["stamp"],label=label,keys=keys,
                     entry=keys[0] if keys else "",reason="业务核对")
        return dispatch(idx,"/api/curation_preview",dict(options,**params))

    def commit(self,idx,proposal):
        return dispatch(idx,"/api/curation_apply",dict(**proposal["input"],preview=proposal["preview"]))

    def test_confirmed_names_search_and_persist_only_in_this_project(self):
        idx=self.index()
        name="受理中心"
        plan=self.plan(idx,name,[ROOT,"actions.py::notify"])
        self.assertEqual(self.read(idx)["revision"],0)
        self.assertEqual(search(idx,name,"bilingual"),[])
        self.commit(idx,plan)
        with self.assertRaises(ValueError):
            self.commit(idx,plan)
        with closing(Index(idx.root,self.base/"another",idx.cache/"engineering")) as second:
            second.refresh()
            hits=search(second,name+"流程","bilingual")
            self.assertEqual(hits[0]["id"],ROOT)
            self.assertIn("人工",hits[0]["reasons"][0])
            self.assertEqual(dispatch(second,"/api/discover",dict(query=name))["key"],ROOT)
        other=self.index("def process(): pass")
        self.assertEqual(self.read(other)["groups"],[])
        self.assertFalse(search(other,name,"bilingual"))

    def test_approved_alias_answers_locally_even_when_online(self):
        from unittest.mock import patch
        idx=self.index()
        self.commit(idx,self.plan(idx,"DeskIntake",[ROOT]))
        idx.online=True
        with patch("atlas.providers.post",side_effect=AssertionError("private name")):
            answer=dispatch(idx,"/api/ask",{"query":"DeskIntake"})
        self.assertEqual(answer["hits"][0]["id"],ROOT)
        self.assertEqual(answer["models"],[])

    def test_reusable_and_transitive_drift(self):
        idx=self.index("def issue(): start()\ndef start(): end()\ndef end(): return 1")
        key="a.py::issue"
        name="出票业务"
        saved=self.commit(idx,self.plan(idx,name,[key]))
        (idx.root/"b.py").write_text("def unrelated(): pass")
        idx.refresh()
        self.assertTrue(self.read(idx)["groups"][0]["active"])
        src=idx.root/"a.py"
        src.write_text(src.read_text().replace("return 1","return 2"))
        idx.refresh()
        self.assertFalse(self.read(idx)["groups"][0]["active"])
        self.assertFalse(search(idx,name,"bilingual"))
        self.assertTrue(self.read(idx)["groups"][0]["changes"])
        with self.assertRaises(ValueError):
            self.plan(idx,name,[key],stamp=saved["stamp"])
        review=self.plan(idx,"",[],action="renew",group=1)
        self.commit(idx,review)
        self.assertEqual(search(idx,name,"bilingual")[0]["id"],key)

    def test_merge_split_retire_and_audit(self):
        idx=self.index()
        pair=[ROOT,"actions.py::notify"]
        self.commit(idx,self.plan(idx,"工单中心",pair))
        split=self.commit(idx,self.plan(idx,"消息中心",pair[1:]))
        self.assertEqual([r["keys"] for r in split["groups"]],[[ROOT],pair[1:]])
        merged=self.commit(idx,self.plan(idx,"审批中心",pair))
        self.assertEqual(len(merged["groups"]),1)
        self.assertEqual(merged["groups"][0]["id"],3)
        revoked=self.commit(idx,self.plan(idx,"",[],action="retire",group=3))
        self.assertEqual(revoked["groups"],[])
        self.assertEqual([r["action"] for r in revoked["history"]],["retire","assign","assign","assign"])
        self.assertTrue(all(r["actor"] and r["reason"] and r["created"] for r in revoked["history"]))
        self.assertTrue(idx.matches_disk())

    def test_forgery_and_disk_drift(self):
        idx=self.index("def publish(): pass")
        key="a.py::publish"
        plan=self.plan(idx,"发布中心",[key])
        plan["input"]["label"]="不同名称"
        with self.assertRaises(ValueError):
            self.commit(idx,plan)
        for args in (dict(keys=["unknown"]),dict(reason=" "),dict(entry="wrong"),dict(keys=[key,key])):
            with self.assertRaises((ValueError,KeyError)):
                self.plan(idx,"发布中心",**dict({"keys":[key]},**args))
        plan=self.plan(idx,"发布中心",[key])
        (idx.root/"a.py").write_text("def publish(): return 1")
        with self.assertRaises(ValueError):
            self.commit(idx,plan)
