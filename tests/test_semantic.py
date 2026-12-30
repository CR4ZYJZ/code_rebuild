import json
import shutil
from contextlib import closing
from unittest.mock import patch

from atlas.semantic import ask, profiles, rank
from atlas.providers import decode_vectors, DIM
from atlas.workbench import dispatch
from atlas.index import Index
from .test_flow import Fixture, ROOT, SAMPLE


class Semantics(Fixture):
    def test_shared_cache_cannot_upload_new_source_with_stale_snapshot(self):
        root = self.base/"tickets"
        shutil.copytree(SAMPLE,root)
        cache = self.base/"cache"
        with closing(Index(root, cache)) as idx, closing(Index(root, cache)) as other:
            idx.refresh()
            idx.online = True
            source = root/"review.py"
            source.write_bytes(source.read_bytes().replace(b"PermissionError",b"PrivateError"))
            other.refresh()
            with patch("atlas.providers.post",side_effect=TimeoutError()) as send:
                with self.assertRaises(ValueError):
                    ask(idx,"ticket")
                send.assert_not_called()

    def test_status_and_refresh_report_online_mode_consistently(self):
        idx = self.index()
        idx.online = True
        self.assertTrue(dispatch(idx, "/api/status", {})["online"])
        self.assertTrue(dispatch(idx, "/api/refresh", {})["online"])

    def test_compound_conditions_keep_the_full_test(self):
        idx = self.index("def allowed(): return True\ndef f():\n if allowed() == False: raise ValueError()\n")
        result = ask(idx, "f")
        self.assertIn("allowed() == False",result["answer"]["text"])
        self.assertFalse(result["flow"]["functions"]["a.py::f"]["steps"][0]["direct"])

    def test_default_offline_and_wrong_snapshot_cannot_upload(self):
        with patch("atlas.providers.post") as send:
            idx = self.index()
            result = dispatch(idx, "/api/ask", {"query":"工单审核流程"})
            self.assertEqual(result["flow"]["root"], ROOT)
            self.assertTrue(result["answer"]["citations"])
            self.assertIn("PermissionError", result["answer"]["text"])
            self.assertIsNone(ask(idx, "海洋气压预测")["flow"])
            with self.assertRaises(ValueError):
                dispatch(idx, "/api/ask", {"query":"ticket", "online":True})
            other = self.index("def ticket(): return 1")
            other.online = True
            ask(other, "ticket")
            send.assert_not_called()

    def test_closed_set_and_cache(self):
        idx = self.index()
        idx.online = True
        ids = [row[0] for row in idx.db.execute("SELECT id FROM nodes")]
        annotations = {key:dict(group="处理", summary="职责", entities=["工单"]) for key in ids}
        answer = dict(entry=ROOT, answer="先检查权限", citations=[dict(id=ROOT, line=8)])
        with patch("atlas.providers.post") as send:
            def response(model, payload):
                if "messages" in payload:
                    value = annotations if "group" in payload["messages"][0]["content"] else answer
                    return dict(model=model, choices=[dict(message=dict(content=json.dumps(value)))])
                return dict(model=model, data=[dict(index=i, embedding=[1.0]*DIM)
                                               for i in range(len(payload["input"]))])
            send.side_effect = response
            result = ask(idx, "工单审核流程")
            self.assertEqual(send.call_count, 4)
            self.assertEqual(result["answer"]["text"], "先检查权限")
            self.assertEqual(result["flow"]["groups"][0]["label"], "处理")
            self.assertEqual(len(result["flow"]["entities"]["工单"]), 8)
            self.assertTrue(any("向量" in reason for reason in result["hits"][0]["reasons"]))
            idx.online = False
            same = ask(idx, "工单审核流程")
            self.assertEqual(same["answer"], result["answer"])
            self.assertTrue(all(r["state"] == "cache" for r in same["models"]))
            idx.online = True
            answer["citations"][0]["line"] = 77
            result = ask(idx, "工单审批")
            self.assertNotEqual(result["answer"]["text"], answer["answer"])
            self.assertEqual(result["models"][-1]["state"], "invalid")

    def test_invalid_model_and_network_fall_back(self):
        idx = self.index()
        idx.online = True
        with patch("atlas.providers.post", side_effect=TimeoutError("sensitive")):
            result = ask(idx, "工单审核流程")
            self.assertEqual(result["flow"]["root"], ROOT)
            self.assertNotIn("sensitive", json.dumps(result))
        with self.assertRaises(ValueError):
            profiles({"made_up":{}}, [ROOT])
        with self.assertRaises(ValueError):
            ask(idx, "?"*301)

    def test_embedding_order_dimension_and_nonfinite(self):
        a = [1.0]*DIM
        b = [-1.0]*DIM
        self.assertEqual(decode_vectors([dict(index=1,embedding=b),dict(index=0,embedding=a)],2),[a,b])
        for v in ([0.0]*DIM, [1], [float('inf')]*DIM, [True]*DIM):
            with self.assertRaises(ValueError):
                decode_vectors([dict(index=0,embedding=v)],1)
        with self.assertRaises(ValueError):
            decode_vectors([dict(index=0,embedding=a)]*2,2)

    def test_dense_retrieval_without_lexical_overlap(self):
        idx = self.index()
        hits = rank(idx,"办理人资质",{},{"access.py::check_permission":[1,0],ROOT:[0,1]},[1,0])
        self.assertEqual(hits[0]["id"], "access.py::check_permission")
