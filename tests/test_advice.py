"""No network or real credentials. Only deterministic provider doubles."""
import json
import shutil
from unittest.mock import patch

from atlas import providers, strata
from atlas.index import Index
from .test_flow import Fixture, ROOT, SAMPLE
from .test_insight import api


class ProjectConsent(Fixture):
    def setUp(self):
        super().setUp()
        mock=patch("atlas.providers.post",side_effect=AssertionError("unexpected request"))
        self.post=mock.start()
        self.addCleanup(mock.stop)
        self.i=self.index()
        self.i.online=False
        self.i.allow_models=True
        self.req=dict(provider="chat",scope="names",query="工单审核流程",keys=[ROOT,"actions.py::notify"],
                      stamp=strata.prepare(self.i)["stamp"])
        env=patch.dict("os.environ",{"DEEPSEEK_API_KEY":"test-placeholder-only",
                                     "DASHSCOPE_API_KEY":"test-placeholder-only"},clear=False)
        env.start()
        self.addCleanup(env.stop)

    def preview(self,**kw):
        return api(self.i,"advice_preview",**dict(self.req,**kw))

    def grant(self,budget=2,**kw):
        request=dict(self.req,**kw)
        p=self.preview(**kw)
        return api(self.i,"advice_grant",**request,preview=p["token"],budget=budget)

    def send(self,**kw):
        request=dict(self.req,**kw)
        return api(self.i,"advice_send",**request,preview=self.preview(**kw)["token"])

    def test_offline_even_with_keys_and_existing_authorization(self):
        self.grant()
        self.i.allow_models=False
        with patch("atlas.providers.os.getenv",side_effect=AssertionError):
            info=api(self.i,"advice_status")
            self.assertFalse(info["enabled"])
            self.assertFalse(any(r["configured"] for r in info["services"]))
            with self.assertRaises(ValueError):
                self.preview()
        self.post.assert_not_called()
        self.assertNotIn("test-placeholder",json.dumps(info))

    def test_preview_binds_exact_candidate_order_fields_and_budget(self):
        plan=self.preview()
        data=json.dumps(plan["payload"],ensure_ascii=False)
        self.assertFalse(plan["permitted"])
        self.assertIn("review_ticket",data)
        self.assertNotIn("actions.py",data)
        self.assertNotIn("def review_ticket(",data)
        self.assertNotIn("test-placeholder",data)
        self.assertNotIn("doc",json.loads(plan["payload"]["messages"][1]["content"])["candidates"][0])
        with self.assertRaises(ValueError):
            self.send()
        for cap in [0,-1,True,101]:
            with self.assertRaises(ValueError):
                self.grant(cap)
        grant=self.grant(2)
        self.assertEqual(grant["remaining"],2)
        for change in (dict(query="new question"),dict(keys=list(reversed(self.req["keys"]))),
                       dict(provider="embedding"),dict(scope="docs")):
            with self.assertRaises(ValueError):
                api(self.i,"advice_send",**dict(self.req,**change),preview=plan["token"])
        with self.assertRaises(ValueError):
            self.send(scope="docs")
        self.assertFalse(self.preview(provider="embedding")["permitted"])
        self.post.assert_not_called()
        self.post.side_effect=None
        self.post.return_value=dict(choices=[dict(message=dict(content=json.dumps(dict(choice=1,reason="first"))))])
        ready=self.preview()
        answer=self.send()
        self.assertEqual(answer["key"],ROOT)
        self.assertEqual(answer["remaining"],1)
        self.post.assert_called_once_with(providers.CHAT,ready["payload"])
        with self.assertRaises(ValueError):
            api(self.i,"advice_send",**self.req,preview=ready["token"])
        self.post.side_effect=OSError("private-provider-exception")
        failed=self.send()
        self.assertEqual(failed["state"],"network")
        self.assertEqual(failed["remaining"],0)
        with self.assertRaises(ValueError):
            self.send()
        status=api(self.i,"advice_status")
        self.assertEqual([e["action"] for e in status["events"]],["request","request","grant"])
        for denied in ["private-provider-exception","test-placeholder",ROOT,self.req["query"]]:
            self.assertNotIn(denied,json.dumps([failed,status],ensure_ascii=False))

    def test_grant_and_revoke_bound_to_project_identity_and_survive_restart(self):
        before=self.preview()
        grant=self.grant()
        old=self.preview()
        src=self.base/"clone"
        shutil.copytree(SAMPLE,src)
        second=Index(src,self.i.cache)
        self.addCleanup(second.close)
        second.allow_models=True
        second.refresh()
        other=dict(self.req,stamp=strata.prepare(second)["stamp"])
        self.assertFalse(api(second,"advice_preview",**other)["permitted"])
        with self.assertRaises(ValueError):
            api(second,"advice_grant",**other,preview=old["token"],budget=2)
        restart=Index(self.i.root,self.i.cache)
        self.addCleanup(restart.close)
        restart.allow_models=True
        restart.refresh()
        self.assertTrue(api(restart,"advice_preview",**self.req)["permitted"])
        with self.assertRaises(ValueError):
            api(restart,"advice_revoke",provider="chat",grant="another")
        api(restart,"advice_revoke",provider="chat",grant=grant["id"])
        with self.assertRaises(ValueError):
            api(self.i,"advice_send",**self.req,preview=old["token"])
        self.assertFalse(self.preview()["permitted"])
        with self.assertRaises(ValueError):
            api(self.i,"advice_grant",**self.req,preview=before["token"],budget=1)
        self.post.assert_not_called()

    def test_embedding_uses_one_bounded_batch_and_only_document_scope_can_include_doc(self):
        self.grant(1,scope="docs",provider="embedding")
        request=dict(provider="embedding",scope="docs")
        p=self.preview(**request)
        self.assertTrue(p["permitted"])
        self.assertEqual(len(p["payload"]["input"]),3)
        self.assertIn("工单审核流程",p["payload"]["input"][1])
        self.assertNotIn("return",str(p["payload"]))
        self.post.side_effect=None
        rows=[dict(index=i,embedding=[a,b]+[0.]*(providers.DIM-2)) for i,(a,b) in enumerate([(1,0),(0,1),(1,0)])]
        self.post.return_value=dict(data=rows[::-1])
        r=self.send(**request)
        self.post.assert_called_once_with(providers.EMBED,p["payload"])
        self.assertEqual(r["key"],"actions.py::notify")
        self.assertEqual(r["remaining"],0)
        self.assertNotIn("embedding",r.get("reason",""))
        self.assertNotIn("vector",r)

    def test_reject_unknown_names_missing_credentials_and_model_generated_operations(self):
        for change in [dict(scope="source"),dict(provider="url"),dict(keys=[ROOT]*2),dict(keys=[]),
                       dict(keys=["outside.py::missing"]),dict(stamp="bad"),dict(query="Bearer "+"x"*34)]:
            with self.assertRaises((ValueError,KeyError)):
                self.preview(**change)
        with patch.dict("os.environ",{"DEEPSEEK_API_KEY":""}):
            with self.assertRaises(ValueError):
                self.grant()
        self.grant()
        self.post.side_effect=None
        self.post.return_value=dict(choices=[dict(message=dict(content='{"choice": 9,"run":"ignored"}'))])
        self.assertEqual(self.send()["state"],"invalid")
        self.assertFalse((self.i.cache/"sandboxes").exists())
