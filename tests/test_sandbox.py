import json
import subprocess
import sys
from pathlib import Path
from .test_flow import Fixture,ROOT
from atlas import sandbox, memory
from atlas.workbench import dispatch


class Sandbox(Fixture):
    def candidate(self,source):
        idx = self.index(source)
        (idx.root/"__init__.py").write_bytes(b"")
        idx.refresh()
        args = ("a.py::f",["a.py::f"],"feature")
        plan = sandbox.preview(idx,*args)
        self.assertFalse(plan["blocked"])
        return Path(sandbox.create(idx,*args,plan["stamp"])["directory"])/"candidate"

    def test_python_physical_lines_only(self):
        before = 'HEADER = "a\u2028b"\nLIMIT=10\n'
        folder = self.candidate(before+"def f(): return LIMIT\n")
        self.assertTrue((folder/"a.py").read_text(encoding="utf8").startswith(before))

    def test_package_root_import_and_standalone(self):
        folder = self.candidate("def f(): return 42\n")
        for root,name in [(folder.parent,"candidate.a"),(folder,"a")]:
            result = subprocess.check_output([sys.executable,"-B","-S","-c",
                     f"from {name} import f; print(f())"],cwd=root)
            self.assertEqual(result.strip(),b"42")

    def test_multiline_signature_with_inline_suite(self):
        self.candidate("def f(\n    x): return x\n")

    def test_private_hook_and_public_method_do_not_collide(self):
        idx = self.index("class Pages:\n def get_page(self,n): return self._get_page(n)\n"
                         " def _get_page(self,n): return n\n")
        keys = ["a.py::Pages.get_page","a.py::Pages._get_page"]
        plan = sandbox.preview(idx,keys[0],keys,"pages")
        self.assertFalse(plan["blocked"])
        self.assertEqual(len(set(plan["mapping"].values())),2)
    def test_graph_drives_isolated_copy_with_evidence(self):
        idx = self.index()
        ids = [ROOT,"actions.py::approve_ticket","actions.py::set_status"]
        args = dict(key=ROOT,keys=ids,module="approval")
        plan = dispatch(idx,"/api/sandbox_preview",args)
        self.assertFalse(plan["blocked"])
        self.assertEqual(len(plan["mapping"]),3)
        self.assertIn("reviewTicket_review",plan["diff"])
        self.assertIn("check_permission",plan["dependencies"][ROOT])
        job = dispatch(idx,"/api/sandbox_create",dict(**args,stamp=plan["stamp"]))
        root = Path(job["directory"])
        self.assertFalse(root.is_relative_to(idx.root))
        self.assertTrue(idx.matches_disk())
        self.assertEqual((root/"baseline/review.py").read_bytes(),(idx.root/"review.py").read_bytes())
        self.assertNotEqual((root/"candidate/review.py").read_bytes(),(idx.root/"review.py").read_bytes())
        self.assertEqual(json.loads((root/"manifest.json").read_text(encoding="utf8"))["mapping"],plan["mapping"])
        self.assertEqual((root/"change.diff").read_text(encoding="utf8"),plan["diff"])
        self.assertFalse(job["executed"])
        for file in (root/"candidate").rglob("*.py"):
            compile(file.read_bytes(),str(file),"exec")
        self.assertNotEqual(job["directory"],sandbox.create(idx,**args,stamp=plan["stamp"])["directory"])

    def test_no_execution_unsafe_shapes_or_outside_targets(self):
        idx = self.index("raise RuntimeError('never run')\n@hook\ndef f(): return 1\ndef g(): return locals()\n")
        key = "a.py::f"
        plan = sandbox.preview(idx,key,[key],"audit")
        self.assertTrue(plan["blocked"])
        with self.assertRaises(ValueError):
            sandbox.create(idx,key,[key],"audit",plan["stamp"])
        with self.assertRaises(ValueError):
            sandbox.preview(idx,key,[key],"../bad")
        with self.assertRaises(ValueError):
            sandbox.preview(idx,key,["a.py::g"],"audit")
        self.assertTrue(sandbox.preview(idx,"a.py::g",["a.py::g"],"test")["blocked"])
        with self.assertRaises(TypeError):
            dispatch(idx,"/api/sandbox_preview",dict(key=key,keys=[key],module="a",directory="x"))

    def test_changes_or_freeze_block_old_plan(self):
        idx = self.index()
        args = (ROOT,[ROOT],"review")
        plan = sandbox.preview(idx,*args)
        proposal = memory.propose(idx,ROOT,"保留",kind="freeze")
        memory.decide(idx,proposal["id"],"confirm")
        self.assertTrue(sandbox.preview(idx,*args)["blocked"])
        with self.assertRaises(ValueError):
            sandbox.create(idx,*args,plan["stamp"])
        other = self.index("def f(v=1): return v\n")
        args = ("a.py::f",["a.py::f"],"ordering")
        preview = sandbox.preview(other,*args)
        (other.root/"a.py").write_text("def f(): return 3\n",encoding="utf8")
        with self.assertRaises(ValueError):
            sandbox.create(other,*args,preview["stamp"])

    def test_draft_must_be_pure_moves(self):
        idx = self.index()
        state = dict(key=ROOT,depth=2,direction="out",events=[dict(kind="move",key=ROOT,module="approval")])
        args = sandbox.from_draft(idx,idx.stats["snapshot"],idx.stats["epoch"],state)
        self.assertEqual(args["keys"],[ROOT])
        state["events"].append(dict(kind="drop",index=1))
        with self.assertRaises(ValueError):
            sandbox.from_draft(idx,idx.stats["snapshot"],idx.stats["epoch"],state)
