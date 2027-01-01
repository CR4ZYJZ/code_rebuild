"""Offline, known-query comparison and editor-based extraction on three pinned projects."""
import argparse
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
import shutil
from statistics import median
import sys
from unittest.mock import patch

from atlas import architecture,curation,cycle,hybrid,knowledge,observations,sheets,sync
from atlas.index import Index
from atlas.registry import fingerprint
from . import learning_run as prior, panorama_run as base,pandas_run as pd
from .focus_run import QUESTIONS
from .refactor_run import inventory
from .run import git,save,timed,utc
from .verify import ROOT,check_files,load,seal,sha

PROJECTS={**base.PROJECTS,"pandas":load(pd.SPEC)["digest"]}
MODES=("precise","names","summary","hybrid")


def questions(project):
    return load(pd.SPEC)["queries"] if project=="pandas" else load(QUESTIONS)[project]


def measure(idx,project,item,queries=None):
    graph=architecture.projection(idx)
    item.update(functions=len(graph.adj),calls=len(graph.calls)-len(graph.inactive))
    _,item["cards_ns"]=timed(knowledge.search,idx)
    with idx.db:
        item["built"],item["build_ns"]=timed(hybrid.build,idx,graph.stamp)
    item["ranking"]=[]
    for q,expected in (queries if queries is not None else questions(project)):
        result=dict(query=q,expected=expected,present=expected in graph.adj)
        for mode in MODES:
            data,ns=timed(lambda:knowledge.search(idx,q,selection=mode))
            if data["cached"]:
                raise ValueError("Unexpected warm query")
            result[mode]=dict(ns=ns,total=data["total"],candidates=data["candidates"],
                              hits=[h["match"] for h in data["hits"][:5]])
        again,warm=timed(lambda:knowledge.search(idx,q,selection="hybrid"))
        result["hybrid"].update(warm_ns=warm,same=again["cached"] and again["hits"]==data["hits"])
        if data["hits"]:
            first=data["hits"][0]
            result["evidence"]={k:first[k] for k in ("why","lines","similarity","support")}
        item["ranking"].append(result)


def make(idx,group,parts,module,item):
    stamp=curation.read(idx)["stamp"]
    keys=sorted(parts)
    view=sheets.load(idx,keys,stamp)
    drawing=dict(groups=[],positions={k:[20+240*i,20+102*j] for i,col in enumerate(view["layout"])
                                       for j,k in enumerate(col)},parts=parts)
    revision=sheets.save(idx,keys,stamp,view["revision"],drawing)["revision"]
    args=idx,keys,stamp,revision,group,module
    plan=sheets.package(*args)
    first=sheets.package(*args,plan["preview"])
    check=sync.scan(idx,first["job"])
    item["sheet"]=dict(revision=revision,parts=parts,mapping=first["mapping"],preview=plan["preview"],
        patch=sha(Path(first["directory"])/"change.diff"),hashes=first["hashes"],
        clean=not check["dirty"] and not check["blocked"] and check["parts"]==parts
              and sheets.load(idx,keys,stamp)["job"]==first["job"])
    return first


def pandas(idx,folder,item):
    spec=load(pd.SPEC)
    a,b=spec["keys"]
    proposal=curation.preview(idx,stamp=curation.read(idx)["stamp"],action="assign",
        label="路径表示",entry=a,keys=[a,b],reason="仅对固定公开用例进行脚本化分包回归")
    curation.apply(idx,**proposal["input"],preview=proposal["preview"])
    job=make(idx,1,{a:"convert",b:"expand"},"path_norm",item)
    edit=dict(status="tested",mapping=job["mapping"],hashes=job["hashes"],sync_clean=item["sheet"]["clean"])
    for side in ("baseline","candidate"):
        edit[side]=pd.test_copy(Path(job["directory"])/side,folder/side,spec,job["hashes"][side])
    item["edit"]=edit
    return Path(job["directory"])/"candidate"


