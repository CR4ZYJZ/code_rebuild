from atlas.search import search
from .test_flow import Fixture


class OwnerRanking(Fixture):
    def test_owner_and_operation_outrank_unrelated_action(self):
        idx=self.index("class Text:\n def append(self): pass\nclass Table:\n"
                       " def add_column(self): pass\n def add_row(self): pass\n"
                       "class Other:\n def add_row(self): pass\n")
        row=search(idx,"给表格添加一行","bilingual",1)[0]
        self.assertEqual(row["qual"],"Table.add_row")
        self.assertTrue(any("对象" in reason for reason in row["reasons"]))
        self.assertEqual(search(idx,"给表格增加一列","bilingual",1)[0]["qual"],"Table.add_column")
        self.assertEqual(search(idx,"Other.add_row 给表格添加一行","bilingual",1)[0]["qual"],"Other.add_row")

    def test_specific_class_beats_generic_doc(self):
        idx=self.index("class Alert:\n def update(self): 'Update live display.'\n"
                       "class Live:\n def update(self): pass")
        self.assertEqual(search(idx,"更新实时显示内容","bilingual")[0]["qual"],"Live.update")
        self.assertEqual(search(idx,"Live.update","keyword")[0]["qual"],"Live.update")
