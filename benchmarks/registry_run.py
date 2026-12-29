"""Small, versioned development pilot. Raw observations precede scoring."""
import argparse
import os
import platform
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from atlas.index import Index
from atlas.operations import plan
from atlas.registry import declare, entries
from atlas.search import search
from atlas.versions import save as save_draft, history, compare_versions, open_version
from .run import ROOT, git, save, timed, utc
from .verify import check_files, load, seal, sha

CASES = ROOT / "benchmarks/registry-cases.json"
SAMPLE = ROOT / "examples/tickets"
ENTRY = "review.py::review_ticket"


def score(spec,data):
    failures = []
    counts = {}
    for group in ("search","trace","operations"):
        rows = data[group]
        counts[group] = len(rows)
        if len(rows) != len(spec[group]):
            raise ValueError("Incomplete records")
        for case,row in zip(spec[group],rows):
            result = row["result"]
            if type(row.get("ns")) is not int or row["ns"] < 0:
                raise ValueError("Missing measurement")
            if group == "operations":
                label, request, status, size, code = case
                checks = result["sites"]
                passed = (result["status"] == status and len(checks)==size and
                          result["snapshot"]==spec["snapshot"] and
                          all(code in s["codes"] for s in checks))
            elif group == "trace":
                label, key, side, lines = case
                request = [label,"graph"]
                passed = any(h["id"]==key and h["trace"] and h["trace"]["direction"]==side
                             and h["trace"]["lines"]==lines for h in result)
            else:
                label, mode, key, line = case
                request = [label,mode]
                passed = not result if key is None else any(
                    h["id"]==key and line in h["evidence"] for h in result[:3])
            if request != row["request"]:
                raise ValueError("Unexpected trial")
            if not passed:
                failures.append(group+":"+label)
    return dict(**counts, failures=failures)


def lifecycle(tmp,index,scenario):
    stats = index.stats
    snapshot,epoch = stats["snapshot"],stats["epoch"]
    state = dict(key=ENTRY, direction="out", depth=1, events=[dict(kind="plan",**scenario)])
    v1 = save_draft(index,snapshot,epoch,state,"adapter")
    state["events"].append(dict(kind="move",key=ENTRY,module="audit"))
    v2 = save_draft(index,snapshot,epoch,state,"split",v1["id"])
    index.close()
    with closing(Index(SAMPLE,tmp)) as reopened:
        after = reopened.refresh()["snapshot"]
        view = open_version(reopened,v1["id"])
        diff = compare_versions(reopened,v1["id"],v2["id"])
        fork = save_draft(reopened,snapshot,epoch,state,"fork",v1["id"])
        declare(reopened,snapshot,ENTRY,1,{},meaning="审核流程入口")
        rejected = False
        try:
            open_version(reopened,v1["id"])
        except ValueError:
            rejected = True
        return dict(first=v1,second=v2,branch=fork,delta=diff,history=history(reopened),
                    entries=entries(reopened)["total"],after=after,stale_rejected=rejected,
                    restored=view["events"])


def summarize(spec,data):
    report = score(spec,data)
    life = data["lifecycle"]
    checks = dict(contracts=life["entries"]==8, readonly=life["after"]==spec["snapshot"],
                  restore=life["restored"]==[dict(kind="plan",**spec["operations"][1][1])],
                  branch=life["branch"]["parent"]==life["second"]["parent"]==life["first"]["id"],
                  diff=any("audit" in s for s in life["delta"]["added"]),
                  stale=life["stale_rejected"] and len(life["history"])==3 and
                  all(v["stale"] for v in life["history"]))
    report["lifecycle"] = checks
    report["failures"].extend(k for k,v in checks.items() if not v)
    return report


def verify(path):
    check_files(path)
    meta = load(path/"manifest.json")
    spec = load(CASES)
    if (meta["format"]!="registry/1" or meta["dirty"] or any(meta["exits"].values())
            or meta["inputs"]["benchmarks/registry-cases.json"] != sha(CASES)
            or meta["snapshot"]!=spec["snapshot"]):
        raise ValueError("Incompatible run")
    result = summarize(spec,load(path/"raw.json"))
    if result != load(path/"summary.json"):
        raise ValueError("Summary mismatch")
    print(meta["revision"], result)
    if result["failures"]:
        raise ValueError("Failures retained in this run")


def run(out,browser):
    if git("status","--porcelain"):
        raise ValueError("Run from a clean checkout")
    spec = load(CASES)
    out.mkdir(parents=True,exist_ok=False)
    meta = dict(format="registry/1", revision=git("rev-parse","HEAD"), start=utc(), python=sys.version,
                os=platform.system(), release=platform.release(), arch=platform.machine(),
                cpu_count=os.cpu_count(), sqlite=sqlite3.sqlite_version, clock="perf_counter_ns",
                model=None, seed=None, maximum_candidates=8, exits={},
                inputs={p:sha(ROOT/p) for p in git("ls-files","atlas","tests","examples","benchmarks").splitlines()})
    save(out/"manifest.json",meta)
    commands = {"tests":[sys.executable,"-m","unittest","discover","-v"]}
    if browser:
        commands["browser"]=["node","tests/browser.cjs"]
        meta["node"]=subprocess.check_output(["node","--version"],encoding="utf8").strip()
    for name,cmd in commands.items():
        proc=subprocess.run(cmd,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                            env=dict(os.environ,PYTHONUTF8="1",PYTHON=sys.executable))
        (out/(name+".txt")).write_bytes(proc.stdout.replace(b"\r\n",b"\n"))
        meta["exits"][name]=proc.returncode
        save(out/"manifest.json",meta)
        proc.check_returncode()
    data = dict(search=[],trace=[],operations=[])
    with tempfile.TemporaryDirectory() as tmp, closing(Index(SAMPLE,tmp)) as index:
        meta["snapshot"]=index.refresh()["snapshot"]
        if meta["snapshot"]!=spec["snapshot"]:
            raise ValueError("Unexpected ticket fixture")
        for group in ("search","trace","operations"):
            for case in spec[group]:
                if group=="operations":
                    request=case[1]
                    result,ns=timed(lambda:plan(index,meta["snapshot"],index.stats["epoch"],**request))
                else:
                    request=[case[0],case[1] if group=="search" else "graph"]
                    result,ns=timed(search,index,*request)
                data[group].append(dict(request=request,result=result,ns=ns))
            save(out/"raw.json",data)
        data["lifecycle"]=lifecycle(tmp,index,spec["operations"][1][1])
    save(out/"raw.json",data)
    save(out/"summary.json",summarize(spec,data))
    meta["dirty"]=bool(git("status","--porcelain","--untracked-files=no") or
                       meta["revision"]!=git("rev-parse","HEAD"))
    meta["end"]=utc()
    save(out/"manifest.json",meta)
    seal(out)
    verify(out)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--browser", action="store_true")
    args=parser.parse_args()
    if args.verify:
        verify(args.verify)
    else:
        path=ROOT/"benchmarks/runs"/datetime.now(timezone.utc).strftime("registry-%Y%m%dT%H%M%SZ")
        print(path)
        run(path,args.browser)
