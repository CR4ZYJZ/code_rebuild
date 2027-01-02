import io
import json
from unittest.mock import patch

from atlas import desktop
from atlas.workbench import dispatch
from .test_flow import Fixture,ROOT,SAMPLE


class Desktop(Fixture):
    def workspace(self,progress=None):
        w=desktop.Workspace(self.base/"personal cache",progress=progress)
        self.addCleanup(w.close)
        return w

    def test_switch_guard_persistence_no_api_for_paths(self):
        events=[]
        w=self.workspace(lambda phase,n: events.append((phase,n)))
        first=w.handle(dict(action="workspace"))
        self.assertTrue(first["sample"])
        self.assertFalse(first["recent"])
        self.assertFalse(w.index.online)
        a=self.base/"甲 项目"
        a.mkdir()
        (a/"start.py").write_text("def start(): pass",encoding="utf8")
        second=w.open(a)
        self.assertNotEqual(first["session"],second["session"])
        self.assertEqual(second["recent"][0]["name"],"甲 项目")
        self.assertNotIn(str(a.parent),str(second))
        self.assertIn(("parse",1),events)
        old=dict(action="api",session=first["session"],route="refresh",args={})
        with self.assertRaises(ValueError):
            w.handle(old)
        live=dict(old,session=second["session"])
        for request in [dict(live,action="select",path=str(SAMPLE)),
                        dict(live,action="recent",project=str(SAMPLE)),
                        dict(live,action="open"),dict(live,route="refresh",args=dict(path="..")),
                        dict(live,route="desktop/open")]:
            with self.assertRaises((ValueError,KeyError,TypeError)):
                w.handle(request)
        self.assertEqual(w.handle(dict(live,route="status"))["nodes"],1)
        with self.assertRaises((OSError,ValueError)):
            w.open(a/"gone")
        self.assertEqual(w.index.root,a)
        w.close()
        x=self.workspace()
        third=x.handle(dict(action="workspace"))
        self.assertFalse(third["sample"])
        self.assertEqual(third["name"],"甲 项目")
        project=third["recent"][0]["id"]
        active=x.handle(dict(action="sample",session=third["session"]))
        self.assertTrue(active["sample"])
        again=x.handle(dict(action="recent",session=active["session"],project=project))
        self.assertEqual(again["name"],"甲 项目")
        forgotten=x.handle(dict(action="forget",session=again["session"],project=project))
        self.assertEqual(forgotten["recent"],[])
        self.assertTrue(a.is_dir())
        with self.assertRaises(ValueError):
            x.handle(dict(action="recent",session=again["session"],project=project))

    def test_cancel_during_index_keeps_current_session(self):
        w=self.workspace()
        active=w.handle(dict(action="workspace"))
        path=self.base/"other"
        path.mkdir()
        (path/"module.py").write_text("def tick(): pass")
        def stop(phase,n):
            if phase=="parse":
                raise desktop.Cancelled()
        w.progress=stop
        with self.assertRaises(desktop.Cancelled):
            w.open(path)
        self.assertEqual(w.handle(dict(action="workspace")),active)
        self.assertEqual(w.index.root,SAMPLE)

    def test_damaged_recent_database_preserved_and_fallback_can_switch(self):
        first=self.workspace()
        project=self.base/"damaged"
        project.mkdir()
        (project/"demo.py").write_bytes(b"def sample(): pass")
        state=first.open(project)
        first.close()
        db,=first.cache.glob(state["project"]+"-*.sqlite")
        original=b"not an sqlite file"*100
        db.write_bytes(original)
        second=self.workspace()
        fallback=second.handle(dict(action="workspace"))
        self.assertTrue(fallback["sample"])
        self.assertIn("索引",fallback["notice"])
        self.assertEqual(db.read_bytes(),original)
        other=self.base/"working"
        other.mkdir()
        self.assertEqual(second.open(other)["name"],"working")
        self.assertEqual(db.read_bytes(),original)

    def test_missing_previous_project_falls_back_instead_of_scanning_elsewhere(self):
        other=self.base/"old"
        other.mkdir()
        w=self.workspace()
        w.open(other)
        w.close()
        other.rename(self.base/"renamed")
        state=self.workspace().handle(dict(action="workspace"))
        self.assertTrue(state["sample"])
        self.assertTrue(state["notice"])

    def test_stdio_frames_no_private_paths_or_provider_calls(self):
        raw=io.StringIO('not json\n{}\n{"action":"workspace","id":"q1"}\n'
                        '{"action":"api","session":"stale","route":"refresh","id":"q2","args":{}}\n')
        out=io.StringIO()
        with patch("atlas.providers.Session",side_effect=AssertionError):
            desktop.serve_pipe(self.base/"personal",raw,out)
        rows=[json.loads(line) for line in out.getvalue().splitlines()]
        self.assertTrue(any(r.get("phase") for r in rows if r.get("id")=="q1"))
        self.assertTrue(next(r for r in rows if r.get("id")=="q1" and "ok" in r)["ok"])
        self.assertFalse(rows[-1]["ok"])
        self.assertNotIn(str(self.base),out.getvalue())

    def test_shared_dispatch_strict_and_searchable(self):
        i=self.index()
        def api(route,**args):
            return dispatch(i,"/api/"+route,args)
        overview=api("desk",replay=True)
        args=dict(replay=True,stamp=overview["layers"]["stamp"])
        self.assertEqual(overview["entries"][0]["id"],ROOT)
        self.assertTrue(overview["sample"])
        self.assertEqual(api("layers",**args)["total"],3)
        self.assertEqual(api("investigate",**args,query="工单审核流程")["key"],ROOT)
        self.assertEqual(api("citation",**args,key=ROOT)["start"],6)
        self.assertEqual(len(api("questions",replay=True)),1)
        self.assertTrue(api("clear_questions")["cleared"])
        self.assertEqual(api("questions",replay=True),[])
        for route,params in [("desk",dict(path="..")),("layers",dict(offset=True)),
                ("investigate",dict(query="q",budget="12")),("citation",dict(key=ROOT,line=True)),
                ("relocate_plan",dict(group=1,stamp="",module="core",parts={},preview="bad"))]:
            with self.assertRaises((TypeError,ValueError)):
                api(route,**params)

    def test_native_and_web_limits_are_the_same(self):
        w=self.workspace()
        session=w.handle(dict(action="workspace"))["session"]
        with self.assertRaises(ValueError):
            w.handle(dict(action="api",session=session,route="status",args=dict(test="x"*33000)))

    def test_cancel_during_stratification_does_not_replace_root(self):
        w=self.workspace()
        first=w.handle(dict(action="workspace"))
        path=self.base/"cancel"
        path.mkdir()
        (path/"f.py").write_text("def run(): return 1")
        def stop(phase,n):
            if phase=="layers":
                raise desktop.Cancelled()
        w.progress=stop
        with self.assertRaises(desktop.Cancelled):
            w.open(path)
        self.assertEqual(w.state(),first)
        self.assertEqual(w.index.root,SAMPLE)
        firstReport=w.handle(dict(action="api",session=first["session"],route="desk",args=dict(replay=True)))
        self.assertEqual(firstReport["layers"]["built"],16)
        nextReport=w.handle(dict(action="api",session=first["session"],route="desk",args=dict(replay=True)))
        self.assertEqual(nextReport["layers"]["built"],0)

    def test_recent_entry_cannot_rebind_to_changed_directory_link(self):
        w=self.workspace()
        src=self.base/"approved"
        src.mkdir()
        initial=w.open(src)
        key=initial["project"]
        live=w.handle(dict(action="sample",session=initial["session"]))
        w.recent[key]=self.base/"unapproved"
        w.recent[key].mkdir()
        with self.assertRaises(ValueError):
            w.handle(dict(action="recent",session=live["session"],project=key))
        self.assertTrue(w.state()["sample"])

    def test_cancel_automatic_restore_can_still_use_sample(self):
        w=self.workspace()
        other=self.base/"restore"
        other.mkdir()
        w.open(other)
        w.close()
        x=self.workspace()
        cancelled=[]
        def stop(phase,n):
            if not cancelled:
                cancelled.append(phase)
                raise desktop.Cancelled()
        x.progress=stop
        state=x.handle(dict(action="workspace"))
        self.assertTrue(state["sample"])
        self.assertIn("取消",state["notice"])
        self.assertEqual(x.index.root,SAMPLE)

    def test_corrupt_recent_list_or_last_id_does_not_prevent_startup(self):
        w=self.workspace()
        w.cache.mkdir()
        for data in [dict(paths=[],last=[]),dict(paths=str(self.base),last="a")]:
            with self.subTest(data=data):
                w.file.write_text(json.dumps(data),encoding="utf8")
                x=self.workspace()
                state=x.handle(dict(action="workspace"))
                self.assertTrue(state["sample"])
                self.assertTrue(state["notice"])
                self.assertEqual(state["recent"],[])

    def test_cancel_same_root_reopen_or_refresh_during_semantic_pass_is_atomic(self):
        path=self.base/"active"
        path.mkdir()
        file=path/"run.py"
        file.write_text("def run(): return 1",encoding="utf8")
        stop=False
        def interrupt(phase,count):
            if stop and phase=="layers":
                raise desktop.Cancelled
        w=self.workspace(interrupt)
        initial=w.open(path)
        def call(route,**kw):
            return w.handle(dict(action="api",session=initial["session"],route=route,args=kw))
        old=call("desk",replay=True)
        file.write_text("def run(): return 2",encoding="utf8")
        stop=True
        for reopen in [True,False]:
            with self.subTest(reopen=reopen):
                with self.assertRaises(desktop.Cancelled):
                    if reopen:
                        w.open(path)
                    else:
                        call("refresh")
                self.assertEqual(w.state(),initial)
                citation=call("citation",key="run.py::run",stamp=old["layers"]["stamp"],replay=True)
                self.assertIn("return 1",citation["lines"][0]["text"])
        stop=False
        stats=call("refresh")
        self.assertEqual(stats["parsed"],1)
        self.assertIn("return 2",call("citation",key="run.py::run",replay=True)["lines"][0]["text"])
        with self.assertRaises(ValueError):
            call("citation",key="run.py::run",stamp=old["layers"]["stamp"],replay=True)

    def test_private_workspace_uses_only_memory_without_loading_or_writing_recent(self):
        secret=self.base/"sensitive"
        secret.mkdir()
        (secret/"user.py").write_text("def invoice(): return 2")
        cache=self.base/"missing"
        with self.assertRaises(ValueError):
            desktop.Workspace(cache,private=True,allow_models=True)
        w=desktop.Workspace(cache,private=True)
        self.addCleanup(w.close)
        w.state()
        active=w.open(secret)
        self.assertEqual(active["recent"],[])
        def call(route,**kw):
            return w.handle(dict(action="api",session=active["session"],route=route,args=kw))
        self.assertTrue(call("desk")["private"])
        self.assertFalse(call("desk")["consultations"])
        self.assertEqual(call("investigate",query="invoice")["key"],"user.py::invoice")
        self.assertTrue(call("questions"))
        self.assertIn("return 2",call("citation",key="user.py::invoice")["lines"][0]["text"])
        for route in ("advice_send","curation_apply","sandbox_create","relocate_create","advice_grant",
                      "review","share","skills","compare","sandbox_preview"):
            with self.assertRaisesRegex(ValueError,"read-only"):
                call(route)
        self.assertEqual(call("refresh")["parsed"],0)
        self.assertEqual({row[2] for row in w.index.db.execute("PRAGMA database_list")},{""})
        self.assertEqual(w.index.db.execute("PRAGMA temp_store").fetchone()[0],2)
        w.close()
        self.assertFalse(cache.exists())
        other=desktop.Workspace(cache,private=True)
        self.addCleanup(other.close)
        self.assertTrue(other.state()["sample"])
        other.open(secret)
        self.assertEqual(dispatch(other.index,"/api/questions",{}),[])
        self.assertFalse(cache.exists())

    def test_private_workspace_does_not_load_persisted_state_or_leak_to_normal_history(self):
        saved=self.workspace()
        project=self.base/"normal"
        project.mkdir()
        saved.open(project)
        saved.close()
        before={p:p.read_bytes() for p in saved.cache.rglob("*") if p.is_file()}
        private=desktop.Workspace(saved.cache,private=True)
        self.addCleanup(private.close)
        self.assertTrue(private.state()["sample"])
        private.open(project)
        private.close()
        self.assertEqual(before,{p:p.read_bytes() for p in saved.cache.rglob("*") if p.is_file()})
