"""From question to checked copies. Only pinned public fixtures have an executor."""
import argparse
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
import platform
import sys
import sysconfig
from time import perf_counter_ns

from atlas import boundary,cycle,memory,team
from atlas.index import Index
from atlas.providers import Session,CHAT
from atlas.registry import fingerprint
from atlas.search import search
from examples.dispatch_demo.tree_lab import TreeLab
from .engineering_run import expected_suite,run_suite,suite_result,upstream,SOURCE
from .lab_run import LABELS,LABEL_HASH,SPEC_HASH,PROJECTS,SIDES,scores
from .node_run import specification
from .refactor_run import CASES,DEPS,inventory,probe
from .run import git,save,utc
from .scale_run import WHEEL_HASH,Quota,unpack
from .verify import ROOT,MODES,load,sha,seal,check_files

QUESTIONS=ROOT/"benchmarks/cycle_cases.json"
INPUTS={QUESTIONS:"7c19cd00bd878f3f61b318d406157ce7cf77122edb7b35c7dcf48525c864f3c7",
        CASES:SPEC_HASH,LABELS:LABEL_HASH}
METHODS=(*MODES,"bilingual")


def scope(project,found):
    expected=specification(project)
    target=set(expected["keys"])
    actual={m["id"] for m in found["members"]}
    correct=len(target & actual)
    entry=found["key"]==expected["key"]
    return dict(entry=entry,precision=correct/max(1,len(actual)),recall=correct/len(target),
                missing=sorted(target-actual),extra=sorted(actual-target),
                exact=entry and target==actual and not found["truncated"] and len(found["members"])==len(actual))


def study(labels,storage):
    storage.mkdir()
    for name,h in labels["files"].items():
        source=Path(sysconfig.get_path("stdlib"))/name
        data=source.read_bytes()
        (storage/name).write_bytes(data)
        if sha(storage/name)!=h:
            raise ValueError("Pinned CPython files required")
    with closing(Index(storage,storage.parent/"cache")) as index:
        stats=index.refresh()
        rows={mode:[] for mode in METHODS}
        unindexed=[]
        for query,expected in labels["holdout"]:
            try:
                index.node(expected)
            except KeyError:
                unindexed.append(expected)
            for mode in METHODS:
                start=perf_counter_ns()
                ids=[hit["id"] for hit in search(index,query,mode,5)]
                rows[mode].append(dict(query=query,ids=ids,ns=perf_counter_ns()-start))
        return dict(snapshot=stats["snapshot"],nodes=stats["nodes"],rank=rows,unindexed=unindexed)


def tree_trial(path):
    data=[1,[2,3,[5,4]]]
    with closing(TreeLab(path)) as app:
        start=app.launch(data,app.preview(data)["stamp"],"0.1.0")
        paused=app.change(start["id"],start["stamp"],"play")
    with closing(TreeLab(path)) as app:
        resumed=app.change(start["id"],paused["stamp"],"retry","0.1.0")
        done=app.change(start["id"],resumed["stamp"],"play")
        history=app.frame(start["id"],len(paused["events"]))
        return dict(data=data,events=done["events"],steps=done["steps"],output=done["output"],
                    statuses=[paused["status"],done["status"]],replay=history["steps"]["0.1.0"]["status"],
                    stable=app.state(start["id"])==done)


