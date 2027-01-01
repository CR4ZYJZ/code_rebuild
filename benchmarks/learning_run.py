"""Offline reproduction of semantic discovery, scripted review and two-way maintenance."""
import argparse
from contextlib import closing
from datetime import datetime,timezone
import gzip
import json
from pathlib import Path
import platform
import shutil
import sys
from unittest.mock import patch
import zipfile

from atlas import architecture,boundary,curation,cycle,insight,sync
from atlas.index import Index
from atlas.contracts import TICKETS
from atlas.providers import CHAT
from atlas.parser import extract
from atlas.registry import fingerprint
from atlas.search import search
from .cycle_run import QUESTIONS
from .engineering_run import expected_suite,run_suite,suite_result,upstream,SOURCE
from .lab_run import scores,PROJECTS,SIDES
from .map_run import BLIND,LOCKS
from .node_run import specification
from .refactor_run import DEPS,inventory,probe
from .run import git,save,timed,utc
from .scale_run import WHEEL_HASH,unpack
from .verify import ROOT,load,sha,seal,check_files

CLICK=ROOT/"benchmarks/holdout_click.json"
INPUTS={**LOCKS,CLICK:"5281b562ea1efc4ce1b97012e22c6bf90e3ee18a13f908cf27c2adfd7706dfac"}
ALIASES={"tickets":"受理中心","django":"翻页兜底处理"}


def verify_partition(stats,data,ids):
    groups=data["groups"]
    keys=[key for g in groups for key in g["keys"]]
    names={g["id"] for g in groups}
    if (len(set(keys))!=len(keys) or sorted(keys)!=sorted(ids) or len(keys)!=stats["functions"]
            or len(names)!=len(groups) or any(g["internal"]<0 or not g["keys"] for g in groups)
            or any(e["source"] not in names or e["target"] not in names or e["source"]==e["target"]
                   or e["count"]<=0 for e in data["edges"])
            or sum(g["internal"] for g in groups)+sum(e["count"] for e in data["edges"])!=stats["calls"]):
        raise ValueError("Inconsistent business projection")


def export(index,record,name):
    current=insight.catalog(index)
    data=insight.export(index,current["stamp"])
    record[name]=dict(groups=[{k:g[k] for k in ("id","keys","internal","kind")} for g in data["groups"]],
                      edges=data["edges"])
    return current


def review_group(index,project,item):
    spec=specification(project)
    alias=ALIASES[project]
    found=insight.understand(index,query=load(QUESTIONS)[project])
    item["discovery"]=dict(key=found["key"],members=[n["id"] for n in found["functions"]],
        bounded=found["bounded"],suggestions=found["suggestions"],writes=found["writes"],edges=found["edges"])
    if (found["key"]!=spec["key"] or set(item["discovery"]["members"])!=set(spec["keys"]) or found["bounded"]):
        raise ValueError("Review unexpected discovery before extraction")
    # Ground truth checked after inference. Scripted reviewer labels are local only.
    proposed=curation.preview(index,stamp=found["stamp"],action="assign",label=alias,entry=found["key"],
        keys=item["discovery"]["members"],reason="固定实验脚本确认已核对的函数选区")
    approved=curation.apply(index,**proposed["input"],preview=proposed["preview"])
    item["review"]=approved["history"][0]
    return approved


