"""Repeat a first-time private open in clean, offline processes. No relevance scoring."""
import argparse
from datetime import datetime, timezone
from importlib.metadata import distribution
import json
import os
from pathlib import Path
import subprocess
import sys

from .refactor_run import inventory
from .run import git, save, utc
from .verify import ROOT, check_files, load, seal, sha

PROJECTS={
    "fastapi":dict(version="0.162.5",files=52,snapshot="b0868403ba61cf3828e53b255b20dec00e46e994f85dd4014d31a68dbe1b00bb"),
    "scipy":dict(version="1.15.3",files=546,snapshot="8fdf2e8832db46f772b493df7b0571b07489b2f925ae4fc1044cf86665d9b33f")
}
WORKER=Path(__file__).with_name("cold_worker.py")


def stage(p,root):
    dist=distribution(p)
    if dist.version!=PROJECTS[p]["version"]:
        raise ValueError("Distribution version mismatch")
    for member in dist.files:
        if (member.parts[0]!=p or member.suffix!=".py"
                or any(t in member.parts for t in ("tests","test","_tests","examples","testing","__pycache__"))):
            continue
        if member.is_absolute() or ".." in member.parts:
            raise ValueError("Invalid package member")
        dest=root/member
        dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open("xb") as f:
            f.write(member.locate().read_bytes())
    if inventory(root)!=PROJECTS[p]["snapshot"]:
        raise ValueError("Unexpected snapshot")


def launch(source,project,cache,bundle=None):
    runtime=bundle/"runtime/python.exe" if bundle else Path(sys.executable)
    env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR","USERPROFILE","TEMP","TMP","HOME") if k in os.environ}
    proc=subprocess.run([runtime,"-I","-B","-X","utf8",WORKER,source,project,cache,bundle or ROOT],
                        cwd=cache.parent,env=env,timeout=900,check=True,stdout=subprocess.PIPE)
    return json.loads(proc.stdout)


def summarize(rows,spec):
    if len(rows)!=3 or not all(
            r["snapshot"]==spec["snapshot"] and r["parsed"]==r["files"]==spec["files"] and
            r["functions"]>0 and r["calls"]>0 and r["missing"]>=0 and r["ms"]>0 and
            r["dbMemory"] and r["offlineGuard"] and not r["violations"] and not r["cache"] and
            not r["model"] and not r["archive"] for r in rows):
        raise ValueError("Offline cold-open checks failed")
    metrics=("functions","calls","missing","warnings","entry","sites","digest","view","python","sqlite")
    return dict(stable=len({tuple(r[k] for k in metrics) for r in rows})==1,
                timesMs=[r["ms"] for r in rows],**{k:rows[0][k] for k in metrics})


def verify(out):
    check_files(out)
    meta=load(out/"manifest.json")
    raw=load(out/"raw.json")
    if meta["projects"]!=PROJECTS or list(raw)!=list(PROJECTS) or not meta["sourcesUnchanged"] or meta["failure"]:
        raise ValueError("Unverified project set")
    if load(out/"summary.json")!={p:summarize(rows,PROJECTS[p]) for p,rows in raw.items()}:
        raise ValueError("Unexpected stability result")


def run(bundle):
    if git("status","--porcelain"):
        raise ValueError("Use a clean checkout")
    name=datetime.now(timezone.utc).strftime("cold-%Y%m%dT%H%M%SZ")
    out=ROOT/"benchmarks/runs"/name
    work=ROOT/".local"/name
    meta=dict(revision=git("rev-parse","HEAD"),projects=PROJECTS,worker=sha(WORKER),start=utc(),failure="")
    if bundle:
        from windows.build import verify as verify_bundle
        verify_bundle(bundle)
        meta.update(build=load(bundle/"build.json"),package=sha(bundle/"SHA256SUMS"))
        if meta["build"]["trial"]:
            raise ValueError("Use a committed build")
    raw,summary={},{}
    print(name,flush=True)
    out.mkdir(parents=True)
    try:
        for p,spec in PROJECTS.items():
            source=work/p
            stage(p,source)
            raw[p]=[]
            for n in range(3):
                row=launch(source,p,work/(p+str(n)),bundle)
                print(p,n+1,row["functions"],row["calls"],row["ms"],flush=True)
                raw[p].append(row)
                save(out/"raw.json",raw)
            summary[p]=summarize(raw[p],spec)
            save(out/"summary.json",summary)
        meta["sourcesUnchanged"]=all(inventory(work/p)==s["snapshot"] for p,s in PROJECTS.items())
    except Exception as exc:
        meta["failure"]=type(exc).__name__
        raise
    finally:
        save(out/"manifest.json",dict(meta,end=utc()))
        seal(out)
    verify(out)
    print("Verified",name,{p:v["stable"] for p,v in summary.items()},flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--verify",type=Path)
    mode.add_argument("--bundle",type=Path)
    args=parser.parse_args()
    if args.verify:
        verify(args.verify.resolve())
        print("Verified",args.verify.name)
    else:
        run(args.bundle.resolve() if args.bundle else None)
