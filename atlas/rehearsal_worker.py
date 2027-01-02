"""Fixed stdin-only unittest runner for an explicitly selected disposable runtime."""
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile
import unittest


class Results(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.cases=[]

    def startTest(self,test):
        super().startTest(test)
        self.cases.append(("test",test.id()))

    def addSubTest(self,test,subtest,err):
        # Keep repeated parameter sets. Only their collective digest leaves the worker.
        self.cases.append(("subtest",test.id(),subtest.id()))
        super().addSubTest(test,subtest,err)


def unpack(directory,contents):
    for name,data in contents.items():
        p=PurePosixPath(name)
        if not p.parts or p.is_absolute() or ".." in p.parts or "\\" in name or ":" in name:
            raise ValueError("Unsafe member")
        f=directory/p
        f.parent.mkdir(exist_ok=True,parents=True)
        with f.open("xb") as out:
            out.write(base64.b64decode(data,validate=True))


def main():
    payload=json.loads(sys.stdin.buffer.read())
    answer=os.dup(1)
    with open(os.devnull,"wb") as null:
        # Never forward the target's stdout or stderr into the report.
        os.dup2(null.fileno(),1)
        os.dup2(null.fileno(),2)
    result=Results()
    cwd=os.getcwd()
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        repo=root/"project"
        repo.mkdir()
        unpack(repo,payload["files"])
        if payload["wheels"]:
            wheelhouse=root/"wheels"
            unpack(wheelhouse,payload["wheels"])
            libs=root/"deps"
            subprocess.run([sys.executable,"-I","-B","-m","pip","--isolated","--disable-pip-version-check",
                            "install","--no-index","--no-input","--no-compile","--no-deps","--no-cache-dir",
                            "--only-binary=:all:","--target",str(libs),
                            *map(str,sorted(wheelhouse.iterdir()))],check=True)
            sys.path.insert(0,str(libs))
        try:
            os.chdir(repo)
            sys.path.insert(0,str(repo))
            tests=unittest.defaultTestLoader.discover(".")
            tests.run(result)
        finally:
            os.chdir(cwd)
    cases=hashlib.sha256(json.dumps(sorted(result.cases)).encode()).hexdigest()
    data=dict(ran=result.testsRun,failed=len(result.failures)+len(result.errors)+len(result.unexpectedSuccesses),
              skipped=len(result.skipped)+len(result.expectedFailures),cases=cases,
              python=".".join(map(str,sys.version_info[:3])))
    with os.fdopen(answer,"wb") as out:
        out.write(json.dumps(data).encode())


if __name__=="__main__":
    main()
