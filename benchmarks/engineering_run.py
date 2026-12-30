"""Fixed-input verification of inserted and removed graph nodes."""
import argparse
from contextlib import closing
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
from time import perf_counter_ns

from atlas import links, sandbox, sync, learning
from atlas.contracts import TICKETS
from atlas.context import pack
from atlas.index import Index
from atlas.equivalence import evaluate
from atlas.registry import fingerprint
from examples.dispatch_demo.fanout import demonstrate
from .node_run import specification
from .refactor_run import CASES, DEPS, inventory, probe
from .run import git, save, utc
from .scale_run import DJANGO_HASH, WHEEL_HASH, unpack
from .verify import ROOT, check_files, load, seal, sha

SOURCE="16b5ccfc5e8c27e6c0561af551d2ea32852d7352c67d452ae3e76b4f6b2ca495"
SUITES=("pagination/__init__.py","pagination/models.py","pagination/custom.py","pagination/tests.py",
        "utils_tests/__init__.py","utils_tests/test_inspect.py","utils_tests/test_functional.py")
SIDES=("baseline","candidate","removed")


def suite_result(rows):
    names=[name for name,_ in rows]
    states=[status for _,status in rows]
    return dict(total=len(names),successful=states.count("ok"),skipped=states.count("skipped"),
                passed="ok" in states and set(states)<={"ok","skipped"} and len(set(names))==len(names))


def compare_suites(suites):
    return len(suites)==3 and all(suite_result(s)["passed"] and s==suites[0] for s in suites)


def upstream(directory):
    archive=ROOT/".local/django-5.2.9.tar.gz"
    if sha(archive)!=SOURCE:
        raise ValueError("Wrong source package")
    with tarfile.open(archive,"r:gz") as source:
        for name in SUITES:
            member=source.getmember("django-5.2.9/tests/"+name)
            path=directory/name
            if not member.isfile() or path.exists():
                raise ValueError("Invalid test member")
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(source.extractfile(member).read())


def run_suite(project,tree,expected,folder,test_hash):
    cmd=[sys.executable,"-I","-B","-S","-X","utf8",str(ROOT/"benchmarks/suite_probe.py"),project]
    if project=="django":
        if inventory(folder)!=test_hash:
            raise ValueError("Suite changed")
        cmd.append(str(folder))
        for name,h in DEPS.items():
            wheel=ROOT/".local/probe-deps"/name
            if sha(wheel)!=h:
                raise ValueError("Unexpected dependency")
            cmd.append(str(wheel))
    if inventory(tree)!=expected:
        raise ValueError("Modified source")
    env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR") if k in os.environ}
    env.update(TEMP=str(tree.parent),TMP=str(tree.parent))
    start=perf_counter_ns()
    p=subprocess.run(cmd,cwd=tree,env=env,capture_output=True,timeout=60)
    elapsed=perf_counter_ns()-start
    if p.returncode:
        raise subprocess.CalledProcessError(p.returncode,project,stderr=p.stderr)
    result=json.loads(p.stdout)
    return dict(result,elapsed_ns=elapsed,exit=p.returncode,unchanged=inventory(tree)==expected)


