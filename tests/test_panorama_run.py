from .test_flow import Fixture,ROOT
from .test_insight import api


class Archive(Fixture):
    def test_reject_corrupt_collapsed_totals_and_paths(self):
        from benchmarks.panorama_run import valid_graph
        data=api(self.index(),"panorama",focus=ROOT,target="actions.py::set_status")
        self.assertTrue(valid_graph(data,8,8))
        data["calls"]+=1
        self.assertFalse(valid_graph(data,8,8))
        data["calls"]-=1
        data["path"][0]["target"]="unknown"
        self.assertFalse(valid_graph(data,8,8))

    def test_reject_wrong_pack(self):
        from benchmarks.panorama_run import valid_parts
        keys=["a","b"]
        record=dict(parts=dict(a="one",b="two"),mapping=dict(a="_atlas_m__one/handler.py::a",
                    b="_atlas_m__two/handler.py::b"),packages=["_atlas_m__one","_atlas_m__two"],
                    crossings=[dict(source="a",target="b",order=1,before="one",after="two",
                                    source_package="_atlas_m__one",target_package="_atlas_m__two")])
        self.assertTrue(valid_parts(record,keys,"m"))
        record["packages"].pop()
        self.assertFalse(valid_parts(record,keys,"m"))
        record["packages"].append("_atlas_m__two")
        record["mapping"]["a"]=record["mapping"]["b"]
        self.assertFalse(valid_parts(record,keys,"m"))

    def test_non_highlight_witness_reversed(self):
        from benchmarks.panorama_run import valid_graph,graph_proof
        idx=self.index()
        graph=api(idx,"panorama")
        proof=graph_proof(idx,graph)
        self.assertTrue(valid_graph(graph,8,8,proof))
        sample=graph["edges"][0]["sample"]
        sample["source"],sample["target"]=sample["target"],sample["source"]
        self.assertFalse(valid_graph(graph,8,8,proof))
