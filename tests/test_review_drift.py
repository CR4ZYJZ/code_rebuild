from .test_flow import Fixture,ROOT
from atlas import curation,insight,architecture


class Invalidation(Fixture):
    def save(self,index,label,keys):
        change=curation.preview(index,stamp=curation.read(index)["stamp"],action="assign",
            entry=keys[0],label=label,reason="checked",keys=keys)
        curation.apply(index,preview=change["preview"],**change["input"])

    def test_call_alias_rebinding_same_destinations(self):
        text=("from helpers import first, second, first as late\n"
              "def task(): first(); second(); late()\n")
        idx=self.index(text)
        (idx.root/"helpers.py").write_text("def first(): pass\ndef second(): pass")
        idx.refresh()
        self.save(idx,"执行",["a.py::task"])
        targets=architecture.projection(idx).adj["a.py::task"]
        (idx.root/"a.py").write_text(text.replace("first as late","second as late"))
        idx.refresh()
        self.assertEqual(targets,architecture.projection(idx).adj["a.py::task"])
        self.assertFalse(curation.read(idx)["groups"][0]["active"])

    def test_catalog_group_includes_disconnected_members(self):
        idx=self.index("class Tools:\n def one(self): pass\n def two(self): pass")
        item=insight.catalog(idx)["groups"][0]
        result=insight.understand(idx,group=item["id"])
        self.assertEqual(len(result["functions"]),2)
        self.assertEqual(set(result["selection"]),{"a.py::Tools.one","a.py::Tools.two"})
        self.assertEqual(len(result["suggestions"][0]["keys"]),1)
        self.save(idx,"工具集",result["selection"])
        area=insight.understand(idx,group="manual-1")
        self.assertEqual(area["outside_budget"],["a.py::Tools.two"])

    def test_manual_handoff_never_transfers_members_or_note(self):
        idx=self.index()
        self.save(idx,"新业务名",[ROOT])
        stamp=curation.read(idx)["stamp"]
        self.assertEqual(curation.template(idx,1,stamp),dict(format="business-name/1",label="新业务名"))
        self.assertEqual(curation.read(idx)["history"][0]["action"],"share")
        with self.assertRaises(ValueError):
            curation.template(idx,1,stamp)

    def test_catalog_preserves_new_manual_boundary(self):
        idx=self.index()
        self.save(idx,"发送消息",["actions.py::notify"])
        group=next(g for g in insight.catalog(idx)["groups"] if g["kind"]=="entry")
        view=insight.understand(idx,group=group["id"])
        self.assertEqual(len(view["functions"]),8)
        self.assertEqual(len(view["selection"]),7)
        self.assertNotIn("actions.py::notify",view["selection"])
