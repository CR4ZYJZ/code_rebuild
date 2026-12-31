"""Offline project architecture, checked copies and preregistered holdout."""
import argparse
import ast
from collections import Counter
from contextlib import closing
from datetime import datetime,timezone
import gzip
import json
from pathlib import Path
import platform
import sys
from unittest.mock import patch
import zipfile

from atlas import architecture,boundary,team
from atlas.index import Index
from atlas.registry import fingerprint
from atlas.search import search
from examples.dispatch_demo import quote_code
from examples.dispatch_demo.business import Studio,DEFAULT
from .cycle_run import assess,INPUTS,measure,METHODS,PROJECTS,scores
from .engineering_run import expected_suite,upstream,SOURCE
from .node_run import specification
from .refactor_run import DEPS
from .run import git,save,timed,utc
from .scale_run import WHEEL_HASH,unpack
from .verify import ROOT,load,sha,seal,check_files

BLIND=ROOT/"benchmarks/unseen.json"
LOCKS={**INPUTS,BLIND:"9ac98162971eb19206306a33e97d9d298ad7c453faaf7a7fa0f7e94070b9f878"}
LEVELS={"modules":"module_edges","features":"feature_edges","business":"business_edges"}


def definitions(root):
    rows=[]
    for path in sorted(root.rglob("*.py")):
        module=ast.parse(path.read_bytes(),filename=path.name)
        for obj in module.body:
            for fn in (obj.body if isinstance(obj,ast.ClassDef) else [obj]):
                if isinstance(fn,(ast.FunctionDef,ast.AsyncFunctionDef)):
                    name=(obj.name+"." if obj is not fn else "")+fn.name
                    rows.append([path.relative_to(root).as_posix(),name,fn.lineno])
    return rows


def structure(index):
    graph,cold=timed(architecture.projection,index)
    again,warm=timed(architecture.projection,index)
    data=graph.export()
    ids={n["id"]:i for i,n in enumerate(data["functions"])}
    def sites():
        for a,b,raw in index.db.execute("SELECT src,dst,site FROM edges"):
            site=json.loads(raw)
            yield [ids[a],ids[b],site["line"],site["order"],fingerprint(site["condition"])]
    result=dict(stamp=graph.stamp,snapshot=graph.snapshot,cold_ns=cold,warm_ns=warm,cached=again is graph,
                stats=data["stats"],definitions=definitions(index.root),sql=fingerprint(sorted(sites())),
                functions=[[n["id"],n["line"],n["unresolved"]] for n in data["functions"]],
                calls=[[ids[e["source"]],ids[e["target"]],e["line"],e["order"],fingerprint(e["condition"])]
                       for e in data["calls"]],entries=[{k:v for k,v in e.items() if k!="title"} for e in data["entries"]],
                cycles=data["cycles"],module_cycles=data["module_cycles"],
                files={p:sha(index.root/p) for p in graph.files})
    for field,links in LEVELS.items():
        result[field]=[dict(id=g["id"],members=[ids[k] for k in g["members"]],internal=g["internal"],
                            basis=g.get("basis"),entry=g.get("entry")) for g in data[field]]
        result[links]=[[e["source"],e["target"],e["count"]] for e in data[links]]
    return result


def score(raw):
    stats,functions,calls=raw["stats"],raw["functions"],raw["calls"]
    keys={k for k,_,_ in functions}
    if (len(keys)!=len(functions) or len(keys)!=stats["functions"] or len(calls)!=stats["calls"]
            or stats["files"]!=len(raw["files"]) or fingerprint(raw["files"])!=raw["snapshot"]
            or fingerprint(sorted(calls))!=raw["sql"] or not raw["cached"]
            or len(raw["entries"])!=stats["entries"] or len(raw["cycles"])!=stats["cycles"]
            or len(raw["module_cycles"])!=stats["module_cycles"]
            or any(e["id"] not in keys for e in raw["entries"])
            or sum(u for _,_,u in functions)!=stats["unresolved"] or any(u<0 for _,_,u in functions)):
        raise ValueError("Index or site mismatch")
    sites={}
    for field,links in LEVELS.items():
        groups=raw[field]
        owner={i:g["id"] for g in groups for i in g["members"]}
        if (len(groups)!=stats[field] or len({g["id"] for g in groups})!=len(groups)
                or sum(len(g["members"]) for g in groups)!=len(functions)
                or set(owner)!=set(range(len(functions)))):
            raise ValueError("Broken partition")
        edges=Counter((owner[a],owner[b]) for a,b,*_ in calls)
        internal=sum(edges[g["id"],g["id"]] for g in groups)
        external=sorted([a,b,n] for (a,b),n in edges.items() if a!=b)
        if (any(g["internal"]!=edges[g["id"],g["id"]] for g in groups)
                or sorted(raw[links])!=external):
            raise ValueError("Non-conservative aggregation")
        sites[field]=dict(internal=internal,crossing=len(calls)-internal)
    business=raw["business"]
    shared=sum(len(g["members"]) for g in business if g["basis"]=="shared")
    isolated=sum(len(g["members"]) for g in business if g["basis"]=="isolated")
    if (shared!=stats["shared_business_functions"] or isolated!=stats["isolated"]
            or sorted(g["entry"] for g in business if g["basis"]=="entry")!=sorted(e["id"] for e in raw["entries"])):
        raise ValueError("Bad ownership")
    reference=Counter(tuple(r) for r in raw["definitions"])
    actual=Counter((key.split("::",1)[0],key.split("::",1)[1].split("@")[0],line)
                   for key,line,_ in functions)
    return dict(stats=stats,sites=sites,definitions=sum(reference.values()),matched=sum((reference & actual).values()),
                missing=[list(row) for row in (reference-actual).elements()],
                cross_file_entries=sum(e["files"]>1 for e in raw["entries"]),
                bounded=sum(e["bounded"] for e in raw["entries"]),cold_ns=raw["cold_ns"],warm_ns=raw["warm_ns"])


