from pathlib import Path
from contextlib import closing
import tempfile
import unittest
from examples.dispatch_demo import quote_code
from examples.dispatch_demo.business import Studio,DEFAULT


class Code(unittest.TestCase):
    def test_export_runs_and_import_roundtrips(self):
        route=["sum","coupon","express","review","log","quote"]
        code=quote_code.encode(route)
        self.assertEqual(quote_code.decode("# local note\n"+code),route)
        # Only exercise generator output constructed from trusted built-in registry constants.
        module={}
        exec(compile(code,"quote.py","exec"),module)
        logs=[]
        self.assertIsNone(module["quote"]([6000,4000],lambda n:False,logs.append))
        self.assertFalse(logs)
        self.assertEqual(module["quote"]([6000,4000],lambda n:True,logs.append),10800)
        self.assertEqual(logs,[10800])

    def test_arbitrary_edits_rejected(self):
        code=quote_code.encode(DEFAULT)
        for edit in (code+"\nprint(1)",code.replace("shipping","coupon', 'shipping"),
                     code.replace("approve(amount)","True"),code.replace("shipping","exec"),
                     "@decorator\n"+code,code.replace("amount =","other =",1)):
            with self.assertRaises(ValueError):
                quote_code.decode(edit)

    def test_preview_does_not_apply_or_change_completed_prefix(self):
        with tempfile.TemporaryDirectory() as tmp,closing(Studio(Path(tmp)/"db")) as app:
            initial=app.start([13000])
            key=initial["id"]
            proposed=quote_code.encode(["sum","coupon","shipping","review","quote"])
            args=dict(key=key,revision=1,code=proposed)
            preview=quote_code.preview(app,**args)
            self.assertEqual(app.get(key),initial)
            with self.assertRaises(PermissionError):
                quote_code.apply(app,**args,actor="reviewer",stamp=preview["stamp"])
            with self.assertRaises(ValueError):
                quote_code.apply(app,**dict(args,code=proposed.replace("coupon","percent")),
                                 actor="operator",stamp=preview["stamp"])
            item=quote_code.apply(app,**args,actor="operator",stamp=preview["stamp"])
            self.assertEqual(item["route"],preview["route"])
            self.assertEqual(app.template()["route"],DEFAULT)
            self.assertEqual(item["events"][-1]["actor"],"operator")
            with self.assertRaises(ValueError):
                quote_code.apply(app,**args,actor="operator",stamp=preview["stamp"])
            for _ in range(4):
                item=app.change(key,item["revision"],"step","operator")
            with self.assertRaises(ValueError):
                quote_code.preview(app,key,item["revision"],quote_code.encode(DEFAULT))
