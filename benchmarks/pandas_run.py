"""One held-out project. Freeze first rankings before attempting the specified extraction."""
import argparse
from contextlib import closing
from datetime import datetime,timezone
from importlib.metadata import distribution
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from unittest.mock import patch

from atlas import architecture,knowledge,sandbox,sync
from atlas.index import Index
from .panorama_run import inputs
from .refactor_run import inventory
from .run import git,save,timed,utc
from .verify import ROOT,check_files,load,seal,sha

SPEC=ROOT/"benchmarks/blind_pandas.json"


def score(rows):
    pos=[r for r in rows if r["expected"] is not None]
    neg=[r for r in rows if r["expected"] is None]
    return dict(first=sum(r["hits"][:1]==[r["expected"]] for r in pos),
                top5=sum(r["expected"] in r["hits"][:5] for r in pos),positive=len(pos),
                negative_ok=sum(not r["hits"] for r in neg),negative=len(neg))


def stage(root,spec):
    dist=distribution("pandas")
    if dist.version!=spec["version"]:
        raise ValueError("Version drift")
    for k in dist.files:
        if (k.parts[0]!="pandas" or k.suffix!=".py" or "tests" in k.parts or "__pycache__" in k.parts):
            continue
        dest=root.joinpath(*k.parts)
        if not dest.resolve().is_relative_to(root) or not k.locate().resolve().is_relative_to(dist.locate_file("pandas").resolve()):
            raise ValueError("Invalid path")
        dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open("xb") as f:
            f.write(k.locate().read_bytes())
    if inventory(root)!=spec["digest"] or len(list(root.rglob("*.py")))!=spec["files"]:
        raise ValueError("Input drift")


def test_copy(root,tmp,spec,expected):
    if inventory(root)!=expected:
        raise ValueError("Unexpected input")
    tmp.mkdir()
    env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR") if k in os.environ}
    env.update(TEMP=str(tmp),TMP=str(tmp),HOME=str(tmp),USERPROFILE=str(tmp))
    proc,ns=timed(lambda:subprocess.run(
        [sys.executable,"-I","-B","-X","utf8",str(ROOT/"benchmarks/pandas_probe.py")],
        input=json.dumps({k:spec[k] for k in ("keys","cases","version")}).encode(),
        cwd=root,env=env,capture_output=True,timeout=90))
    return dict(ns=ns,exit=proc.returncode,unchanged=inventory(root)==expected,
                rows=json.loads(proc.stdout) if proc.returncode==0 else [])


def extract(idx,storage,spec):
    keys=spec["keys"]
    args=(idx,keys[0],keys,"path_norm")
    available={n["id"] for n in idx.graph(keys[0],"both",3,75)["nodes"]}
    if idx.matches_disk() and not set(keys)<=available:
        return dict(status="blocked",reasons=["Unconnected selection in indexed neighborhood"])
    plan=sandbox.preview(*args)
    if plan["blocked"]:
        return dict(status="blocked",reasons=plan["blocked"])
    ref=sandbox.create(*args,plan["stamp"])
    scan=sync.scan(idx,ref["job"])
    data=dict(status="tested",mapping=ref["mapping"],hashes=ref["hashes"],
              sync_clean=not scan["blocked"] and not scan["dirty"])
    for side in ("baseline","candidate"):
        data[side]=test_copy(Path(ref["directory"])/side,storage/side,spec,ref["hashes"][side])
    return data


def verify_questions(ranking,spec):
    if [[r["query"],r["expected"]] for r in ranking]!=spec["queries"] or any(
        len(r["hits"])!=min(5,r["total"]) or r["cached"] for r in ranking):
        raise ValueError("Missing or repeated query")


