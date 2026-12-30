"""End-to-end node package, graph round trip and execution on two pinned public fixtures."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import platform
import sys

from atlas import sandbox, sync
from atlas.contracts import TICKETS
from atlas.equivalence import evaluate
from atlas.index import Index
from atlas.registry import fingerprint
from examples.dispatch_demo.__main__ import exercise
from .refactor_run import CASES, DEPS, inventory, probe
from .run import git, save, utc
from .scale_run import DJANGO_HASH, WHEEL_HASH, unpack
from .verify import ROOT, check_files, load, seal, sha


def specification(project):
    spec = load(CASES)[project]
    cases = spec["cases"]
    seen = [c[1:-1] for c in cases]
    def include(*values):
        args = list(values[:-1])
        if args not in seen:
            cases.append(["generated-"+str(len(cases)+1),*values])
            seen.append(args)
    if project=="tickets":
        for decision in ("approve","reject","APPROVE",None):
            for mode in ("normal","role","team","missing_team","missing_roles","missing_history","missing_outbox","prior"):
                expected = "approved" if decision=="approve" else "rejected"
                if mode in ("role","team"):
                    expected = "PermissionError"
                elif mode.startswith("missing_"):
                    expected = "KeyError"
                include(decision,mode,expected)
    else:
        for count in (0,1,4,5,8,9,12,13):
            last = max(1,(count+3)//4)
            for number in sorted({-1,0,1,last-1,last,last+1}):
                for method in ("page","get_page"):
                    expected = number if 1<=number<=last else last if method=="get_page" else "EmptyPage"
                    include(method,number,count,0,True,expected)
    return dict(spec,observe_paths=True)


def measure(project,storage,raw):
    spec = specification(project)
    raw.update(stage="source",cases=spec["cases"])
    expected = TICKETS["snapshot"] if project=="tickets" else DJANGO_HASH
    root = ROOT/"examples/tickets"
    if project=="django":
        root = storage/"unpacked"
        unpack(ROOT/".local/django-5.2.9-py3-none-any.whl",root)
    with closing(Index(root,storage/"cache")) as idx:
        raw["snapshot"] = idx.refresh()["snapshot"]
        if raw["snapshot"]!=expected:
            raise ValueError("Unknown fixture")
        raw["stage"] = "create"
        args = (spec["key"],spec["keys"],spec["module"])
        preview = sandbox.preview(idx,*args)
        if preview["blocked"]:
            raise ValueError(preview["blocked"])
        first = sandbox.create(idx,*args,preview["stamp"])
        job = first["job"]
        initial = sync.scan(idx,job)
        raw["stage"] = "edit"
        target,expr = (("access.py::read_roles","user['roles']") if project=="tickets"
                       else (spec["key"],"self.page(number)"))
        path = Path(first["directory"])/"candidate"/first["mapping"][target].split("::")[0]
        text = path.read_text(encoding="utf8")
        if text.count("return "+expr+"\n")!=1:
            raise ValueError("Unexpected body")
        path.write_bytes(text.replace("return "+expr+"\n","return ("+expr+")\n").encode())
        raw["stage"] = "sync"
        edit = sync.scan(idx,job)
        try:
            sync.plan(idx,job,initial["stamp"],"stale")
        except ValueError:
            raw["conflict_blocked"] = True
        else:
            raw["conflict_blocked"] = False
        accepted = sync.accept(idx,job,edit["stamp"])
        rename = (job,accepted["stamp"],spec["module"]+"_next")
        preview = sync.plan(idx,*rename)
        final = sync.apply(idx,*rename,preview["stamp"])
        folder = Path(final["directory"])
        print("Local copies",folder,flush=True)
        raw["stage"] = "reparse"
        observed = sync.scan(idx,final["job"])
        raw["graph"] = dict(before=fingerprint(initial["nodes"]),after=fingerprint(observed["nodes"]),
            accepted=fingerprint(accepted["nodes"]),revision=accepted["revision"],
            changed=[dict(key=c["key"],fields=c["fields"]) for c in edit["changed"]],
            uids={k:v["uid"] for k,v in initial["nodes"].items()},
            actual={k:v["uid"] for k,v in observed["nodes"].items()},
            edges=[[k,c["order"],c["target"]] for k,v in observed["nodes"].items()
                   for c in v["calls"] if c["target"]],
            clean=not observed["dirty"] and not observed["blocked"])
        raw.update(mapping=final["mapping"],hashes=final["hashes"],patch=sha(folder/"change.diff"),
                   parent_hashes=first["hashes"],edited=inventory(Path(first["directory"])/"candidate"))
        for side in ("baseline","candidate"):
            raw["stage"] = side
            settings = dict(spec,mapping=final["mapping"]) if side=="candidate" else spec
            raw[side] = probe(project,settings,folder/side,final["hashes"][side])
        raw["source_after"] = idx.refresh()["snapshot"]
    if project=="tickets":
        raw["stage"] = "demo"
        raw["demo"] = exercise(storage/"demo.sqlite")
    raw.pop("stage")


def demo_ok(records):
    a,b = records
    events = [r["event"] for r in a["events"]]
    return (events==["started","attempt","completed","inserted","removed","inserted","inserted","attempt",
                     "logged","completed","attempt","waiting","approved","attempt","retry_scheduled","attempt",
                     "failed","retried","attempt","completed"]
            and [r["event"] for r in b["events"]]==["started","attempt","completed","attempt","completed"]
            and all(s["state"]["status"]=="completed" and s["state"]["value"]==7 for s in records)
            and a["state"]["attempts"]=={"double":1,"log":1,"human":1,"finish":3}
            and b["state"]["route"]==["double","finish"])


def summarize(project,raw):
    if "error" in raw:
        return dict(status="failed",error=raw["error"])
    spec = specification(project)
    g = raw["graph"]
    expected = TICKETS["snapshot"] if project=="tickets" else DJANGO_HASH
    checks = dict(cases=raw["cases"]==spec["cases"],source=raw["snapshot"]==raw["source_after"]==
        raw["hashes"]["baseline"]==raw["parent_hashes"]["baseline"]==expected,
        copies=len({expected,raw["edited"],raw["hashes"]["candidate"],raw["parent_hashes"]["candidate"]})==4,
        conflict=raw["conflict_blocked"],stable=g["uids"]==g["actual"] and len(set(g["uids"].values()))==len(spec["keys"]),
        selected=sorted(spec["keys"])==sorted(g["actual"])==sorted(raw["mapping"])==sorted(raw["baseline"]["api"]),
        roundtrip=(g["before"]!=g["accepted"]==g["after"] and g["revision"]==2 and g["clean"]
                   and len(g["changed"])==1 and g["changed"][0]["fields"]==["source"]))
    if project=="tickets":
        checks["demo"] = demo_ok(raw["demo"])
    result = evaluate(raw["cases"],raw["baseline"],raw["candidate"])
    result.update(checks=checks,generated=len(raw["cases"])-len(load(CASES)[project]["cases"]),
                  paths=len({tuple(row["branches"]) for row in raw["baseline"]["rows"]}))
    return result


def verify(folder):
    check_files(folder)
    meta = load(folder/"manifest.json")
    if meta["format"]!="conformance/1" or meta["dirty"] or meta["cases"]!=sha(CASES):
        raise ValueError("Unexpected revision")
    result = summarize(meta["project"],load(folder/"raw.json"))
    if result!=load(folder/"summary.json"):
        raise ValueError("Summary drift")
    print(folder.name,result)
    if result["status"]!="matched" or not all(result["checks"].values()):
        raise ValueError("Retained failure")


def run(project):
    if git("status","--porcelain"):
        raise ValueError("Clean working tree required")
    name = datetime.now(timezone.utc).strftime("nodes-"+project+"-%Y%m%dT%H%M%SZ")
    output = ROOT/"benchmarks/runs"/name
    storage = ROOT/".local"/name
    output.mkdir(parents=True)
    storage.mkdir(parents=True)
    meta = dict(format="conformance/1",revision=git("rev-parse","HEAD"),project=project,cases=sha(CASES),
                start=utc(),python=sys.version,platform=platform.system(),deps=DEPS if project=="django" else {},
                wheel=WHEEL_HASH if project=="django" else None,clock="perf_counter_ns",
                inputs={p:sha(ROOT/p) for p in git("ls-files","atlas","tests","examples","benchmarks").splitlines()})
    save(output/"manifest.json",meta)
    raw = {}
    try:
        measure(project,storage,raw)
        result = summarize(project,raw)
    except (Exception,KeyboardInterrupt) as exc:
        raw["error"]=dict(stage=raw.pop("stage","compare"),type=type(exc).__name__)
        if hasattr(exc,"returncode"):
            raw["error"]["exit"]=exc.returncode
        result = summarize(project,raw)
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify",type=Path)
    parser.add_argument("--project",choices=("tickets","django"),default="tickets")
    args = parser.parse_args()
    if args.verify:
        verify(args.verify)
    else:
        run(args.project)
