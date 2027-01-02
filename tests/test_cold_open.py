import copy
import unittest

from benchmarks import cold_open


class ColdOpen(unittest.TestCase):
    def test_worker_refuses_network_and_opens_bare_repo_without_imports(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as tmp:
            path=Path(tmp)
            src=path/"novel"
            src.mkdir()
            (src/"sample.py").write_text("raise RuntimeError()\ndef start(): return finish()\ndef finish(): return 2\n",encoding="utf8")
            row=cold_open.launch(src,"sample",path/"missing")
            self.assertEqual(row["files"],1)
            self.assertEqual(row["functions"],2)
            self.assertEqual(row["calls"],1)
            self.assertEqual(row["model"],0)
            self.assertEqual(row["violations"],[])
            self.assertFalse((path/"missing").exists())
            self.assertTrue(row["offlineGuard"])

    def test_stability_distinct_from_accuracy_or_coverage(self):
        rows=[dict(snapshot="abc",files=3,functions=8,calls=8,parsed=3,warnings=0,model=0,
                   dbMemory=True,offlineGuard=True,violations=[],digest="graph",missing=1,cache=False,
                   python="3.10",sqlite="3",archive=False,ms=5,entry="start",sites=2,view="x") for _ in range(3)]
        dataset=dict(files=3,snapshot="abc")
        self.assertTrue(cold_open.summarize(rows,dataset)["stable"])
        rows[-1]["digest"]="changed"
        self.assertFalse(cold_open.summarize(rows,dataset)["stable"])
        for changes in [dict(cache=True),dict(violations=["socket.connect"]),dict(model=2),dict(parsed=0),
                        dict(files=9),dict(snapshot="different"),dict(dbMemory=False),dict(archive=True)]:
            broken=copy.deepcopy(rows)
            broken[0].update(changes)
            with self.assertRaises(ValueError):
                cold_open.summarize(broken,dataset)