def assess(raw,ranking,spec):
    verify_questions(ranking,spec)
    if raw["snapshot"]!=spec["digest"] or raw["after"]!=raw["snapshot"] or raw["requests"]:
        raise ValueError("Source drift or remote request")
    result=dict(score(ranking),functions=raw["functions"],calls=raw["calls"],
                present=sum(r["present"] for r in ranking))
    edit=raw["edit"]
    result.update(status=edit["status"],observed=0,matched=0)
    if edit["status"]=="blocked" and edit["reasons"]:
        return result
    if edit["status"]!="tested":
        raise ValueError("Incomplete trial")
    if (set(edit["mapping"])!=set(spec["keys"]) or edit["hashes"]["baseline"]!=raw["snapshot"]
            or edit["hashes"]["candidate"]==raw["snapshot"]):
        raise ValueError("Wrong copies")
    expected=[(k,c) for k in spec["keys"] for c in spec["cases"]]
    a,b=edit["baseline"],edit["candidate"]
    result.update(sync_clean=edit["sync_clean"],exits=[a["exit"],b["exit"]])
    for side in a,b:
        if not side["unchanged"] or (not side["exit"] and
                [(r["key"],r["case"]) for r in side["rows"]]!=expected):
            raise ValueError("Bad probe data")
    if any(result["exits"]):
        result["status"]="probe_error"
        return result
    for left,right in zip(a["rows"],b["rows"]):
        if left["key"] in left["trace"] and edit["mapping"][right["key"]] in right["trace"]:
            result["observed"]+=1
            result["matched"]+={k:v for k,v in left.items() if k!="trace"}=={
                               k:v for k,v in right.items() if k!="trace"}
    result["cases"]=len(expected)
    return result


def verify(folder,ranking_only=False):
    check_files(folder)
    meta=load(folder/"manifest.json")
    if meta["dirty"] or meta["drift"] or meta["spec"]!=sha(SPEC) or meta["ranking"]!=sha(folder/"ranking.json"):
        raise ValueError("Wrong inputs")
    raw,ranking,spec=load(folder/"raw.json"),load(folder/"ranking.json"),load(SPEC)
    if ranking_only:
        verify_questions(ranking,spec)
        if raw["snapshot"]!=spec["digest"] or raw["requests"] or not raw.get("error") or "edit" in raw:
            raise ValueError("Unexpected previous trial")
        print(folder.name,"Ranking only, extraction failed",score(ranking),flush=True)
        return
    summary=assess(raw,ranking,spec)
    if summary!=load(folder/"summary.json"):
        raise ValueError("Summary drift")
    print(folder.name,summary,flush=True)


def run():
    name=datetime.now(timezone.utc).strftime("pandas-%Y%m%dT%H%M%SZ")
    folder,storage=ROOT/"benchmarks/runs"/name,ROOT/".local"/name
    print(name,flush=True)
    if git("status","--porcelain"):
        raise ValueError("Requires clean checkout")
    folder.mkdir(parents=True)
    storage.mkdir(parents=True)
    root=storage/"src"
    spec=load(SPEC)
    meta=dict(format="pandas/1",start=utc(),revision=git("rev-parse","HEAD"),dirty=False,
              spec=sha(SPEC),inputs=inputs(),python=sys.version,platform=platform.system())
    raw,ranking,summary={},[],{}
    with patch("atlas.providers.post",side_effect=RuntimeError("Offline")) as guard:
        try:
            stage(root,spec)
            with closing(Index(root,storage/"cache")) as idx:
                stats,ns=timed(idx.refresh)
                if stats["snapshot"]!=spec["digest"]:
                    raise ValueError("Unexpected index coverage")
                graph=architecture.projection(idx)
                raw.update(snapshot=stats["snapshot"],index_ns=ns,functions=len(graph.adj),
                           calls=len(graph.calls)-len(graph.inactive))
                for q,expected in spec["queries"]:
                    data,ns=timed(lambda:knowledge.search(idx,q,selection="precise"))
                    ranking.append(dict(query=q,expected=expected,present=expected in graph.adj,
                        hits=[h["match"] for h in data["hits"][:5]],total=data["total"],ns=ns,cached=data["cached"]))
                    save(folder/"ranking.json",ranking)
                meta["ranking"]=sha(folder/"ranking.json")
                print(score(ranking),flush=True)
                raw["edit"]=extract(idx,storage,spec)
                raw.update(after=inventory(root),requests=guard.call_count)
                summary=assess(raw,ranking,spec)
        except Exception as exc:
            raw["error"]=type(exc).__name__
            raise
        finally:
            raw["requests"]=guard.call_count
            meta.update(end=utc(),drift=meta["inputs"]!=inputs() or meta["revision"]!=git("rev-parse","HEAD"))
            save(folder/"manifest.json",meta)
            save(folder/"raw.json",raw)
            save(folder/"summary.json",summary)
            seal(folder)
    verify(folder)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",type=Path)
    parser.add_argument("--ranking-only",action="store_true",help="Recount a ranking archived before an extraction failure")
    args=parser.parse_args()
    if args.ranking_only and not args.verify:
        parser.error("--ranking-only requires --verify")
    verify(args.verify,args.ranking_only) if args.verify else run()
