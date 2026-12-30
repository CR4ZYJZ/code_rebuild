"""Fixed offline retrieval and transfer pilot with optional scoped DeepSeek plans."""
import argparse
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
import platform
import sys
import sysconfig
from time import perf_counter_ns

from atlas import agent,exchange,learning,links,sandbox,sync
from atlas.context import pack
from atlas.contracts import TICKETS
from atlas.equivalence import evaluate
from atlas.index import Index
from atlas.providers import Session,CHAT
from atlas.registry import fingerprint
from atlas.search import search
from examples.dispatch_demo.business import Studio
from .engineering_run import expected_suite,run_suite,suite_result,upstream,SOURCE
from .node_run import specification
from .refactor_run import CASES,DEPS,inventory,probe
from .run import git,save,utc
from .scale_run import DJANGO_HASH,WHEEL_HASH,Quota,unpack
from .verify import ROOT,MODES,load,sha,seal,check_files

LABELS=ROOT/"benchmarks/transfer_cases.json"
LABEL_HASH="9b2222867c79fd41e395325f64f1fa2183347fc2403ee43df76bc11160ca22a0"
SPEC_HASH="7469f67525fad6e6aeac95e8bd99d2cc6d203017f9a5243eae3bb87fb497df25"
PROJECTS={"tickets":TICKETS["snapshot"],"django":DJANGO_HASH}
GOALS={"tickets":"工单审核流程。请将所列审核入口与关联实现一起提取为功能包，保留每个原入口及行为。",
       "django":"Paginator.get_page 遇到超出范围的页码怎么办？请把所列分页函数一起提取为功能包，保持原行为。"}
SIDES=("baseline","candidate")


def validate_selection(project,keys):
    allowed=specification(project)["keys"]
    return (sha(CASES)==SPEC_HASH and len(set(keys))==len(keys) and set(keys)==set(allowed)
            and specification(project)["key"] in keys and len(allowed)<=(4 if project=="django" else 8))


def scores(labels,rows):
    if len(labels)!=len(rows) or not labels:
        raise ValueError("Incomplete run")
    ranks=[]
    for (query,expected),row in zip(labels,rows):
        ids=row["ids"]
        if query!=row["query"] or len(ids)>5 or len(set(ids))!=len(ids) or row["ns"]<0:
            raise ValueError("Bad ranking")
        ranks.append(ids.index(expected)+1 if expected in ids else 0)
    return dict(n=len(rows),top1=ranks.count(1),top5=sum(bool(r) for r in ranks),
                mrr5=sum(1/r for r in ranks if r)/len(rows))


def rank(index,labels):
    rows={mode:[] for mode in MODES}
    for query,expected in labels:
        index.node(expected)
        for mode in MODES:
            start=perf_counter_ns()
            ids=[row["id"] for row in search(index,query,mode,5)]
            rows[mode].append(dict(query=query,ids=ids,ns=perf_counter_ns()-start))
    return rows


def verify_transfer(rows,number):
    return ([r["transfers"] for r in rows]==[[],[number],[]] and
            all(0<r["used"]<=r["budget"] and r["private"] is False for r in rows))


def share(index):
    # A separate, static call-site forwarding rehearsal in an isolated sample copy.
    spec=specification("tickets")
    args=(index,spec["key"],spec["keys"],spec["module"])
    job=sandbox.create(*args,sandbox.preview(*args)["stamp"])
    graph=sync.scan(index,job["job"])
    site=(index,job["job"],graph["stamp"],spec["key"],2,"insert")
    links.apply(*site,links.propose(*site)["stamp"])
    draft,=learning.history(index)
    learning.decide(index,draft["id"],draft["stamp"],"enable")
    item,=learning.history(index)
    return exchange.publish(index,item["id"],item["stamp"])


def transfer(source,index,key,release):
    def observation():
        p=pack(index,key,budget=2400)
        return dict(used=p["used"],budget=p["budget"],transfers=p["transfers"],
                    private=any(w in p["text"] for w in ("review_ticket","approve_ticket","review.py::")),
                    digest=fingerprint(p["text"]))
    before=observation()
    entry,=exchange.catalog(index,key)
    exchange.decide(index,key,entry["id"],entry["stamp"],"adopt")
    during=observation()
    item,=learning.history(source)
    learning.decide(source,item["id"],item["stamp"],"withdraw")
    return dict(release=release,rows=[before,during,observation()])


