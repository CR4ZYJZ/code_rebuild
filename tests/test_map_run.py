from copy import deepcopy
from .test_flow import Fixture


class Measures(Fixture):
    def test_projection_is_conservative(self):
        from benchmarks.map_run import structure,score
        idx=self.index()
        raw=structure(idx)
        row=score(raw)
        self.assertEqual(row["definitions"],8)
        self.assertEqual(row["matched"],8)
        self.assertEqual(row["cross_file_entries"],1)
        for field in ("modules","features","business"):
            self.assertEqual(sum(row["sites"][field].values()),8)
            altered=deepcopy(raw)
            altered[field][0]["members"].pop()
            with self.assertRaises(ValueError):
                score(altered)
        raw["calls"].pop()
        with self.assertRaises(ValueError):
            score(raw)

    def test_ast_reference_is_limited_to_direct_definitions(self):
        from benchmarks.map_run import structure,score
        idx=self.index("class A:\n @staticmethod\n async def check(): pass\n"
                       "def outer():\n def inner(): pass\n return inner()\n")
        row=score(structure(idx))
        self.assertEqual((row["definitions"],row["matched"],row["stats"]["functions"]),(2,2,3))

    def test_missing_gold_scored_as_zero(self):
        from benchmarks.map_run import blind,blind_score
        result=blind(self.index())
        scores=blind_score(result)
        self.assertEqual(scores["missing"],12)
        self.assertEqual(scores["retrieval"]["bilingual"]["top5"],0)
        result["rank"]["bilingual"].pop()
        with self.assertRaises(ValueError):
            blind_score(result)

    def test_interruption_retains_partial_rankings(self):
        from benchmarks.map_run import blind
        from unittest.mock import patch
        log={}
        with patch("benchmarks.map_run.search",side_effect=[[],RuntimeError("test")]):
            with self.assertRaises(RuntimeError):
                blind(self.index(),log)
        self.assertEqual(len(log["rank"]["keyword"]),1)