def observed(idx,item,project,spec):
    rows=[dict(trace=r["trace"],branches=r["branches"],direct=r["direct"],raised=r["exception"] is not None,
               sites=item["baseline"]["sites"][i]) for i,r in enumerate(item["baseline"]["rows"])]
    target=next(k for k in spec["keys"] if k.endswith("::set_status" if project=="tickets" else "._get_page"))
    item["observations"]={k:observations.correlate(idx,spec["key"],item["snapshot"],rows,dst)
                          for k,dst in (("entry",""),("target",target))}


def trial(project,storage,item):
    folder=storage/project
    folder.mkdir()
    source=folder/"source"
    if project=="tickets":
        shutil.copytree(ROOT/"examples/tickets",source,ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
    elif project=="django":
        prior.unpack(ROOT/".local/django-5.2.9-py3-none-any.whl",source)
        prior.upstream(folder/"tests")
    else:
        pd.stage(source,load(pd.SPEC))
    work=folder/"analysis"
    shutil.copytree(source,work)
    with closing(Index(work,folder/"cache")) as idx:
        item["snapshot"]=idx.refresh()["snapshot"]
        if item["snapshot"]!=PROJECTS[project]:
            raise ValueError("Unexpected source")
        measure(idx,project,item)
        item["before"]=observations.evolution(idx)
        if project=="pandas":
            candidate=pandas(idx,folder,item)
        else:
            spec=base.specification(project)
            prior.review_group(idx,project,item)
            parts=base.assignments(project)
            first=make(idx,1,parts,spec["module"],item)
            prior.paired(idx,project,folder,item,layout="flow",parts=parts,first=first)
            observed(idx,item,project,spec)
            candidates=[d for d in (idx.cache/"sandboxes").iterdir() if sha(d/"change.diff")==item["patch"]]
            final,=candidates
            candidate=final/"candidate"
        item["after"]=idx.refresh()["snapshot"]
        if item["after"]!=item["snapshot"]:
            raise ValueError("Analysis input changed")
        expected=(item["hashes"] if project!="pandas" else item["edit"]["hashes"])["candidate"]
        if inventory(candidate)!=expected:
            raise ValueError("Unverified candidate")
        # Only overlay generated Python files in the disposable analysis clone.
        for f in candidate.rglob("*.py"):
            dest=work/f.relative_to(candidate)
            dest.parent.mkdir(parents=True,exist_ok=True)
            if not dest.exists() or sha(f)!=sha(dest):
                shutil.copyfile(f,dest)
        item["next_snapshot"]=idx.refresh()["snapshot"]
        graph=architecture.projection(idx)
        with idx.db:
            item["rebuilt"],item["incremental_ns"]=timed(hybrid.build,idx,graph.stamp)
        item["evolution"]=observations.evolution(idx)
    item["original"]=prior.source_hash(source)


def metrics(rows,mode):
    data=[dict(row[mode],expected=row["expected"]) for row in rows]
    if not all(len(d["hits"])==min(5,d["total"]) and d["ns"]>0 for d in data):
        raise ValueError("Invalid query result")
    return dict(pd.score(data),median_ns=median(r["ns"] for r in data))


def assess(project,item):
    rows=item["ranking"]
    evo=item["evolution"]
    sheet=item["sheet"]
    checks=dict(queries=[[r["query"],r["expected"]] for r in rows]==questions(project),
        cached=all(r["hybrid"]["same"] for r in rows),
        snapshots=PROJECTS[project]==item["original"]==item["after"]==item["snapshot"]==sheet["hashes"]["baseline"],
        editor=sheet["clean"] and set(sheet["mapping"])==set(sheet["parts"])
            and all("__"+part+"/handler.py::" in sheet["mapping"][k] for k,part in sheet["parts"].items()),
        evolution=evo["previous"]==item["snapshot"]!=evo["snapshot"]==item["next_snapshot"]
            and evo["changed"]["total"]>0 and evo["added"]["total"]>0
            and 0<item["rebuilt"]<=evo["count"] and item["built"]==item["functions"]
            and (project=="tickets" or item["rebuilt"]<evo["count"]))
    result=dict(checks=checks,queries={mode:metrics(rows,mode) for mode in MODES},functions=item["functions"],
        build_ns=item["build_ns"],rebuilt=item["rebuilt"],incremental_ns=item["incremental_ns"],
        warm_ns=median(r["hybrid"]["warm_ns"] for r in rows),parts=len(set(sheet["parts"].values())),
        changes={k:evo[k]["total"] for k in ("added","changed","removed","edges_in","edges_out")})
    if project=="pandas":
        records=[dict(row["hybrid"],query=row["query"],expected=row["expected"],cached=False,present=row["present"])
                 for row in rows]
        data=pd.assess(dict(item,requests=0),records,load(pd.SPEC))
        checks["behavior"]=data["observed"]==data["matched"]==len(load(pd.SPEC)["cases"])*2
        result["matched"]=data["matched"]
    else:
        spec=base.specification(project)
        report=cycle.compare(item,spec["keys"])
        checks["behavior"]=report["status"]=="matched" and report["matched"]==len(spec["cases"])
        checks["sync"]=item["edit"]["conflict"] and item["edit"]["revision"]==2
        result.update(matched=report["matched"],suite=prior.suite_result(item["suites"]["baseline"]["rows"]),tracks={})
        for name,obs in item["observations"].items():
            cases=[p["cases"] for p in obs["paths"]]
            if (sorted(sum(cases,[])+obs["unmatched"]+obs["ambiguous"])!=list(range(1,len(spec["cases"])+1))
                    or obs["snapshot"]!=item["snapshot"]):
                raise ValueError("Observation counting error")
            result["tracks"][name]=[len(x) for x in cases]
        checks["trajectories"]=all(sum(c>0 for c in values)>=2 for values in result["tracks"].values())
    return result


def verify(folder):
    check_files(folder)
    meta=load(folder/"manifest.json")
    raw=load(folder/"raw.json")
    if meta["dirty"] or meta["drift"] or meta["requests"] or set(raw)!=set(PROJECTS):
        raise ValueError("Trial integrity")
    scores={p:assess(p,raw[p]) for p in PROJECTS}
    if scores!=load(folder/"summary.json") or not all(all(s["checks"].values()) for s in scores.values()):
        raise ValueError("Invalid measurements")
    print("Verified",folder.name)


def run():
    if git("status","--porcelain"):
        raise ValueError("Clean checkout required")
    name=datetime.now(timezone.utc).strftime("hybrid-%Y%m%dT%H%M%SZ")
    print(name,flush=True)
    folder,storage=ROOT/"benchmarks/runs"/name,ROOT/".local"/name
    folder.mkdir(parents=True)
    storage.mkdir(parents=True)
    meta=dict(format="hybrid/1",revision=git("rev-parse","HEAD"),dirty=False,inputs=base.inputs(),
              start=utc(),python=sys.version)
    raw,summary={},{}
    with patch("atlas.providers.post",side_effect=RuntimeError("Offline")) as guard:
        try:
            for project in PROJECTS:
                raw[project]={}
                trial(project,storage,raw[project])
                data=summary[project]=assess(project,raw[project])
                save(folder/"raw.json",raw)
                save(folder/"summary.json",summary)
                print(project,data["checks"],data["queries"]["hybrid"],flush=True)
                if not all(data["checks"].values()):
                    raise ValueError("Review this trial")
        finally:
            meta.update(end=utc(),requests=guard.call_count,drift=meta["inputs"]!=base.inputs()
                        or meta["revision"]!=git("rev-parse","HEAD"))
            save(folder/"manifest.json",meta)
            save(folder/"raw.json",raw)
            save(folder/"summary.json",summary)
            seal(folder)
    verify(folder)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",type=Path)
    args=parser.parse_args()
    verify(args.verify) if args.verify else run()