def measure(project,index,storage,item,online,quota,*,collaborate=False):
    stats=index.refresh()
    if stats["snapshot"]!=PROJECTS[project] or any(sha(p)!=h for p,h in INPUTS.items()):
        raise ValueError("Input drift")
    question=load(QUESTIONS)[project]
    start=perf_counter_ns()
    found=boundary.discover(index,question)
    item.update(snapshot=stats["snapshot"],files=stats["files"],nodes=stats["nodes"],
                discovery=found,discovery_ns=perf_counter_ns()-start)
    # Ground truth is consulted only after discovery. An over-broad result never leaves the machine.
    if not scope(project,found)["exact"]:
        raise ValueError("Review detected scope")
    session=Session(index,quota if project=="django" else [1]) if online else None
    index.online=online
    controller=team if collaborate else cycle
    try:
        proposal=controller.propose(index,found,session)
    finally:
        index.online=False
        item["model"]=session.records if session else []
    item["mode"]=proposal["mode"]
    if not proposal["plan"]:
        raise ValueError("No accepted proposal")
    item["selected"]=proposal["plan"]["keys"]
    item["advice"]=fingerprint([proposal["reason"],proposal["checks"]])
    spec=specification(project)
    tests=storage/"tests"
    item["suite_hash"]=inventory(tests) if project=="django" else sha(ROOT/"benchmarks/suite_probe.py")
    journal=item["cycle"]={}

    def inspect(job):
        if job["hashes"]["baseline"]!=PROJECTS[project] or not set(job["keys"])<=set(spec["keys"]):
            raise ValueError("Unexpected target")
        report=dict(cases=spec["cases"],suites={},patch=sha(Path(job["directory"])/"change.diff"))
        journal["attempts"][-1]["observations"]=report
        for side in SIDES:
            tree=Path(job["directory"])/side
            config=dict(spec,mapping=job["mapping"] if side=="candidate" else {})
            expected=job["hashes"][side]
            report["stage"]=side+"-probe"
            report[side]=probe(project,config,tree,expected)
            report["stage"]=side+"-suite"
            report["suites"][side]=run_suite(project,tree,expected,tests,item["suite_hash"])
        del report["stage"]
        return report

    policy=dict(cases=spec["cases"],expected=lambda rows:expected_suite(project,rows)) if collaborate else {}
    controller.run(index,found,proposal,inspect,journal=journal,**policy)
    final=item["cycle"]["attempts"][-1]
    item.update(final.pop("observations",{}))
    if project=="tickets":
        # Independent rehearsal in the temporary records database. Keep one leaf frozen.
        leaf=next(m["id"] for m in found["members"] if not any(e["source"]==m["id"] for e in found["edges"]))
        record=memory.propose(index,leaf,"保留现有依赖位置","freeze")
        memory.decide(index,record["id"],"confirm")
        item["freeze"]=leaf
        journal=item["rehearsal"]={}
        controller.run(index,found,controller.propose(index,found),inspect,journal=journal,**policy)
        item["tree"]=tree_trial(storage/"tree.sqlite")
    item["after"]=index.refresh()["snapshot"]
    print(project,item["mode"],found["key"],item["cycle"]["status"],flush=True)


def checked(project,step,report):
    spec=specification(project)
    suites=[report["suites"][s] for s in SIDES]
    comparison=cycle.compare(report,step["keys"])
    return (comparison==step["comparison"] and comparison["status"]==step["status"]=="matched"
            and step["hashes"]["baseline"]==PROJECTS[project] and step["hashes"]["candidate"]!=PROJECTS[project]
            and sorted(step["mapping"])==step["keys"] and bool(step["graph"])
            and report["cases"]==spec["cases"] and sorted(report["baseline"]["api"])==sorted(spec["keys"])
            and all(expected_suite(project,s["rows"]) for s in suites))


def assess(project,item,online):
    discovery=item["discovery"]
    coverage=scope(project,discovery)
    records=item["model"]
    expected=specification(project)
    final=item["cycle"]["attempts"][-1]
    suite_hash=("5feabd510dcd746f6440bbc8c74518f0a1dafc7e277db1c58dd8512bd57f12ff"
                if project=="django" else sha(ROOT/"benchmarks/suite_probe.py"))
    checks=dict(scope=coverage["exact"] and discovery["query"]==load(QUESTIONS)[project] and
                discovery["stamp"]==fingerprint({k:v for k,v in discovery.items() if k!="stamp"}),
                source=item["after"]==item["snapshot"]==discovery["snapshot"]==PROJECTS[project],
                model=(len(records)==1 and records[0]["state"]==item["mode"]=="live" and
                       records[0]["model"]==CHAT) if online else not records and item["mode"]=="local",
                extract=item["cycle"]["status"]=="matched" and item["suite_hash"]==suite_hash and
                sorted(expected["keys"])==item["selected"]==final["keys"] and checked(project,final,item))
    if project=="tickets":
        rehearsal=item["rehearsal"]
        blocked,partial=rehearsal["attempts"]
        leaf=item["freeze"]
        checks["feedback"]=(rehearsal["status"]=="partial" and blocked["status"]=="blocked"
            and blocked["retained"]==[leaf] and blocked["keys"]==sorted(expected["keys"])
            and [r["id"] for r in blocked["blocked"]]==[leaf]
            and partial["keys"]==sorted(set(expected["keys"])-{leaf})
            and checked(project,partial,partial["observations"]))
        tree=item["tree"]
        checks["tree"]=(tree["stable"] and tree["replay"]=="failed" and tree["statuses"]==["paused","completed"]
            and tree["output"]==24 and len(tree["steps"])==8
            and all(row["status"]=="done" and row["attempt"]==(2 if k=="0.1.0" else 1)
                    for k,row in tree["steps"].items()))
    return dict(checks=checks,scope=coverage,matched=final.get("comparison",{}).get("matched",0),
                suite=suite_result(item["suites"]["baseline"]["rows"]))


