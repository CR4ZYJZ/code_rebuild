from contextlib import closing
from unittest.mock import patch
from atlas.index import Index
from atlas import curation
from .test_flow import Fixture,ROOT
from .test_insight import api


class Knowledge(Fixture):
    def test_project_library_and_cited_entry(self):
        idx=self.index()
        book=api(idx,"knowledge",query="工单审核流程")
        self.assertEqual(book["count"],4)
        self.assertEqual(book["hits"][0]["match"],ROOT)
        self.assertEqual(book["hits"][0]["kind"],"entry")
        card=api(idx,"knowledge_card",key=book["hits"][0]["id"],stamp=book["stamp"])
        self.assertEqual(card["size"],8)
        self.assertIn("ticket.status",card["writes"])
        self.assertIn("PermissionError",card["raises"])
        self.assertEqual(card["members"][0]["line"],6)
        modules=api(idx,"knowledge",scope="module",query="review.py")
        details=api(idx,"knowledge_card",key=modules["hits"][0]["id"],stamp=modules["stamp"])
        self.assertEqual(len(details["neighbors"]),2)
        self.assertEqual(sum(r["count"] for r in details["neighbors"]),5)
        self.assertFalse(api(idx,"knowledge",query="殡仪馆")["hits"])
        with closing(Index(idx.root,idx.cache)) as other:
            other.refresh()
            self.assertEqual(api(other,"knowledge")["built"],0)

    def test_manual_labels_refresh_and_stale_books_are_rejected(self):
        idx=self.index("def a(): return 1\ndef b(): return 2")
        before=api(idx,"knowledge")
        change=curation.preview(idx,stamp=before["stamp"],action="assign",reason="复核",
                                label="报价查询",entry="a.py::a",keys=["a.py::a"])
        curation.apply(idx,**change["input"],preview=change["preview"])
        saved=api(idx,"knowledge",query="报价查询")
        self.assertEqual(saved["hits"][0]["kind"],"manual")
        self.assertLess(saved["built"],saved["count"])
        with self.assertRaises(ValueError):
            api(idx,"knowledge_card",key=before["hits"][0]["id"],stamp=before["stamp"])
        (idx.root/"a.py").write_bytes(b"def a(): return 7\ndef b(): return 2")
        idx.refresh()
        self.assertFalse(any(r["kind"]=="manual" for r in api(idx,"knowledge",query="报价查询")["hits"]))

    def test_no_implicit_model_calls_or_other_projects(self):
        idx=self.index("def a(): pass")
        idx.online=True
        with patch("atlas.providers.post") as send:
            book=api(idx,"knowledge",query="a")
            with self.assertRaises(ValueError):
                api(idx,"knowledge_enrich",stamp=book["stamp"])
            with self.assertRaises(ValueError):
                api(idx,"knowledge",query="a",mode="models")
            send.assert_not_called()

    def test_more_than_fifty_functions_before_grouping(self):
        idx=self.index("def a(): return 'catalogmarker'")
        for number in range(60):
            (idx.root/f"m{number}.py").write_text("def run(): return 'catalogmarker'")
        idx.refresh()
        result=api(idx,"knowledge",scope="module",query="catalogmarker")
        self.assertEqual(result["total"],61)
        pages=[api(idx,"knowledge",scope="module",query="catalogmarker",offset=i) for i in range(0,61,15)]
        self.assertEqual(len({h["id"] for p in pages for h in p["hits"]}),61)