def measure(project,storage,raw):
    raw["stage"]="source"
    spec=specification(project)
    root=ROOT/"examples/tickets"
    tests=storage/"tests"
    expected=TICKETS["snapshot"]
    if project=="django":
        root=storage/"unpacked"
        expected=DJANGO_HASH
        unpack(ROOT/".local/django-5.2.9-py3-none-any.whl",root)
        upstream(tests)
    raw.update(cases=spec["cases"],suite_hash=inventory(tests) if project=="django" else sha(ROOT/"benchmarks/suite_probe.py"))
    with closing(Index(root,storage/"cache")) as index:
        raw["stage"]="index"
        raw["snapshot"]=index.refresh()["snapshot"]
        if raw["snapshot"]!=expected:
            raise ValueError("Source drift")
        raw["stage"]="extract"
        args=(spec["key"],spec["keys"],spec["module"])
        first=sandbox.create(index,*args,sandbox.preview(index,*args)["stamp"])
        raw["stage"]="insert"
        initial=sync.scan(index,first["job"])
        def generate(view,action):
            values=(index,view["job"],view["stamp"],spec["key"],2,action)
            plan=links.propose(*values)
            if plan["blocked"]:
                raise ValueError("Blocked")
            return links.apply(*values,plan["stamp"])
        added=generate(initial,"insert")
        active=sync.scan(index,added["job"])
        site,=active["links"]
        raw["edge"]={k:site[k] for k in ("name","kind","source","target","order")}
        raw["stage"]="learn"
        lesson,=learning.history(index)
        # These are fresh, private test stores. Never publish to the user's working memory.
        def recalled():
            return len(pack(index,spec["key"])["skills"])
        recalls=[recalled()]
        learning.decide(index,lesson["id"],lesson["stamp"],"enable")
        recalls.append(recalled())
        enabled,=learning.history(index)
        learning.decide(index,enabled["id"],enabled["stamp"],"withdraw")
        recalls.append(recalled())
        raw["lesson"]=dict(tested=lesson["tested"],recalls=recalls,scope=lesson["scope"])
        raw["stage"]="remove"
        removed=generate(active,"remove")
        final=sync.scan(index,removed["job"])
        raw["graphs"]=[dict(hash=fingerprint(data["nodes"]),links=len(data["links"]),
                            clean=not data["dirty"] and not data["blocked"]) for data in (initial,active,final)]
        raw["generations"]=[dict(hashes=g["hashes"],patch=sha(Path(g["directory"])/"change.diff"),
                                 mapping=g["mapping"]) for g in (first,added,removed)]
        print(project,[Path(g["directory"]).name for g in (first,added,removed)],flush=True)
        raw["suites"]={}
        for side,generation in zip(SIDES,(first,added,removed)):
            label="baseline" if side=="baseline" else "candidate"
            tree=Path(generation["directory"])/label
            h=generation["hashes"][label]
            options=dict(spec,links=generation["links"],mapping=generation["mapping"] if side!="baseline" else {})
            raw["stage"]=side+"-probe"
            raw[side]=probe(project,options,tree,h)
            raw["stage"]=side+"-suite"
            raw["suites"][side]=run_suite(project,tree,h,tests,raw["suite_hash"])
            print(side,suite_result(raw["suites"][side]["rows"]),flush=True)
        raw["source_after"]=index.refresh()["snapshot"]
        if project=="tickets":
            raw["stage"]="subgraphs"
            raw["dynamic"]=demonstrate(storage/"fanout.sqlite")
        raw.pop("stage")


def expected_suite(project,rows):
    # Pinned case IDs from the fixed upstream and in-repo suites. One Python-version skip is allowed.
    ids={"tickets":"b0eb7a004cd9585b872121758e8a59be524c874810af70780de005aebd00a8f7",
         "django":"850c779037f8562d7dc30dfcdd7e17a6f155e286bcd1a8c7c70bb51b47be9eb9"}
    allowed="utils_tests.test_inspect.TestInspectMethods.test_func_accepts_kwargs_deferred_annotations"
    return (fingerprint(sorted(name for name,_ in rows))==ids[project] and
            all(status=="ok" or (status=="skipped" and name==allowed) for name,status in rows))


def recovered(run):
    from examples.dispatch_demo.fanout import digest
    paused,done=run["paused"],run["final"]
    branch="0.1.0"
    siblings={"0.0","0.1.1","0.2"}
    expected=siblings|{branch,"0.1","0"}
    if not (paused["status"]=="paused" and done["status"]=="completed"
            and paused["id"]==done["id"] and paused["version"]==done["version"]
            and paused["plan"]==done["plan"] and done["fingerprint"]==paused["fingerprint"]==digest(done["plan"])
            and expected==set(done["plan"]["steps"])==set(paused["steps"])==set(done["steps"])):
        return False
    before,after=paused["steps"],done["steps"]
    prefix=paused["events"]
    events=done["events"]
    attempts=[(e["event"],e["node"],e.get("attempt")) for e in events]
    return (before[branch]["status"]=="failed" and before[branch].get("error")=="TimeoutError"
            and all(before[k]["status"]=="done" and before[k]==after[k] for k in siblings)
            and all(before[k]["status"]=="pending" for k in ("0","0.1"))
            and all(s["status"]=="done" and s["attempt"]==(2 if k==branch else 1) for k,s in after.items())
            and done["output"]==after["0"]["result"]==18 and after["0"]["inputs"]==[2,8,8]
            and after["0.1"]["inputs"]==[4,4] and after[branch]["result"]==4
            and len(prefix)==4 and events[:4]==prefix
            and attempts==[("done","0.0",1),("failed",branch,1),("done","0.1.1",1),("done","0.2",1),
                           ("retry",branch,None),("done",branch,2),("done","0.1",1),("done","0",1)]
            and events[4].get("actor")=="operator"
            and all(e.get("key")==done["id"]+"/"+e["node"] for e in events if e["event"]!="retry"))