def summarize(raw,online):
    if "error" in raw:
        return dict(status="failed",error=raw["error"])
    projects={p:assess(p,raw[p],online) for p in PROJECTS}
    retrieval={}
    for name,path in (("regression",LABELS),("additional",QUESTIONS)):
        corpus=load(path)
        if raw[name]["snapshot"]!=fingerprint(corpus["files"]):
            raise ValueError("Wrong corpus")
        retrieval[name]={mode:scores(corpus["holdout"],raw[name]["rank"][mode]) for mode in METHODS}
    ok=all(all(v["checks"].values()) for v in projects.values()) and raw["django_requests"]==int(online)
    return dict(status="matched" if ok else "failed",projects=projects,retrieval=retrieval)


def verify(path):
    check_files(path)
    meta=load(path/"manifest.json")
    if (meta["format"]!="cycle/1" or meta["dirty"] or meta["wheel"]!=WHEEL_HASH or meta["sdist"]!=SOURCE
            or meta["deps"]!=DEPS or any(sha(p)!=h or meta["inputs"][p.relative_to(ROOT).as_posix()]!=h
                                         for p,h in INPUTS.items())):
        raise ValueError("Unexpected measurement configuration")
    result=summarize(load(path/"raw.json"),meta["online"])
    if result!=load(path/"summary.json") or result["status"]!="matched":
        raise ValueError("Failed or inconsistent run")
    print(path.name,result["status"],result["retrieval"]["additional"]["bilingual"])


def run(online):
    if git("status","--porcelain"):
        raise ValueError("Clean checkout required")
    name=datetime.now(timezone.utc).strftime("cycle-%Y%m%dT%H%M%SZ")
    out=ROOT/"benchmarks/runs"/name
    storage=ROOT/".local"/name
    out.mkdir(parents=True)
    storage.mkdir(parents=True)
    meta=dict(format="cycle/1",revision=git("rev-parse","HEAD"),start=utc(),online=online,
              python=sys.version,platform=platform.system(),wheel=WHEEL_HASH,sdist=SOURCE,deps=DEPS,
              inputs={p:sha(ROOT/p) for p in git("ls-files","atlas","examples","tests","benchmarks").splitlines()})
    save(out/"manifest.json",meta)
    raw={}
    quota=Quota(out.parent) if online else None
    print(name,flush=True)
    try:
        for project in PROJECTS:
            stage=project
            root=ROOT/"examples/tickets"
            if project=="django":
                root=storage/"django"
                unpack(ROOT/".local/django-5.2.9-py3-none-any.whl",root)
                upstream(storage/"tests")
            raw[project]={}
            with closing(Index(root,storage/"cache")) as index:
                measure(project,index,storage,raw[project],online,quota)
            if not all(assess(project,raw[project],online)["checks"].values()):
                raise ValueError("Failed checks")
        stage="retrieval"
        raw["regression"]=study(load(LABELS),storage/"regression")
        raw["additional"]=study(load(QUESTIONS),storage/"additional")
        raw["django_requests"]=quota.used if quota else 0
        result=summarize(raw,online)
    except (Exception,KeyboardInterrupt) as exc:
        raw.update(error=dict(stage=stage,type=type(exc).__name__),django_requests=quota.used if quota else 0)
        if hasattr(exc,"returncode"):
            raw["error"]["exit"]=exc.returncode
        result=summarize(raw,online)
        raise
    finally:
        save(out/"raw.json",raw)
        save(out/"summary.json",result)
        meta.update(end=utc(),dirty=bool(git("status","--porcelain","--untracked-files=no")
                                        or git("rev-parse","HEAD")!=meta["revision"]))
        save(out/"manifest.json",meta)
        seal(out)
    verify(out)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--online",action="store_true")
    parser.add_argument("--verify",type=Path)
    options=parser.parse_args()
    if options.verify:
        verify(options.verify)
    else:
        run(options.online)