def quote(path):
    with closing(Studio(path)) as app:
        state=app.start([10000,20000,3000],1,0)
        first=app.change(state["id"],1,"insert","operator","sum","coupon")
        failed=app.run(first["id"])
    with closing(Studio(path)) as app:
        key=first["id"]
        app.change(key,failed["revision"],"retry","operator")
        waiting=app.run(key)
        app.change(key,waiting["revision"],"approve","reviewer")
        result=app.run(key)
        return dict(status=[failed["status"],waiting["status"],result["status"]],
                    cents=result["value"],attempts=[r["attempt"] for r in result["lines"]],
                    events=result["events"],route=result["route"],template=app.template())


def extract(project,index,storage,tests,raw,online,quota):
    spec=specification(project)
    if not validate_selection(project,spec["keys"]) or index.stats["snapshot"]!=PROJECTS[project]:
        raise ValueError("Unapproved source or selection")
    raw.update(goal=GOALS[project],cases=spec["cases"],allowed=spec["keys"])
    session=Session(index,quota if project=="django" else [1]) if online else None
    index.online=online
    start=perf_counter_ns()
    try:
        view=agent.plan(index,spec["key"],raw["goal"],session,spec["keys"])
    finally:
        index.online=False
        raw.update(model=session.records if session else [],plan_ns=perf_counter_ns()-start)
    plan=view["plan"]
    raw["mode"]=view["mode"]
    raw["selected"]=plan["keys"] if plan else []
    if not plan or plan["blocked"] or not validate_selection(project,plan["keys"]):
        raise ValueError("No verified plan")
    raw.update(module=plan["module"],stamp=plan["stamp"],
               rationale_hash=fingerprint([view["reason"],view["checks"]]))
    job=sandbox.create(index,plan["key"],plan["keys"],plan["module"],plan["stamp"])
    scan=sync.scan(index,job["job"])
    raw.update(hashes=job["hashes"],mapping=job["mapping"],patch=sha(Path(job["directory"])/"change.diff"),
               clean=not scan["blocked"] and not scan["dirty"],suites={},
               suite_hash=inventory(tests) if project=="django" else sha(ROOT/"benchmarks/suite_probe.py"))
    for side in SIDES:
        tree=Path(job["directory"])/side
        expected=job["hashes"][side]
        config=dict(spec,mapping=job["mapping"] if side=="candidate" else {})
        raw[side]=probe(project,config,tree,expected)
        raw["suites"][side]=run_suite(project,tree,expected,tests,raw["suite_hash"])
    raw["after"]=index.refresh()["snapshot"]
    print(project,raw["mode"],len(raw["selected"]),len(raw["cases"]),flush=True)


def measure(storage,raw,online,quota):
    labels=load(LABELS)
    tests=storage/"tests"
    cache=storage/"cache"
    with closing(Index(ROOT/"examples/tickets",cache)) as source:
        for project,expected in PROJECTS.items():
            raw["stage"]=project
            if project=="django":
                root=storage/"django"
                unpack(ROOT/".local/django-5.2.9-py3-none-any.whl",root)
                upstream(tests)
            with closing(Index(root,cache) if project=="django" else Index(source.root,cache)) as index:
                stats=index.refresh()
                if stats["snapshot"]!=expected:
                    raise ValueError("Source drift")
                item=raw[project]=dict(snapshot=stats["snapshot"],nodes=stats["nodes"],files=stats["files"])
                item["rank"]=rank(index,labels[project])
                if project=="django":
                    raw["transfer"]=transfer(source,index,specification(project)["key"],release)
                extract(project,index,storage,tests,item,online,quota)
                if not all(assess(project,item,online)["checks"].values()):
                    raise ValueError("Failed project gate")
                if project=="tickets":
                    raw["quote"]=quote(storage/"quote.sqlite")
                    source.refresh()
                    release=share(source)
    raw["stage"]="holdout"
    root=storage/"stdlib"
    root.mkdir()
    for file,expected in labels["files"].items():
        p=Path(sysconfig.get_path("stdlib"))/file
        if sha(p)!=expected:
            raise ValueError("Holdout requires pinned CPython files")
        (root/file).write_bytes(p.read_bytes())
    with closing(Index(root,cache)) as index:
        stats=index.refresh()
        raw["holdout"]=dict(snapshot=stats["snapshot"],nodes=stats["nodes"],rank=rank(index,labels["holdout"]))
    raw.pop("stage")


