import tempfile
import unittest
from pathlib import Path

from atlas.index import Index
from atlas.search import search
from atlas.registry import declare
from atlas.units import browse


class Incremental(unittest.TestCase):
    def test_stale_declaration_rejected_even_if_revision_unchanged(self):
        self.write("a.py","def f(x): pass\n")
        snapshot = self.index.refresh()["snapshot"]
        other = Index(self.root,self.cache)
        self.addCleanup(other.close)
        self.write("b.py","def g(): pass\n")
        other.refresh()
        with self.assertRaises(ValueError):
            declare(self.index,snapshot,"a.py::f",1,{"x":"int"})

    def test_bounded_graph_order_after_incremental_relink(self):
        self.write("c.py","def sink(): pass\n")
        code = "from c import sink\ndef run(): sink()\n"
        for file in ["a.py","b.py"]:
            self.write(file,code)
        self.index.refresh()
        def selected():
            return self.index.graph("c.py::sink","in",1,2)["nodes"][1]["id"]
        initial = selected()
        self.write("a.py",code+"# changed\n")
        self.index.refresh()
        self.assertEqual(initial,selected())

    def test_phrase_and_qualified_function_disambiguation(self):
        self.write("a.py","class Delivery:\n def send_order(self): pass\n def fetch(self): pass\n")
        self.write("z.py","def send_order(): pass\ndef fetch_record_or_500(): pass\n")
        self.index.refresh()
        for query,label in [("send_order 的调用条件","send_order"),("Delivery.send_order 的调用条件","Delivery.send_order"),
                            ("fetch record or 500 用途","fetch_record_or_500")]:
            with self.subTest(query=query):
                self.assertEqual(search(self.index,query)[0]["qual"],label)

    def test_identifier_inside_english_sentence_remains_searchable(self):
        self.write("foo.py","def transfer(): pass\ndef send_order(): pass\n")
        self.index.refresh()
        hits = search(self.index,"how does send_order work?")
        self.assertIn("问题中的标识符",hits[0]["reasons"])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"src"
        self.root.mkdir()
        self.cache = Path(tmp.name)/"cache"
        self.index = Index(self.root,self.cache)
        self.addCleanup(self.index.close)

    def write(self, name, text):
        path = self.root/name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(text.encode())
        return path

    def test_local_rebuild_matches_clean_and_tracks_unknown_symbols(self):
        self.write("a.py","from b import save\ndef f(): return save()\n")
        self.write("c.py","def other(): pass\n")
        self.assertEqual(self.index.refresh()["semantic"]["built"],2)
        self.assertEqual(self.index.refresh()["semantic"]["reused"],2)
        b = self.write("b.py","def save(): return 'outbox'\ndef untouched(): pass\n")
        delta = self.index.refresh()
        self.assertEqual(delta["edges"],1)
        self.assertEqual(delta["semantic"]["linked"],3)
        self.assertEqual(search(self.index,"发件箱")[0]["id"],"b.py::save")
        self.write("b.py","def save(): return 'history'\ndef untouched(): pass\n")
        stats = self.index.refresh()["semantic"]
        self.assertEqual((stats["built"],stats["reused"]),(1,3))
        self.assertFalse(search(self.index,"发件箱"))
        self.write("b/__init__.py","def save(): pass\n")
        self.assertEqual(self.index.refresh()["edges"],0)
        b.unlink()
        stats = self.index.refresh()
        self.assertEqual(stats["semantic"]["deleted"],2)
        self.assertEqual(stats["edges"],1)
        self.assertFalse(search(self.index,"history"))
        new = Index(self.root,self.cache)
        self.addCleanup(new.close)
        self.assertEqual(new.refresh()["semantic"]["built"],0)
        clean = Index(self.root,self.cache.parent/"clean")
        self.addCleanup(clean.close)
        clean.refresh()
        for query in ("save","f","历史","untouched"):
            self.assertEqual(search(new,query,"graph"),search(clean,query,"graph"))

    def test_pagination_and_manual_revision(self):
        self.write("core/orders.py","class Queue:\n def send(self): pass\n def retry(self): pass\n")
        stats = self.index.refresh()
        module = browse(self.index)["items"][0]
        self.assertEqual(module["count"],2)
        feature = browse(self.index,module["name"])["items"][0]
        self.assertEqual(feature["name"],"Queue")
        page = browse(self.index,module["name"],feature["name"],limit=1)
        self.assertEqual(page["total"],2)
        key = page["items"][0]["id"]
        declare(self.index,stats["snapshot"],key,1,{},meaning="蓝鲸出库")
        self.assertEqual(search(self.index,"蓝鲸")[0]["id"],key)
        self.assertEqual(self.index.refresh()["semantic"]["built"],0)
        self.assertEqual(search(self.index,"蓝鲸")[0]["id"],key)
        with self.assertRaises(ValueError):
            browse(self.index,feature="bad")
        with self.assertRaises(ValueError):
            browse(self.index,limit=10000)

    def test_source_line_move_invalidates_evidence(self):
        self.write("a.py","def f(): return 'outbox'\n")
        self.index.refresh()
        self.write("a.py","\n\ndef f(): return 'outbox'\n")
        self.index.refresh()
        self.assertEqual(search(self.index,"发件箱")[0]["evidence"],[3])
