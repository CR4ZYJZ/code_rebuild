import json
import sys
from unittest.mock import patch

from atlas.workbench import dispatch
from .test_flow import Fixture


class RuntimeInfo(Fixture):
    def test_read_only_detection_separates_syntax_version_and_test_status(self):
        i=self.index("raise RuntimeError('never import project')\ndef f(x): return x\n")
        (i.root/"pyproject.toml").write_text('[project]\nrequires-python = ">=3.9,<3.15"\n')
        (i.root/".python-version").write_text("3.8.1\n")
        (i.root/"uv.lock").write_text("PRIVATE_DEPENDENCIES")
        (i.root/"requirements.txt").write_text("https://internal.invalid/wheel?credential=private\n")
        (i.root/"setup.py").write_text("raise RuntimeError('never run setup')\n")
        (i.root/".env").write_text("PRIVATE_CONFIGURATION")
        (i.root/"broken.py").write_text("def broken(")
        i.refresh()
        before={p.name:p.read_bytes() for p in i.root.iterdir()}
        with patch("subprocess.Popen",side_effect=AssertionError),patch("socket.create_connection",side_effect=AssertionError):
            r=dispatch(i,"/api/runtime_info",{})
        self.assertEqual(before,{p.name:p.read_bytes() for p in i.root.iterdir()})
        self.assertEqual(r["host"],".".join(map(str,sys.version_info[:3])))
        self.assertEqual(r["tested"],False)
        self.assertEqual(r["warnings"],1)
        self.assertEqual(r["version"],"different")
        self.assertEqual({c["file"] for c in r["constraints"]},{"pyproject.toml",".python-version"})
        self.assertEqual(set(r["locks"]),{"uv.lock"})
        self.assertIn("requirements.txt",r["manifests"])
        self.assertIn("setup.py",r["manifests"])
        for forbidden in ("private","internal","configuration","dependencies",str(i.root),".env"):
            self.assertNotIn(forbidden,json.dumps(r,ensure_ascii=False).lower())
        (i.root/".python-version").write_text(r["host"])
        changed=dispatch(i,"/api/runtime_info",{})
        self.assertNotEqual(changed["stamp"],r["stamp"])
        self.assertEqual(changed["version"],"matches" if sys.version_info[:2]<(3,15) else "different")

    def test_unsupported_or_sensitive_hints_remain_unknown(self):
        i=self.index("def run(): return 0")
        self.assertEqual(dispatch(i,"/api/runtime_info",{})["version"],"unknown")
        (i.root/".python-version").write_text("secret-site")
        (i.root/"pyproject.toml").write_text('[project]\nrequires-python = "secret:never-send"\n')
        (i.root/"Pipfile").write_bytes(b"\x00"*300000)
        r=dispatch(i,"/api/runtime_info",{})
        self.assertNotIn("secret",json.dumps(r))
        self.assertEqual(r["version"],"unknown")
        self.assertIn("Pipfile",r["unreadable"])
        with self.assertRaises((TypeError,ValueError)):
            dispatch(i,"/api/runtime_info",{"path":"../other"})

    def test_poetry_cfg_venv_and_unsupported_expressions(self):
        from atlas import runtime_info as runtime
        host=(3,12,7)
        for s in (">=3.8, <3.13","==3.12.*","!=3.11.*","~=3.12.0","~=3.9","^3.10","3.12"):
            self.assertEqual(runtime.compare(host,s),"matches",s)
        for s in ("<3.12","!=3.12.*","==3.12","~=3.11.1","^2.7","3.12.8","==3.13.*"):
            self.assertEqual(runtime.compare(host,s),"different",s)
        for s in ("3.10 || 3.12","~3.10",">=3.11rc1","dynamic","=>3.9","","~=3","3.*"):
            self.assertEqual(runtime.compare(host,s),"unknown",s)
        i=self.index("def run(): pass")
        (i.root/"pyproject.toml").write_text('[tool.poetry.dependencies]\npython = "^3.10"\n')
        (i.root/"setup.cfg").write_text("[options]\npython_requires = >=3.7\n")
        (i.root/".venv").mkdir()
        (i.root/".venv/pyvenv.cfg").write_text("home = hidden\\location\nversion = 3.12.7\n")
        r=runtime.report(i)
        self.assertEqual({s["spec"] for s in r["constraints"]},{"^3.10",">=3.7","3.12.7"})
        self.assertNotIn("hidden",json.dumps(r))

    def test_configuration_links_are_never_read(self):
        from atlas import runtime_info
        i=self.index("def run(): pass")
        (i.root/".python-version").write_text("2.7")
        with patch.object(runtime_info,"is_link",return_value=True):
            r=runtime_info.report(i)
        self.assertEqual(r["constraints"],[])
        self.assertEqual(r["version"],"unknown")