def unpack_blind(target):
    spec=load(BLIND)
    wheel=ROOT/".local"/spec["package"]
    if sha(BLIND)!=LOCKS[BLIND] or sha(wheel)!=spec["sha256"]:
        raise ValueError("Holdout drift")
    target.mkdir()
    with zipfile.ZipFile(wheel) as archive:
        for name in archive.namelist():
            if name.startswith("rich/") and name.endswith(".py"):
                path=target/name
                if not path.resolve().is_relative_to(target.resolve()):
                    raise ValueError("Unsafe path")
                path.parent.mkdir(exist_ok=True,parents=True)
                with path.open("xb") as file:
                    file.write(archive.read(name))


def blind(index,log=None):
    labels=load(BLIND)["questions"]
    result={} if log is None else log
    result.update(rank={m:[] for m in METHODS},entries=[],missing=[])
    for query,_ in labels:
        for method in METHODS:
            rows,ns=timed(search,index,query,method,5)
            result["rank"][method].append(dict(query=query,ids=[r["id"] for r in rows],ns=ns))
        view,ns=timed(boundary.discover,index,query)
        result["entries"].append(dict(query=query,ids=[view["key"]] if view["key"] else [],ns=ns))
    ids={r[0] for r in index.db.execute("SELECT id FROM nodes")}
    result["missing"]=[k for _,k in labels if k not in ids]
    return result


def blind_score(result,ids=None):
    labels=load(BLIND)["questions"]
    if (set(result["rank"])!=set(METHODS) or any(len(r["ids"])>1 for r in result["entries"])
            or ids is not None and (result["missing"]!=[k for _,k in labels if k not in ids]
            or any(k not in ids for rows in [*result["rank"].values(),result["entries"]] for r in rows for k in r["ids"]))):
        raise ValueError("Invalid holdout")
    return dict(missing=len(result["missing"]),entry=scores(labels,result["entries"])["top1"],
                retrieval={m:scores(labels,rows) for m,rows in result["rank"].items()})


def roundtrip(path):
    with closing(Studio(path)) as app:
        initial=app.start([12000,18000])
        key=initial["id"]
        graph=app.change(key,1,"insert","operator","sum","coupon")
        source=quote_code.export(app,key)["code"]
        updated=source.replace("shipping","express")
        plan=quote_code.preview(app,key,graph["revision"],updated)
        new=quote_code.apply(app,key,graph["revision"],updated,"operator",plan["stamp"])
        back=quote_code.export(app,key)["code"]
        waiting=app.run(key)
        app.change(key,waiting["revision"],"approve","reviewer")
        done=app.run(key)
        return dict(route=graph["route"],source=source,updated=updated,back=back,roundtrip=new["route"],
                    events=done["events"],value=done["value"],status=done["status"],template=app.template()["route"])