def assess(project,item,online):
    spec=specification(project)
    result=evaluate(spec["cases"],item["baseline"],item["candidate"])
    suites=[item["suites"][s] for s in SIDES]
    suite_hash=("5feabd510dcd746f6440bbc8c74518f0a1dafc7e277db1c58dd8512bd57f12ff" if project=="django"
                else sha(ROOT/"benchmarks/suite_probe.py"))
    records=item["model"]
    model_ok=(len(records)==1 and records[0]["model"]==CHAT and
              records[0]["state"]==item["mode"]=="live") if online else not records and item["mode"]=="local"
    checks=dict(source=item["snapshot"]==item["after"]==item["hashes"]["baseline"]==PROJECTS[project],
                plan=model_ok and item["goal"]==GOALS[project] and spec["keys"]==item["allowed"]
                  and validate_selection(project,item["selected"]) and sorted(item["mapping"])==item["selected"],
                graph=item["clean"] and item["hashes"]["candidate"]!=item["snapshot"],
                behavior=result["status"]=="matched" and spec["cases"]==item["cases"]
                  and sorted(item["baseline"]["api"])==sorted(spec["keys"]),
                suites=item["suite_hash"]==suite_hash and expected_suite(project,suites[0]["rows"])
                  and suites[0]["rows"]==suites[1]["rows"] and all(s["ok"] and s["unchanged"] and not s["exit"]
                  and s["ran"]==len(s["rows"]) and suite_result(s["rows"])["passed"] for s in suites))
    return dict(checks=checks,mode=item["mode"],selected=len(item["selected"]),matched=result["matched"],
                total=result["total"],suite=suite_result(suites[0]["rows"]))


def summarize(raw,online):
    if "error" in raw:
        return dict(status="failed",error=raw["error"])
    labels=load(LABELS)
    projects={p:assess(p,raw[p],online) for p in PROJECTS}
    ranking={p:{m:scores(labels[p],raw[p]["rank"][m]) for m in MODES} for p in (*PROJECTS,"holdout")}
    transfer=raw["transfer"]
    q=raw["quote"]
    checks=dict(transfer=verify_transfer(transfer["rows"],transfer["release"]["id"]),
                projects=all(all(p["checks"].values()) for p in projects.values()),
                budget=raw["django_requests"]==int(online),
                holdout=raw["holdout"]["snapshot"]==fingerprint(labels["files"]),
                quote=q["status"]==["failed","waiting","completed"] and q["attempts"]==[2,1,1]
                  and q["cents"]==30800 and "coupon" not in q["template"]["route"])
    return dict(status="matched" if all(checks.values()) else "failed",checks=checks,
                projects=projects,retrieval=ranking)


def verify(folder):
    check_files(folder)
    meta=load(folder/"manifest.json")
    if (meta["format"]!="lab/1" or meta["dirty"] or meta["labels"]!=sha(LABELS) or sha(LABELS)!=LABEL_HASH
            or sha(CASES)!=SPEC_HASH or meta["wheel"]!=WHEEL_HASH or meta["sdist"]!=SOURCE or meta["deps"]!=DEPS):
        raise ValueError("Wrong configuration")
    result=summarize(load(folder/"raw.json"),meta["online"])
    if result!=load(folder/"summary.json") or result["status"]!="matched":
        raise ValueError("Failed or inconsistent run")
    print(folder.name,result["status"],result["checks"])


def run(online):
    if git("status","--porcelain") or sha(LABELS)!=LABEL_HASH or sha(CASES)!=SPEC_HASH:
        raise ValueError("Expected clean checkout and pinned inputs")
    name=datetime.now(timezone.utc).strftime("lab-%Y%m%dT%H%M%SZ")
    out=ROOT/"benchmarks/runs"/name
    storage=ROOT/".local"/name
    out.mkdir(parents=True)
    storage.mkdir(parents=True)
    meta=dict(format="lab/1",revision=git("rev-parse","HEAD"),start=utc(),online=online,clock="perf_counter_ns",
              python=sys.version,platform=platform.system(),wheel=WHEEL_HASH,sdist=SOURCE,deps=DEPS,labels=sha(LABELS),
              inputs={p:sha(ROOT/p) for p in git("ls-files","atlas","examples","tests","benchmarks").splitlines()})
    save(out/"manifest.json",meta)
    raw={}
    quota=Quota(out.parent) if online else None
    print(name,flush=True)
    try:
        measure(storage,raw,online,quota)
        raw["django_requests"]=quota.used if quota else 0
        result=summarize(raw,online)
    except (Exception,KeyboardInterrupt) as exc:
        raw.update(error=dict(stage=raw.get("stage","comparison"),type=type(exc).__name__),
                   django_requests=quota.used if quota else 0)
        result=summarize(raw,online)
        raise
    finally:
        save(out/"raw.json",raw)
        save(out/"summary.json",result)
        meta.update(end=utc(),dirty=bool(git("status","--porcelain","--untracked-files=no")
                                         or meta["revision"]!=git("rev-parse","HEAD")))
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