def paired(index,project,storage,item,layout="keep",parts=None,first=None):
    spec=specification(project)
    stamp=curation.read(index)["stamp"]
    args=(index,1,stamp,spec["module"])
    if first is None:
        plan=curation.package(*args,parts=parts)
        first=curation.package(*args,plan["stamp"],parts=parts)
    job=first["job"]
    old=sync.scan(index,job)
    item["parent_hashes"]=first["hashes"]
    target,expr=(("access.py::read_roles","user['roles']") if project=="tickets" else (spec["key"],"self.page(number)"))
    path=Path(first["directory"])/"candidate"/first["mapping"][target].split("::")[0]
    text=path.read_text(encoding="utf8")
    if text.count("return "+expr+"\n")!=1:
        raise ValueError("Unexpected implementation")
    path.write_bytes(text.replace("return "+expr+"\n","return ("+expr+")\n").encode())
    edit=sync.scan(index,job)
    item["edit"]=dict(before=fingerprint(old["nodes"]),changes=[dict(key=d["key"],fields=d["fields"])
                   for d in edit["changed"]],file=sha(path),conflict=False,target=target)
    try:
        sync.accept(index,job,old["stamp"])
    except ValueError:
        item["edit"]["conflict"]=True
    accepted=sync.accept(index,job,edit["stamp"])
    args=(index,job,accepted["stamp"],spec["module"]+"_next")
    preview=sync.plan(*args,layout=layout)
    final=sync.apply(*args,preview["stamp"],layout=layout)
    folder=Path(final["directory"])
    scan=sync.scan(index,final["job"])
    if scan["blocked"] or scan["dirty"] or old["boundary"]!=scan["boundary"]:
        raise ValueError("Readback failed")
    item["edit"].update(revision=accepted["revision"],accepted=fingerprint(accepted["nodes"]),
        final=fingerprint(scan["nodes"]),copied=sha(folder/"candidate"/final["mapping"][target].split("::")[0]),
        business=scan["business"],edges={k:len(v) for k,v in scan["boundary"].items()})
    if parts:
        item.update(parts=final["parts"],crossings=final["crossings"],packages=final["packages"],
                    migration=final["migration"])
    if layout=="flow":
        def definitions(scan):
            return {key:dict(line=n["line"],signature=n["signature"],source=fingerprint(n["source"]),
                calls=fingerprint(n["calls"]),body=n["body"]) for key,n in scan["nodes"].items()}
        item["order"]=dict(arrangement=final["arrangement"],before=definitions(accepted),after=definitions(scan))
    tests=storage/"tests"
    item.update(mode="local",selected=final["keys"],hashes=final["hashes"],mapping=final["mapping"],
                patch=sha(folder/"change.diff"),cases=spec["cases"],suites={},
                suite_hash=inventory(tests) if project=="django" else sha(ROOT/"benchmarks/suite_probe.py"))
    for side in SIDES:
        root=folder/side
        expected=final["hashes"][side]
        item[side]=probe(project,dict(spec,observe_direct=bool(parts),
                              mapping=final["mapping"] if side=="candidate" else {}),root,expected)
        item["suites"][side]=run_suite(project,root,expected,tests,item["suite_hash"])


def recalled(index,project):
    return [r["id"] for r in search(index,ALIASES[project],"bilingual",12)
            if any(reason.startswith("人工校正") for reason in r["reasons"])]


def drift(index,project,item):
    # Only the disposable fixture clone is edited, after all executable trials.
    target="access.py::read_roles" if project=="tickets" else "django/core/paginator.py::Paginator._get_page"
    node=index.node(target)
    path=index.root/node["path"]
    old=path.read_bytes()
    lines=old.splitlines(keepends=True)
    line=node["line"]-1
    lines[line]=lines[line].rstrip(b"\r\n")+b"  # drift\n"
    try:
        path.write_bytes(b"".join(lines))
        other=index.refresh()
        updated=curation.read(index)["groups"][0]
        item["drift"]=dict(snapshot=other["snapshot"],target=target,changes=updated["changes"],
                           active=updated["active"],aliases=recalled(index,project))
    finally:
        path.write_bytes(old)
        item["restored"]=index.refresh()["snapshot"]


def source_hash(root):
    return fingerprint({p.relative_to(root).as_posix():sha(p) for p in root.rglob("*.py")
                        if "__pycache__" not in p.parts})


