import tempfile
from pathlib import Path
import unittest

from windows import build


class Bundle(unittest.TestCase):
    def test_allowlist_includes_runtime_assets_but_not_other_user_files(self):
        names=["atlas/index.py","atlas/desktop.py","atlas/web/desktop.html","atlas/web/board.js",
               "examples/tickets/review.py","evidence/deep-20270102T013300Z/django.json"]
        others=[".env","atlas/.env","atlas/__pycache__/index.pyc","atlas/web/private.txt","atlas/creds.json",
                "atlas/../api.py","examples/quotes/main.py","evidence/deep-20270102T013300Z/raw.json",
                "benchmarks/unfamiliar.json","sample.sqlite","C:/temp/atlas/index.py","atlas/.hidden.py"]
        self.assertEqual([p for p in names+others if build.include(p)],names)

    def test_detect_modified_runtime_untracked_package_and_missing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            f=folder/"app.exe"
            f.write_bytes(b"sample")
            build.seal(folder)
            build.verify(folder)
            f.write_bytes(b"other")
            with self.assertRaises(ValueError):
                build.verify(folder)
            f.write_bytes(b"sample")
            (folder/"recent.json").write_bytes(b"{}")
            with self.assertRaises(ValueError):
                build.verify(folder)
            f.unlink()
            with self.assertRaises(ValueError):
                build.verify(folder)

    def test_corrupt_inputs_cannot_be_extracted(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            for name in build.INPUTS:
                (folder/name).write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                build.check_inputs(folder)

    def test_no_external_asset_references_and_no_stdio_http_server(self):
        host=(build.ROOT/"windows"/"Host.cs").read_text(encoding="utf8")
        self.assertIn("atlas.invalid",host)
        self.assertIn("--pipe",host)
        self.assertIn("NavigationStarting",host)
        self.assertIn("WebResourceRequested",host)
        self.assertIn("RedirectStandardInput = true",host)
        self.assertNotIn("127.0.0.1",host)