def summarize(raw,structures,holdout):
    projects={}
    for project in ("tickets","django"):
        item=raw[project]
        data=structures[project]
        result=assess(project,item,False)
        result["map"]=score(data)
        def policy(rows):
            return expected_suite(project,rows)
        for label,verdict in ([("cycle","matched"),("rehearsal","partial")] if project=="tickets" else [("cycle","matched")]):
            journal=item[label]
            check=team.audit(item["discovery"],journal,specification(project)["cases"],policy,
                             item if label=="cycle" else None)
            result["checks"][label]=(check==verdict and data["snapshot"]==PROJECTS[project]
                                      and journal["handoffs"][0]["data"]["map"]==data["stamp"])
        projects[project]=result
    q=raw["quote"]
    checks=dict(projects=all(all(r["checks"].values()) for r in projects.values()),
                offline=raw["requests"]==0 and all(not raw[p]["model"] and raw[p]["mode"]=="local" for p in PROJECTS),
                quote=(q["source"]==quote_code.encode(q["route"]) and q["updated"]==q["back"]==quote_code.encode(q["roundtrip"])
                       and q["roundtrip"]==["sum","coupon","express","review","quote"] and q["template"]==DEFAULT
                       and q["value"]==30800 and q["status"]=="completed" and any(e["event"]=="code" for e in q["events"])))
    result=dict(status="matched" if all(checks.values()) else "failed",checks=checks,projects=projects)
    if holdout:
        data=structures["rich"]
        result["rich"]=dict(map=score(data),**blind_score(raw["rich"],{k for k,*_ in data["functions"]}))
    return result


def verify(path):
    check_files(path)
    meta=load(path/"manifest.json")
    if (meta["format"]!="system-map/1" or meta["dirty"] or meta["wheel"]!=WHEEL_HASH or meta["sdist"]!=SOURCE
            or meta["deps"]!=DEPS or any(sha(p)!=h or meta["inputs"][p.relative_to(ROOT).as_posix()]!=h
                                         for p,h in LOCKS.items())):
        raise ValueError("Configuration mismatch")
    structures=json.loads(gzip.decompress((path/"structure.json.gz").read_bytes()))
    result=summarize(load(path/"raw.json"),structures,meta["blind"])
    if result!=load(path/"summary.json") or result["status"]!="matched":
        raise ValueError("Failed or inconsistent measurements")
    print(path.name,"verified",result["checks"],flush=True)


def run(holdout):
    if git("status","--porcelain") or any(sha(p)!=h for p,h in LOCKS.items()):
        raise ValueError("Clean checkout and locked inputs required")
    name=datetime.now(timezone.utc).strftime("system-%Y%m%dT%H%M%SZ")
    out=ROOT/"benchmarks/runs"/name
    storage=ROOT/".local"/name
    out.mkdir(parents=True)
    storage.mkdir(parents=True)
    meta=dict(format="system-map/1",revision=git("rev-parse","HEAD"),start=utc(),blind=holdout,
              python=sys.version,platform=platform.system(),wheel=WHEEL_HASH,sdist=SOURCE,deps=DEPS,
              inputs={p:sha(ROOT/p) for p in git("ls-files","atlas","examples","tests","benchmarks").splitlines()})
    save(out/"manifest.json",meta)
    print(name,flush=True)
    raw,structures,result={},{},dict(status="failed")
    guard=patch("atlas.providers.post",side_effect=RuntimeError("Offline experiment"))
    provider=guard.start()
    try:
        for stage in (["tickets","django","rich"] if holdout else ["tickets","django"]):
            root=ROOT/"examples/tickets"
            if stage=="django":
                root=storage/"django"
                unpack(ROOT/".local/django-5.2.9-py3-none-any.whl",root)
                upstream(storage/"tests")
            elif stage=="rich":
                root=storage/"holdout"
                unpack_blind(root)
            with closing(Index(root,storage/"cache")) as index:
                _,index_ns=timed(index.refresh)
                data=structures[stage]=structure(index)
                data["index_ns"]=index_ns
                counts=score(data)
                print(stage,counts["matched"],"/",counts["definitions"],counts["sites"],flush=True)
                if stage=="rich":
                    raw[stage]={}
                    blind(index,raw[stage])
                else:
                    item=raw[stage]={}
                    measure(stage,index,storage,item,False,None,collaborate=True)
                    if not all(assess(stage,item,False)["checks"].values()):
                        raise ValueError("Failed trials")
                if not index.matches_disk():
                    raise ValueError("Source drift")
            if stage=="tickets":
                raw["quote"]=roundtrip(storage/"quote.sqlite")
        stage="summary"
        raw["requests"]=provider.call_count
        result=summarize(raw,structures,holdout)
    except (Exception,KeyboardInterrupt) as exc:
        raw["error"]=dict(stage=stage,type=type(exc).__name__)
        raise
    finally:
        guard.stop()
        raw["requests"]=provider.call_count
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
    parser.add_argument("--blind",action="store_true")
    parser.add_argument("--verify",type=Path)
    args=parser.parse_args()
    if args.verify:
        verify(args.verify)
    else:
        run(args.blind)