def trial(project,storage,item,structure):
    source=ROOT/"examples/tickets"
    if project=="django":
        source=storage/"django"
        unpack(ROOT/".local/django-5.2.9-py3-none-any.whl",source)
        upstream(storage/"tests")
    root=storage/("study-"+project)
    shutil.copytree(source,root,ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
    cache=storage/"cache"
    with closing(Index(root,cache)) as idx:
        item["snapshot"]=idx.refresh()["snapshot"]
        if item["snapshot"]!=PROJECTS[project]:
            raise ValueError("Unpinned source")
        before,item["catalog_ns"]=timed(export,idx,structure,"before")
        graph=architecture.projection(idx)
        structure["ids"]=graph.kind["function"]
        item.update(stats=graph.stats,counts=before["counts"],aliases_before=recalled(idx,project))
        review_group(idx,project,item)
        item["reviewed"]=export(idx,structure,"after")["counts"]
    with closing(Index(root,cache)) as idx:
        idx.refresh()
        item["reopened"]=recalled(idx,project)
        paired(idx,project,storage,item)
        item["after"]=idx.refresh()["snapshot"]
        drift(idx,project,item)
    item["source_after"]=source_hash(source)


def evaluation(package,spec,storage,item):
    wheel=ROOT/".local"/spec["package"]
    if sha(wheel)!=spec["sha256"]:
        raise ValueError("Wheel drift")
    root=storage/("unseen-"+package)
    root.mkdir()
    with zipfile.ZipFile(wheel) as archive:
        for name in archive.namelist():
            if not name.startswith(package+"/") or not name.endswith(".py"):
                continue
            path=root/name
            if not path.resolve().is_relative_to(root.resolve()):
                raise ValueError("Unsafe path")
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("xb") as file:
                file.write(archive.read(name))
    with closing(Index(root,storage/"cache")) as idx:
        stats=idx.refresh()
        item.update(snapshot=stats["snapshot"],files=dict(idx.db.execute("SELECT path,hash FROM files")),
                    ids=sorted(k for k, in idx.db.execute("SELECT id FROM nodes")),rank=[],entries=[])
        for query,_ in spec["questions"]:
            hits,ns=timed(search,idx,query,"bilingual",5)
            item["rank"].append(dict(query=query,ids=[r["id"] for r in hits],ns=ns))
            result,ns=timed(boundary.discover,idx,query)
            item["entries"].append(dict(query=query,ids=[result["key"]] if result["key"] else [],ns=ns))
        if not idx.matches_disk():
            raise ValueError("Package changed")


def score_rank(item,spec):
    names=set(item["ids"])
    labels=spec["questions"]
    if (fingerprint(item["files"])!=item["snapshot"] or len(names)!=len(item["ids"])
            or any(len(r["ids"])>1 for r in item["entries"])
            or any(not set(r["ids"])<=names for r in item["entries"]+item["rank"])):
        raise ValueError("Invalid corpus or ranking")
    return dict(files=len(item["files"]),functions=len(names),missing=sum(k not in names for _,k in labels),
                retrieval=scores(labels,item["rank"]),entry=scores(labels,item["entries"])["top1"])


def assess(project,item,structure):
    expected=PROJECTS[project]
    spec=specification(project)
    comparison=cycle.compare(item,spec["keys"])
    edit=item["edit"]
    scope=item["discovery"]
    d=item["drift"]
    for part in ("before","after"):
        verify_partition(item["stats"],structure[part],structure["ids"])
    manual=[g for g in structure["after"]["groups"] if g["kind"]=="manual"]
    suite_hash=("5feabd510dcd746f6440bbc8c74518f0a1dafc7e277db1c58dd8512bd57f12ff"
                if project=="django" else sha(ROOT/"benchmarks/suite_probe.py"))
    keys=sorted(spec["keys"])
    checks=dict(discovery=scope["key"]==spec["key"] and sorted(scope["members"])==keys and not scope["bounded"],
        source=item["after"]==item["snapshot"]==item["restored"]==item["source_after"]==item["hashes"]["baseline"]==expected,
        review=len(manual)==1 and manual[0]["keys"]==keys and item["review"]["updated"]==[edit["business"]]
               and edit["business"]["label"]==ALIASES[project] and not item["aliases_before"]
               and item["reopened"][0]==spec["key"] and sorted(item["reopened"])==keys,
        stale=d["target"] in d["changes"] and d["snapshot"]!=expected and not d["active"] and not d["aliases"],
        sync=edit["revision"]==2 and edit["accepted"]==edit["final"]!=edit["before"] and edit["file"]==edit["copied"]
             and edit["conflict"] and edit["changes"]==[dict(key=edit["target"],fields=["source"])]
             and sorted(item["mapping"])==item["selected"]==keys and item["hashes"]["candidate"]!=expected,
        behavior=item["cases"]==spec["cases"] and comparison["status"]=="matched" and item["suite_hash"]==suite_hash
             and all(expected_suite(project,item["suites"][s]["rows"]) for s in SIDES))
    return dict(checks=checks,counts=item["counts"],reviewed=item["reviewed"],matched=comparison["matched"],
                suite=suite_result(item["suites"]["baseline"]["rows"]),suggestions=len(scope["suggestions"]),
                catalog_ns=item["catalog_ns"])


def summarize(raw,structures,holdout):
    trials={p:assess(p,raw[p],structures[p]) for p in PROJECTS}
    ranking={"rich":score_rank(raw["rich"],load(BLIND))}
    if holdout:
        ranking["click"]=score_rank(raw["click"],load(CLICK))
    good=not raw["requests"] and all(all(t["checks"].values()) for t in trials.values())
    return dict(status="matched" if good else "failed",projects=trials,ranking=ranking)


def model_metrics(raw):
    record,=raw["records"]
    expected=PROJECTS["tickets"]
    if (record["stage"]!="architecture" or record["model"]!=CHAT or raw["snapshot"]!=expected
            or raw["after"]!=expected or source_hash(ROOT/"examples/tickets")!=expected):
        raise ValueError("Unpinned model input")
    allowed={}
    for file in sorted((ROOT/"examples/tickets").glob("*.py")):
        for n in extract(file.name,file.read_text(encoding="utf8")):
            allowed[n["id"]]={s["line"] for s in n["control"]["steps"] if s["kind"]!="limit"}
    claims=[c for g in raw["groups"] for c in g]
    if record["state"] in ("live","cache"):
        if (sorted(c["id"] for c in claims)!=sorted(TICKETS["nodes"])
                or any(type(c["line"])!=int or c["line"] not in allowed[c["id"]] for c in claims)):
            raise ValueError("Missing or wrong citation")
    elif claims:
        raise ValueError("Invalid model result")
    return dict(state=record["state"],groups=len(raw["groups"]),citations=len(claims))


def ticket_model():
    if git("status","--porcelain"):
        raise ValueError("Clean revision required")
    name=datetime.now(timezone.utc).strftime("advice-%Y%m%dT%H%M%SZ")
    out=ROOT/"benchmarks/runs"/name
    out.mkdir(parents=True)
    data=dict(start=utc(),revision=git("rev-parse","HEAD"))
    with closing(Index(ROOT/"examples/tickets",ROOT/".local"/name)) as idx:
        data["snapshot"]=idx.refresh()["snapshot"]
        if data["snapshot"]!=PROJECTS["tickets"] or not idx.matches_disk():
            raise ValueError("Expected public ticket fixture")
        idx.online=True
        result=insight.suggest(idx,insight.catalog(idx)["stamp"])
        data.update(after=idx.refresh()["snapshot"],end=utc(),records=result["records"],
            groups=[[dict(id=c["id"],line=c["line"],digest=fingerprint([g["label"],c["summary"],c["entities"]]))
                     for c in g["claims"]] for g in result["suggestions"]])
    save(out/"raw.json",data)
    save(out/"summary.json",model_metrics(data))
    seal(out)
    verify(out)


def verify(folder):
    check_files(folder)
    if folder.name.startswith("advice-"):
        result=model_metrics(load(folder/"raw.json"))
        if result!=load(folder/"summary.json"):
            raise ValueError("Invalid summary")
        print(folder.name,result)
        return
    meta=load(folder/"manifest.json")
    if (meta["format"]!="architecture-learning/1" or meta["dirty"] or meta["wheel"]!=WHEEL_HASH
            or meta["sdist"]!=SOURCE or meta["deps"]!=DEPS or any(sha(p)!=h or
            meta["inputs"][p.relative_to(ROOT).as_posix()]!=h for p,h in INPUTS.items())):
        raise ValueError("Drift")
    structures=json.loads(gzip.decompress((folder/"structure.json.gz").read_bytes()))
    result=summarize(load(folder/"raw.json"),structures,meta["holdout"])
    if result!=load(folder/"summary.json") or result["status"]!="matched":
        raise ValueError("Failed or inconsistent run")
    print(folder.name,result["status"],result["ranking"],flush=True)


def run(holdout):
    if git("status","--porcelain") or any(sha(p)!=h for p,h in INPUTS.items()):
        raise ValueError("Clean revision and pinned inputs required")
    name=datetime.now(timezone.utc).strftime("learning-%Y%m%dT%H%M%SZ")
    out=ROOT/"benchmarks/runs"/name
    storage=ROOT/".local"/name
    out.mkdir(parents=True)
    storage.mkdir(parents=True)
    print(name,flush=True)
    meta=dict(format="architecture-learning/1",revision=git("rev-parse","HEAD"),start=utc(),
              holdout=holdout,python=sys.version,platform=platform.system(),wheel=WHEEL_HASH,sdist=SOURCE,deps=DEPS,
              inputs={p:sha(ROOT/p) for p in git("ls-files","atlas","examples","tests","benchmarks").splitlines()})
    save(out/"manifest.json",meta)
    raw,structures,result={},{},dict(status="failed")
    with patch("atlas.providers.post",side_effect=RuntimeError("Offline trials")) as guard:
        try:
            for stage in ("tickets","django"):
                raw[stage]={}
                structures[stage]={}
                trial(stage,storage,raw[stage],structures[stage])
                result_item=assess(stage,raw[stage],structures[stage])
                print(stage,result_item["checks"],flush=True)
                if not all(result_item["checks"].values()):
                    raise ValueError("Failed trial")
            for stage,path in [("rich",BLIND)]+([("click",CLICK)] if holdout else []):
                raw[stage]={}
                evaluation(stage,load(path),storage,raw[stage])
            raw["requests"]=guard.call_count
            result=summarize(raw,structures,holdout)
        except (Exception,KeyboardInterrupt) as exc:
            raw["error"]=dict(stage=stage,type=type(exc).__name__)
            raise
        finally:
            raw["requests"]=guard.call_count
            save(out/"raw.json",raw)
            save(out/"summary.json",result)
            (out/"structure.json.gz").write_bytes(gzip.compress(json.dumps(structures,sort_keys=True).encode(),mtime=0))
            meta.update(end=utc(),dirty=bool(git("status","--porcelain","--untracked-files=no")
                or git("rev-parse","HEAD")!=meta["revision"]))
            save(out/"manifest.json",meta)
            seal(out)
    verify(out)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    choice=parser.add_mutually_exclusive_group()
    choice.add_argument("--holdout",action="store_true")
    choice.add_argument("--ticket-model",action="store_true")
    choice.add_argument("--verify",type=Path)
    args=parser.parse_args()
    if args.verify:
        verify(args.verify)
    elif args.ticket_model:
        ticket_model()
    else:
        run(args.holdout)