def summarize(project,raw):
    if "error" in raw:
        return dict(status="failed",error=raw["error"])
    original=raw["baseline"]
    cases=specification(project)["cases"]
    added=evaluate(cases,original,raw["candidate"])
    removed=evaluate(cases,original,raw["removed"])
    snapshots=[g["hashes"] for g in raw["generations"]]
    expected=TICKETS["snapshot"] if project=="tickets" else DJANGO_HASH
    target="actions.py::approve_ticket" if project=="tickets" else "django/core/paginator.py::Paginator.page"
    edge=raw["edge"]
    # Expected reachability comes from fixture inputs and the unchanged public call sequence.
    expected_hits=[[edge["name"]] if (target in row["trace"] and edge["source"] in row["trace"]) else []
                   for row in original["rows"]]
    graphs=raw["graphs"]
    suites=[raw["suites"][s] for s in SIDES]
    checks=dict(source=raw["snapshot"]==raw["source_after"]==expected and
                all(snap["baseline"]==expected for snap in snapshots),
                isolate=snapshots[0]==snapshots[2] and len({expected,snapshots[0]["candidate"],snapshots[1]["candidate"]})==3,
                graph=[g["links"] for g in graphs]==[0,1,0] and all(g["clean"] for g in graphs)
                      and len({g["hash"] for g in graphs})==1,
                playbook=raw["lesson"]==dict(scope="read-only",tested=True,recalls=[0,1,0]),
                inputs=cases==raw["cases"] and sorted(original["api"])==sorted(specification(project)["keys"]),
                behavior=added["status"]==removed["status"]=="matched",
                forwarding=edge["source"]==specification(project)["key"] and edge["target"]==target
                    and edge["order"]==2 and any(expected_hits) and expected_hits==raw["candidate"]["forwarding"]
                    and original["forwarding"]==raw["removed"]["forwarding"]==[[] for _ in cases],
                suites=expected_suite(project,suites[0]["rows"]) and compare_suites([s["rows"] for s in suites]) and
                       all(s["ok"] and s["unchanged"] and not s["exit"] and s["ran"]==len(s["rows"]) for s in suites))
    if project=="tickets":
        checks["fanout"]=recovered(raw["dynamic"])
    return dict(status="matched" if all(checks.values()) else "failed",checks=checks,total=len(cases),
                inserted=added["matched"],removed=removed["matched"],forwarded=sum(map(len,raw["candidate"]["forwarding"])),
                suites=[suite_result(s["rows"]) for s in suites])


def verify(folder):
    check_files(folder)
    meta=load(folder/"manifest.json")
    project=meta["project"]
    raw=load(folder/"raw.json")
    if (project not in ("django","tickets") or meta["format"]!="engineering/1" or meta["dirty"]
           or meta["cases"]!=sha(CASES) or (project=="django" and
           (meta["sdist"]!=SOURCE or meta["wheel"]!=WHEEL_HASH or meta["deps"]!=DEPS))):
        raise ValueError("Unexpected measurement configuration")
    if "error" not in raw:
        suite_hash=("5feabd510dcd746f6440bbc8c74518f0a1dafc7e277db1c58dd8512bd57f12ff" if project=="django"
                    else meta["inputs"]["benchmarks/suite_probe.py"])
        if raw["suite_hash"]!=suite_hash or len(raw["suites"]["baseline"]["rows"])!=(62 if project=="django" else 6):
            raise ValueError("Unexpected suite")
    stats=summarize(project,raw)
    if stats!=load(folder/"summary.json"):
        raise ValueError("Cannot reproduce summary")
    print(folder.name,stats)
    if stats["status"]!="matched":
        raise ValueError("Retained failure")


def run(project):
    if git("status","--porcelain"):
        raise ValueError("Clean checkout required")
    name=datetime.now(timezone.utc).strftime("engineering-"+project+"-%Y%m%dT%H%M%SZ")
    output=ROOT/"benchmarks/runs"/name
    storage=ROOT/".local"/name
    output.mkdir(parents=True)
    storage.mkdir(parents=True)
    meta=dict(format="engineering/1",revision=git("rev-parse","HEAD"),project=project,cases=sha(CASES),
              start=utc(),python=sys.version,platform=platform.system(),clock="perf_counter_ns",
              inputs={p:sha(ROOT/p) for p in git("ls-files","atlas","tests","examples","benchmarks").splitlines()})
    if project=="django":
        meta.update(wheel=WHEEL_HASH,sdist=SOURCE,deps=DEPS)
    save(output/"manifest.json",meta)
    raw={}
    try:
        measure(project,storage,raw)
        result=summarize(project,raw)
    except (Exception,KeyboardInterrupt) as exc:
        raw["error"]=dict(stage=raw.pop("stage","comparison"),type=type(exc).__name__)
        if hasattr(exc,"returncode"):
            raw["error"]["exit"]=exc.returncode
        result=summarize(project,raw)
        raise
    finally:
        save(output/"raw.json",raw)
        save(output/"summary.json",result)
        meta.update(end=utc(),dirty=bool(git("status","--porcelain","--untracked-files=no")
                                         or git("rev-parse","HEAD")!=meta["revision"]))
        save(output/"manifest.json",meta)
        seal(output)
    verify(output)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",type=Path)
    parser.add_argument("--project",choices=("tickets","django"),default="tickets")
    args=parser.parse_args()
    if args.verify:
        verify(args.verify)
    else:
        run(args.project)
