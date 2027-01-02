"""Isolated, version-pinned replay. One trusted subprocess per side, no provider access."""
import argparse
from contextlib import closing
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch

from atlas import curation,sheets,sync,observations
from atlas.index import Index
from . import hybrid_run as old,plot_run
from .run import git,save,utc
from .verify import ROOT,check_files,load,seal,sha

PROJECTS={**old.PROJECTS,"plot":load(plot_run.SPEC)["digest"]}
SIZES={"tickets":3,"django":8,"pandas":6,"plot":6}


def stage(project,target):
    if project=="tickets":
        shutil.copytree(ROOT/"examples/tickets",target,ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
    elif project=="django":
        old.prior.unpack(ROOT/".local/django-5.2.9-py3-none-any.whl",target)
    elif project=="pandas":
        old.pd.stage(target,load(old.pd.SPEC))
    elif project=="plot":
        plot_run.stage(target)
    if old.inventory(target)!=PROJECTS[project]:
        raise ValueError("Wrong input")


def assignment(project):
    if project in ("tickets","django"):
        spec=old.base.specification(project)
        return spec["key"],old.base.assignments(project)
    keys=load(old.pd.SPEC)["keys"] if project=="pandas" else [
        "matplotlib/colors.py::is_color_like","matplotlib/colors.py::_is_nth_color"]
    return keys[0],dict(zip(keys,["entry","support"]))


def exercise(root,project,entry,keys,cache,digest,capture):
    cfg=dict(project=project,entry=entry,keys=keys,cache=str(cache),digest=digest,capture=capture)
    tmp=cache.parent/("trace" if capture else "test")
    tmp.mkdir(exist_ok=True)
    env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR") if k in os.environ}
    env.update(HOME=str(tmp),USERPROFILE=str(tmp),TMP=str(tmp),TEMP=str(tmp),MPLCONFIGDIR=str(tmp))
    proc=subprocess.run([sys.executable,"-I","-B","-X","utf8",str(ROOT/"benchmarks/replay_probe.py")],
                        input=json.dumps(cfg).encode(),cwd=root,capture_output=True,env=env,timeout=210)
    if proc.returncode:
        print(proc.stderr.decode("utf8","replace")[-650:])
        raise ValueError("Subprocess failed")
    return json.loads(proc.stdout)


def trial(project,work,folder):
    source=work/"source"
    stage(project,source)
    analysis=work/"analysis"
    shutil.copytree(source,analysis)
    cache=work/"cache"
    entry,parts=assignment(project)
    keys=sorted(parts)
    record={}
    with closing(Index(analysis,cache)) as idx:
        snap=idx.refresh()["snapshot"]
        record.update(snapshot=snap,entry=entry,initial=observations.evolution(idx))
        if snap!=PROJECTS[project]:
            raise ValueError("Unexpected source")
        data=curation.preview(idx,stamp=curation.read(idx)["stamp"],action="assign",label="入口与依赖",
            entry=entry,keys=keys,reason="固定公开样例的脚本化分包核对")
        curation.apply(idx,**data["input"],preview=data["preview"])
        first=old.make(idx,1,parts,"original",record)
        job=first["job"]
        handler=Path(first["directory"])/"candidate"/first["mapping"][entry].split("::")[0]
        scan=sync.scan(idx,job)
        initial=handler.read_bytes()
        original=scan["nodes"][entry]["source"].encode()
        if initial.count(original)!=1:
            raise ValueError("Cannot attribute edit")
        # Negative control, then restore the original text with a review comment.
        code=original.rpartition(b"return ")
        if not code[1]:
            raise ValueError("No return")
        handler.write_bytes(initial.replace(original,code[0]+b"return None  # "+code[2]))
        record["blocked"]=bool(sync.scan(idx,job)["blocked"])
        handler.write_bytes(initial.replace(original,original+b"  # reviewed"))
        edit=sync.scan(idx,job)
        accepted=sync.accept(idx,job,edit["stamp"])
        record["accepted"]=accepted["revision"]
        before=old.inventory(Path(first["directory"])/"candidate")
        args=dict(keys=keys,stamp=curation.read(idx)["stamp"])
        drawing=sheets.load(idx,**args)["drawing"]
        drawing["parts"][entry]="gateway"
        sheets.save(idx,**args,revision=1,drawing=drawing)
        params=dict(**args,module="revised",group=1,parent=job,revision=2)
        plan=sheets.package(idx,**params)
        out=sheets.package(idx,**params,preview=plan["preview"])
        new=Path(out["directory"])/"candidate"
        new_file=new/out["mapping"][entry].split("::")[0]
        record.update(moves=plan["moves"],parent_revision=out["parent"]["revision"],
                      parent_hash=before,parent_after=old.inventory(Path(first["directory"])/"candidate"),
                      retained=original+b"  # reviewed" in new_file.read_bytes(),
                      hashes=out["hashes"],mapping=out["mapping"],patch=sha(new.parent/"change.diff"),
                      clean=not sync.scan(idx,out["job"])["dirty"])
        for side in ("baseline","candidate"):
            observation=exercise(new.parent/side,project,entry,keys,cache,out["hashes"][side],side=="baseline")
            capture=observation.pop("capture")
            if capture:
                save(folder/(project+"-trace.json"),capture)
                record["paths"]=observations.correlate(idx,entry,snap,capture["rows"])
            record[side]=observation
        for f in new.rglob("*.py"):
            dest=analysis/f.relative_to(new)
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(f,dest)
        idx.refresh()
        record["evolution"]=observations.evolution(idx)
        record["unchanged"]=old.inventory(source)
    return record


def assess(project,r,capture):
    base,after=r["baseline"],r["candidate"]
    paths=r["paths"]
    coverage=paths["coverage"]
    n=SIZES[project]
    obs=[i for p in paths["paths"] for i in p["cases"]]
    gates=dict(snapshot=r["snapshot"]==PROJECTS[project]==r["hashes"]["baseline"]==r["unchanged"]==capture["snapshot"],
        edited=r["retained"] and r["blocked"] and r["accepted"]==r["parent_revision"]==2,
        moved=r["moves"]==[r["entry"]] and r["clean"] and r["parent_hash"]==r["parent_after"],
        executed=r["mapping"][r["entry"]] in after["frames"] and not base["frames"],
        matched=len(base["outputs"])==n and base["outputs"]==after["outputs"] and base["signature"]==after["signature"]
            and any(row[0]!="raises" for row in base["outputs"]),
        captured=not capture["dropped"] and len(capture["rows"])==n==paths["total"]
            and sorted(obs+paths["unmatched"]+paths["ambiguous"])==list(range(1,n+1))
            and coverage["hit"]==sum(bool(p["cases"]) for p in paths["paths"]),
        evolved=r["snapshot"]==r["evolution"]["previous"]!=r["evolution"]["snapshot"]
            and len(r["evolution"]["timeline"])==2)
    return dict(gates=gates,cases=n,observed=len(obs),coverage=coverage,handlers=len(set(after["frames"]) & set(r["mapping"].values())),
                impact=r["evolution"]["impact"]["total"])


def verify(folder):
    check_files(folder)
    meta=load(folder/"manifest.json")
    raw=load(folder/"raw.json")
    scores={p:assess(p,raw[p],load(folder/(p+"-trace.json"))) for p in PROJECTS}
    if (meta["drift"] or meta["dirty"] or meta["requests"] or scores!=load(folder/"summary.json")
            or not all(all(s["gates"].values()) for s in scores.values())):
        raise ValueError("Unverified run")
    print("Verified",folder.name)


def run(pilot=False):
    name=datetime.now(timezone.utc).strftime(("pilot-" if pilot else "replay-")+"%Y%m%dT%H%M%SZ")
    folder=ROOT/"benchmarks/runs"/name
    meta=dict(start=utc(),revision=git("rev-parse","HEAD"),inputs=old.base.inputs(),dirty=bool(git("status","--porcelain")))
    if meta["dirty"] and not pilot:
        raise ValueError("Clean checkout required")
    folder.mkdir(parents=True)
    print(name,flush=True)
    raw,scores={},{}
    with patch("atlas.providers.post",side_effect=RuntimeError("Offline")) as guard:
        try:
            for p in PROJECTS:
                work=ROOT/".local"/name/p
                work.mkdir(parents=True)
                raw[p]=trial(p,work,folder)
                scores[p]=assess(p,raw[p],load(folder/(p+"-trace.json")))
                print(p,scores[p],flush=True)
        finally:
            meta.update(end=utc(),requests=guard.call_count,drift=meta["inputs"]!=old.base.inputs()
                        or meta["revision"]!=git("rev-parse","HEAD"))
            for k,v in (("manifest",meta),("raw",raw),("summary",scores)):
                save(folder/(k+".json"),v)
            seal(folder)
    if not pilot:
        verify(folder)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",type=Path)
    parser.add_argument("--pilot",action="store_true")
    args=parser.parse_args()
    verify(args.verify) if args.verify else run(args.pilot)
