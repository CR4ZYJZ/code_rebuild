import json
from unittest.mock import patch

from atlas import context, learning, links, sandbox, sync
from atlas.workbench import dispatch
from .test_flow import Fixture,ROOT


class Planner(Fixture):
    def test_offline_proposal_creates_nothing(self):
        idx=self.index()
        result=dispatch(idx,"/api/refactor",dict(key=ROOT,goal="提取审核模块"))
        self.assertEqual(result["mode"],"local")
        self.assertIn("reviewTicket_review",result["plan"]["diff"])
        self.assertFalse((idx.cache/"sandboxes").exists())
        with self.assertRaises((TypeError,ValueError)):
            dispatch(idx,"/api/refactor",dict(key=ROOT,goal="x",session="yes"))
        other=self.index("def f(): return 7")
        other.online=True
        with patch("atlas.providers.post") as post:
            dispatch(other,"/api/refactor",dict(key="a.py::f",goal="提取",provider="tickets"))
            post.assert_not_called()

    def test_model_selects_only_evidence(self):
        idx=self.index()
        idx.online=True
        args=dict(key=ROOT,goal="提取工单审核",provider="tickets")
        correct=dict(keys=[ROOT,"actions.py::approve_ticket"],module="review",reason="原入口",
                     checks=["覆盖通过和拒绝分支"])
        for invalid in (dict(keys=["unknown"]),dict(keys=[ROOT,ROOT]),dict(module="../a"),
                        dict(command="run"),dict(checks="abc"),dict(reason=""),dict(keys=7)):
            answer=json.dumps(dict(correct,**invalid))
            with patch("atlas.providers.post",return_value={"choices":[{"message":{"content":answer}}]}):
                view=dispatch(idx,"/api/refactor",args)
                self.assertEqual((view["mode"],view["plan"]),("invalid",None))
        with patch("atlas.providers.post",return_value={"choices":[{"message":{"content":json.dumps(correct)}}]}) as post:
            view=dispatch(idx,"/api/refactor",args)
            self.assertEqual(view["mode"],"live")
            self.assertCountEqual(view["plan"]["keys"],correct["keys"])
            self.assertIn("review_ticket",post.call_args.args[1]["messages"][1]["content"])
            self.assertTrue(view["edges"])
            self.assertEqual(dispatch(idx,"/api/refactor",args)["mode"],"cache")
            post.assert_called_once()
        self.assertTrue(idx.matches_disk())


class Transfer(Fixture):
    def setUp(self):
        super().setUp()
        self.src=self.index()
        self.dst=self.index("def customer_name(): return 'secret'")
        self.key="a.py::customer_name"
        keys=[n["id"] for n in self.src.graph(ROOT)["nodes"]]
        args=(self.src,ROOT,keys,"tickets")
        created=sandbox.create(*args,sandbox.preview(*args)["stamp"])
        graph=sync.scan(self.src,created["job"])
        params=(self.src,created["job"],graph["stamp"],ROOT,2,"insert")
        links.apply(*params,links.propose(*params)["stamp"])

    def release(self):
        lesson,=learning.history(self.src)
        return dispatch(self.src,"/api/share",dict(version=lesson["id"],stamp=lesson["stamp"]))

    def publish(self):
        lesson,=learning.history(self.src)
        learning.decide(self.src,lesson["id"],lesson["stamp"],"enable")
        return self.release()["id"]

    def modify(self,number,op):
        entry,=dispatch(self.dst,"/api/exchange",dict(key=self.key))
        return dispatch(self.dst,"/api/adoption",dict(key=self.key,version=number,action=op,stamp=entry["stamp"]))

    def test_selective_adoption_is_private_and_revocable(self):
        with self.assertRaises(ValueError):
            self.release()
        version=self.publish()
        self.assertEqual(context.pack(self.dst,self.key)["transfers"],[])
        self.modify(version,"adopt")
        packed=context.pack(self.dst,self.key,budget=400)
        self.assertLessEqual(packed["used"],400)
        self.assertEqual(packed["transfers"],[version])
        self.assertIn("customer_name",packed["text"])
        self.assertNotIn("ticket",packed["text"])
        self.assertNotIn("ticket",str([list(row) for row in self.src.db.execute("SELECT * FROM exchange.releases")]))
        with self.assertRaises(ValueError):
            self.modify(version,"revoke")
        self.modify(version,"drop")
        self.assertFalse(context.pack(self.dst,self.key)["transfers"])
        self.modify(version,"adopt")
        lesson,=learning.history(self.src)
        learning.decide(self.src,lesson["id"],lesson["stamp"],"withdraw")
        self.assertFalse(context.pack(self.dst,self.key)["transfers"])

    def test_stale_binding_and_owner_revoke(self):
        version=self.publish()
        entry,=dispatch(self.dst,"/api/exchange",dict(key=self.key))
        self.modify(version,"adopt")
        with self.assertRaises(ValueError):
            dispatch(self.dst,"/api/adoption",dict(key=self.key,version=version,action="drop",stamp=entry["stamp"]))
        (self.dst.root/"a.py").write_text("def customer_name(): return 123")
        self.dst.refresh()
        self.assertFalse(context.pack(self.dst,self.key)["transfers"])
        first,=dispatch(self.src,"/api/exchange",dict(key=ROOT))
        dispatch(self.src,"/api/adoption",dict(key=ROOT,version=version,action="revoke",stamp=first["stamp"]))
        self.assertFalse(dispatch(self.dst,"/api/exchange",dict(key=self.key)))

    def test_old_publication_cannot_replay_after_revoke(self):
        lesson,=learning.history(self.src)
        learning.decide(self.src,lesson["id"],lesson["stamp"],"enable")
        item,=learning.history(self.src)
        version=self.release()["id"]
        entry,=dispatch(self.src,"/api/exchange",dict(key=ROOT))
        dispatch(self.src,"/api/adoption",dict(key=ROOT,version=version,action="revoke",stamp=entry["stamp"]))
        with self.assertRaises(ValueError):
            dispatch(self.src,"/api/share",dict(version=item["id"],stamp=item["stamp"]))
        self.assertNotEqual(self.release()["id"],version)

    def test_recreated_library_does_not_restore_a_binding(self):
        from atlas.index import Index
        version=self.publish()
        self.modify(version,"adopt")
        self.src.close()
        self.dst.close()
        path=self.base/"cache/engineering/exchange.sqlite"
        path.rename(path.with_suffix(".old"))
        self.src=self.index()
        self.dst=Index(self.base/"project",self.base/"cache")
        self.addCleanup(self.dst.close)
        self.dst.refresh()
        self.assertEqual(self.release()["id"],version)
        self.assertFalse(context.pack(self.dst,self.key)["transfers"])

    def test_rules_change_requires_fresh_consent(self):
        version=self.publish()
        self.modify(version,"adopt")
        with self.src.db:
            self.src.db.execute("UPDATE exchange.releases SET rules='[\"ports\"]'")
        self.assertFalse(context.pack(self.dst,self.key)["transfers"])
