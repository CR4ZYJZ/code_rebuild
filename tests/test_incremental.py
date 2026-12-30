import tempfile
import unittest
from pathlib import Path

from atlas.index import Index
from atlas.search import search
from atlas.registry import declare
from atlas.units import browse


class Incremental(unittest.TestCase):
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
