"""Unzip into a new non-ASCII path. Exercise the real binary and a separately instrumented host."""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from zipfile import ZipFile

from . import build


def close_window(process,title):
    user=ctypes.windll.user32
    matches=[]
    @ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    def inspect(hwnd,_):
        owner=wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
        if owner.value==process.pid:
            text=ctypes.create_unicode_buffer(200)
            user.GetWindowTextW(hwnd,text,len(text))
            if text.value==title:
                matches.append(hwnd)
        return True
    for _ in range(450):
        user.EnumWindows(inspect,0)
        if matches:
            user.PostMessageW(wintypes.HWND(matches[0]),0x10,0,0)
            return
        if process.poll() is not None:
            break
        time.sleep(.1)
    raise ValueError("Expected restored native window was not found")


def run(archive):
    started=time.monotonic()
    base=build.ROOT/".local"/"windows-checks"
    base.mkdir(exist_ok=True,parents=True)
    folder=Path(tempfile.mkdtemp(prefix="便携 测试 ",dir=base))
    print(folder.name,flush=True)
    app=folder/"CodeAtlas"
    with ZipFile(archive) as z:
        if any(not p.startswith("CodeAtlas/") or ".." in Path(p).parts for p in z.namelist()):
            raise ValueError("Unexpected ZIP member")
        z.extractall(folder)
    build.verify(app)
    fixture=folder/"第二个 项目"
    fixture.mkdir()
    src=fixture/"demo.py"
    src.write_bytes(b"def farewell(): return 1\n")
    env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR","USERPROFILE","TEMP","TMP","APPDATA",
          "PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMDATA","COMSPEC") if k in os.environ}
    env.update(LOCALAPPDATA=str(folder/"profile"),PATH=str(Path(os.environ["SystemRoot"])/"System32"),
               PYTHONHOME="absent",PYTHONPATH="absent")
    Path(env["LOCALAPPDATA"]).mkdir()
    runtime=app/"runtime/python.exe"
    script=("import json,sqlite3,sys; from atlas.desktop import SAMPLE; "
            "print(json.dumps([sys.version.split()[0],sqlite3.sqlite_version,sys.flags.isolated,SAMPLE.is_dir()]))")
    result=json.loads(subprocess.check_output([runtime,"-I","-B","-c",script],env=env,cwd=folder))
    if result[2:]!=[1,True]:
        raise ValueError("Runtime is not isolated")
    embedded={"python":result[0],"sqlite":result[1],"isolated":True}
    smoke=app/"WindowSmoke.exe"
    build.compile_host(app,smoke,smoke=True)
    def launch(exe,title="",*args):
        info=subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow=0
        proc=subprocess.Popen([exe,*args],cwd=folder,env=env,startupinfo=info)
        try:
            if title:
                close_window(proc,title)
            if proc.wait(timeout=90):
                raise ValueError("Nonzero application exit")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
    workspace=Path(env["LOCALAPPDATA"])/"CodeAtlas/workspace"
    launch(app/"CodeAtlas-Private.exe","私密只读 · Code Atlas","--allow-models")
    if workspace.exists():
        raise ValueError("Private executable created a workspace")
    launch(smoke)
    before=build.inventory(workspace)
    launch(smoke,"","--private")
    private=json.loads((folder/"private.json").read_text(encoding="utf-8-sig"))
    if (not before or before!=build.inventory(workspace) or private["error"] or not private["childExited"]
            or private["childExitCode"] or private["passed"][-1]!="no-history"
            or "picker-storage" not in private["passed"]):
        raise ValueError("Private session failed: "+private["error"])
    smoke.unlink()
    native=json.loads((folder/"smoke.json").read_text(encoding="utf-8-sig"))
    print(json.dumps(native,ensure_ascii=False),flush=True)
    if (native["error"] or not native["childExited"] or native["childExitCode"]
            or native["passed"][-1]!="recent" or "picker-storage" not in native["passed"]):
        raise ValueError("Native smoke failed")
    launch(app/"CodeAtlas.exe","第二个 项目 · Code Atlas")
    build.verify(app)
    if list(fixture.iterdir())!=[src] or src.read_bytes()!=b"def farewell(): return 1\n":
        raise ValueError("Source changed")
    evidence=dict(archive=archive.name,sha256=build.hashfile(archive),bytes=archive.stat().st_size,
                  release=json.loads((app/"build.json").read_bytes()),runtime=embedded,native=native,
                  privacy=private,workspaceUnchanged=True,privateStartup=True,
                  productionRestored=True,privateProfile=True,bundleUnchanged=True,fixtureUnchanged=True,
                  elapsedMs=round((time.monotonic()-started)*1000))
    (folder/"result.json").write_bytes((json.dumps(evidence,indent=2)+"\n").encode())
    print(json.dumps(evidence))
    return evidence


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    args=parser.parse_args()
    run(args.archive.resolve())
