"""The real worker runs only against a trusted synthetic fixture in this file."""
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from atlas import rehearsal, sandbox
from .test_flow import Fixture


class Rehearsal(Fixture):
    def job(self):
        i=self.index("def inc(x): return x+1\n")
        (i.root/"test_logic.py").write_text(
            'import unittest\nfrom a import inc\nclass Suite(unittest.TestCase):\n'
            '    def test_call(self): print("private sample output"); self.assertEqual(inc(1),2)\n')
        i.refresh()
        args=i,"a.py::inc",["a.py::inc"],"logic"
        plan=sandbox.preview(*args)
        job=sandbox.create(*args,plan["stamp"])
        return i,Path(job["directory"])

    image="sha256:"+"a"*64

    def test_preview_never_runs_and_request_is_bound_to_snapshot_and_image(self):
        i,d=self.job()
        with patch("subprocess.Popen",side_effect=AssertionError):
            p=rehearsal.prepare(d,self.image)
            self.assertFalse(p["executed"])
            self.assertNotIn("private sample",str(p))
            with self.assertRaises(ValueError):
                rehearsal.execute(d,self.image,"stale")
            with self.assertRaises(ValueError):
                rehearsal.execute(d,"sha256:"+"b"*64,p["approval"])
            with self.assertRaises(ValueError):
                rehearsal.prepare(d,"python:latest")
            (d/"candidate/a.py").write_text("def inc(x): return 0")
            with self.assertRaises(ValueError):
                rehearsal.execute(d,self.image,p["approval"])
        self.assertTrue(i.matches_disk())

    def test_trusted_baseline_and_candidate_exercise_real_worker_in_disposable_trees(self):
        i,d=self.job()
        def fixture(image,body):
            self.assertEqual(image,self.image)
            worker=[sys.executable,"-I","-B","-X","utf8","-c",rehearsal.WORKER]
            p=subprocess.run(worker,input=body,capture_output=True,cwd=self.base,
                             env=rehearsal.minimal_env(),timeout=30,check=True)
            self.assertEqual(p.stderr,b"")
            self.assertNotIn(b"private sample",p.stdout)
            return rehearsal.check(p.stdout)
        plan=rehearsal.prepare(d,self.image)
        with patch.object(rehearsal,"_container",side_effect=fixture) as run:
            result=rehearsal.execute(d,self.image,plan["approval"])
            self.assertEqual(run.call_count,2)
        self.assertEqual(result["state"],"same-tests-passed")
        self.assertEqual(result["baseline"]["ran"],1)
        self.assertEqual(result["candidate"]["ran"],1)
        self.assertTrue(i.matches_disk())
        self.assertNotIn("private sample",str(result))

    def test_worker_compares_successful_subtests_with_multiplicity(self):
        import base64
        def run(values):
            source=("import unittest\nclass Suite(unittest.TestCase):\n"
                    "    def test_parent(self):\n"
                    f"        for value in {values!r}:\n"
                    "            with self.subTest(value=value): self.assertTrue(value)\n")
            data=dict(files={"test_values.py":base64.b64encode(source.encode()).decode()},wheels={})
            p=subprocess.run([sys.executable,"-I","-B","-X","utf8","-c",rehearsal.WORKER],
                             input=json.dumps(data).encode(),capture_output=True,cwd=self.base,
                             env=rehearsal.minimal_env(),timeout=30,check=True)
            self.assertNotIn(b"private value",p.stdout)
            return rehearsal.check(p.stdout)
        before=run(["private value","private value"])
        after=run(["private value"])
        self.assertEqual((before["ran"],after["ran"],before["failed"],after["failed"]),(1,1,0,0))
        _,job=self.job()
        preview=rehearsal.prepare(job,self.image)
        with patch.object(rehearsal,"_container",side_effect=[before,after]):
            self.assertEqual(rehearsal.execute(job,self.image,preview["approval"])["state"],"unverified")
        self.assertNotEqual(after["cases"],run(["different value"])["cases"])
        self.assertEqual(run([1,2])["cases"],run([2,1])["cases"])

    def test_missing_engine_or_no_tests_never_means_verified(self):
        i,d=self.job()
        plan=rehearsal.prepare(d,self.image)
        with patch.object(rehearsal,"_container",side_effect=OSError("private path")):
            result=rehearsal.execute(d,self.image,plan["approval"])
        self.assertEqual(result["state"],"unverified")
        self.assertNotIn("private path",str(result))
        no_tests=dict(ran=0,failed=0,skipped=0,python="3.11.1",cases="a"*64)
        with patch.object(rehearsal,"_container",return_value=no_tests):
            self.assertEqual(rehearsal.execute(d,self.image,plan["approval"])["state"],"unverified")
        with self.assertRaises(ValueError):
            rehearsal.check(json.dumps(dict(no_tests,secret="unknown")).encode())

    def test_no_host_mounts_no_pull_no_environment_inheritance(self):
        cmd=rehearsal.arguments(self.image)
        for flag in ("--network=none","--read-only","--cap-drop=ALL","--security-opt=no-new-privileges",
                     "--pull=never","--user=65534:65534","--rm"):
            self.assertIn(flag,cmd)
        self.assertFalse(any(s.startswith(("--mount","--volume","-v","--env-file")) for s in cmd))
        with patch.dict("os.environ",{"DEEPSEEK_API_KEY":"local","PYTHONPATH":"local","DOCKER_HOST":"local"}):
            self.assertFalse({"DEEPSEEK_API_KEY","PYTHONPATH","DOCKER_HOST"}&rehearsal.minimal_env().keys())

    def test_wheelhouse_and_test_discovery_are_part_of_preview(self):
        i,d=self.job()
        wh=self.base/"wheels"
        wh.mkdir()
        (wh/"test-1-py3-none-any.whl").write_bytes(b"placeholder")
        p=rehearsal.prepare(d,self.image,wh)
        self.assertEqual(p["wheels"],1)
        (wh/"test-1-py3-none-any.whl").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            rehearsal.execute(d,self.image,p["approval"],wh)
        (wh/"other.txt").write_text("unreviewed")
        with self.assertRaises(ValueError):
            rehearsal.prepare(d,self.image,wh)

    def test_worker_reconstructs_an_offline_dependency_in_temporary_directory(self):
        import base64
        from io import BytesIO
        import importlib.util
        from zipfile import ZipFile
        if not importlib.util.find_spec("pip"):
            self.skipTest("Local pip is needed for this isolated wheel fixture")
        pkg="atlas_demo_dependency"
        metadata=pkg+"-1.0.dist-info/"
        buf=BytesIO()
        with ZipFile(buf,"w") as z:
            z.writestr(pkg+".py","def add(n): return n+1\n")
            z.writestr(metadata+"METADATA","Metadata-Version: 2.1\nName: atlas-demo-dependency\nVersion: 1.0\n")
            z.writestr(metadata+"WHEEL","Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
            z.writestr(metadata+"RECORD","".join(n+",,\n" for n in z.namelist()+[metadata+"RECORD"]))
        script=("import unittest\nfrom atlas_demo_dependency import add\n"
                "class Suite(unittest.TestCase):\n    def test_inc(self): self.assertEqual(add(2),3)\n")
        data=dict(files={"test_dep.py":base64.b64encode(script.encode()).decode()},
                  wheels={pkg+"-1.0-py3-none-any.whl":base64.b64encode(buf.getvalue()).decode()})
        p=subprocess.run([sys.executable,"-I","-B","-X","utf8","-c",rehearsal.WORKER],
                         input=json.dumps(data).encode(),capture_output=True,cwd=self.base,
                         env=rehearsal.minimal_env(),timeout=50,check=True)
        self.assertEqual(rehearsal.check(p.stdout)["ran"],1)
        self.assertEqual(rehearsal.check(p.stdout)["failed"],0)
        self.assertIsNone(importlib.util.find_spec(pkg))
