import json
from pathlib import Path
import subprocess
import sys

from atlas import curation,relocate,sync
from atlas.index import Index
from .test_flow import Fixture,ROOT


class SharedExtraction(Fixture):
    def approve(self,i,entry,parts):
        proof=curation.preview(i,stamp=curation.read(i)["stamp"],action="assign",
                               label="配送审核",reason="核对边界",keys=list(parts),entry=entry)
        live=curation.apply(i,**proof["input"],preview=proof["preview"])
        return dict(group=1,stamp=live["stamp"],parts=parts,module="delivery")

    def nested(self):
        root=self.base/"src"
        files={"shop/__init__.py":"","shop/orders/__init__.py":"","shop/rules/__init__.py":"",
               "shop/orders/place.py":"from ..rules.price import amount\n"
                   "def dispatch(n, *, discount=1):\n    return amount(n) - discount\n",
               "shop/rules/price.py":"RATE = 3\ndef amount(n):\n    return n * RATE\n"}
        for path,text in files.items():
            p=root/path
            p.parent.mkdir(exist_ok=True,parents=True)
            p.write_text(text,encoding="utf8")
        i=Index(root,self.base/"cache")
        self.addCleanup(i.close)
        i.refresh()
        key="shop/orders/place.py::dispatch"
        price="shop/rules/price.py::amount"
        args=self.approve(i,key,{key:"orders",price:"rules"})
        return i,key,price,args

    def test_common_ancestor_preserves_api_and_runtime_bindings_and_round_trips(self):
        i,key,price,args=self.nested()
        plan=relocate.package(i,**args)
        self.assertEqual(plan["blocked"],[])
        self.assertEqual(plan["relocation"]["base"],"shop")
        self.assertEqual(plan["relocation"]["moved"],2)
        self.assertIn("from .._atlas_delivery__orders.handler",plan["diff"])
        self.assertIn("shop/_atlas_delivery__rules/handler.py",plan["mapping"][price])
        self.assertEqual(plan["crossings"][0]["target"],price)
        self.assertIn("RATE",plan["dependencies"][price])
        self.assertTrue(any(p["symbol"]=="amount" and p["source"]==key for p in plan["relocation"]["ports"]))
        self.assertFalse((i.cache/"sandboxes").exists())
        with self.assertRaises(ValueError):
            relocate.package(i,**dict(args,module="changed"),preview=plan["stamp"])
        job=relocate.package(i,**args,preview=plan["stamp"])
        folder=Path(job["directory"])
        self.assertTrue(i.matches_disk())
        self.assertFalse(job["executed"])
        manifest=json.loads((folder/"candidate/shop/_atlas_delivery__rules/node.json").read_bytes())
        self.assertEqual(manifest["relocation"]["base"],"shop")
        self.assertEqual(manifest["relocation"]["ports"][0]["symbol"],"RATE")
        # The only code run here is this test's own fixture in a separate process.
        for root in ("baseline","candidate"):
            code=("import sys; sys.path.insert(0,'.'); from shop.orders.place import dispatch; "
                  "import shop.rules.price as rules; print(dispatch(4)); "
                  "rules.RATE=7; print(dispatch(4,discount=2))")
            output=subprocess.check_output([sys.executable,"-I","-B","-c",code],cwd=folder/root,text=True)
            self.assertEqual(output,"11\n26\n")
        scan=sync.scan(i,job["job"])
        self.assertEqual(scan["blocked"],[])
        self.assertEqual(scan["relocation"],plan["relocation"])
        changed=sync.plan(i,job["job"],scan["stamp"],"new_delivery")
        self.assertEqual(changed["blocked"],[])
        self.assertIn("shop/_atlas_new_delivery__orders/",changed["mapping"][key])
        self.assertEqual(changed["relocation"]["base"],"shop")
        again=sync.apply(i,job["job"],scan["stamp"],"new_delivery",changed["stamp"])
        self.assertEqual(sync.scan(i,again["job"])["blocked"],[])

    def test_group_requires_review_no_cross_package_or_ambiguous_roots(self):
        i,key,price,args=self.nested()
        with self.assertRaises(ValueError):
            relocate.package(i,**dict(args,group=999))
        with self.assertRaises(ValueError):
            relocate.package(i,**dict(args,stamp=""))
        with self.assertRaises(ValueError):
            relocate.package(i,**dict(args,module="../out"))
        (i.root/"shop/__init__.py").unlink()
        i.refresh()
        plan=relocate.package(i,**dict(args,stamp=curation.read(i)["stamp"]))
        self.assertTrue(plan["blocked"])
        self.assertIn("包",plan["blocked"][0]["reason"])
        self.assertEqual(plan["diff"],"")

    def test_directory_collision_even_when_only_non_python_content(self):
        i,key,price,args=self.nested()
        name=i.root/"shop/_atlas_delivery__rules"
        name.mkdir()
        (name/"notes.txt").write_text("occupied")
        plan=relocate.package(i,**args)
        self.assertTrue(plan["blocked"])
        with self.assertRaises(ValueError):
            relocate.package(i,**args,preview=plan["stamp"])

    def test_disallow_script_relocation_when_parent_import_not_available(self):
        i,key,price,args=self.nested()
        path=i.root/"shop/orders/place.py"
        path.write_text(path.read_text()+"\nif __name__ == '__main__': print(dispatch(3))\n")
        i.refresh()
        args["stamp"]=curation.read(i)["stamp"]
        self.assertTrue(relocate.package(i,**args)["blocked"])

    def test_ticket_group_also_allows_one_shared_module(self):
        i=self.index()
        parts={k:"core" for k, in i.db.execute("SELECT id FROM units")}
        args=self.approve(i,ROOT,parts)
        plan=relocate.package(i,**args)
        self.assertFalse(plan["blocked"])
        self.assertEqual(plan["relocation"]["base"],".")
        self.assertEqual(len(plan["packages"]),1)
        self.assertEqual(len(plan["mapping"]),8)
        self.assertEqual(plan["crossings"],[])
        self.assertTrue(i.matches_disk())
