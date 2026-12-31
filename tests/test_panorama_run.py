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
                    b="_atlas_m__two/handler.py::b"),crossings=[dict(source="a",target="b",order=1,before="one",after="two")])
        self.assertTrue(valid_parts(record,keys,"m"))
        record["mapping"]["a"]=record["mapping"]["b"]
        self.assertFalse(valid_parts(record,keys,"m"))
